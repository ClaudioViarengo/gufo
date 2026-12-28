#pragma once
#include <hip/hip_runtime.h>

#include <algorithm>
#include <array>
#include <gufo/ext/host_budget.hpp>
#include <gufo/ext/platform/mapped_file.hpp>
#include <vector>

#include "src/families/qwen/qwen4exp_engine/rocm/device_model.hpp"

namespace gufo::models::qwen4exp::rocm {
// One executor, one stream. The router keeps its logical IDs; only dispatched
// indices change. A tag covers all three projections and is published only
// after all copies.
struct ExpertWindow {
  platform::PlatformFile file = platform::kInvalidFile;
  ExpertWindow() = default;
  ExpertWindow(const ExpertWindow&) = delete;
  ExpertWindow& operator=(const ExpertWindow&) = delete;
  // A single positioned read normally fills the entire staging page.
  // Handle short reads and never submit a partially filled buffer to HIP.
  bool ReadPage(std::uint64_t offset, char* dst, std::size_t left) {
    while (left) {
      const auto got = platform::ReadFileAt(file, dst, left, offset);
      if (!got || got > left)
        return false;
      dst += got;
      left -= got;
      offset += got;
    }
    return true;
  }
  std::array<DeviceTensor, 3> tensors{};
  std::array<std::size_t, 3> strides{};
  std::vector<unsigned> tags;
  std::vector<char> buffer;
  // Slot 1 is the shared workspace. Other slots own their original
  // projections until the next KV growth needs the space.
  struct Slot {
    std::array<void*, 3> ptr{};
    std::array<std::uint64_t, 3> offset{};
  };
  std::size_t arena_bytes = 0, rows = 0;
  static constexpr std::size_t banks = 4;
  std::array<char*, banks> arena{};
  // The resident layer count excludes the shared staging layer.
  // Keep the 3 projections of each group balanced over the four banks.
  static constexpr unsigned max_dynamic_layers = 21;
  static bool DynamicLimit(unsigned n) {
    return n >= 9 && n <= max_dynamic_layers && (n - 1) % banks == 0;
  }
  std::array<Slot, max_dynamic_layers + 1> slots{};
  // On unified memory a bounded set of read-only Q6_K layers can stay
  // mapped instead of transferring hundreds of expert slices per token.
  struct HostLayer {
    char* host = nullptr;
    Slot view{};
  };
  // Four Q6_K layers are about 2.46 GiB. Keep the driver's host margin.
  static constexpr unsigned max_mapped = 4;
  std::array<HostLayer, max_mapped> mapped_layers{};
  unsigned mapped_count = 0;
  const Slot* Mapped(unsigned id) const {
    return id >= 2 && id < 2 + mapped_count ? &mapped_layers[id - 2].view
                                            : nullptr;
  }
  void ReleaseMapped(unsigned keep) {
    while (mapped_count > keep) {
      auto& entry = mapped_layers[--mapped_count];
      (void)hipHostFree(entry.host);
      entry = {};
    }
  }
  // Called only at a synchronized KV layout change. Keep the staging layer
  // intact. Failure leaves every not-yet-published layer on normal paging.
  void RebalanceMapped() {
    const unsigned goal = shared > 10 ? std::min(max_mapped, shared - 10) : 0;
    ReleaseMapped(goal);
    while (mapped_count < goal) {
      const auto bytes = SlotBytes();
      if (ext::HostAvailableBytes() < bytes + (5632ull << 20))
        break;
      const unsigned id = mapped_count + 2;
      auto& entry = mapped_layers[mapped_count];
      void* gpu = nullptr;
      if (hipHostMalloc(reinterpret_cast<void**>(&entry.host), bytes,
                        hipHostMallocMapped) != hipSuccess ||
          hipHostGetDevicePointer(&gpu, entry.host, 0) != hipSuccess) {
        if (entry.host)
          (void)hipHostFree(entry.host);
        entry = {};
        (void)hipGetLastError();
        break;
      }
      std::size_t offset = 0;
      for (unsigned j = 0; j < 3; ++j) {
        const auto size = tags.size() * strides[j];
        if (!ReadPage(slots[id].offset[j], entry.host + offset, size)) {
          (void)hipHostFree(entry.host);
          entry = {};
          return;
        }
        entry.view.ptr[j] = static_cast<char*>(gpu) + offset;
        offset += size + 4096;
      }
      ++mapped_count;
    }
    std::fprintf(stderr, "[loop-cache] shared=%u mapped=%u bytes=%zu\n", shared,
                 mapped_count, mapped_count * SlotBytes());
  }
  unsigned limit = 0, shared = 1;
  std::size_t baseline = 0, allocated_rows = 0;
  std::uint64_t last_report = 0;
  std::uint64_t fetched = 0, replaced = 0, hits = 0;
  std::size_t LayerBytes() const {
    return tags.size() * (strides[0] + strides[1] + strides[2]);
  }
  bool Read(void* dst, std::uint64_t offset, std::size_t left) {
    auto* out = static_cast<char*>(dst);
    while (left) {
      auto n = std::min(left, buffer.size());
      if (!ReadPage(offset, buffer.data(), n) ||
          hipMemcpy(out, buffer.data(), n, hipMemcpyHostToDevice) != hipSuccess)
        return false;
      left -= n;
      offset += n;
      out += n;
    }
    return true;
  }
  std::size_t SlotBytes() const { return LayerBytes() + 3 * 4096; }
  bool Restore(unsigned id) {
    auto& slot = slots[id];
    for (unsigned j = 0; j < 3; ++j) {
      const auto n = tags.size() * strides[j];
      if (!Upload(slot.ptr[j], slot.offset[j], n))
        return false;
    }
    // Only the return from paging owns a DMA ring. The first bind still
    // uses Read. Publish the layer only after all three projections land.
    return !copy || hipStreamSynchronize(copy) == hipSuccess;
  }
  void Bind() {
    auto cursors = arena;
    for (auto& ptr : cursors)
      ptr += arena_bytes;
    unsigned next = 0;
    for (unsigned i = limit; i >= 2; --i) {
      for (unsigned j = 0; j < 3; ++j) {
        auto& cursor = cursors[next++ % banks];
        cursor -= tags.size() * strides[j] + 4096;
        slots[i].ptr[j] = cursor;
      }
    }
    rows = 0;
    shared = limit;
  }
  // Expand towards the high addresses, moving the last tensor first.
  // HIP copies must not overlap. On shrink, reverse both orders.
  bool Move(std::size_t count, std::size_t width, std::size_t target,
            std::size_t keep) {
    if (!rows || rows == target || !keep)
      return true;
    const bool grow = target > rows;
    const auto distance = (grow ? target - rows : rows - target) * width;
    for (auto* start : arena)
      for (std::size_t k = 1; k < count; ++k) {
        const auto index = grow ? count - k : k;
        const auto bytes = keep * width;
        for (std::size_t done = 0; done < bytes;) {
          auto n = std::min(bytes - done, distance * index);
          auto off = grow ? bytes - done - n : done;
          if (hipMemcpy(start + index * target * width + off,
                        start + index * rows * width + off, n,
                        hipMemcpyDeviceToDevice) != hipSuccess)
            return false;
          done += n;
        }
      }
    return true;
  }
  void Report(std::size_t tokens, std::size_t rows) const {
    std::fprintf(stderr,
                 "[experts] layers=%u tokens=%zu kv_rows=%zu freed_bytes=%zu "
                 "fetched=%llu evicted=%llu hits=%llu\n",
                 shared == 1 ? 0 : shared, tokens, rows,
                 (shared - 1) * LayerBytes(), (unsigned long long)fetched,
                 (unsigned long long)replaced, (unsigned long long)hits);
  }
  // Decoding reuses any of the 256 slots. Wide prefill keeps contiguous
  // expert runs so it can issue large sequential reads and DMA transfers.
  std::array<unsigned, 256> logical{}, heat{};
  std::array<std::uint64_t, 256> touched{};
  std::array<bool, 256> locked{}, speculative{};
  std::array<std::array<unsigned, 256>, max_dynamic_layers + 1> frequency{};
  std::array<std::int32_t, 256> mapped{};
  std::uint64_t tick = 0, predictions = 0, useful = 0, transfers = 0;
  unsigned predict_layer = 0;
  bool remapped = false;
  struct Page {
    char* data = nullptr;
    hipEvent_t done = nullptr;
    bool busy = false;
  };
  std::array<Page, 3> pages{};
  hipStream_t copy = nullptr;
  hipEvent_t ready = nullptr;
  unsigned cursor = 0;
  static constexpr std::size_t chunk = 4u << 20;
  bool attempted = false;
  ~ExpertWindow() {
    ReleaseMapped(0);
    CloseCopies();
    if (platform::FileValid(file))
      platform::CloseFile(file);
  }
  void CloseCopies() {
    if (copy)
      (void)hipStreamSynchronize(copy);
    for (auto& page : pages) {
      if (page.done)
        (void)hipEventDestroy(page.done);
      if (page.data)
        (void)hipHostFree(page.data);
      page = {};
    }
    if (ready)
      (void)hipEventDestroy(ready);
    if (copy)
      (void)hipStreamDestroy(copy);
    copy = nullptr;
    ready = nullptr;
  }
  bool InitCopies() {
    if (hipStreamCreateWithFlags(&copy, hipStreamNonBlocking) != hipSuccess ||
        hipEventCreateWithFlags(&ready, hipEventDisableTiming) != hipSuccess)
      return false;
    for (auto& page : pages)
      if (hipHostMalloc(reinterpret_cast<void**>(&page.data), chunk,
                        hipHostMallocDefault) != hipSuccess ||
          hipEventCreateWithFlags(&page.done, hipEventDisableTiming) !=
              hipSuccess)
        return false;
    return true;
  }
  bool Upload(void* dest, std::uint64_t offset, std::size_t bytes) {
    if (!copy)
      return Read(dest, offset, bytes);
    auto* out = static_cast<char*>(dest);
    while (bytes) {
      auto& page = pages[cursor++ % pages.size()];
      if (page.busy && hipEventSynchronize(page.done) != hipSuccess)
        return false;
      auto n = std::min(bytes, chunk);
      if (!ReadPage(offset, page.data, n) ||
          hipMemcpyAsync(out, page.data, n, hipMemcpyHostToDevice, copy) !=
              hipSuccess ||
          hipEventRecord(page.done, copy) != hipSuccess) {
        (void)hipStreamSynchronize(copy);
        return false;
      }
      page.busy = true;
      ++transfers;
      offset += n;
      out += n;
      bytes -= n;
    }
    return true;
  }
  void ResetMap() {
    for (unsigned i = 0; i < 256; ++i)
      logical[i] = i;
    heat.fill(0);
    touched.fill(0);
    speculative.fill(false);
    frequency = {};
    predict_layer = 0;
  }
  int Find(unsigned layer, unsigned id) const {
    for (int i = 0; i < 256; ++i)
      if (tags[i] == layer && logical[i] == id)
        return i;
    return -1;
  }
  int Victim() const {
    int best = -1;
    auto rank = [&](unsigned i) {
      auto age = std::min<std::uint64_t>(tick - touched[i], 96);
      return (heat[i] >> (age / 12)) * 128 + (96 - age);
    };
    for (int i = 0; i < 256; ++i)
      if (!locked[i]) {
        if (!tags[i])
          return i;
        if (best < 0 || rank(i) < rank(best))
          best = i;
      }
    return best;
  }
  bool Fill(unsigned layer, unsigned id, int dst, bool ahead) {
    if (dst < 0)
      return false;
    const auto prior = tags[dst];
    tags[dst] = 0;
    for (unsigned j = 0; j < 3; ++j)
      if (!Upload(static_cast<char*>(tensors[j].data) + dst * strides[j],
                  slots[layer].offset[j] + id * strides[j], strides[j]))
        return false;
    tags[dst] = layer;
    logical[dst] = id;
    speculative[dst] = ahead;
    heat[dst] = ahead ? 0 : 1;
    touched[dst] = tick;
    ++fetched;
    if (prior)
      ++replaced;
    if (ahead)
      ++predictions;
    return true;
  }
  // Submitted after the current layer's kernels. No slot they can read
  // may be used for a prediction. A prediction never changes routing.
  void Prefetch() {
    if (!predict_layer || !copy)
      return;
    const auto& scores = frequency[predict_layer];
    for (int n = 0; n < 2; ++n) {
      int best = -1;
      for (int id = 0; id < 256; ++id)
        if (scores[id] >= 6 && (best < 0 || scores[id] > scores[best]) &&
            Find(predict_layer, id) < 0)
          best = id;
      if (best < 0)
        break;
      int dst = Victim();
      if (dst < 0 || !Fill(predict_layer, best, dst, true))
        break;
      locked[dst] = true;
    }
    predict_layer = 0;
  }
  std::vector<std::int32_t> routes;
  std::vector<unsigned char> need;
  bool Load(const DeviceLayer& layer, std::int32_t* ids, std::size_t count,
            hipStream_t stream, std::string* error, bool allow_remap,
            const std::uint32_t* histogram = nullptr) {
    auto fail = [&](const char* msg) {
      if (error)
        *error = msg;
      return false;
    };
    if (!attempted) {
      attempted = true;
      ResetMap();
      if (!InitCopies()) {
        CloseCopies();
        (void)hipGetLastError();
      }
    }
    // All uploads, including speculative ones, are ordered on copy. The
    // consumer already waits on ready below. Don't drain unrelated DMA
    // here while the CPU is planning the next layer.
    need.assign(tags.size(), 0);
    if (histogram) {
      // Wide prefill uses physical slot == expert id. The tiled histogram
      // ignores invalid routes, so require the exact cardinality as well.
      std::size_t total = 0;
      for (std::size_t id = 0; id < tags.size(); ++id) {
        total += histogram[id];
        need[id] = histogram[id] != 0;
      }
      if (total != count)
        return fail("Invalid expert histogram");
    } else {
      routes.resize(count);
      if (hipMemcpyAsync(routes.data(), ids, count * sizeof(std::int32_t),
                         hipMemcpyDeviceToHost, stream) != hipSuccess ||
          hipStreamSynchronize(stream) != hipSuccess)
        return fail("Expert synchronization failed");
      for (auto id : routes) {
        if (id < 0 || static_cast<std::size_t>(id) >= tags.size())
          return fail("Invalid expert route");
        need[id] = 1;
      }
    }
    const auto layer_id = layer.expert_layer;
    predict_layer = 0;
    remapped = !histogram && allow_remap && limit && count <= mapped.size();
    if (remapped) {
      ++tick;
      locked.fill(false);
      auto& scores = frequency[layer_id];
      for (auto& x : scores)
        x = x * 3 / 4;
      std::array<int, 256> map;
      map.fill(-1);
      // Protect all hits before selecting any victims.
      for (unsigned id = 0; id < 256; ++id)
        if (need[id]) {
          scores[id] += 4;
          int slot = map[id] = Find(layer_id, id);
          if (slot < 0)
            continue;
          locked[slot] = true;
          ++hits;
          if (speculative[slot])
            ++useful;
          speculative[slot] = false;
          heat[slot] = std::min(16u, heat[slot] + 2);
          touched[slot] = tick;
        }
      for (unsigned id = 0; id < 256; ++id)
        if (need[id] && map[id] < 0) {
          int slot = map[id] = Victim();
          if (!Fill(layer_id, id, slot, false))
            return fail("Expert transfer failed");
          locked[slot] = true;
        }
      for (std::size_t i = 0; i < count; ++i)
        mapped[i] = map[routes[i]];
      if (hipMemcpyAsync(ids, mapped.data(), count * sizeof(*ids),
                         hipMemcpyHostToDevice, stream) != hipSuccess)
        return fail("Expert route remap failed");
      predict_layer = layer_id == shared ? 1 : layer_id + 1;
      if (Mapped(predict_layer))
        predict_layer = 2 + mapped_count;
    } else {
      auto present = [&](std::size_t i) {
        return tags[i] == layer_id && (!limit || logical[i] == i);
      };
      for (std::size_t i = 0; i < tags.size();) {
        if (!need[i] || present(i)) {
          if (need[i])
            ++hits;
          ++i;
          continue;
        }
        auto end = i + 1;
        while (end < tags.size() && need[end] && !present(end))
          ++end;
        fetched += end - i;
        for (auto k = i; k < end; ++k) {
          if (tags[k])
            ++replaced;
          tags[k] = 0;
          if (limit) {
            logical[k] = k;
            heat[k] = 0;
            speculative[k] = false;
          }
        }
        for (unsigned j = 0; j < 3; ++j)
          if (!Upload(static_cast<char*>(tensors[j].data) + i * strides[j],
                      layer.expert_offsets[j] + i * strides[j],
                      (end - i) * strides[j]))
            return fail("GGUF expert transfer failed");
        std::fill(tags.begin() + i, tags.begin() + end, layer_id);
        i = end;
      }
    }
    if (copy && (hipEventRecord(ready, copy) != hipSuccess ||
                 hipStreamWaitEvent(stream, ready, 0) != hipSuccess))
      return fail("Expert DMA barrier failed");
    if (limit && fetched - last_report >= 1024) {
      last_report = fetched;
      std::fprintf(stderr,
                   "[expert_cache] fetched=%llu evicted=%llu hits=%llu "
                   "predicted=%llu useful=%llu dma=%llu\n",
                   (unsigned long long)fetched, (unsigned long long)replaced,
                   (unsigned long long)hits, (unsigned long long)predictions,
                   (unsigned long long)useful, (unsigned long long)transfers);
    }
    return true;
  }
};
}  // namespace gufo::models::qwen4exp::rocm
