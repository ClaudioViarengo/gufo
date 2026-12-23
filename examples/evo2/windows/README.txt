Gufo EVO 2 | 0.44.0-evo2 | Windows 11 x64 | AMD gfx1151
https://github.com/ClaudioViarengo/gufo
Unofficial Qwen4 35B-A3B build. No GGUF weights included.

1. Extract the entire ZIP into a short writable folder. Verify the SHA256
   against the release. The executable and scripts are not code-signed.
2. Double-click Install.cmd as your normal user. No compilation or system
   Python required. The installer uses curl, Windows PowerShell, and about
   2.5 GB free disk space, plus your models. Internet required for first
   installation. Current AMD graphics driver and VC++ x64 runtime required.
3. Start Gufo EVO 2 from the desktop. Save a preset with a compatible GGUF,
   a unique API model name and optional matching mmproj and DFlash2 files.
   Adjust the context to fit your machine. The initial setting is 32768.
   The GUI starts without loading any weights. Leave the launcher running.
4. Restart OpenCode after saving. Select Gufo EVO 2 and the saved model.
   OpenCode itself is not installed. No client default is changed.
   The first generation loads the selected model. Stop unloads it.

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
