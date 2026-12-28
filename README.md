# Gufo EVO 2 for AMD Ryzen AI Max

A Windows-focused fork of [Gufo v0.44.0](https://github.com/gufo-org/gufo/tree/v0.44.0) for long coding sessions on the Radeon 8060S (`gfx1151`). The primary target is Qwen4 35B A3B with a single active session, optional DFlash2 and vision.

**The biggest gain was a repeat edit near 256K.** EVO 2 restored 260,096 of 260,779 input tokens and reached the first streamed token in **0.85 s**, down from **147.76 s** on EVO. First-pass processing was slightly slower in this run. [See the full comparison](#coding-benchmarks).

[Windows installation](#windows-installation) · [Run the engine](#run-the-engine) · [GUI and OpenCode](#gui-and-opencode) · [Optimizations](#optimizations) · [Benchmarks](#coding-benchmarks) · [Troubleshooting](#troubleshooting-and-rollback)

## [EVO-X3 RC18 · Windows x64](https://github.com/ClaudioViarengo/gufo/releases/tag/v3.0.0-rc.18)

[Windows x64](https://github.com/ClaudioViarengo/gufo/releases/download/v3.0.0-rc.18/Gufo-Suite-3.0.0-rc.18-Windows-x64.zip) · [Client x64](https://github.com/ClaudioViarengo/gufo/releases/download/v3.0.0-rc.18/Gufo-Suite-3.0.0-rc.18-Client-x64.zip) · [Source](https://github.com/ClaudioViarengo/gufo/releases/download/v3.0.0-rc.18/Gufo-Suite-3.0.0-rc.18-Source.zip) · [SHA-256](https://github.com/ClaudioViarengo/gufo/releases/download/v3.0.0-rc.18/SHA256SUMS.txt)

**Loop Transformer defaults to Off.** RC18 completed a one-million-token window with the loop disabled at **36.48 tokens/s** and with Adaptive at **32.91 tokens/s**. At 949,975 input tokens the default profile improved generation by **56.7%** over RC17. The new expert memory policy works with either setting.

| Input tokens | RC17 | RC18 Off | RC18 Adaptive |
|---:|---:|---:|---:|
| 499,980 | 162.95 | 163.07 | 155.86 |
| 849,976 | 48.82 | 58.62 | 57.07 |
| 899,982 | 35.54 | 53.20 | 56.19 |
| 949,975 | 27.03 | 42.35 | 42.49 |
| 999,920 | — | 36.48 | 32.91 |

Client generation rates in tokens/s on a Radeon 8060S with IronClad Dual Q6_K, DFlash2, FP16 KV and one session. We extended a cached prompt and generated 80 predictable numeric tokens per request with thinking off. The final request used 999,920 input tokens and generated 80. RC17 stopped below 30 tokens/s. These rates are specific to this workload.

**LongBench v2 with thinking enabled.** RC17 and RC18 Adaptive each scored 9/12 on both IronClad and Qwen4 Standard Q6_K, with inputs up to 357,046 tokens. On three additional cases, IronClad improved from 2/3 to 3/3 and Standard dropped from 3/3 to 2/3. Switching the loop off recovered both regressed answers. These small samples do not establish an overall quality gain or measure comprehension at 1M.

[Method and results](https://github.com/ClaudioViarengo/gufo/blob/v3.0.0-rc.18/docs/internal/models/qwen4-35b-a3b/rc18-results.md) · [Speed data](https://github.com/ClaudioViarengo/gufo/blob/v3.0.0-rc.18/docs/internal/models/qwen4-35b-a3b/rc18-speed.csv) · [Quality data](https://github.com/ClaudioViarengo/gufo/blob/v3.0.0-rc.18/docs/internal/models/qwen4-35b-a3b/rc18-quality.csv)

## EVO-X3 RC16 · Experimental long-context results

**25/25 selected RULER cases earned full credit** on IronClad Dual Qwen4 35B A3B Q6_K with a Radeon 8060S. The two longest cases tested UUID lookup at **897,076 input tokens** and four-step variable tracking at **899,959 input tokens**. This sample covers three of the 13 RULER tasks.

The measurements apply to an experimental RC16 build. The EVO 2 downloads below are unchanged. [See the method, limitations and results](docs/internal/models/qwen4-35b-a3b/rc16-ruler.md) · [Per-request data](docs/internal/models/qwen4-35b-a3b/rc16-ruler.csv)

## Windows installation

### Prebuilt Windows x64 package

[Download Gufo EVO 2 for gfx1151](https://github.com/ClaudioViarengo/gufo/releases/download/v0.44.0-evo2.2/Gufo-EVO2-v0.44.0-evo2.2-windows-x86_64-gfx1151.zip) · [SHA256](https://github.com/ClaudioViarengo/gufo/releases/download/v0.44.0-evo2.2/SHA256SUMS.txt) · [Installation options](examples/evo2/windows/README.txt)

1. Verify the ZIP with PowerShell `Get-FileHash .\Gufo-EVO2-v0.44.0-evo2.2-windows-x86_64-gfx1151.zip` and compare the result with SHA256SUMS.txt. Extract the entire archive and run **Install.cmd** as a normal user.
2. The installer downloads the verified runtime, embedded Python and GUI dependencies (about 385 MB). Allow 2.5 GB free plus your models. No compiler is needed. It adds a desktop shortcut and a dedicated OpenCode provider. OpenCode and GGUF files are separate.
3. Choose **1** Standard, **2** Uncensored, **A** both or Enter to skip. **LM Studio is optional.** Setup reuses verified local files and downloads missing files from Hugging Face. Run **Models.cmd** later to repeat. Use **D 1** for details.
4. Launch **Gufo EVO 2** and check the selected preset. Restart OpenCode to see the provider. The first generation loads the model. The launcher listens on 8090 and the engine uses 8080.

**Windows installer v0.44.0-evo2.2** downloads [Standard](https://huggingface.co/lmstudio-community/Qwen4-35B-A3B-GGUF) or [Uncensored AD](https://huggingface.co/AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF) Q6_K with its own Vision projector, applies [Multilingual Fix v3.2](https://huggingface.co/LPFchan/Qwen4-35B-A3B-Multilingual-Fix-LoRA) to each model separately, and prepares verified DFlash2 + Vision presets. See the [pinned revisions and checksums](examples/evo2/windows/huggingface.json). Interrupted transfers resume on retry.

Allow 166 GB free for a fresh build or 272 GB for both including temporary space. Local Multilingual Fix files need about 56 GB per conversion. For unattended setup use **.\Install-Gufo-EVO2.ps1 -DownloadModels Both**. Prepared presets use 262144 tokens of context and unlimited output and thinking within context. Adjust context to fit available memory.

**Already installed a previous EVO 2 ZIP?** Close the GUI and run **Update-Models.cmd** from the new extracted ZIP. For a custom installation path see the [model guide](examples/evo2/windows/README.txt). The engine is unchanged.

This is an unsigned community build for Windows 11 x64. The scripts in [examples/evo2/windows](examples/evo2/windows) are the installer sources. Use the packaged ZIP above for installation. The automatic GitHub source archives do not include the executable.

### Build from source

Build from the `codex/evo2-gfx1151` branch. Upstream Gufo release ZIPs contain the upstream engine. Model weights, projectors and private client settings are supplied separately.

### 1. Prepare the machine

The measured system was a GMKtec EVO-X2 with a Ryzen AI Max 395, Radeon 8060S and 64 GB of shared memory. Available RAM, the GPU memory budget, model format and other applications all affect the context that fits.

Install these prerequisites on Windows 11 x64.

- Current AMD graphics driver and Visual Studio 2022 Build Tools with **Desktop development with C++**, MSVC x64 and a Windows SDK.
- Git, CMake 3.29 or newer, Ninja, and Python 3.12. The Visual Studio wrapper below loads the bundled build tools.
- [Rustup](https://rustup.rs/) with the MSVC x64 toolchain. The repository pins Rust in [rust-toolchain.toml](rust-toolchain.toml).
- A full vcpkg checkout, TheRock 10.1.0 for Windows gfx1151 and the XRT 2.21 SDK. The commands below install these into a new workspace. XRT headers are needed to build. The optional NPU designs and IRON are outside this GPU setup.

Use **PowerShell** in a writable directory with a short path. Keep the same session for all steps. If you already have the SDKs, set the three paths to your installations and skip their downloads.

```powershell
git clone --branch codex/evo2-gfx1151 https://github.com/ClaudioViarengo/gufo.git gufo-evo2
Set-Location gufo-evo2
$repo = (Get-Location).Path
$deps = Join-Path (Split-Path $repo -Parent) 'evo2-deps'
New-Item -ItemType Directory -Force -Path $deps | Out-Null
$env:VCPKG_ROOT = Join-Path $deps 'vcpkg'
$env:HIP_PATH = Join-Path $deps 'therock'
$xrt = Join-Path $deps 'xrt'
git clone https://github.com/microsoft/vcpkg.git $env:VCPKG_ROOT
& "$env:VCPKG_ROOT\bootstrap-vcpkg.bat"
```

Download the two SDK archives and verify the checksums pinned in [BUILD-WINDOWS.md](BUILD-WINDOWS.md) before extraction.

```powershell
function Install-GufoSdkArchive($Url, $Expected, $Destination) {
    $archive = Join-Path $deps ($Url.Split('/')[-1])
    curl.exe -fL --retry 3 -o $archive $Url
    if ($LASTEXITCODE -ne 0) { throw "Download failed for $Url" }
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $Expected) {
        throw "Unexpected SHA256 for $archive"
    }
    New-Item -ItemType Directory -Force -Path $Destination | Out-Null
    tar.exe -xf $archive -C $Destination
    if ($LASTEXITCODE -ne 0) { throw "Extraction failed for $archive" }
}
Install-GufoSdkArchive 'https://stable.repo.amd.com/rocm/core/tarball/therock-dist-windows-gfx1151-10.1.0.tar.gz' '42698635d66eee273fd0ef580b68494aa2363a4fa6cf733db7806438863a8136' $env:HIP_PATH
Install-GufoSdkArchive 'https://github.com/Xilinx/XRT/releases/download/2.21.75/xrt_windows_sdk.zip' 'ccc244c2c423588972ade76142cdc01049477aaa39a35be97e782b97eb7c5295' $xrt
```

### 2. Build and verify

The patch command updates the SDK's HIP math headers for MSVC compatibility. Repeat it after replacing the SDK. Initial configuration builds vcpkg dependencies and can take several minutes. Stop on any error before continuing.

```powershell
py -3.12 tools\windows\patch_sdk_math.py $env:HIP_PATH
$xrtConfig = (Join-Path $xrt 'xrt_sdk\xrt\share\cmake\XRT').Replace('\','/')
.\tools\windows\vs-env.cmd cmake --preset windows-release -B build/evo `
    "-DXRT_DIR=$xrtConfig" -DGUFO_EXTENSIONS=qwen4_35b_a3b `
    -DCMAKE_HIP_ARCHITECTURES=gfx1151 -DGUFO_RELEASE_VERSION=0.44.0-evo2
.\tools\windows\vs-env.cmd cmake --build build/evo --target gufo --parallel 8
$gufo = Join-Path $repo 'build\evo\gufo.exe'
& $gufo --version
& $gufo diagnose
```

Check for the EVO 2 version and the `qwen4_35b_a3b` extension. This build selects that extension only. Keep the executable, DLLs and runtime subdirectories together.

## Run the engine

Choose either direct serving or the launcher below. Both use the same GPU. Stop the direct server with **Ctrl+C** before starting the same preset through the GUI.

For a first text-only check, replace the path with a Gufo-compatible GGUF. A quantization label alone does not guarantee tensor compatibility.

```powershell
$model = 'C:\Models\Qwen4-35B-A3B-Multilingual-Fix-Q6_K.gguf'
& $gufo serve --host 127.0.0.1 --port 8080 --sessions 1 llm `
    --model $model --served-model-name qwen4-evo --context 8192
```

From another PowerShell window, check `Invoke-RestMethod http://127.0.0.1:8080/v1/models` once the engine is ready. For the long-context setup, supply a compatible DFlash2 draft and the vision projector for the **same model variant**. Keep the model files separate.

```powershell
$draft = 'C:\Models\Qwen4-35B-A3B-DFlash2-Q4_K_M.gguf'
$projector = 'C:\Models\mmproj-Qwen4-35B-A3B-BF16.gguf'
$env:GUFO_EVO_VISION_IDLE_SECONDS = '60'
& $gufo serve --host 127.0.0.1 --port 8080 --sessions 1 llm `
    --model $model --served-model-name qwen4-evo --context 262144 `
    --speculative dflash2 --dflash-model $draft --mmproj $projector `
    --max-tokens -1 --think on --reasoning-effort high --preserve-thinking off
```

Leave RAM cache on Auto. In the GUI, use `-1` for both output and thinking budgets if you want no additional token cap. The remaining context, stop conditions and client limits still apply. OpenCode can manage conversation history and compaction with Preserve reasoning in history set to Off.

## GUI and OpenCode

The optional [GUI integration](examples/evo2/README.md) targets a specific revision of [Gufo-GUI](https://github.com/thomas9120/Gufo-GUI). Use a separate checkout. The following commands run from the EVO 2 repository root. The test checks authentication, model listing and validation without loading a model.

```powershell
git clone https://github.com/thomas9120/Gufo-GUI.git ../Gufo-GUI-evo
git -C ../Gufo-GUI-evo checkout 6e4eff80b39cdd5433335ca4aff4491215cf67dc
$patch = (Resolve-Path examples/evo2/gui.patch).Path
git -C ../Gufo-GUI-evo apply --check $patch
git -C ../Gufo-GUI-evo apply $patch
Copy-Item examples/evo2/gufo_api.py ../Gufo-GUI-evo/tools/gui/
py -3.12 -m venv ../Gufo-GUI-evo/.venv
$python = (Resolve-Path ../Gufo-GUI-evo/.venv/Scripts/python.exe).Path
& $python -m pip install -r ../Gufo-GUI-evo/tools/gui/requirements.txt
& $python examples/evo2/test_gateway.py ../Gufo-GUI-evo
$env:GUFO_GATEWAY_KEY = & $python -c "import secrets; print(secrets.token_urlsafe(32))"
& $python ../Gufo-GUI-evo/tools/gui/server.py --port 8090
```

1. Open [the launcher](http://127.0.0.1:8090). Select the built `gufo.exe`, bind the engine to `127.0.0.1:8080`, and save a preset for each model with a unique API name. Set the context, draft and projector for each preset.
2. Keep the launcher running. In OpenCode or another OpenAI-compatible client, set the base URL to **`http://127.0.0.1:8090/v1`**, supply the same bearer key and select a saved model ID. Allow time for cold loading. The public example leaves client configuration to you.
3. The first generation loads the requested preset. Switching to a different model stops the idle engine and clears the RAM cache. After editing a running preset, unload and reload it to apply changes.

The example generates a fresh key for this PowerShell session. For repeat use, supply the same random key from your local secret store to the launcher and client. Without `GUFO_GATEWAY_KEY` the patched GUI starts without the gateway. The key protects the gateway only. Keep both ports on loopback and route shared clients through 8090 to avoid races with direct requests on 8080.

| Route relative to `/v1` | Purpose |
|---|---|
| `GET /models`, `GET /models/{id}` | Inspect saved models without loading weights |
| `POST /chat/completions`, `POST /responses`, `POST /completions` | Forward OpenAI-compatible requests to Gufo, including streaming |
| `GET /gufo/status` | Check the active model, engine state and gateway request count |
| `POST /gufo/load` | Send `{"model":"qwen4-evo"}` to load a saved preset |
| `POST /gufo/unload` | Send the same JSON or `{}` to release the active model from memory |

The last three routes are local extensions. Send JSON with `Authorization: Bearer <key>`. If a switch or unload returns HTTP 409, let the current request finish and retry.

## Optimizations

| Area | How EVO 2 works |
|---|---|
| Long-context cache | In RAM-only sessions a late aligned checkpoint can replace its earlier source near the end of a large continuation. This avoids rereading an entire prompt after a small edit when cache space is tight. |
| Coding sessions | Tracks the common prefix even on long partial hits, learns useful branch points and considers intermediate and tool-result boundaries. Logs expose common, selected and unretained token counts. Changing reasoning effort can change the prompt prefix. |
| Unified memory | Tries smaller prefill workspaces when a wide pass would exceed the available memory budget. At long contexts, automatic snapshot capacity can reach 6.25 GiB when there is headroom. |
| N-gram reads | A second cache keeps evicted rows using up to 16 MiB of row storage. A complete prefetch can overlap the read and host copy with early layer execution. |
| HIP attention and MoE | Specializes the eight-split attention merge for 256-wide heads. Wide mixture-of-experts routing accumulates counts in shared memory before updating global counters. |
| DFlash2 | Reacts more quickly to rejected drafts at long contexts and adjusts the cost of verification when observed acceptance is low. |
| Vision | Uploads vision weights on demand, reuses workspace and releases idle resources. Set `GUFO_EVO_VISION_IDLE_SECONDS` to 5–3600 before starting the engine. Default 60 seconds. Memory pressure can trigger earlier release. |
| Performance panel | Monitor shows live metrics. Benchmark measures local requests. Auto Tune proposes settings to apply in the launcher. Diagnostics shows cache reuse, N-gram and vision events. |

## Coding benchmarks

**EVO → EVO 2** on the same machine and Standard Qwen4-35B-A3B-Multilingual-Fix Q6_K model. One sequence per build, one session, 262,144-token context, DFlash2, automatic RAM cache, disk cache off, temperature 0 and seed 42. The benchmark alone requested a 128-token thinking budget within 704 output tokens. Each pair used the same request hash.

The prompts contained excerpts of Gufo source plus independent coding exercises. Growth extended the excerpt, an edit changed the final instruction, and the branch inserted a change after roughly 100K tokens. The switch from High to XHigh at 192K changed the prefix. TTFT measures seconds to first streamed content, including reasoning. Total time includes generation.

| Task | Input tokens | TTFT (s) | Total (s) | Decode (tok/s) | Reuse (%) |
|---|---:|---:|---:|---:|---:|
| 100K Python initial | 102301 | 55.58 → 55.70 | 57.30 → 57.44 | 111.15 → 108.21 | 0.00 → 0.00 |
| 100K Python edit | 102304 | 1.34 → 1.42 | 3.97 → 4.09 | 105.47 → 103.65 | 98.09 → 98.09 |
| 128K TypeScript growth | 130989 | 17.62 → 17.86 | 19.60 → 19.86 | 103.17 → 101.83 | 76.61 → 76.61 |
| 128K TypeScript edit | 130992 | 1.43 → 1.39 | 4.95 → 4.92 | 124.63 → 124.36 | 98.50 → 98.50 |
| 128K TypeScript branch | 130982 | 16.36 → 16.48 | 19.33 → 19.50 | 89.90 → 88.42 | 78.06 → 78.06 |
| 192K C++20 growth | 196528 | 108.31 → 109.79 | 110.59 → 112.14 | 104.55 → 101.92 | 0.00 → 0.00 |
| 192K C++20 edit | 196531 | 1.89 → 1.83 | 4.70 → 4.72 | 112.11 → 109.42 | 99.00 → 99.00 |
| 256K Python growth | 260776 | 38.66 → 39.56 | 42.19 → 43.09 | 101.29 → 101.04 | 74.61 → 74.61 |
| **256K Python edit** | 260779 | 147.76 → 0.85 | 151.73 → 4.78 | 110.69 → 111.88 | 0.00 → 99.74 |
| Tool call | 4559 | 3.86 → 2.93 | 5.00 → 4.09 | 82.73 → 81.06 | 0.00 → 0.00 |
| Tool result | 4629 | 0.26 → 0.28 | 2.28 → 2.30 | 103.77 → 103.61 | 98.34 → 98.34 |
| Compacted session | 86 | 0.23 → 0.24 | 2.52 → 2.50 | 129.58 → 130.30 | 0.00 → 0.00 |

Across the first nine requests, total time fell **34.7%**, from 414.36 to 270.55 seconds. Excluding the 256K edit, time increased from 262.63 to 265.77 seconds. Aggregate decode fell from 107.40 to 106.27 tok/s. Logical N-gram reads fell from 2,962,687 to 1,611,084, including work avoided by cache reuse. These single-run results do not isolate individual kernel gains.

**Correctness and limits.** Both builds passed the 100K Python checks, TypeScript parsing and C++20 syntax checks. Both failed the 256K Python tasks with a TypeError and a NameError. The tool result and compacted session used fixed transcripts. In additional EVO 2 checks, eight successive tool-result questions returned the expected numbers. Vision answered two image requests in 1.35 and 8.21 seconds with a five-second test timeout and two logged releases. Other model variants were not benchmarked on EVO 2.

## Troubleshooting and rollback

- **Missing DLL or HIP error.** Check [the Windows build notes](BUILD-WINDOWS.md), the driver, SDK paths and the complete build folder. Stop the running engine before relinking.
- **Model fails to load.** Try a short context and a compatible text model first. Add the matching draft and projector one at a time. Check available host memory and the launcher log.
- **Slow follow-up.** Compare `common_tokens` and `selected_tokens` in the cache log. A changed prefix limits possible reuse. A large gap may mean the useful checkpoint was not retained.
- **Rollback.** Keep the previous engine and GUI in separate folders and back up presets before switching. Stop the engine, exit the launcher and reopen the previous installation with its saved configuration. Switching builds discards in-memory state.

## Project and license

See the [original v0.44.0 README](https://github.com/gufo-org/gufo/blob/v0.44.0/README.md), [model guides](docs/models/README.md), [server API](docs/server/README.md), [contributing guide](CONTRIBUTING.md) and [security policy](SECURITY.md). Shared serving changes can affect other extensions, which have not been qualified on this fork.

Gufo is [MIT licensed](LICENSE). See the [GUI license](examples/evo2/GUI-LICENSE), [NOTICE](NOTICE), [third-party notices](THIRD_PARTY_NOTICES.md) and [licenses](licenses/). Model weights remain subject to their publishers’ terms.
