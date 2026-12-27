#ifndef GUFO_QWEN_KV_SPILL_HPP_
#define GUFO_QWEN_KV_SPILL_HPP_

#include <hip/hip_fp16.h>
#include <hip/hip_runtime.h>

#include <algorithm>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <future>
#include <gufo/ext/experimental/admission_query.hpp>
#include <memory>
#include <string>
#include <vector>

#include "src/runtime/mem/ledger.hpp"

namespace gufo::models::qwen4exp::rocm {

inline constexpr std::size_t kResidentKvRows = 260000;

inline const char* SpillDirectory() {
  const char* path = std::getenv("GUFO_KV_OFFLOAD_DIR");
  return path && *path ? path : nullptr;
}
inline std::size_t KvDiskRows() {
  const auto* v = std::getenv("GUFO_KV_EMERGENCY_SSD");
  return v && std::string_view(v) == "1" ? 8192 : 0;
}
inline bool Kv8Enabled() {
  const auto* v = std::getenv("GUFO_KV_Q8");
  return v && std::string_view(v) == "1";
}
inline bool ManagedKv() {
  return SpillDirectory() || Kv8Enabled() || std::getenv("GUFO_EXPERT_LAYERS");
}
bool ConvertKv8(void*, void*, std::size_t, bool, hipStream_t);

// Only a single live request owns a pair of alternating staging slots.
// A prefix that fits is consumed in-place (FP16) or unpacked on device (Q8).
// The host and the filesystem are used only when the growing layer no longer
// fits.
class KvSpill {
public:
  static std::shared_ptr<KvSpill> Create(std::size_t row, std::size_t context,
                                         std::size_t resident, __half* k,
                                         __half* v, unsigned char* fixed,
                                         std::string* error) {
    auto s = std::make_shared<KvSpill>();
    s->row_ = row;
    s->encoded_ = s->q8_ ? row / 64 * 36 : row;
    s->max_ = context + 2048;
    s->k_ = k;
    s->v_ = v;
    s->gpu_ = fixed;
    if (!fixed) {
      Fail(error, "Missing reserved KV prefix");
      return {};
    }
    s->capacity_ = std::min(context, resident);
    s->stride_ = s->capacity_ + (s->q8_ ? 0 : 2048);
    if (s->q8_ && context > s->capacity_ &&
        hipMalloc(reinterpret_cast<void**>(&s->codec_), kBatch * s->encoded_) !=
            hipSuccess) {
      Fail(error, "KV codec allocation failed");
      return {};
    }
    if (!row || row % 64 || hipGetDevice(&s->device_) != hipSuccess ||
        hipStreamCreateWithFlags(&s->async_, hipStreamNonBlocking) !=
            hipSuccess ||
        hipEventCreateWithFlags(&s->ready_, hipEventDisableTiming) !=
            hipSuccess ||
        hipEventCreateWithFlags(&s->done_, hipEventDisableTiming) !=
            hipSuccess) {
      Fail(error, "KV transfer initialization failed");
      return {};
    }
    return s;
  }

  ~KvSpill() {
    if (job_.valid())
      job_.wait();
    if (async_) {
      hipStreamSynchronize(async_);
      hipStreamDestroy(async_);
    }
    if (ready_)
      hipEventDestroy(ready_);
    if (done_)
      hipEventDestroy(done_);
    if (codec_)
      hipFree(codec_);
    if (!dir_.empty()) {
      for (int i = 0; i < 2; ++i) {
        files_[i].close();
        std::error_code ec;
        std::filesystem::remove(dir_ / Name(i), ec);
      }
      std::error_code ec;
      std::filesystem::remove(dir_, ec);
    }
  }

  void Link(const std::shared_ptr<KvSpill>& next) { next_ = next; }

  bool Bind(__half*& k, __half*& v, std::size_t start, std::size_t rows,
            hipStream_t stream, std::string* error) {
    if (start > valid_ || start + rows > max_ - 2048)
      return Fail(error, "KV position outside stored range");
    if (!Await(stream, error))
      return false;
    const bool primed = primed_ == start && start;
    primed_ = 0;
    if (start == 0)
      valid_ = 0;
    if (gpu_ && !q8_ && start + rows <= capacity_) {
      k = reinterpret_cast<__half*>(gpu_);
      v = reinterpret_cast<__half*>(gpu_ + stride_ * encoded_);
    } else if (!primed && !Load(k, v, start, stream, error))
      return false;
    auto next = next_.lock();
    return !next || next->Prime(start, stream, error);
  }

