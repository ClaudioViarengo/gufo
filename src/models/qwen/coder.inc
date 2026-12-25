// Included from runner.cpp inside gufo::models::qwen.
// Qwen3-Coder 67-layer local profile. Keep the model's Q5_K experts resident.
namespace coder {
using namespace gufo::ext;
using namespace gufo::cache;
using Ptr = const unsigned char*;
constexpr size_t vocab = 151936, row = 67 * 1024 * 2, batch = 128;
extern "C" int gufo_coder_step(Ptr const*, void*, void*, int, int, float*, int,
                               int, const uint32_t*, int, float*, void**, int, ::gufo::hybrid::Projection*);
extern "C" int gufo_coder_logits(Ptr, float*, int, int, float*, void*);
extern "C" void gufo_coder_free(void*);
size_t round32(size_t n) {
  return (n + 31) / 32 * 32;
}
void check(hipError_t e) {
  if (e != hipSuccess)
    throw std::runtime_error(hipGetErrorString(e));
}
struct Buffer {
  void* data = nullptr;
  explicit Buffer(size_t bytes) { check(hipMalloc(&data, bytes)); }
  Buffer(const Buffer&) = delete;
  ~Buffer() {
    if (data)
      (void)hipFree(data);
  }
};
size_t scratch(size_t n) {
  // Per-token intermediates and one softmax partial per head and 256 keys.
  // Matrix prefill reduces 1024 keys per partial. Short batches and
  // verification use 256 keys but at most 32 rows beyond 64K.
  size_t partial = 32 * 132 * batch * std::min<size_t>(256, (n + 255) / 256);
  return (vocab + 4 + batch * 65536 + partial) * sizeof(float);
}
struct Session : Slot {
  MutationGuard& guard;
  size_t capacity, pos = 0;
  // Keep the prefix resident. When capacity exceeds the device budget,
  // page only the active layer's tail through a single extra device buffer.
  // Pinned mappings of the full tail exceed the Windows HIP driver budget.
  static constexpr size_t packedRow = 1088;
  size_t resident, packedRows, layerBytes;
  Buffer kv, work;
  std::unique_ptr<unsigned char[]> tail;
  static size_t budget(size_t n, size_t available) {
    size_t reserve = (size_t(2) << 30) + scratch(n);
    return available > reserve ? available - reserve : 0;
  }
  static size_t prefix(size_t n, size_t available) {
    if (n <= 65536)
      return round32(n);
    if (n <= 131072 && round32(n) * row <= budget(n, available))
      return round32(n);
    return 65536;
  }
  struct Shortfall : std::runtime_error {
    Shortfall()
        : std::runtime_error("Insufficient GPU memory for Total Recall KV") {}
  };
  static size_t keep(size_t n, size_t available, size_t resident) {
    if (resident == round32(n))
      return 0;
    size_t count = round32(n) - resident;
    size_t space = budget(n, available);
    size_t required = resident * row + count * (2048 + packedRow);
    if (space < required)
      throw Shortfall();
    // Distribute the packed budget by position across all 67 layers.
    // Until the live prompt reaches this frontier no layer accesses host RAM.
    if (space - required >= 66 * count * packedRow)
      return count;
    return (space - required) / (66 * packedRow) / 1024 * 1024;
  }
  void* execution = nullptr;
  ::gufo::hybrid::Projection hybrid;
  // Only immutable, causal KV rows are memoized. Sampling, logits and
  // request state are never reused. Recording token IDs needs no KV copy.
  std::vector<TextRunnerToken> materialized;
  std::string owner;
  std::vector<float> next = std::vector<float>(vocab);
  Session(MutationGuard& g, size_t n, size_t available, size_t fp16, bool retry)
      : guard(g),
        capacity(n),
        resident(fp16),
        packedRows(retry ? 0 : keep(n, available, resident)),
        layerBytes((round32(n) - resident - packedRows) * packedRow),
        kv(resident * row + (round32(n) - resident) * 2048 +
           packedRows * 67 * packedRow + layerBytes),
        work(scratch(n)) {
    if (layerBytes)
      tail.reset(new unsigned char[layerBytes * 67]);
  }
  ~Session() override {
    gufo_coder_free(execution);
    guard.BeforeRelease({0}, 0, capacity);
  }
  bool IsValid() const noexcept override { return true; }
};
struct Prompt : TextPromptContext {
  bool allow = false;
  std::string owner;
  bool TokenizationIndependent() const override { return true; }
};
struct State : TextRunnerState {
  std::shared_ptr<const Prompt> request;
  size_t reused = 0;
  std::array<TextRunnerToken, batch> proposal{};
  size_t width = 0, used = 0, backoff = 0, origin = 0;
  // A suffix match predicts computation only. The sampler always selects
  // from the original full distribution, including constraints and penalties.
  size_t Plan(TextRunnerToken id, size_t room,
              const tokenization::QwenTokenizer& tok) {
    const auto& history = s.materialized;
    if (backoff) {
      --backoff;
      return 0;
    }
    constexpr size_t minimum = 14;
    if (history.size() < minimum + 8 || room < 8 || tok.IsSpecialToken(id))
      return 0;
    size_t best = minimum - 1, end = 0;
    const size_t size = history.size();
    // After a long run, try to resume at the next source position.
    // The correction itself always comes from the regular decode loop.
    if (used >= 24 && origin + used + 8 <= size) {
      end = origin + used + 1;
      best = used;
    } else
      for (size_t j = size - 8; j >= minimum - 1; --j) {
        if (history[j] != id || history[j - 1] != history[size - 1] ||
            history[j + 1 - minimum] != history[size + 1 - minimum])
          continue;
        size_t k = 1;
        while (k <= j && k < 96 && history[j - k] == history[size - k])
          ++k;
        if (k > best) {
          best = k;
          end = j + 1;
        }
        if (k == 96)
          break;
      }
    if (!end)
      return 0;
    origin = end - 1;
    size_t horizon =
        std::min({room, best < 24 ? size_t{64} : batch, size - end + 1});
    if (s.pos + horizon > 65536)
      horizon = std::min<size_t>(32, horizon);
    size_t count = 1;
    proposal[0] = id;
    while (count < horizon && !tok.IsSpecialToken(history[end + count - 1])) {
      proposal[count] = history[end + count - 1];
      ++count;
    }
    return count >= 8 ? count : 0;
  }
  Session& s;
  explicit State(Session& session) : s(session) {}
  void Invalidate() noexcept override { s.pos = 0; }
};
// No host or disk snapshots. Only live causal KV can be reused.
struct LiveCache : Adapter {
  size_t capacity;
  ComponentDescriptor desc{{0}, 1, ComponentKind::kAppendRows, row, 4};
  size_t available;
  LiveCache(size_t n, size_t budget) : capacity(n), available(budget) {}
  Capabilities GetCapabilities() const override { return {}; }
  std::span<const ComponentDescriptor> Components() const override {
    return {&desc, 1};
  }
  Identity CompatibilityIdentity() const override { return {'Q', '3', 'M', 1}; }
  std::unique_ptr<Slot> CreateSlot(MutationGuard& g) override {
    // Retain the requested context before considering a shorter one.
    // Retry only allocation failures. Each failed session releases its buffers.
    size_t fp16 = Session::prefix(capacity, available);
    for (bool retry = false;; retry = true) {
      try {
        if (retry && Session::budget(capacity, available) <
                         fp16 * row + (round32(capacity) - fp16) *
                                          (2048 + Session::packedRow))
          throw Session::Shortfall();
        auto session =
            std::make_unique<Session>(g, capacity, available, fp16, retry);
        std::fprintf(stderr,
                     "[loader] event=kv_layout fp16_tokens=%zu q8_tokens=%zu "
                     "gpu_tokens=%zu\n",
                     std::min(capacity, fp16),
                     capacity - std::min(capacity, fp16),
                     std::min(capacity, fp16 + session->packedRows));
        return session;
      } catch (const Session::Shortfall&) {
        if (fp16 <= 8192)
          throw;
      } catch (const std::bad_alloc&) {
        if (fp16 <= 8192)
          throw;
      } catch (const std::runtime_error& ex) {
        if (fp16 <= 8192 || std::string_view(ex.what()) !=
                                hipGetErrorString(hipErrorOutOfMemory))
          throw;
        (void)hipGetLastError();
      }
      fp16 = std::max<size_t>(8192, ((fp16 * 3 / 4) / 4096) * 4096);
      std::fprintf(stderr,
                   "[loader] event=kv_retry reason=memory fp16_tokens=%zu\n",
                   fp16);
    }
  }
  std::vector<ComponentPosition> Positions(const Slot& s) const override {
    return {{{0}, static_cast<const Session&>(s).pos}};
  }
  std::vector<Rows> PlanPrefill(const Slot&, Rows first,
                                Rows end) const override {
    std::vector<Rows> p;
    while (first < end) {
      first = std::min(first + batch, end);
      p.push_back(first);
    }
    return p;
  }
  void BeginRestore(Slot&, std::span<const ComponentPosition>) override {
    throw std::logic_error("live KV only");
  }
  Completion CapturePrivate(const Slot&, ComponentId, std::span<std::byte>,
                            Stream&) override {
    throw std::logic_error("no private state");
  }
  Completion LoadPrivate(Slot&, ComponentId, std::span<const std::byte>,
                         Stream&) override {
    throw std::logic_error("no private state");
  }
  Completion CopyRowsOut(const Slot&, ComponentId, Rows, Rows,
                         std::span<std::byte>, Stream&) override {
    throw std::logic_error("live KV only");
  }
  Completion CopyRowsIn(Slot&, ComponentId, Rows, Rows,
                        std::span<const std::byte>, Stream&) override {
    throw std::logic_error("live KV only");
  }
  bool Validate(Slot&, std::span<const ComponentPosition>) override {
    return false;
  }
  bool Invalidate(Slot& s) noexcept override {
    static_cast<Session&>(s).pos = 0;
    return true;
  }
};
struct Runner : TextModelRunner {
  size_t n, bytes = 0, initialFree = 0;
  std::unique_ptr<tokenization::QwenTokenizer> tok;
  std::vector<std::unique_ptr<Buffer>> tensors;
  std::vector<Ptr> weights;
  Runner(const core::GgufReader& reader, const TextRunnerOptions& opt)
      : n(opt.max_context ? opt.max_context : 32768) {
    if (opt.speculative.backend != TextSpeculativeBackend::kDisabled)
      throw std::runtime_error("Qwen3 Coder requires speculative off");
    if (n > 262144 || !opt.vision_model_path.empty())
      throw std::runtime_error(
          "Qwen3 Coder supports text only up to 262144 tokens on this device");
    // On Windows HIP can report zero free bytes after resident weights
    // have been allocated. Take the budget once and account for our tensors.
    size_t total = 0;
    check(hipMemGetInfo(&initialFree, &total));
    std::string err;
    tok = tokenization::QwenTokenizer::CreateFromGguf(reader, &err);
    if (!tok || tok->GetVocabSize() != vocab)
      throw std::runtime_error("Qwen3 tokenizer: " + err);
    std::vector<const core::GgufTensorInfo*> layout;
    using enum core::GgmlType;
    auto load = [&](std::string name, core::GgmlType type,
                    std::vector<uint64_t> shape) {
      auto t = reader.FindTensor(name + ".weight");
      if (!t || !t->sized || t->type != type || t->dimensions != shape ||
          !t->data)
        throw std::runtime_error("Invalid Qwen3 Coder tensor: " + name);
      layout.push_back(t);
    };
    load("token_embd", kQ5_K, {2048, vocab});
    load("output_norm", kF32, {2048});
    load("output", kQ6_K, {2048, vocab});
    for (int i = 0; i < 67; i++) {
      std::string b = "blk." + std::to_string(i) + ".";
      load(b + "attn_norm", kF32, {2048});
      load(b + "attn_q", kQ5_K, {2048, 4096});
      load(b + "attn_k", kQ5_K, {2048, 512});
      load(b + "attn_v", kQ5_K, {2048, 512});
      load(b + "attn_q_norm", kF32, {128});
      load(b + "attn_k_norm", kF32, {128});
      load(b + "attn_output", kQ5_K, {4096, 2048});
      load(b + "ffn_norm", kF32, {2048});
      load(b + "ffn_gate_inp", kF32, {2048, 128});
      load(b + "ffn_gate_exps", kQ5_K, {2048, 768, 128});
      load(b + "ffn_up_exps", kQ5_K, {2048, 768, 128});
      load(b + "ffn_down_exps", kQ5_K, {768, 2048, 128});
    }
    // Validate before allocating. Read the GGUF in file order and
    // suballocate aligned tensor ranges from larger device buffers.
    struct Range {
      size_t index;
      const core::GgufTensorInfo* t;
    };
    std::vector<Range> order;
    for (size_t i = 0; i < layout.size(); ++i)
      order.push_back({i, layout[i]});
    std::sort(order.begin(), order.end(),
              [](auto a, auto b) { return a.t->offset < b.t->offset; });
    weights.resize(layout.size());
    constexpr size_t stagingBytes = 16 * 1024 * 1024;
    void* page = nullptr;
    check(hipHostMalloc(&page, stagingBytes));
    auto release = [](void* ptr) { (void)hipHostFree(ptr); };
    std::unique_ptr<void, decltype(release)> staging(page, release);
    auto aligned = [](size_t size) { return (size + 255) / 256 * 256; };
    for (size_t first = 0; first < order.size();) {
      size_t end = first, len = 0;
      while (end < order.size() && len < 384 * 1024 * 1024)
        len += aligned(order[end++].t->size_bytes);
      auto b = std::make_unique<Buffer>(len);
      auto dest = static_cast<unsigned char*>(b->data);
      for (; first < end; ++first) {
        auto [idx, t] = order[first];
        weights[idx] = dest;
        for (size_t offset = 0; offset < t->size_bytes;
             offset += stagingBytes) {
          size_t size = std::min(stagingBytes, t->size_bytes - offset);
          std::copy_n(static_cast<Ptr>(t->data) + offset, size,
                      static_cast<unsigned char*>(page));
          check(hipMemcpy(dest + offset, page, size, hipMemcpyHostToDevice));
        }
        dest += aligned(t->size_bytes);
      }
      bytes += len;
      tensors.push_back(std::move(b));
    }
  }
  TextRunnerDescriptor Descriptor() const override {
    return {.model_id = "qwen3-coder-42b",
            .state_abi = "q3moe-fp16-q8tail-v3",
            .max_context = static_cast<uint32_t>(n),
            .capabilities = {.incremental_prefill = true,
                             .incremental_text_is_exact = true,
                             .prefix_reuse = false},
            .scheduling = {.pass_tokens = batch}};
  }
  TextRunnerResourceClaim ResourceClaim() const override {
    auto prefix =
        Session::prefix(n, initialFree > bytes ? initialFree - bytes : 0);
    size_t extra = (round32(n) - prefix) * (2048 + 68 * Session::packedRow);
    return {.resident_weights_bytes = bytes,
            .per_request_state_bytes = prefix * row + extra + scratch(n)};
  }
  std::vector<TextExecutionPlan> SupportedPlans() const override {
    return {{.kind = TextExecutionPlanKind::kSerial, .physical_width = 1}};
  }
  uint32_t VocabularySize() const override { return vocab; }
  std::vector<TextRunnerToken> Tokenize(std::string_view text) const override {
    return tok->Encode(text);
  }
  std::string Decode(std::span<const TextRunnerToken> ids) const override {
    return tok->Decode(ids);
  }
  std::optional<std::vector<TextRunnerToken>> RenderAndTokenize(
      const ChatRequest& r) const override {
    auto options = QwenChatOptions(r, static_cast<uint32_t>(n));
    options.enable_thinking = false;
    options.preserve_thinking = false;
    options.coder_instruct = true;
    return tokenization::QwenChatTemplate::RenderAndTokenize(
        *tok, r.messages,
        r.tool_choice == ChatRequest::ToolChoice::kNone
            ? std::span<const tokenization::ChatTool>{}
            : std::span<const tokenization::ChatTool>{r.tools},
        options);
  }
  std::optional<TextPreparedPrompt> PreparePrompt(
      const ChatRequest& r) const override {
    auto p = TextModelRunner::PreparePrompt(r);
    if (p) {
      auto ctx = std::make_shared<Prompt>();
      ctx->allow = r.cache_prompt && r.cache_capture;
      ctx->owner = r.client_id;
      p->context = std::move(ctx);
    }
    return p;
  }
  void SetPromptContext(
      TextRunnerState& st,
      std::shared_ptr<const TextPromptContext> c) const override {
    static_cast<State&>(st).request =
        std::dynamic_pointer_cast<const Prompt>(c);
  }
  sampling::JsonConstraint::ToolFormat ToolFormat() const override {
    return sampling::JsonConstraint::ToolFormat::kQwen;
  }
  std::shared_ptr<const sampling::ConstraintVocabulary>
  BuildConstraintVocabulary() const override {
    return std::make_shared<const sampling::ConstraintVocabulary>(
        vocab, [this](uint32_t id) {
          return sampling::ConstraintVocabulary::Piece{tok->DecodeTokenCopy(id),
                                                       tok->IsStopToken(id)};
        });
  }
  std::unique_ptr<ComponentCacheResources> CreateComponentCacheResources(
      ResourceLedger& ledger, size_t) const override {
    return hip::CreateHipComponentCacheResources(
        std::make_unique<LiveCache>(
            n, initialFree > bytes ? initialFree - bytes : 0),
        ledger, HipComponentCacheHooks());
  }
  std::unique_ptr<TextRunnerState> BindComponentState(Adapter&,
                                                      Slot& s) const override {
    return std::make_unique<State>(static_cast<Session&>(s));
  }
  void ReconcileComponentState(TextRunnerState& st, size_t pos) const override {
    auto& s = static_cast<State&>(st).s;
    if (pos != 0 && pos != s.pos)
      throw std::logic_error("Qwen3 cache position mismatch");
    s.pos = pos;
  }
  void Step(Session& s, std::span<const TextRunnerToken> tokens, bool last,
            bool verify = false) const {
    if (tokens.empty() || tokens.size() > batch || s.pos + tokens.size() > n ||
        std::any_of(tokens.begin(), tokens.end(),
                    [](auto id) { return size_t(id) >= vocab; }))
      throw std::out_of_range("Qwen3 token or context");
    if (s.pos + tokens.size() > 65536 && verify && tokens.size() > 32)
      throw std::logic_error("Qwen3 verification batch too large");
    s.guard.BeforeOverwrite({0}, s.pos, s.pos + tokens.size());
    check(static_cast<hipError_t>(gufo_coder_step(
        weights.data(), s.kv.data, s.tail.get(), int(s.resident),
        int(s.packedRows), static_cast<float*>(s.work.data), int(round32(n)),
        int(s.pos), tokens.data(), int(tokens.size()),
        last ? s.next.data() : nullptr, &s.execution,
        last ? (verify ? 0 : int(tokens.size() - 1)) : -1, &s.hybrid)));
    s.pos += verify ? 1 : tokens.size();
  }
  TextPrefillStep Prefill(TextRunnerState& st,
                          std::span<const TextRunnerToken> prompt, size_t start,
                          size_t limit) const override {
    auto& state = static_cast<State&>(st);
    auto& s = state.s;
    if (!start) {
      s.pos = 0;
      state.reused = 0;
      state.width = state.used = state.backoff = 0;
      // Even on an exact replay, run the final token to rebuild logits.
      if (state.request && state.request->allow &&
          state.request->owner == s.owner && !prompt.empty()) {
        const size_t end = std::min(s.materialized.size(), prompt.size() - 1);
        while (state.reused < end &&
               s.materialized[state.reused] == prompt[state.reused])
          ++state.reused;
      }
      s.materialized.clear();
    }
    if (s.pos != start || start > prompt.size())
      throw std::logic_error("Qwen3 invalid prefill offset");
    size_t cnt = std::min({limit, prompt.size() - start, batch});
    const size_t skip =
        start < state.reused ? std::min(cnt, state.reused - start) : 0;
    s.pos += skip;
    if (cnt > skip)
      Step(s, prompt.subspan(start + skip, cnt - skip),
           start + cnt == prompt.size());
    if (s.pos == prompt.size() && state.request && state.request->allow) {
      s.owner = state.request->owner;
      s.materialized.assign(prompt.begin(), prompt.end());
    }
    return {.consumed_tokens = cnt, .decode_ready = s.pos == prompt.size()};
  }
  TextDecodeSelection SelectNext(
      TextRunnerState& st, sampling::SamplerState& sampler) const override {
    auto& s = static_cast<State&>(st).s;
    auto id = sampler.Sample(s.next);
    return {.stop = st.stop_at_eos() && tok->IsStopToken(id),
            .token = id,
            .piece = tok->DecodeTokenCopy(id),
            .logprobs = sampler.config().logprobs
                            ? sampling::CollectLogprobs(
                                  s.next, id, sampler.config().logprobs)
                            : std::nullopt};
  }
  void Advance(TextRunnerState& st, TextRunnerToken id) const override {
    auto& state = static_cast<State&>(st);
    auto& s = state.s;
    if (s.pos >= n)
      throw std::out_of_range("Qwen3 context");
    if (state.used < state.width && state.proposal[state.used] == id) {
      check(static_cast<hipError_t>(gufo_coder_logits(
          weights[2], static_cast<float*>(s.work.data), int(state.width),
          int(state.used), s.next.data(), s.execution)));
      ++state.used;
      ++s.pos;
    } else {
      // Stop at the first mismatch. Uncommitted KV tail is unreachable by
      // causal attention and will be overwritten by the next real tokens.
      if (state.used < state.width && state.used < 8)
        state.backoff = 48;
      state.width = state.Plan(id, n - s.pos, *tok);
      state.used = 0;
      if (state.width) {
        Step(s, {state.proposal.data(), state.width}, true, true);
        state.used = 1;
      } else
        Step(s, {&id, 1}, true);
    }
    if (!s.materialized.empty() && s.materialized.size() + 1 == s.pos)
      s.materialized.push_back(id);
  }
  size_t CheckpointPosition(const TextRunnerState& st) const override {
    return static_cast<const State&>(st).s.pos;
  }
};
}  // namespace coder
