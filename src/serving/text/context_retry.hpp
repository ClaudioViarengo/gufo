#pragma once
#include <cstdint>
#include <string>
#include <string_view>

namespace gufo::server::context_retry {
// Restrict automatic retries to memory errors during model/session creation.
// A bad file, missing tensor, unsupported backend, or driver fault must
// surface.
inline bool MemoryFailure(std::string message) {
  for (auto& ch : message) {
    if (ch >= 'A' && ch <= 'Z')
      ch += 'a' - 'A';
  }
  for (std::string_view term : {"out of memory",
                                "out of host memory",
                                "out of device memory",
                                "hiperroroutofmemory",
                                "hiperrormemoryallocation",
                                "bad_alloc",
                                "not enough memory",
                                "insufficient gpu memory",
                                "insufficient device memory",
                                "insufficient host memory",
                                "insufficient free memory",
                                "memory allocation failed",
                                "device allocation failed",
                                "session state allocation failed",
                                "session table allocation failed",
                                "insufficient memory for",
                                "cannot allocate memory",
                                "not enough free device memory",
                                "not enough gpu memory",
                                "not enough device memory",
                                "does not fit in device memory",
                                "cannot allocate the resident n-gram table"}) {
    if (message.find(term) != std::string::npos)
      return true;
  }
  return false;
}
inline std::uint32_t Lower(std::uint32_t current) {
  for (auto k : {256u, 192u, 128u, 96u, 64u, 48u, 32u, 24u, 16u, 12u, 8u}) {
    if (k * 1024u < current)
      return k * 1024u;
  }
  return 0;
}
template<class Attempt, class Notify>
bool Load(std::uint32_t requested, std::string& error, Attempt attempt,
          Notify notify) {
  auto limit = requested;
  for (;;) {
    error.clear();
    auto actual = limit;
    if (attempt(limit, actual, error))
      return true;
    const auto next = Lower(actual);
    if (!next || (limit && next >= limit) || !MemoryFailure(error))
      return false;
    notify(actual, next);
    limit = next;
  }
}
}  // namespace gufo::server::context_retry
