#pragma once
#include <hip/hip_runtime.h>

#include <memory>

namespace gufo::hybrid {
// One immutable matrix per owner and phase. Lifetime follows the loaded model.
struct Projection {
  struct State;
  std::shared_ptr<State> state;
  bool disabled = false;
  bool Run(const char* stage, hipStream_t stream, const void* weight, int type,
           const void* input, int input_type, float* output, int rows, int n,
           int k, int input_stride = 0, int weight_stride = 0,
           const float* bias = nullptr);
};
}  // namespace gufo::hybrid
