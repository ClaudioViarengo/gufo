#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <gufo/ext/experimental/hybrid.hpp>
#include <mutex>
#include <stdexcept>
#include <string_view>
#include <vector>

#include "src/platform/npu/bfp_gemm.hpp"
#include "src/runtime/quant/ggml_dequant.hpp"

namespace gufo::hybrid {
using Type = core::GgmlType;
struct Projection::State {
  npu::Device device;
  npu::BfpGemm gemm;
  int id = -1;
  const void* matrix = nullptr;
  int n = 0, k = 0, type = 0;
  unsigned long long calls = 0, total_rows = 0;
  double elapsed = 0, busy = 0;
  std::chrono::steady_clock::time_point start;
};

namespace {
std::size_t RowBytes(Type type, int k) {
  switch (type) {
    case Type::kQ4_K:
      return k % 256 == 0 ? k / 256 * 144 : 0;
    case Type::kQ5_K:
      return k % 256 == 0 ? k / 256 * 176 : 0;
    case Type::kQ6_K:
      return k % 256 == 0 ? k / 256 * 210 : 0;
    case Type::kQ8_0:
      return k % 32 == 0 ? k / 32 * 34 : 0;
    case Type::kBF16:
    case Type::kF16:
      return k * 2;
    case Type::kF32:
      return k * 4;
    default:
      return 0;
  }
}
std::vector<float> Read(hipStream_t stream, const void* device, Type type,
                        int rows, int k, int stride) {
  auto width = RowBytes(type, k);
  auto pitch = stride ? RowBytes(type, stride) : width;
  if (!width || pitch < width)
    throw std::runtime_error("layout");
  std::vector<unsigned char> packed(width * rows);
  if (hipMemcpy2DAsync(packed.data(), width, device, pitch, width, rows,
                       hipMemcpyDeviceToHost, stream) != hipSuccess ||
      hipStreamSynchronize(stream) != hipSuccess)
    throw std::runtime_error("download");
  std::vector<float> dense(std::size_t(rows) * k);
  for (int i = 0; i < rows; ++i)
    if (!quant::DequantizeRow(type, packed.data() + i * width,
                              dense.data() + std::size_t(i) * k, k))
      throw std::runtime_error("format");
  return dense;
}
}  // namespace

bool Projection::Run(const char* stage, hipStream_t stream, const void* weight,
                     int type, const void* input, int input_type, float* output,
                     int rows, int n, int k, int input_stride,
                     int weight_stride, const float* bias) {
  static const char* mode = std::getenv("GUFO_X3_STAGE");
  const std::string_view selected = mode ? mode : "";
  const bool combined =
      selected == "prefill_vision" && (std::string_view(stage) == "prefill" ||
                                       std::string_view(stage) == "vision");
  if ((!combined && selected != stage) || !weight || !input || !output ||
      rows < 1 || rows > 8192 || n < 128 || k < 128 || n > 8192 || k > 16384 ||
      std::size_t(n) * k > 48000000 || n % 128 || k % 128)
    return false;
  if (std::string_view(stage) == "prefill" && rows < 128)
    return false;
  static std::mutex guard;
  const std::lock_guard lock(guard);
  if (disabled || (state && (state->matrix != weight || state->n != n ||
                             state->k != k || state->type != type)))
    return false;
  hipStreamCaptureStatus capture{};
  if (hipStreamIsCapturing(stream, &capture) != hipSuccess ||
      capture != hipStreamCaptureStatusNone)
    return false;
  const auto begin = std::chrono::steady_clock::now();
  try {
    if (!state) {
      auto data =
          Read(stream, weight, static_cast<Type>(type), n, k, weight_stride);
      auto candidate = std::make_shared<State>();
      candidate->start = begin;
      candidate->device = npu::Device::Open();
      candidate->gemm = npu::BfpGemm::Open(
          candidate->device, npu::FindDesign("bfpgemm"), 128ULL << 20);
      candidate->id = candidate->gemm.Upload(n, k, data);
      candidate->matrix = weight;
      candidate->n = n;
      candidate->k = k;
      candidate->type = type;
      state = std::move(candidate);
    }
    auto x = Read(stream, input, static_cast<Type>(input_type), rows, k,
                  input_stride);
    std::vector<float> y(std::size_t(rows) * n);
    state->gemm.Run(state->id, x.data(), rows, y.data());
    state->busy += state->gemm.TakeBusyMs();
    if (bias) {
      auto b = Read(stream, bias, Type::kF32, 1, n, 0);
      for (std::size_t i = 0; i < y.size(); ++i)
        y[i] += b[i % n];
    }
    if (!std::all_of(y.begin(), y.end(),
                     [](float v) { return std::isfinite(v); }))
      throw std::runtime_error("nonfinite");
    if (hipMemcpyAsync(output, y.data(), y.size() * sizeof(float),
                       hipMemcpyHostToDevice, stream) != hipSuccess ||
        hipStreamSynchronize(stream) != hipSuccess)
      throw std::runtime_error("upload");
    state->elapsed += std::chrono::duration<double, std::milli>(
                          std::chrono::steady_clock::now() - begin)
                          .count();
    state->total_rows += rows;
    if (++state->calls == 1 || state->calls % 32 == 0)
      std::fprintf(stderr,
                   "[x3] stage=%s device=npu calls=%llu rows=%llu ms=%.3f "
                   "busy_ms=%.3f interval_ms=%.3f\n",
                   stage, state->calls, state->total_rows, state->elapsed,
                   state->busy,
                   std::chrono::duration<double, std::milli>(
                       std::chrono::steady_clock::now() - state->start)
                       .count());
    return true;
  } catch (const std::exception& e) {
    disabled = true;
    state.reset();
    std::fprintf(stderr, "[x3] stage=%s device=gpu fallback=%s\n", stage,
                 e.what());
    return false;
  }
}
}  // namespace gufo::hybrid
