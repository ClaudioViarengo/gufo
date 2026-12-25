# Gufo Suite EVO-X3 Hybrid

**Windows x64 · AMD Ryzen AI Max+ 395 / Radeon 8060S (gfx1151) · 3.0.0-rc.2**

Gufo Suite runs language models on your PC. The GPU generates text, the NPU accelerates supported prefill and vision operations, and a local search service indexes project files for OpenCode. A single launcher manages model presets, an OpenAI-compatible API, live performance data and a coding test bench.

[Download the Windows installer and checksums](https://github.com/ClaudioViarengo/gufo/releases/tag/v3.0.0-rc.2) · [EVO-X3 source](https://github.com/ClaudioViarengo/gufo/tree/codex/evo3-hybrid)

## Install on a new PC

1. Install the AMD graphics and NPU drivers. This build targets the hardware above. Other devices have not been validated. Use a local drive with room for the package, weights and cache. Check the RAM available for your chosen model and context.
2. Download the **Windows-x64.zip** release asset and **SHA256SUMS.txt**. In PowerShell, run `Get-FileHash .\Gufo-Suite-3.0.0-rc.2-Windows-x64.zip -Algorithm SHA256` and compare the result. This release candidate is unsigned.
3. Extract the entire archive to a short local path such as `C:\GufoSetup`. Close any running Gufo instance and double-click **Install.cmd**. Python 3.12, the engine, runtime libraries, GUI and search dependencies are bundled. No system Python, Git, LM Studio or earlier Gufo installation is required.
4. Choose one model, review its Hugging Face repositories and confirm the download. Choose **0** to skip it and scan existing libraries. The installer verifies SHA-256 digests, installs under `%LOCALAPPDATA%\Gufo Suite` and creates a desktop shortcut.
5. In **Gufo Suite**, select **Start** to load the model. Check the selected preset and context before use. If memory is tight, reduce the context. To add another model or resume an interrupted transfer, close Gufo and run **Models.cmd** in the installed folder.

For unattended model selection, use `Install.cmd --model tbrill`. Other identifiers are listed below. Use `--model skip` to skip the generative model download. The separate search model is requested on first launch.

## Tested profiles

| Menu | Model | Identifier | Download¹ | Input | Draft |
| --- | --- | --- | ---: | --- | --- |
| 1 | Qwen4 35B TBrill 2.0 200x Q6_K | tbrill | 44.8 GB | Text + image | DFlash2 |
| 2 | Qwen4 35B Standard Q6_K | standard | 52.5 GB | Text + image | DFlash2 |
| 3 | Qwen4 35B Uncensored AD Q6_K | uncensored | 55.3 GB | Text + image | DFlash2 |
| 4 | Qwen3.8 27B Turbo Fable Q6_K | turbo | 25.9 GB | Text + image | — |
| 5 | Qwen4 35B Deckard Q4_K_M | deckard | 36.3 GB | Text | DFlash2 |
| 6 | Qwen3 Coder 42B Total Recall Q5_K_S | recall | 29.2 GB | Text | — |
| 7 | Inkling 2 Mini Q8_0 | inkling | 28.8 GB | Text + image | DFlash2 |

¹ Decimal GB for model assets only, including the matching projector and draft where applicable. **Allow 175 GB free for Standard or Uncensored**. Both rebuild the Multilingual Fix variant locally from pinned inputs and an adapter. Source files are retained. TBrill requires both shards. Weights are downloaded separately and remain subject to each publisher’s terms.

The launcher searches its own model folders, compatible legacy libraries and LM Studio. Five profiles default to **Prefill + Vision** when the matching projector passes verification. The final image projection can run on the NPU. Deckard has no verified projector in this catalog. Total Recall is text only. Reload the model after changing NPU settings.

## Coding and search

- The launcher runs at [127.0.0.1:18090](http://127.0.0.1:18090/). The API base is `http://127.0.0.1:18090/v1`. The native engine uses port 18080 and embeddings use 18187. Run one installation at a time.
- The first launch checks the Hugging Face cache and downloads missing **EmbeddingGemma 2** assets, up to 1.53 GB. If access is gated, obtain access from the publisher, set `HF_TOKEN` in your environment and retry from **Models**. Keep the token private.
- Install OpenCode Desktop v2 with its CLI for coding tasks. Reopen your project and select the Gufo provider. The plugins index the active workspace, search unfamiliar code and read known files directly. The test bench manages coding runs and reports. React previews also require Node.js and the project dependencies.
- **Performance** shows search latency, cache use, token counts and gateway output. The last 40 responses are held in memory, up to 32,768 characters each. Direct native requests bypass this view. Keep the local dashboard, API keys, generated text and indexes private.
- Reinstalling a managed copy moves its previous binaries into a sibling rollback folder and transfers its model library and user data. Back up your work before updating.

## Avvio rapido in italiano

Installa i driver AMD per GPU e NPU. Estrai lo ZIP Windows, avvia **Install.cmd**, scegli un modello da **1** a **7** e conferma con **S**. Con **0** puoi usare i modelli locali. Per Standard e Uncensored tieni liberi 175 GB. Apri **Gufo Suite** dal desktop, seleziona il preset e premi **Avvia**. Per riprendere un download chiudi Gufo e avvia `%LOCALAPPDATA%\Gufo Suite\Models.cmd`. OpenCode Desktop v2 serve per il flusso di coding e il Banco prove.

## Source and credits

This Windows fork builds on [Gufo](https://github.com/gufo-org/gufo). The separate Source ZIP contains the engine, suite, packaging scripts and targeted tests. See the engine LICENSE, NOTICE and THIRD_PARTY_NOTICES.md and the GUI license for attribution. The compiler toolchain and model weights are distributed separately. GitHub’s automatically generated source archives do not include the Windows runtime.
