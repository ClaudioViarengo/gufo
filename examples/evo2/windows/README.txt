Gufo EVO 2 | 0.44.0-evo2.2 | Windows 11 x64 | AMD gfx1151
https://github.com/ClaudioViarengo/gufo
Unofficial Qwen4 35B-A3B build. No GGUF weights included.

1. Extract the entire ZIP into a short writable folder. Verify the SHA256
   against the release. The executable and scripts are not code-signed.
2. Double-click Install.cmd as your normal user. No compilation or system
   Python required. The installer uses curl, Windows PowerShell, and about
   2.5 GB free disk space, plus your models. Internet required for first
   installation. Current AMD graphics driver and VC++ x64 runtime required.
3. Choose a model during setup or press Enter to skip. Launch Gufo EVO 2
   from the desktop. If you skipped preparation, save your own compatible
   GGUF preset. Manual setup starts at 32768 tokens. Prepared presets use
   262144 tokens. Reduce this value if your available memory requires it.
   The GUI starts without loading any weights. Leave the launcher running.
4. Restart OpenCode after saving. Select Gufo EVO 2 and the saved model.
   OpenCode itself is not installed. No client default is changed.
   The first generation loads the selected model. Stop unloads it.

Preparing Qwen4 35B Multilingual Fix Q6_K
  LM Studio is optional. Choose 1 Standard, 2 Uncensored, A both or Enter
  to skip. Use D 1 for details. Models.cmd repeats setup with the GUI closed.
  Local verified models take priority. Setup scans the installed models
  folder, the older Gufo-EVO-X2 download folder and %USERPROFILE%\.lmstudio\models
  (override the last directory with -ModelsDir). Missing files download
  directly from pinned Hugging Face revisions. No Hugging Face CLI required.

  Sources listed in huggingface.json
    lmstudio-community/Qwen4-35B-A3B-GGUF (Standard Q6_K and BF16 projector)
    AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF (both AD-Q6_K shards and F16 projector)
    LPFchan/Qwen4-35B-A3B-Multilingual-Fix-LoRA (v3.2)
  The installer applies the adapter to each model's own output head to
  reconstruct the verified local GGUF. AtomicChat shards are joined in order.
  It checks the source, reconstructed and converted hashes before saving.
  No model weights are bundled. The respective model licenses apply.
  Downloads use models\sources and can resume after interruption. Run
  Models.cmd again. If only a projector is missing, the model is reused.

  From scratch allow about 53 GB and 55 GB of transfers respectively,
  plus the shared draft and adapter. Allow 166 GB free for either build
  or 272 GB for both in sequence, including temporary space. The cache
  retains the downloaded originals. The merged intermediate is temporary.

  Supported local files
  lmstudio-community Standard
    Qwen4-35B-A3B-Multilingual-Fix-Q6_K.gguf
    mmproj-Qwen4-35B-A3B-BF16.gguf
  AtomicChat Uncensored
    Qwen4-35B-A3B-Uncensored-Multilingual-Fix-AD-Q6_K.gguf
    mmproj-Qwen4-35B-A3B-F16.gguf

  Standard splits packed HC tensors, preserves the down weights, and
  decodes the injection and SSM gate weights to F32. AtomicChat keeps
  these weights intact and converts its own Vision projector to BF16
  with F32 patch embeddings. Both generate Q8_0 output.weight from that
  same model's F16 head for DFlash2. No external weights are spliced in.
  The separate 240 MB draft downloads from gufo-org on Hugging Face when
  missing. The draft hash and URL are in prepare_models.py.
  Originals stay in place. Allow 56 GB free per new conversion. SHA-256
  verification can take minutes. Verified copies in models or the legacy
  Gufo-EVO-X2 download folder can be reused. Keep referenced files in place.
  The last prepared preset is selected. Generation and thinking budgets
  are -1 within context and preserve thinking is off for new presets.

  For an existing EVO 2 Windows ZIP installation, exit the GUI and run
  Update-Models.cmd in the new extracted ZIP. For custom paths use
  .\Install-Gufo-EVO2.ps1 -UpdateModels -Destination D:\GufoEVO2
  This refreshes only the model tools and guide. Existing presets and API
  credentials stay in place. Selecting a model refreshes its preset.

Local API http://127.0.0.1:8090/v1 | Engine http://127.0.0.1:8080/v1
The launcher bearer key is created locally in client-api.key. Never publish
it or your OpenCode configuration. The gateway key only covers the gateway.
Use GET /v1/models, GET /v1/gufo/status and POST /v1/gufo/load or unload
with a JSON body such as {"model":"qwen4-evo"} and the bearer header.
Do not run two models concurrently on the same GPU. If migrating from
another launcher, exit it first or choose different ports.

PowerShell options (from this extracted folder)
  .\Install-Gufo-EVO2.ps1 -GuiPort 8092 -EnginePort 8082 -OpenCodeSchema 1
  .\Install-Gufo-EVO2.ps1 -SkipOpenCode -NoShortcut -Destination C:\GufoEVO2
  .\Install-Gufo-EVO2.ps1 -ModelsDir D:\Models
  .\Install-Gufo-EVO2.ps1 -ModelPath D:\Models\Qwen4-35B-A3B-Multilingual-Fix-Q6_K.gguf
  .\Install-Gufo-EVO2.ps1 -DownloadModels Both
  .\Install-Gufo-EVO2.ps1 -SkipModels
  Models.cmd --download both (also accepts standard or uncensored)
  After setup, Models.cmd --directory D:\Models or Models.cmd --model FILE
Default destination %LOCALAPPDATA%\Gufo-EVO2-0.44.0
Default cache %LOCALAPPDATA%\Gufo-EVO2-Downloads (override with -Cache)
Existing destination and shortcut are preserved. For a cached offline
install put all files listed in dependencies.json into the cache first.
The installer downloads the official Gufo v0.44.0 Windows runtime bundle,
embedded Python 3.12.10 and pinned Flask/Waitress dependencies. It verifies
sizes and SHA256 hashes. The upstream EXE is retained as gufo-upstream.exe.
The active runtime\gufo.exe is the EVO 2 executable from this ZIP.
The upstream GUI engine updater may replace the custom build. Keep this ZIP.

OpenCode uses OPENCODE_CONFIG_DIR, then XDG_CONFIG_HOME/opencode or
%USERPROFILE%\.config\opencode. The bridge maintains only gufo-evo2.
It creates a timestamped backup before changing existing JSON/JSONC.
Auto detects provider (schema 1) or providers (schema 2, default when
absent). Set -OpenCodeSchema 1 or 2 to override. If an unrelated provider
already uses this ID, resolve the conflict before retrying. To retry
after fixing a config, run from the installed folder:
  .\python\python.exe -X utf8 .\launcher.py --install
  .\python\pythonw.exe -X utf8 .\launcher.py
See gui.log for diagnostic output. To disable sync, exit the launcher and
set opencode to false in options.json. To uninstall, exit the launcher,
remove the gufo-evo2 entry from OpenCode or restore your backup, preserve
models and presets, and remove this installation and shortcut.

Based on gufo-org/gufo v0.44.0 and thomas9120/Gufo-GUI revision 6e4eff80
with the performance panel and local OpenAI-compatible gateway patches.
See LICENSE, NOTICE, THIRD_PARTY_NOTICES.md, licenses and gui/LICENSE.
Runtime and Python packages retain the notices in their distributions.
Binary SHA256 af978c89bd4d3da95134d6d9169ba63946af1b706273808b7b533fe7f526916d
