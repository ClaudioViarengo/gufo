#pragma once
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <iterator>
#include <string>
#include <string_view>

#include "src/ext/text.hpp"

namespace gufo::server {
inline std::string TurboRead(const std::filesystem::path& file) {
  std::ifstream in(file, std::ios::binary);
  if (!in)
    return {};
  return {std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>()};
}
// Only the launcher supplies this directory, generated from the local GGUF.
// Never evaluate Jinja or resolve arbitrary user paths in the server.
template<class Request>
inline void ApplyTurbo(ext::ChatRequest& chat, const std::string& model,
                       const Request& req) {
  const char* dir = std::getenv("GUFO_TURBO_DIR");
  if (!dir || !*dir)
    return;
  const std::filesystem::path root(dir);
  if (model.empty() || (TurboRead(root / "model.txt") != model &&
                        TurboRead(root / "tbrill-model.txt") != model))
    return;
  auto mode = TurboRead(root / "mode.txt");
  if (mode.empty() || mode == "disabled")
    return;
  bool client = false;
  for (const auto& [k, v] : req.headers)
    if ((k == "x-gufo-client" || k == "X-Gufo-Client") && v == "opencode")
      client = true;
  if (mode == "auto")
    mode = client ? "coder" : "manual";
  const auto names = TurboRead(root / "names.txt");
  const auto valid = [&](const std::string& s) {
    return !s.empty() && s.size() < 96 &&
           s.find_first_not_of("abcdefghijklmnopqrstuvwxyz0123456789-") ==
               std::string::npos &&
           names.find("\n" + s + "\n") != std::string::npos;
  };
  std::string effort;
  bool user = false;
  for (auto& m : chat.messages) {
    if (m.role != ext::ChatRole::kUser)
      continue;
    user = true;
    const auto pos = m.content.find_first_not_of(" \n\t\r");
    if (pos == std::string::npos)
      continue;
    const auto text = std::string_view(m.content).substr(pos);
    if (text == "help" || text == "HELP" || text == "Help" ||
        text == "help menu" || text == "menu") {
      mode = "help";
      effort.clear();
      continue;
    }
    if (!text.starts_with("{REASON:"))
      continue;
    const auto end = text.find('}');
    if (end == text.npos || end > 104)
      continue;
    std::string tag(text.substr(8, end - 8)), level;
    if (tag == "high" || tag == "low" || tag == "off" || tag == "xhigh" ||
        tag == "medium")
      level = tag;
    else if (!valid(tag) && !tag.empty()) {
      if (tag[0] == 'x')
        level = "xhigh";
      else if (tag[0] == '0')
        level = "low";
      else if (tag[0] == 'i')
        level = "off";
      if (!level.empty())
        tag.erase(0, 1);
    }
    if (!valid(tag))
      continue;
    mode = tag;
    effort = level;
    m.content.erase(pos, end + 1);
    for (auto& image : m.images)
      if (image.offset > pos)
        image.offset -= std::min(image.offset - pos, end + 1);
    if (m.content.find_first_not_of(" \t\r\n") == m.content.npos &&
        mode == "help")
      m.content = "Show the Turbo Brilliance help menu.";
  }
  if (!user || !valid(mode))
    return;
  auto& r = chat.reasoning;
  if (!effort.empty()) {
    r.enabled = effort != "off";
    r.effort = effort == "xhigh" ? ReasoningEffort::kXHigh
               : effort == "low" ? ReasoningEffort::kLow
                                 : ReasoningEffort::kHigh;
  }
  const auto instruction = TurboRead(root / (mode + ".txt"));
  if (!instruction.empty())
    chat.messages.insert(chat.messages.begin(),
                         ext::ChatMessage(ext::ChatRole::kSystem, instruction));
  const auto e = r.effort.value_or(ReasoningEffort::kHigh);
  const char* level =
      !r.enabled.value_or(true)                                      ? "off"
      : e == ReasoningEffort::kXHigh || e == ReasoningEffort::kMax   ? "xhigh"
      : e == ReasoningEffort::kLow || e == ReasoningEffort::kMinimal ? "low"
                                                                     : "high";
  std::cerr << "[turbo] mode=" << mode << " effort=" << level
            << " bytes=" << instruction.size() << std::endl;
}
}  // namespace gufo::server
