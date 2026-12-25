#include "src/models/qwen/probe.hpp"

#include <filesystem>
#include <string>

#include "src/families/qwen/config/qwen_config.hpp"

namespace gufo::models::qwen {

bool ProbeQwenGguf(const core::GgufReader& reader) {
  const auto architecture =
      reader.GetMetadataString("general.architecture").value_or("");
  if (architecture == "qwen3moe") {
    return reader.GetMetadataFloat32("qwen3moe.rope.freq_base") == 10000000.f &&
           reader.GetMetadataFloat32(
               "qwen3moe.attention.layer_norm_rms_epsilon") == 1e-6f &&
           reader.GetMetadataUint64("qwen3moe.attention.key_length") == 128 &&
           reader.GetMetadataUint64("qwen3moe.attention.value_length") == 128 &&
           reader.GetMetadataUint64("qwen3moe.block_count") == 67 &&
           reader.GetMetadataUint64("qwen3moe.embedding_length") == 2048 &&
           reader.GetMetadataUint64("qwen3moe.attention.head_count") == 32 &&
           reader.GetMetadataUint64("qwen3moe.attention.head_count_kv") == 4 &&
           reader.GetMetadataUint64("qwen3moe.expert_count") == 128 &&
           reader.GetMetadataUint64("qwen3moe.expert_used_count") == 8 &&
           reader.GetMetadataUint64("qwen3moe.expert_feed_forward_length") ==
               768;
  }
  if (architecture == "qwen4exp") {
    return false;
  }
  if (architecture != "qwen" && architecture != "qwen2" &&
      architecture != "qwen35" && architecture != "qwen38") {
    return false;
  }
  const std::string prefix = std::string(architecture) + ".";
  const auto embedding_length =
      reader.GetMetadataUint64("qwen35.embedding_length")
          .value_or(reader.GetMetadataUint64(prefix + "embedding_length")
                        .value_or(0));
  return embedding_length == 5120;
}

std::optional<sampling::TextSamplingDefaults> QwenSamplingDefaults(
    const core::ModelConfig& config) {
  return sampling::PresetDefaults(sampling::TextPreset(config));
}

std::optional<sampling::TextSamplingDefaults> QwenSamplingDefaults(
    const core::GgufReader& reader) {
  const auto config = ExtractQwenConfig(reader);
  if (!config.has_value()) {
    return std::nullopt;
  }
  return QwenSamplingDefaults(*config);
}

bool ProbeQwen(std::string_view model_root) {
  try {
    std::filesystem::path p(model_root);
    if (!std::filesystem::exists(p)) {
      return false;
    }
    if (std::filesystem::is_regular_file(p)) {
      std::string err;
      auto reader = core::GgufReader::OpenFile(p.string(), &err);
      if (!reader)
        return false;
      return ProbeQwenGguf(*reader);
    }
    return false;
  } catch (...) {
    return false;
  }
}

}  // namespace gufo::models::qwen
