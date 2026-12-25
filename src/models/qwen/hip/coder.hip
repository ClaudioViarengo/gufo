// Native gfx1151 Qwen3-Coder path. Each wave computes one output row
// for a tile of prompt positions sharing a Q5_K matrix.
#include <gufo/ext/experimental/hybrid.hpp>
#include <hip/hip_fp16.h>
#include <hip/hip_runtime.h>

#include <cmath>
#include <cstdint>

namespace gufo::models::qwen::coder {
using Byte = unsigned char;
using Ptr = const Byte*;
constexpr int top = 8, experts = 128, layers = 67, tile = 8;
constexpr int maxBatch = 128;
struct Routing {
  int ids[maxBatch * top];
  int rows[experts][maxBatch];
  int count[experts];
  int group[experts + maxBatch * top / tile];
  int groups;
};
__device__ float scale(Ptr b) {
  return __half2float(*reinterpret_cast<const __half*>(b));
}
__device__ float sum(float v) {
#pragma unroll
  for (int n = 16; n; n /= 2)
    v += __shfl_xor(v, n, 32);
  return v;
}
__device__ float unpack(Ptr b, int j, int lane) {
  Ptr s = b + 4;
  int d = j < 4 ? s[j] & 63 : (s[j + 4] & 15) | ((s[j - 4] >> 6) << 4);
  int m = j < 4 ? s[j + 4] & 63 : (s[j + 4] >> 4) | ((s[j] >> 6) << 4);
  int v = ((b[48 + (j / 2) * 32 + lane] >> (4 * (j % 2))) & 15) |
          (((b[16 + lane] >> j) & 1) << 4);
  return scale(b) * d * v - scale(b + 2) * m;
}
struct Tokens {
  int id[maxBatch];
};
__global__ void embed(Ptr table, Tokens input, float* x, int* position,
                      int pos) {
  if (!blockIdx.x && !blockIdx.y && !threadIdx.x)
    *position = pos;
  int i = blockIdx.x * 256 + threadIdx.x, t = blockIdx.y;
  x[t * 2048 + i] =
      unpack(table + (input.id[t] * 8 + i / 256) * 176, (i % 256) / 32, i % 32);
}
// Pack token/top-k slots into disjoint expert lists without a CPU roundtrip.
// An expert occurs at most once in each token's top eight.
__global__ void group(Routing* r, int batch) {
  int t = threadIdx.x;
  r->count[t] = 0;
  if (!t)
    r->groups = 0;
  __syncthreads();
  for (int i = t; i < batch * top; i += experts) {
    int e = r->ids[i];
    int idx = atomicAdd(&r->count[e], 1);
    r->rows[e][idx] = i;
  }
  __syncthreads();
  int count = (r->count[t] + tile - 1) / tile;
  int base = atomicAdd(&r->groups, count);
  for (int j = 0; j < count; ++j)
    r->group[base + j] = t * maxBatch + j * tile;
}

enum Kind { Qkv, Output, Expand, Down };
template<Kind kind, int T>
__global__ void project(Ptr w, Ptr other, Ptr third,
                        const float* __restrict__ x, float* __restrict__ y,
                        const Routing* __restrict__ routes, int batch) {
  constexpr bool moe = kind == Expand || kind == Down;
  constexpr int cols = kind == Down ? 768 : kind == Output ? 4096 : 2048;
  constexpr int rows = kind == Expand ? 768 : 2048;
  constexpr int stride = kind == Qkv ? 5120 : kind == Expand ? 1536 : 2048;
  constexpr int M = T == 1 ? 1 : 2;
  int row = (blockIdx.x * 4 + threadIdx.x / 32) * M, lane = threadIdx.x % 32;
  int start = blockIdx.y * T;
  int in[T], out[T], valid;
  if constexpr (moe) {
    int e;
    if constexpr (T == 1) {
      e = routes->ids[start];
      valid = 1;
      in[0] = kind == Down ? start : start / top;
      out[0] = start;
    } else {
      if (int(blockIdx.y) >= routes->groups)
        return;
      int key = routes->group[blockIdx.y];
      e = key / maxBatch;
      start = key % maxBatch;
      valid = routes->count[e] - start;
#pragma unroll
      for (int t = 0; t < T; ++t) {
        int slot = routes->rows[e][start + (t < valid ? t : 0)];
        in[t] = kind == Down ? slot : slot / top;
        out[t] = slot;
      }
    }
    if constexpr (kind == Expand)
      if (row >= 768)
        w = other;
    w += size_t(e * rows + (row % rows)) * (cols / 256 * 176);
  } else {
    valid = batch - start;
#pragma unroll
    for (int t = 0; t < T; t++)
      in[t] = out[t] = start + (t < valid ? t : 0);
    int src = row;
    if constexpr (kind == Qkv)
      if (row >= 4096) {
        w = row >= 4608 ? third : other;
        src = row % 512;
      }
    w += src * (cols / 256 * 176);
  }
  if constexpr (T == 1 && kind == Expand) {
    // For decode the gate and up rows share the input and write only the
    // activated product. No second GEMV or intermediate activation pass.
    Ptr u = other + size_t(routes->ids[start] * 768 + row) * (2048 / 256 * 176);
    float gate = 0, up = 0;
#pragma unroll 1
    for (int b = 0; b < 8; b++) {
#pragma unroll
      for (int j = 0; j < 8; j++) {
        float a = x[in[0] * 2048 + b * 256 + j * 32 + lane];
        gate = fmaf(a, unpack(w + b * 176, j, lane), gate);
        up = fmaf(a, unpack(u + b * 176, j, lane), up);
      }
    }
    gate = sum(gate);
    up = sum(up);
    if (!lane)
      y[start * 768 + row] = gate * up / (1 + expf(-gate));
    return;
  }
  float acc[M][T] = {};
  constexpr int unroll = (T == 1 && !moe) ? 2 : 1;
#pragma unroll unroll
  for (int b = 0; b < cols / 256; b++) {
#pragma unroll
    for (int j = 0; j < 8; j++) {
      float xv[T];
#pragma unroll
      for (int t = 0; t < T; t++)
        xv[t] = x[in[t] * cols + b * 256 + j * 32 + lane];
#pragma unroll
      for (int r = 0; r < M; r++) {
        float a = unpack(w + (r * (cols / 256) + b) * 176, j, lane);
#pragma unroll
        for (int t = 0; t < T; t++)
          acc[r][t] = fmaf(xv[t], a, acc[r][t]);
      }
    }
  }
#pragma unroll
  for (int r = 0; r < M; r++) {
#pragma unroll
    for (int t = 0; t < T; t++) {
      float z = sum(acc[r][t]);
      if (!lane && t < valid)
        y[out[t] * stride + row + r] = z;
    }
  }
}
template<int T>
__global__ void unembed(Ptr w, const float* x, float* y) {
  int r = blockIdx.x * 4 + threadIdx.x / 32, lane = threadIdx.x % 32;
  float z[T] = {};
#pragma unroll 1
  for (int b = 0; b < 8; b++) {
    Ptr p = w + (r * 8 + b) * 210;
#pragma unroll
    for (int j = 0; j < 8; j++) {
      int lo =
          (p[64 * (j / 4) + (j % 2) * 32 + lane] >> (4 * ((j / 2) % 2))) & 15;
      int hi = (p[128 + 32 * (j / 4) + lane] >> (2 * (j % 4))) & 3;
      float a =
          scale(p + 208) *
          reinterpret_cast<const signed char*>(p + 192)[j * 2 + lane / 16] *
          ((lo + 16 * hi) - 32);
#pragma unroll
      for (int k = 0; k < T; k++)
        z[k] = fmaf(x[k * 2048 + b * 256 + j * 32 + lane], a, z[k]);
    }
  }
#pragma unroll
  for (int k = 0; k < T; k++) {
    float total = sum(z[k]);
    if (!lane)
      y[k * 151936 + r] = total;
  }
}
template<int count>
__global__ void norm(Ptr weight, float* x, float* y, const float* residual,
                     const float* weights) {
  int b = blockIdx.x, t = threadIdx.x;
  x += b * 2048;
  if (y)
    y += b * 2048;
  if constexpr (count > 0)
    residual += b * count * 2048;
  // Parallelize the residual load, then reduce the original 32 columns
  // in their original order to avoid changing which experts are selected.
  __shared__ float vals[2048], inv;
#pragma unroll
  for (int i = t; i < 2048; i += 256) {
    float val = x[i];
    if constexpr (count == 1)
      val += residual[i];
    if constexpr (count == 8) {
      float v = 0;
#pragma unroll
      for (int e = 0; e < 8; e++)
        v += weights[b * 8 + e] * residual[e * 2048 + i];
      val += v;
    }
    if constexpr (count != 0)
      x[i] = val;
    vals[i] = val;
  }
  __syncthreads();
  if (t < 32) {
    float z = 0;
#pragma unroll
    for (int i = t; i < 2048; i += 32)
      z += vals[i] * vals[i];
    float v = sum(z);
    if (!t)
      inv = rsqrtf(v / 2048 + 1e-6f);
  }
  __syncthreads();
  for (int i = t; i < 2048; i += 256)
    y[i] = vals[i] * inv * reinterpret_cast<const float*>(weight)[i];
}
__global__ void gate(Ptr w, const float* x, float* scores) {
  int t = threadIdx.x % 32, r = blockIdx.x * 4 + threadIdx.x / 32,
      b = blockIdx.y;
  float v = 0;
  for (int i = t; i < 2048; i += 32)
    v = fmaf(x[b * 2048 + i], reinterpret_cast<const float*>(w)[r * 2048 + i],
             v);
  v = sum(v);
  if (!t)
    scores[b * 128 + r] = v;
}
__global__ void router(const float* scores, Routing* routes, float* weights) {
  int t = threadIdx.x, b = blockIdx.x;
  float a[4];
  for (int j = 0; j < 4; j++)
    a[j] = scores[b * 128 + j * 32 + t];
  float z = 0, m = 0, ws[8];
#pragma unroll 1
  for (int i = 0; i < 8; i++) {
    float best = a[0];
    int p = t;
#pragma unroll
    for (int j = 1; j < 4; j++)
      if (a[j] > best) {
        best = a[j];
        p = j * 32 + t;
      }
#pragma unroll
    for (int n = 16; n; n /= 2) {
      float v = __shfl_xor(best, n, 32);
      int j = __shfl_xor(p, n, 32);
      if (v > best || (v == best && j < p)) {
        best = v;
        p = j;
      }
    }
    if (!i)
      m = best;
    if (!t)
      routes->ids[b * 8 + i] = p;
    ws[i] = expf(best - m);
    z += ws[i];
#pragma unroll
    for (int j = 0; j < 4; j++)
      if (j * 32 + t == p)
        a[j] = -INFINITY;
  }
  if (!t)
    for (int j = 0; j < 8; j++)
      weights[b * 8 + j] = ws[j] / z;
}
__global__ void activate(const float* projections, float* hidden) {
  int slot = blockIdx.y, i = blockIdx.x * 256 + threadIdx.x;
  const float* p = projections + slot * 1536;
  float g = p[i];
  hidden[slot * 768 + i] = g * p[768 + i] / (1 + expf(-g));
}
// 32-token tiles. Consecutive lanes read keys at adjacent positions and
// values at adjacent channels. Never expose a later prompt token to a query.
__global__ void rope(float* qkv, Ptr qn, Ptr kn, __half* kv, __half* spill,
                     int resident, const int* position) {
  int h = blockIdx.x, t = threadIdx.x, b = blockIdx.y;
  float* x = qkv + b * 5120 + 128 * h;
  const float* w = reinterpret_cast<const float*>(h < 32 ? qn : kn);
  float z = 0;
  for (int j = t; j < 128; j += 32)
    z += x[j] * x[j];
  float a = rsqrtf(sum(z) / 128 + 1e-6f);
  int index = *position + b;
  for (int i = t; i < 64; i += 32) {
    float angle = index * powf(1e7f, -float(i) / 64);
    float c = cosf(angle), s = sinf(angle), l = x[i] * a * w[i],
          r = x[i + 64] * a * w[i + 64];
    if (h < 32) {
      x[i] = c * l - s * r;
      x[i + 64] = s * l + c * r;
    } else {
      int offset = index;
      if (index >= resident) {
        kv = spill;
        offset -= resident;
      }
      auto tile_base = kv + size_t(offset / 32) * 32768 + (h - 32) * 8192;
      auto key = tile_base + index % 32;
      auto value = tile_base + 4096 + 128 * (index % 32);
      key[i * 32] = __float2half(c * l - s * r);
      key[(i + 64) * 32] = __float2half(s * l + c * r);
      value[i] = __float2half(x[512 + i]);
      value[i + 64] = __float2half(x[576 + i]);
    }
  }
}
constexpr int packedTile = 32768 + 1024 * sizeof(__half);
struct PackedView {
  unsigned char* local;
  unsigned char* staging;
  int rows;
  __device__ unsigned char* tileAt(int row) const {
    return row < rows ? local + (row / 32) * packedTile
                      : staging + ((row - rows) / 32) * packedTile;
  }
};
// Decode directly from packed cache. Reproduce the FP16 rounding of
// restoreTail, including the scale shared by each 32-channel group.
__device__ __forceinline__ float unpackByte(const unsigned char* tile, int head,
                                            int index, int scale) {
  auto scales = reinterpret_cast<const __half*>(tile + 32768);
  float step = __half2float(scales[head * 256 + scale]);
  int v = reinterpret_cast<const signed char*>(tile)[head * 8192 + index];
  return __half2float(__float2half(step * v));
}
// Group query heads sharing a KV head once the context fills enough waves.
template<int S, int G, bool Packed = false>
__global__ void attention(const float* q, const __half* kv, const __half* spill,
                          int resident, const int* position, float* partial,
                          float* out, PackedView view) {
  int t = threadIdx.x, h = blockIdx.x * G, b = blockIdx.y,
      start = blockIdx.z * S;
  int n = min(S, *position + b + 1 - start);
  if (n <= 0)
    return;
  q += b * 5120 + h * 128;
  kv = start < resident ? kv + size_t(start) * 1024
                        : spill + size_t(start - resident) * 1024;
  kv += h / 8 * 8192;
  const bool fromPacked = Packed && start >= resident;
  // The resident boundary is a multiple of the split size unless
  // the complete tail is on device.
  auto packed = fromPacked ? view.tileAt(start - resident) : nullptr;
  __shared__ float part[G][128], scores[G][S], query[G][128];
  float m[G], z[G] = {}, y[G] = {};
#pragma unroll
  for (int r = 0; r < G; r++) {
    m[r] = -INFINITY;
    query[r][t] = q[128 * r + t];
  }
  __syncthreads();
  for (int j = t; j < n; j += 128) {
    const auto* key = kv + (j / 32) * 32768 + j % 32;
    float a[G] = {};
#pragma unroll 16
    for (int i = 0; i < 128; i++) {
      float k = fromPacked ? unpackByte(packed + (j / 32) * packedTile, h / 8,
                                        i * 32 + j % 32, i / 32 * 32 + j % 32)
                           : __half2float(key[i * 32]);
#pragma unroll
      for (int r = 0; r < G; r++)
        a[r] = fmaf(query[r][i], k, a[r]);
    }
#pragma unroll
    for (int r = 0; r < G; r++) {
      scores[r][j] = a[r] * 0.08838834765f;
      m[r] = fmaxf(m[r], scores[r][j]);
    }
  }
  for (int r = 0; r < G; r++)
    part[r][t] = m[r];
  __syncthreads();
  for (int s = 64; s; s /= 2) {
    if (t < s)
      for (int r = 0; r < G; r++)
        part[r][t] = fmaxf(part[r][t], part[r][t + s]);
    __syncthreads();
  }
  for (int r = 0; r < G; r++)
    m[r] = part[r][0];
  __syncthreads();
  for (int j = t; j < n; j += 128)
    for (int r = 0; r < G; r++) {
      scores[r][j] = expf(scores[r][j] - m[r]);
      z[r] += scores[r][j];
    }
  for (int r = 0; r < G; r++)
    part[r][t] = z[r];
  __syncthreads();
  for (int s = 64; s; s /= 2) {
    if (t < s)
      for (int r = 0; r < G; r++)
        part[r][t] += part[r][t + s];
    __syncthreads();
  }
#pragma unroll 8
  for (int j = 0; j < n; j++) {
    float v =
        fromPacked
            ? unpackByte(packed + (j / 32) * packedTile, h / 8,
                         4096 + (j % 32) * 128 + t, 128 + t / 32 * 32 + j % 32)
            : __half2float(kv[(j / 32) * 32768 + 4096 + (j % 32) * 128 + t]);
#pragma unroll
    for (int r = 0; r < G; r++)
      y[r] += scores[r][j] * v;
  }
  for (int r = 0; r < G; r++) {
    if (gridDim.z == 1)
      out[(b * 32 + h + r) * 128 + t] = y[r] / part[r][0];
    else {
      float* p = partial + ((b * 32 + h + r) * gridDim.z + blockIdx.z) * 132;
      p[t] = y[r];
      if (!t) {
        p[128] = m[r];
        p[129] = part[r][0];
      }
    }
  }
}
template<int S>
__global__ void merge(const float* partial, float* out, const int* position,
                      int parts) {
  int t = threadIdx.x, h = blockIdx.x, b = blockIdx.y;
  int n = (*position + b) / S + 1;
  auto p = partial + (b * 32 + h) * parts * 132;
  float m = p[128];
  for (int j = 1; j < n; j++)
    m = fmaxf(m, p[j * 132 + 128]);
  float z = 0, y = 0;
  for (int j = 0; j < n; j++) {
    float a = expf(p[j * 132 + 128] - m);
    y += a * p[j * 132 + t];
    z += a * p[j * 132 + 129];
  }
  out[(b * 32 + h) * 128 + t] = y / z;
}
// A long decode has up to 1024 partials per head. Fetch their maxima
// cooperatively, then accumulate the rows in the original order.
__global__ void mergeDeep(const float* partial, float* out, const int* position,
                          int parts) {
  int t = threadIdx.x, h = blockIdx.x, b = blockIdx.y;
  int n = (*position + b) / 256 + 1;
  auto p = partial + (b * 32 + h) * parts * 132;
  __shared__ float factors[1024], waves[4];
  float m = -INFINITY;
  for (int j = t; j < n; j += 128) {
    float a = p[j * 132 + 128];
    factors[j] = a;
    m = fmaxf(m, a);
  }
#pragma unroll
  for (int j = 16; j > 0; j >>= 1)
    m = fmaxf(m, __shfl_xor(m, j));
  if (t % 32 == 0)
    waves[t / 32] = m;
  __syncthreads();
  m = fmaxf(fmaxf(waves[0], waves[1]), fmaxf(waves[2], waves[3]));
  for (int j = t; j < n; j += 128)
    factors[j] = expf(factors[j] - m);
  __syncthreads();
  float y = 0, z = 0;
#pragma unroll 8
  for (int j = 0; j < n; j++) {
    float a = factors[j];
    y += a * p[j * 132 + t];
    z += a * p[j * 132 + 129];
  }
  out[(b * 32 + h) * 128 + t] = y / z;
}
template<int S, int G, bool Packed = false, bool Deep = false>
void attend(const float* q, const __half* layer, const __half* spill,
            int resident, int pos, float* scratch, float* a, int B,
            hipStream_t stream, const int* position, PackedView packed = {}) {
  int parts = (pos + B + S - 1) / S;

  attention<S, G, Packed><<<dim3(32 / G, B, parts), 128, 0, stream>>>(
      q, layer, spill, resident, position, scratch, a, packed);
  if constexpr (Deep)
    mergeDeep<<<dim3(32, B), 128, 0, stream>>>(scratch, a, position, parts);
  else if (parts > 1)
    merge<S><<<dim3(32, B), 128, 0, stream>>>(scratch, a, position, parts);
}
// Long causal prefill. One wave evaluates two tokens x eight query heads
// against the same 16 keys. Keep the online softmax and sums in float.
// At the tail, mask both keys and values before any floating-point use.
using Half16 = __attribute__((__vector_size__(32))) _Float16;
using Float8 = __attribute__((__vector_size__(32))) float;
__device__ __forceinline__ Half16 fragment(const _Float16* x) {
  union {
    Half16 h;
    uint4 v[2];
  } bits;
  bits.v[0] = *reinterpret_cast<const uint4*>(x);
  bits.v[1] = *reinterpret_cast<const uint4*>(x + 8);
  return bits.h;
}
__device__ __forceinline__ void writeFragment(_Float16* x, Half16 h) {
  union {
    Half16 h;
    uint4 v[2];
  } bits;
  bits.h = h;
  *reinterpret_cast<uint4*>(x) = bits.v[0];
  *reinterpret_cast<uint4*>(x + 8) = bits.v[1];
}
template<int S>
__global__ void prefAttention(const float* q, const __half* layer,
                              const __half* spill, int resident, int pos, int B,
                              float* partial) {
  int t = threadIdx.x, c = t % 16, halfWave = t % 32 / 16,
      first = blockIdx.x * 8;
  int b = first + t / 32 * 2 + c / 8, h = blockIdx.y * 8 + c % 8,
      start = blockIdx.z * S;
  int n = min(S, pos + min(first + 8, B) - start);
  if (n <= 0)
    return;
  auto kv = start < resident ? layer + size_t(start) * 1024
                             : spill + size_t(start - resident) * 1024;
  kv += blockIdx.y * 8192;
  q += min(b, B - 1) * 5120 + h * 128;
  __shared__ __align__(16) _Float16 k[16][136], v[128][24];
  Half16 query[8];
  Float8 out[8] = {};
#pragma unroll
  for (int d = 0; d < 8; d++)
#pragma unroll
    for (int i = 0; i < 16; i++)
      query[d][i] = q[d * 16 + i];
  float m = -INFINITY, z = 0;
  for (int j = 0; j < n; j += 16) {
    auto tileKv = reinterpret_cast<const _Float16*>(kv + (j / 32) * 32768);
    Half16 newK, newV;
    int base = t / 16 * 16;
    // Coalesce both global reads, then transpose into 16-byte LDS stores.
    // Avoid reading unfinished rows from the last 16-key tile.
#pragma unroll
    for (int i = 0; i < 16; i++) {
      newK[i] = j + c < n ? tileKv[(base + i) * 32 + j % 32 + c] : (_Float16)0;
      newV[i] = j + i < n ? tileKv[4096 + (j % 32 + i) * 128 + t] : (_Float16)0;
    }
    __syncthreads();
    writeFragment(&k[c][base], newK);
    writeFragment(&v[t][0], newV);
    __syncthreads();
    Float8 score = {};
#pragma unroll
    for (int d = 0; d < 8; d++)
      score = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(
          fragment(&k[c][d * 16]), query[d], score);
    float next = m;
#pragma unroll
    for (int i = 0; i < 8; i++) {
      score[i] = start + j + i * 2 + halfWave <= pos + b
                     ? score[i] * 0.08838834765f
                     : -INFINITY;
      next = fmaxf(next, score[i]);
    }
    next = fmaxf(next, __shfl_xor(next, 16));
    // A partition with no visible keys is ignored by merge.
    if (next == -INFINITY)
      next = 0;
    float scale = expf(m - next), sum = 0;
    Half16 p;
#pragma unroll
    for (int i = 0; i < 8; i++) {
      float weight = expf(score[i] - next);
      sum += weight;
      float other = __shfl_xor(weight, 16);
      p[2 * i] = halfWave ? other : weight;
      p[2 * i + 1] = halfWave ? weight : other;
    }
    z = z * scale + (sum + __shfl_xor(sum, 16));
    m = next;
#pragma unroll
    for (int d = 0; d < 8; d++)
      out[d] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(
          fragment(&v[d * 16 + c][0]), p, out[d] * scale);
  }
  if (b >= B || start > pos + b)
    return;
  float* dst = partial + ((b * 32 + h) * gridDim.z + blockIdx.z) * 132;
#pragma unroll
  for (int d = 0; d < 8; d++)
#pragma unroll
    for (int i = 0; i < 8; i++)
      dst[16 * d + 2 * i + halfWave] = out[d][i];
  if (!halfWave) {
    dst[128] = m;
    dst[129] = z;
  }
}
template<int S>
void attendLong(const float* q, const __half* layer, const __half* spill,
                int resident, int pos, float* scratch, float* a, int B,
                hipStream_t stream, const int* position) {
  int parts = (pos + B + S - 1) / S;
  prefAttention<S><<<dim3((B + 7) / 8, 4, parts), 128, 0, stream>>>(
      q, layer, spill, resident, pos, B, scratch);
  merge<S><<<dim3(32, B), 128, 0, stream>>>(scratch, a, position, parts);
}

// A 32-token tile contains 4 heads. Store signed bytes in the original
// tiled order and one FP16 scale per group of 32 channels of a token.
// Each wave updates one group; earlier tokens are never requantized.

__global__ void storeTail(__half* x, PackedView packed, int first) {
  int token = first + blockIdx.x, group = blockIdx.y * 4 + threadIdx.x / 32;
  int head = group / 8, sub = group % 8, lane = threadIdx.x % 32;
  int channel = sub % 4 * 32 + lane, row = token % 32;
  int index =
      head * 8192 + (sub < 4 ? channel * 32 + row : 4096 + row * 128 + channel);
  auto tileBase = packed.tileAt(token);
  auto scales = reinterpret_cast<__half*>(tileBase + 32768);
  auto value = x + (token / 32) * 32768 + index;
  float v = __half2float(*value), peak = fabsf(v);
#pragma unroll
  for (int n = 16; n; n /= 2)
    peak = fmaxf(peak, __shfl_xor(peak, n));
  __half scale = __float2half(peak / 127.f);
  float step = __half2float(scale);
  if (!lane)
    scales[group * 32 + row] = scale;
  int q = step > 0 ? max(-127, min(127, int(rintf(v / step)))) : 0;
  reinterpret_cast<signed char*>(tileBase)[index] = static_cast<signed char>(q);
  *value = __float2half(q * step);
}
__global__ void restoreTail(PackedView packed, __half* x) {
  int index = blockIdx.x * 256 + threadIdx.x;
  int inner = index % 8192;
  int scale =
      (index % 32768) / 8192 * 256 +
      (inner < 4096 ? (inner / 1024) * 32 + inner % 32
                    : 128 + (inner % 128) / 32 * 32 + (inner - 4096) / 128);
  auto tileBase = packed.tileAt((index / 32768) * 32);
  float step =
      __half2float(reinterpret_cast<const __half*>(tileBase + 32768)[scale]);
  x[index] = __float2half(
      step * reinterpret_cast<const signed char*>(tileBase)[index % 32768]);
}

template<int T>
hipError_t forward(Ptr const* w, void* cache, void* hostTail, int resident,
                   int packedRows, float* work, int capacity, int pos, int B,
                   hipStream_t stream, const int* position, int outputRow,
                   ::gufo::hybrid::Projection* hybrid) {
  auto kv = static_cast<__half*>(cache);
  float *x = work, *normed = x + 2048 * B, *q = normed + 2048 * B,
        *a = q + 5120 * B, *y = a + 4096 * B;
  float *g = y + 16384 * B, *hidden = g + 12288 * B, *prob = hidden + 6144 * B,
        *weights = prob + 128 * B;
  auto routes = reinterpret_cast<Routing*>(weights + B * 8);
  auto scratch = reinterpret_cast<float*>(routes + 1);

  const bool matrix =
      capacity >= 65536 && pos >= 4096 && B > 8 && outputRow != 0;
  const bool direct = pos + B > resident && !matrix && B <= 8;
  int tiles = (B + T - 1) / T;
  int groups = T == 1 ? B * top : experts + B * top / tile;
  norm<0><<<B, 256, 0, stream>>>(w[3], x, normed, nullptr, nullptr);
  for (int l = 0; l < layers; l++) {
    auto p = w + 3 + 12 * l;
    project<Qkv, T><<<dim3((T == 1 ? 1280 : 640), tiles), 128, 0, stream>>>(
        p[1], p[2], p[3], normed, q, nullptr, B);
    auto layer = kv + size_t(resident) * 1024 * l;
    auto spill = kv + size_t(resident) * 1024 * layers;
    auto storage =
        reinterpret_cast<unsigned char*>(spill + (capacity - resident) * 1024);
    size_t stride = size_t(packedRows) * 1088;
    PackedView packed{storage + l * stride, storage + layers * stride,
                      packedRows};
    int frontier = resident + packedRows;
    size_t hostStride = size_t(capacity - frontier) * 1088;
    auto tail = hostTail
                    ? static_cast<unsigned char*>(hostTail) + l * hostStride
                    : nullptr;
    if (pos > resident) {
      int tiles = (pos - resident + 31) / 32;
      if (pos > frontier) {
        size_t bytes = size_t((pos - frontier + 31) / 32) * packedTile;
        auto copy = hipMemcpyAsync(packed.staging, tail, bytes,
                                   hipMemcpyHostToDevice, stream);
        if (copy != hipSuccess)
          return copy;
      }
      if (!direct)
        restoreTail<<<tiles * 128, 256, 0, stream>>>(packed, spill);
    }
    rope<<<dim3(36, B), 32, 0, stream>>>(q, p[4], p[5], layer, spill, resident,
                                         position);
    if (pos + B > resident) {
      int begin = pos > resident ? pos - resident : 0;
      int end = pos + B - resident;
      storeTail<<<dim3(end - begin, 8), 128, 0, stream>>>(spill, packed, begin);
      if (pos + B > frontier) {
        size_t first = pos > frontier ? size_t(pos - frontier) / 32 : 0;
        size_t tiles = size_t(pos + B - frontier + 31) / 32 - first;
        auto copy = hipMemcpyAsync(
            tail + first * packedTile, packed.staging + first * packedTile,
            tiles * packedTile, hipMemcpyDeviceToHost, stream);
        if (copy != hipSuccess)
          return copy;
      }
    }
    // Use matrix tiles only for deep prompt prefill. The decode and
    // proposal verifier keep their original scalar attention.
    if (matrix)
      attendLong<1024>(q, layer, spill, resident, pos, scratch, a, B, stream,
                       position);
    else if (direct && B == 1)
      attend<256, 8, true, true>(q, layer, spill, resident, pos, scratch, a, B,
                                 stream, position, packed);
    else if (direct)
      attend<256, 4, true, true>(q, layer, spill, resident, pos, scratch, a, B,
                                 stream, position, packed);
    else if (B == 1 && pos >= 4096)
      attend<256, 8, false, true>(q, layer, spill, resident, pos, scratch, a, B,
                                  stream, position);
    else if (B > 8)
      attend<256, 4>(q, layer, spill, resident, pos, scratch, a, B, stream,
                     position);
    else
      attend<256, 1>(q, layer, spill, resident, pos, scratch, a, B, stream,
                     position);
    if (l != 0 || B != 128 || outputRow == 0 ||
        !hybrid->Run("prefill", stream, p[6], 13, a, 0, y, B, 2048, 4096))
      project<Output, T><<<dim3((T == 1 ? 512 : 256), tiles), 128, 0, stream>>>(
          p[6], nullptr, nullptr, a, y, nullptr, B);
    norm<1><<<B, 256, 0, stream>>>(p[7], x, normed, y, nullptr);
    gate<<<dim3(32, B), 128, 0, stream>>>(p[8], normed, prob);
    router<<<B, 32, 0, stream>>>(prob, routes, weights);
    if constexpr (T > 1)
      group<<<1, 128, 0, stream>>>(routes, B);
    project<Expand, T><<<dim3(192, groups), 128, 0, stream>>>(
        p[9], p[10], nullptr, normed, T == 1 ? hidden : g, routes, B);
    if constexpr (T > 1)
      activate<<<dim3(3, B * 8), 256, 0, stream>>>(g, hidden);
    project<Down, T><<<dim3((T == 1 ? 512 : 256), groups), 128, 0, stream>>>(
        p[11], nullptr, nullptr, hidden, y, routes, B);
    if (l + 1 < layers)
      norm<8><<<B, 256, 0, stream>>>(p[12], x, normed, y, weights);
    else if (outputRow >= 0)
      norm<8><<<B, 256, 0, stream>>>(w[1], x, normed, y, weights);
  }
  if (outputRow >= 0)
    unembed<1><<<151936 / 4, 128, 0, stream>>>(w[2], normed + outputRow * 2048,
                                               work - 151940);
  return hipSuccess;
}
// Project nearby accepted rows in tiles. Keep the logits on device,
// transfer only the row selected by the normal Gufo sampling loop.
extern "C" int gufo_coder_logits(Ptr w, float* work, int count, int index,
                                 float* host, void* state) {
  auto stream = static_cast<hipStream_t>(state);
  constexpr int width = 8;
  const int start = index - (index - 1) % width;
  float* hidden = work + 151940 + count * 2048;
  if (start + width <= count) {
    float* tileOut = hidden + count * 2048;
    if (start == index)
      unembed<width>
          <<<151936 / 4, 128, 0, stream>>>(w, hidden + index * 2048, tileOut);
    work = tileOut + (index - start) * 151936;
  } else {
    unembed<1><<<151936 / 4, 128, 0, stream>>>(w, hidden + index * 2048, work);
  }
  auto err = hipGetLastError();
  if (err != hipSuccess)
    return err;
  err = hipMemcpyAsync(host, work, 151936 * sizeof(float),
                       hipMemcpyDeviceToHost, stream);
  if (err != hipSuccess)
    return err;
  return hipStreamSynchronize(stream);
}
// A private non-blocking stream avoids unrelated device-wide barriers.
extern "C" void gufo_coder_free(void* state) {
  if (state)
    (void)hipStreamDestroy(static_cast<hipStream_t>(state));
}
extern "C" int gufo_coder_step(Ptr const* w, void* cache, void* hostTail,
                               int resident, int packedRows, float* work,
                               int capacity, int pos, const uint32_t* ids,
                               int count, float* host, void** state,
                               int outputRow, ::gufo::hybrid::Projection* hybrid) {
  auto stream = static_cast<hipStream_t>(*state);
  if (!stream) {
    auto err = hipStreamCreateWithFlags(&stream, hipStreamNonBlocking);
    if (err != hipSuccess)
      return err;
    *state = stream;
  }
  float* logits = work;
  int* position = reinterpret_cast<int*>(work + 151936);
  work += 151940;
  Tokens input{};
  for (int i = 0; i < count; i++)
    input.id[i] = ids[i];
  embed<<<dim3(8, count), 256, 0, stream>>>(w[0], input, work, position, pos);
  hipError_t status;
  if (count >= 8)
    status = forward<tile>(w, cache, hostTail, resident, packedRows, work,
                           capacity, pos, count, stream, position, outputRow, hybrid);
  else
    status = forward<1>(w, cache, hostTail, resident, packedRows, work,
                        capacity, pos, count, stream, position, outputRow, hybrid);
  if (status != hipSuccess)
    return status;
  auto err = hipGetLastError();
  if (err != hipSuccess)
    return err;
  if (host) {
    err = hipMemcpyAsync(host, logits, 151936 * sizeof(float),
                         hipMemcpyDeviceToHost, stream);
    if (err != hipSuccess)
      return err;
  }
  return hipStreamSynchronize(stream);
}
}  // namespace gufo::models::qwen::coder