  bool Load(void* k, void* v, std::size_t count, hipStream_t stream,
            std::string* error) {
    if (!Await(stream, error))
      return false;
    primed_ = 0;
    if (!count)
      return true;
    if (count > valid_)
      return Fail(error, "KV history not available");
    return Transfer(k, 0, 0, count, true, stream, error) &&
           (!v || Transfer(v, 1, 0, count, true, stream, error));
  }

  bool Save(void* k, void* v, std::size_t start, std::size_t count,
            hipStream_t stream, std::string* error) {
    if (start > valid_)
      return Fail(error, "KV write would leave a gap");
    if (count && (!Transfer(k, 0, start, count, false, stream, error) ||
                  (v && !Transfer(v, 1, start, count, false, stream, error))))
      return false;
    valid_ = std::max(valid_, start + count);
    return true;
  }

private:
  static constexpr std::size_t kBatch = 2048;

  static bool Fail(std::string* error, const char* msg) {
    if (error)
      *error = msg;
    return false;
  }
  static const char* Name(int v) { return v ? "values.bin" : "keys.bin"; }
  static bool Allowed(const char* limit, std::size_t bytes) {
    const char* s = std::getenv(limit);
    return !s || !*s || bytes <= (std::strtoull(s, nullptr, 10) << 20);
  }

  bool OpenDisk(std::string* error) {
    if (!dir_.empty())
      return true;
    const char* base = SpillDirectory();
    if (!base)
      return Fail(error, "KV storage unavailable");
    static std::atomic_uint64_t serial{0};
    auto path = std::filesystem::path(base) /
                ("layer-" + std::to_string(serial.fetch_add(1)));
    std::error_code ec;
    if (!std::filesystem::create_directory(path, ec))
      return Fail(error, "Cannot create KV spill folder");
    dir_ = path;
    std::fprintf(stderr, "[kv] tier=disk q8=%d\n", int(q8_));
    disk_.resize(kBatch * encoded_);
    for (int i = 0; i < 2; ++i) {
      files_[i].open(path / Name(i), std::ios::in | std::ios::out |
                                         std::ios::binary | std::ios::trunc);
      if (!files_[i])
        return Fail(error, "Cannot open KV spill file");
    }
    return true;
  }

  // Host tiles are individually reclaimable. Never reserve a full context
  // on the CPU. New tiles switch to disk below the configured free floor.
  bool Host(int which, std::size_t start, std::size_t count,
            unsigned char* device, bool read, hipStream_t stream,
            std::string* error) {
    auto& pages = host_[which];
    const auto tile_size = kBatch * encoded_;
    while (count) {
      auto index = start / kBatch, offset = start % kBatch;
      auto rows = std::min(count, kBatch - offset), bytes = rows * encoded_;
      if (index >= pages.size()) {
        if (read || index != pages.size())
          return Fail(error, "Missing KV tile");
        pages.emplace_back();
        if (Allowed("GUFO_KV_RAM_LAYER_MIB", 2 * (index + 1) * tile_size) &&
            gufo::mem::HostAvailableBytes() >
                gufo::mem::HostReserveBytes() + tile_size + (128ull << 20)) {
          try {
            pages.back().resize(tile_size);
            if (index == 0 && which == 0)
              std::fprintf(stderr, "[kv] tier=ram q8=%d\n", int(q8_));
          } catch (const std::bad_alloc&) {
          }
        }
        if (pages.back().empty()) {
          // Only the final four tiles may back onto disk. Rebase their
          // file offsets, so a preceding RAM range never creates a hole.
          const auto tail = max_ - 2048 - capacity_;
          const auto disk_rows = std::min(tail, KvDiskRows());
          if (!disk_rows || index * kBatch < tail - disk_rows) {
            pages.pop_back();
            return Fail(
                error,
                "KV RAM reserve reached. Enable Q8 or reduce the context.");
          }
          if (!OpenDisk(error)) {
            pages.pop_back();
            return false;
          }
        }
      }
      auto& page = pages[index];
      auto* host =
          page.empty() ? disk_.data() : page.data() + offset * encoded_;
      auto& file = files_[which];
      const auto tail = max_ - 2048 - capacity_;
      const auto file_row =
          page.empty() ? start - (tail - std::min(tail, KvDiskRows())) : 0;
      if (page.empty() && read) {
        file.seekg(static_cast<std::streamoff>(file_row * encoded_));
        if (!file.read(reinterpret_cast<char*>(host),
                       static_cast<std::streamsize>(bytes)))
          return Fail(error, "KV disk read failed");
      }
      const auto status = read ? hipMemcpyAsync(device, host, bytes,
                                                hipMemcpyHostToDevice, stream)
                               : hipMemcpyAsync(host, device, bytes,
                                                hipMemcpyDeviceToHost, stream);
      if (status != hipSuccess || ((!read || page.empty()) &&
                                   hipStreamSynchronize(stream) != hipSuccess))
        return Fail(error, "KV transfer failed");
      if (page.empty() && !read) {
        file.seekp(static_cast<std::streamoff>(file_row * encoded_));
        if (!file.write(reinterpret_cast<char*>(host),
                        static_cast<std::streamsize>(bytes)) ||
            !file.flush())
          return Fail(error, "KV disk write failed");
      }
      start += rows;
      device += bytes;
      count -= rows;
    }
    return true;
  }

