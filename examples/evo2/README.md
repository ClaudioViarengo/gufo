# Gufo EVO 2

Experimental Windows fork of [gufo-org/gufo v0.44.0](https://github.com/gufo-org/gufo/tree/v0.44.0), tested on a Ryzen AI Max 395 with Radeon 8060S (gfx1151). Build the engine from this branch. The release badges and downloads in the upstream README refer to upstream builds.

## Engine

Follow [BUILD-WINDOWS.md](../../BUILD-WINDOWS.md) for the HIP SDK, MSVC, Rust, XRT and vcpkg setup. With the dependencies configured, select the Qwen4 extension and the target GPU.

```powershell
cmake --preset windows-release -B build/evo -DGUFO_EXTENSIONS=qwen4_35b_a3b -DCMAKE_HIP_ARCHITECTURES=gfx1151 -DGUFO_RELEASE_VERSION=0.44.0-evo2
cmake --build build/evo --target gufo --parallel 8
```

- RAM-only history retains a late aligned checkpoint for long edits. With sufficient headroom, automatic snapshot capacity can reach 6.25 GiB. Additional log fields show the common prefix and how much could be restored.
- Prefill can overlap N-gram reads and a host copy with layer execution. A bounded secondary cache holds evicted rows. Wide MoE routing uses shared histograms and attention uses a specialized eight-split merge.
- DFlash2 adapts its verification cost to observed acceptance. Long prompts and tool-result boundaries inform cache placement.
- Vision loads on demand. Set `GUFO_EVO_VISION_IDLE_SECONDS` to 5–3600 before starting the engine. The default is 60. Memory pressure may trigger earlier release.

Use compatible model files and matching vision projectors. No weights, local presets or keys are provided. Keep a working upstream installation for rollback. Shared serving changes can affect other extensions, which have not been qualified here.

## Optional Windows GUI and gateway

Use a separate checkout of [Gufo-GUI](https://github.com/thomas9120/Gufo-GUI). The patch is specific to the revision below and includes the performance panel and Vision timeout control. See [GUI-LICENSE](GUI-LICENSE). From the root of this fork, use Python 3.12 and a fresh virtual environment.

```powershell
git clone https://github.com/thomas9120/Gufo-GUI.git ../Gufo-GUI-evo
git -C ../Gufo-GUI-evo checkout 6e4eff80b39cdd5433335ca4aff4491215cf67dc
git -C ../Gufo-GUI-evo apply (Resolve-Path examples/evo2/gui.patch).Path
Copy-Item examples/evo2/gufo_api.py ../Gufo-GUI-evo/tools/gui/
python -m pip install -r ../Gufo-GUI-evo/tools/gui/requirements.txt
python examples/evo2/test_gateway.py ../Gufo-GUI-evo
$env:GUFO_GATEWAY_KEY = python -c "import secrets; print(secrets.token_urlsafe(32))"
python ../Gufo-GUI-evo/tools/gui/server.py --port 8090
```

The example generates a new key each time. For a persistent setup, supply the same random key from your local secret store to both processes. Without the variable the launcher runs without the gateway. Save a preset using a distinct API model name, the built executable, a loopback host and a separate engine port (e.g. 8080). Avoid exposing either port to the network. The gateway key only protects the gateway.

Configure OpenCode or another OpenAI-compatible client with base URL `http://127.0.0.1:8090/v1`, the bearer key and an ID from `GET /v1/models`. Allow time for cold loading. This example does not rewrite client configuration. Chat Completions, Responses and legacy Completions pass through to Gufo. The first request loads the named preset. Switching models stops the idle engine and drops the RAM cache. Use the gateway consistently, since direct engine requests can race a switch.

Additional local routes use the same bearer authentication. GET `/v1/gufo/status` reports state. POST `/v1/gufo/load` with `{"model":"ID"}` waits for readiness. POST `/v1/gufo/unload` with that body or `{}` releases the running engine. Retry a 409 after generation finishes. The launcher must stay open.

## Single-machine observations

One sequential coding run per build, EVO vs EVO 2, using the same Qwen4 35B A3B Multilingual Fix Q6_K model, DFlash2, 262144 context, seed 42, temperature 0, up to 704 generated tokens including a requested 128-token thinking budget. The nine requests included four initial or extended prompts, four tail edits and one branch. High switched to XHigh at 192K. Each task used an excerpt of Gufo source plus an independent coding exercise.

| Tail edit | Input tokens | EVO first token | EVO 2 first token |
|---|---:|---:|---:|
| Python | 102304 | 1.34 s | 1.42 s |
| TypeScript | 130992 | 1.43 s | 1.39 s |
| C++20 | 196531 | 1.89 s | 1.83 s |
| Python | 260779 | 147.76 s | 0.85 s |

EVO 2 reused 260096 tokens on the last edit where EVO reused zero. Total time fell from 414.36 to 270.55 seconds. Excluding that one request, total time increased from 262.63 to 265.77 seconds. Aggregate decode fell from 107.40 to 106.27 tokens/s. Both builds failed the two Python dependency-ordering tasks at 256K. These observations measure cache reuse in a specific workload and do not establish a general speedup or quality gain.