  bool Transfer(void* raw, int which, std::size_t start, std::size_t count,
                bool load, hipStream_t stream, std::string* error) {
    auto* a = static_cast<unsigned char*>(raw) + start * row_;
    if (gpu_ && start < capacity_) {
      const auto rows = std::min(count, capacity_ - start);
      auto* b = gpu_ + (which * stride_ + start) * encoded_;
      if (q8_) {
        if (!ConvertKv8(a, b, rows * row_, !load, stream))
          return Fail(error, "KV Q8 kernel failed");
      } else if (a != b && hipMemcpyAsync(load ? a : b, load ? b : a,
                                          rows * row_, hipMemcpyDeviceToDevice,
                                          stream) != hipSuccess) {
        return Fail(error, "KV device copy failed");
      }
      a += rows * row_;
      start += rows;
      count -= rows;
      if (!count)
        return true;
    }
    if (!SpillDirectory() || start < capacity_)
      return Fail(error, "KV buffer exhausted");
    start -= capacity_;
    if (!q8_)
      return Host(which, start, count, a, load, stream, error);
    while (count) {
      auto rows = std::min(count, kBatch);
      if (!load && !ConvertKv8(a, codec_, rows * row_, true, stream))
        return Fail(error, "KV packing failed");
      if (!Host(which, start, rows, codec_, load, stream, error))
        return false;
      if (load && !ConvertKv8(a, codec_, rows * row_, false, stream))
        return Fail(error, "KV unpacking failed");
      a += rows * row_;
      start += rows;
      count -= rows;
    }
    return true;
  }

  bool Prime(std::size_t count, hipStream_t stream, std::string* error) {
    if (!count || count > valid_ || (!q8_ && count <= capacity_) || pending_)
      return true;
    if (hipEventRecord(ready_, stream) != hipSuccess ||
        hipStreamWaitEvent(async_, ready_, 0) != hipSuccess)
      return Fail(error, "KV prefetch start failed");
    primed_ = count;
    pending_ = true;
    auto enqueue = [this, count] {
      return Transfer(k_, 0, 0, count, true, async_, nullptr) &&
             Transfer(v_, 1, 0, count, true, async_, nullptr) &&
             hipEventRecord(done_, async_) == hipSuccess;
    };
    if (gpu_ && count <= capacity_)
      return enqueue() || Fail(error, "KV prefetch failed");
    job_ = std::async(std::launch::async, [this, enqueue] {
      return hipSetDevice(device_) == hipSuccess && enqueue();
    });
    return true;
  }

  bool Await(hipStream_t stream, std::string* error) {
    if (!pending_)
      return true;
    pending_ = false;
    if (job_.valid() && !job_.get())
      return Fail(error, "KV async transfer failed");
    return hipStreamWaitEvent(stream, done_, 0) == hipSuccess ||
           Fail(error, "KV prefetch wait failed");
  }

  bool q8_ = Kv8Enabled(), pending_ = false;
  std::size_t row_ = 0, encoded_ = 0, max_ = 0, capacity_ = 0, valid_ = 0,
              primed_ = 0, stride_ = 0;
  unsigned char* gpu_ = nullptr;
  unsigned char* codec_ = nullptr;
  __half *k_ = nullptr, *v_ = nullptr;
  std::filesystem::path dir_;
  std::fstream files_[2];
  std::vector<std::vector<unsigned char>> host_[2];
  std::vector<unsigned char> disk_;
  std::weak_ptr<KvSpill> next_;
  int device_ = 0;
  hipStream_t async_ = nullptr;
  hipEvent_t ready_ = nullptr, done_ = nullptr;
  std::future<bool> job_;
};

}  // namespace gufo::models::qwen4exp::rocm
#endif
