"""Local browser launcher. Run with python tools/gui/server.py."""

import argparse
from copy import deepcopy
import re
import hmac
import json
import os
from pathlib import Path
import secrets
import shlex
import signal
import subprocess
import threading
import webbrowser

from flask import Flask, abort, jsonify, render_template, request, send_file
from werkzeug.exceptions import HTTPException

from command import build_command
from extension_manager import ExtensionJobManager, list_catalog, parse_extension_source, validate_extension_name
from extensions import clear_cache as clear_extensions_cache, inspect_executable
from files import browse_directory
from launcher_process import AdapterRequestError, ProcessManager
from models import MODEL_FAMILIES, SPECULATIVE_MODES
from presets import (CONTROL_DEFAULTS, RANGES, change_preset, export_presets, find_preset, import_presets, load_document,
                     new_document, resolved_settings, save_document)
from settings import (dynamic_experts, ADAPTER_INACTIVE_FLAG, ADAPTER_KINDS, DEFAULTS, ROOT, settings_path,
                      validate_adapter_scale, validate_settings)
from setup_manager import RESTART_EXIT_CODE, SetupJobManager


# A backup of 100 presets exceeds the small default request limit.
REQUEST_MAX_BYTES = 32768
SAVE_MAX_BYTES = 256 * 1024
IMPORT_MAX_BYTES = 16 * 1024 * 1024


def _request_limit(operation, limit=REQUEST_MAX_BYTES):
    size = "16 MiB" if limit == IMPORT_MAX_BYTES else f"{limit//1024} KiB"
    return {"bytes": limit, "message": f"{operation} is too large. The limit is {size} ({limit} bytes)."}


REQUEST_LIMITS = {
    "preview": _request_limit("Preview request"),
    "start": _request_limit("Start request"),
    "presets": _request_limit("Save request", SAVE_MAX_BYTES),
    "presets/import": _request_limit("Preset import request", IMPORT_MAX_BYTES),
}


def _validate_live_adapters(raw):
    if not isinstance(raw, list):
        raise ValueError("adapters: provide an array of scale updates.")
    normalized = []
    seen = set()
    for entry in raw:
        if not isinstance(entry, dict) or set(entry) != {"id", "scale"}:
            raise ValueError("adapters: each entry must contain only id and scale.")
        ident = entry["id"]
        if type(ident) is not int or ident < 0:
            raise ValueError("adapters: IDs must be nonnegative whole numbers.")
        if ident in seen:
            raise ValueError(f"adapters: duplicate ID {ident}.")
        seen.add(ident)
        scale = validate_adapter_scale(entry["scale"], f"Adapter #{ident} scale")
        normalized.append({"id": ident, "scale": scale})
    return normalized


def create_app(config_path, manager, exit_event, ui_port=8090, extension_manager=None, setup_manager=None):
    app = Flask(__name__)
    app.config.update(MAX_CONTENT_LENGTH=REQUEST_MAX_BYTES, TRUSTED_HOSTS=["127.0.0.1", "localhost"])
    token = secrets.token_urlsafe(32)
    action_lock = threading.Lock()
    # Pairs each snapshot with its launch record; Stop does not hold it, so
    # status keeps reporting "stopping" while the engine releases GPU memory.
    status_lock = threading.Lock()
    shutting_down = False
    running = None
    ext_manager = extension_manager if extension_manager is not None else ExtensionJobManager()
    setup_mgr = setup_manager if setup_manager is not None else SetupJobManager(on_engine_updated=clear_extensions_cache)
    try:
        document = load_document(config_path)
        load_error = ""
    except (ValueError, OSError) as exc:
        document, load_error = new_document(), str(exc)

    from evo_perf import mount
    mount(app, manager, config_path, exit_event)

    @app.before_request
    def local_requests_only():
        origin = request.headers.get("Origin")
        if origin and origin != request.host_url.rstrip("/"):
            abort(403, "Open the launcher directly on localhost.")
        if request.path.startswith("/api/"):
            if not hmac.compare_digest(request.headers.get("X-Gufo-Token", ""), token):
                abort(403, "Reload the launcher page to reconnect.")
            if shutting_down or exit_event.is_set():
                abort(503, "The launcher is shutting down.")

    @app.after_request
    def response_headers(response):
        if (request.path in ("/api/settings","/api/presets","/api/presets/export","/api/presets/import") and
                response.is_json):
            payload=response.get_json()
            import local_models
            for item in payload.get('document',payload).get('presets',[]):
                if request.headers.get('X-Gufo-Templates')!='1':item.pop('prompt',None)
                if 'document' in payload:
                    model=item['settings']['model']
                    item['available']=Path(model).is_file()
                    item['model_label']=local_models.TITLES.get(local_models.key(model),Path(model).stem or item['name'])
            response.set_data(json.dumps(payload))
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "connect-src 'self'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        )
        return response

    @app.errorhandler(ValueError)
    @app.errorhandler(OSError)
    def invalid_input(error):
        return jsonify(error=str(error)), 400

    @app.errorhandler(HTTPException)
    def http_error(error):
        if error.code == 413:
            limit = REQUEST_LIMITS.get(request.path.removeprefix("/api/"), _request_limit("Request"))
            return jsonify(error=limit["message"]), 413
        return jsonify(error=error.description), error.code

    @app.get("/")
    def index():
        return render_template("index.html", token=token, request_limits=REQUEST_LIMITS,
                               adapter_kinds=ADAPTER_KINDS, inactive_flag=ADAPTER_INACTIVE_FLAG)

    @app.get("/logo.jpg")
    def logo():
        # A small copy: the 2048px source is 2.4 MB, and responses are not cached.
        return send_file(ROOT / "assets/gufo-logo-192.jpg")

    def reload_catalog():
        nonlocal document
        with action_lock:
            document=load_document(config_path)
    def reserve_catalog():
        with action_lock:
            if _server_is_active() or app.config.get("INSTALLING"):return False
            app.config["INSTALLING"]=True
            return True
    app.config["RESERVE_CATALOG"]=reserve_catalog
    app.config["RELOAD_CATALOG"]=reload_catalog

    @app.get("/api/settings")
    def settings():
        with action_lock:
            current = resolved_settings(document)
            return jsonify(document=document, settings=current, defaults=DEFAULTS,
                           control_defaults=CONTROL_DEFAULTS,control_ranges=RANGES,
                           families=MODEL_FAMILIES, modes=SPECULATIVE_MODES,
                           extensions=inspect_executable(current["executable"]),
                           setup=setup_mgr.summary_for_settings(current["executable"]),
                           path=str(config_path), warning=load_error,
                           saved=config_path.exists() and not load_error, home=str(Path.home()))

    def _resolve_extension_executable(payload, *, locked=False):
        if "executable" in payload:
            executable = payload["executable"]
            if not isinstance(executable, str) or any(ord(c) < 32 for c in executable):
                raise ValueError("executable: enter a single line of text.")
            executable = executable.strip()
            if executable and not Path(executable).expanduser().is_absolute():
                raise ValueError("executable: use a full filesystem path.")
            return executable
        if locked:
            return resolved_settings(document)["executable"]
        with action_lock:
            return resolved_settings(document)["executable"]

    def _server_is_active():
        snapshot = manager.snapshot()
        return snapshot.get("pid") is not None or snapshot.get("state") in ("loading", "ready", "stopping")

    def _assert_idle_for(target):
        if target in ("extensions", "setup-execute") and _server_is_active():
            if target == "extensions":
                raise ValueError("Stop the running Gufo server before managing extensions.")
            raise ValueError("Stop the running Gufo server before running setup or updates.")
        if target in ("server", "setup-plan", "setup-execute") and ext_manager.is_running():
            if target == "server":
                raise ValueError("Wait for the running extension task to finish or cancel it before starting Gufo.")
            raise ValueError("Wait for the running extension task to finish or cancel it before running setup or updates.")
        if target in ("server", "extensions") and setup_mgr.is_running():
            if target == "server":
                raise ValueError("Wait for the running setup task to finish or cancel it before starting Gufo.")
            raise ValueError("Wait for the running setup task to finish or cancel it before managing extensions.")

    @app.post("/api/extensions")
    def extensions():
        payload = request.get_json(silent=True)
        if payload is None:
            payload = {}
        if not isinstance(payload, dict) or set(payload) - {"executable", "refresh"}:
            raise ValueError("Invalid extension inspection request.")
        refresh = payload.get("refresh", False)
        if type(refresh) is not bool:
            raise ValueError("refresh: expected a checkbox value.")
        executable = _resolve_extension_executable(payload)
        return jsonify(inspect_executable(executable, refresh=refresh))

    @app.post("/api/extensions/catalog")
    def extensions_catalog():
        payload = request.get_json(silent=True)
        if payload is None:
            payload = {}
        if not isinstance(payload, dict) or set(payload) - {"executable"}:
            raise ValueError("Invalid extension catalog request.")
        executable = _resolve_extension_executable(payload)
        return jsonify(list_catalog(executable))

    @app.get("/api/extensions/job")
    def extensions_job():
        return jsonify(ext_manager.snapshot())

    @app.post("/api/extensions/install")
    def extensions_install():
        with action_lock:
            _assert_idle_for("extensions")
            payload = request.get_json(silent=True)
            if not isinstance(payload, dict) or set(payload) - {"executable", "source", "replace_builtin", "confirmed"}:
                raise ValueError("Invalid extension install request.")
            parsed = parse_extension_source(payload.get("source"))
            replace_builtin = payload.get("replace_builtin", False)
            confirmed = payload.get("confirmed", False)
            if type(replace_builtin) is not bool or type(confirmed) is not bool:
                raise ValueError("Expected a checkbox value.")
            if not parsed["trusted"] and not confirmed:
                raise ValueError("Confirm that you trust this unreviewed extension source before installing.")
            executable = _resolve_extension_executable(payload, locked=True)
            args = ["install", parsed["source"]]
            if replace_builtin:
                args.append("--replace-builtin")
            if not parsed["trusted"]:
                args.append("--yes")
            return jsonify(ext_manager.start(executable, "install", args, target=parsed["source"]))

    @app.post("/api/extensions/update")
    def extensions_update():
        with action_lock:
            _assert_idle_for("extensions")
            payload = request.get_json(silent=True)
            if payload is None:
                payload = {}
            if not isinstance(payload, dict) or set(payload) - {"executable", "name"}:
                raise ValueError("Invalid extension update request.")
            executable = _resolve_extension_executable(payload, locked=True)
            name = payload.get("name")
            args = ["update"]
            target = "all"
            if name is not None and name != "":
                target = validate_extension_name(name)
                args.append(target)
            return jsonify(ext_manager.start(executable, "update", args, target=target))

    @app.post("/api/extensions/remove")
    def extensions_remove():
        with action_lock:
            _assert_idle_for("extensions")
            payload = request.get_json(silent=True)
            if not isinstance(payload, dict) or set(payload) - {"executable", "name"}:
                raise ValueError("Invalid extension remove request.")
            name = validate_extension_name(payload.get("name"))
            executable = _resolve_extension_executable(payload, locked=True)
            return jsonify(ext_manager.start(executable, "remove", ["remove", name], target=name))

    @app.post("/api/extensions/cancel")
    def extensions_cancel():
        return jsonify(ext_manager.cancel())

    @app.get("/api/setup/status")
    def setup_status():
        return jsonify(setup_mgr.status())

    @app.post("/api/setup/gui-check")
    def setup_gui_check():
        payload = request.get_json(silent=True)
        if payload is not None and (not isinstance(payload, dict) or payload):
            raise ValueError("Invalid GUI update check request.")
        return jsonify(setup_mgr.check_gui_update())

    @app.post("/api/setup/options")
    def setup_save_options():
        with action_lock:
            if setup_mgr.is_running():
                raise ValueError("Wait for the current setup task to finish or cancel it before changing settings.")
            payload = request.get_json(silent=True)
            return jsonify(setup_mgr.save_options(payload))

    @app.post("/api/setup/plan")
    def setup_plan():
        with action_lock:
            _assert_idle_for("setup-plan")
            payload = request.get_json(silent=True)
            if not isinstance(payload, dict) or set(payload) - {"action", "options"}:
                raise ValueError("Invalid setup inspection request.")
            return jsonify(setup_mgr.start_plan(payload.get("action"), payload.get("options")))

    @app.post("/api/setup/execute")
    def setup_execute():
        with action_lock:
            _assert_idle_for("setup-execute")
            payload = request.get_json(silent=True)
            if not isinstance(payload, dict) or set(payload) - {"action", "confirmed", "elevation"}:
                raise ValueError("Invalid setup execution request.")
            confirmed = payload.get("confirmed", False)
            if type(confirmed) is not bool:
                raise ValueError("Expected a checkbox value.")
            elevation = payload.get("elevation", "")
            if not isinstance(elevation, str):
                raise ValueError("Unsupported elevation mode.")
            return jsonify(setup_mgr.start_execute(payload.get("action"), confirmed=confirmed, elevation=elevation))

    @app.get("/api/setup/job")
    def setup_job():
        return jsonify(setup_mgr.snapshot(after=request.args.get("after", 0)))

    @app.post("/api/setup/cancel")
    def setup_cancel():
        return jsonify(setup_mgr.cancel())

    @app.get("/api/setup/logs")
    def setup_logs():
        return jsonify(setup_mgr.read_logs(request.args.get("file", "")))

    @app.post("/api/presets")
    def save():
        nonlocal document, load_error
        request.max_content_length = SAVE_MAX_BYTES
        with action_lock:
            if app.config.get("INSTALLING"):abort(409,"Model preparation in progress")
            data=request.get_json()
            if isinstance(data,dict) and ('prompt' in data or 'controls' in data) and request.headers.get("X-Gufo-Templates")!="1":
                abort(403,"Edit prompts on the server.")
            document = save_document(config_path, change_preset(document,data))
            sync = app.config.get("CONTEXT_SAVED")
            if sync:
                try:
                    sync()
                except (OSError, ValueError) as exc:
                    print("Gufo profile sync:", exc, flush=True)
            load_error = ""
            return jsonify(document=document)

    @app.get("/api/presets/export")
    def export():
        with action_lock:
            backup = export_presets(document)
            compact = json.dumps({"data": backup, "revision": document["revision"]},
                                 separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            response = jsonify(backup)
            if len(compact) > IMPORT_MAX_BYTES:
                response.headers["X-Gufo-Export-Warning"] = (
                    "This backup is too large to import in one request (over 16 MiB). "
                    "The download itself is complete."
                )
            return response

    @app.post("/api/presets/import")
    def import_backup():
        nonlocal document, load_error
        request.max_content_length = IMPORT_MAX_BYTES
        with action_lock:
            if app.config.get("INSTALLING"):abort(409,"Model preparation in progress")
            added = import_presets(document, request.get_json())
            count = len(added["presets"]) - len(document["presets"])
            document = save_document(config_path, added)
            callback=app.config.get("CONTEXT_SAVED")
            if callback:callback()
            load_error = ""
            return jsonify(document=document, imported=count)

    @app.get("/api/browse")
    def browse():
        return jsonify(browse_directory(request.args.get("path", ""), request.args.get("kind", "gguf")))

    @app.post("/api/preview")
    def preview():
        payload = request.get_json()
        values = validate_settings(payload)
        command = build_command(values, extension_info=inspect_executable(values["executable"]))
        display = subprocess.list2cmdline(command) if os.name == "nt" else shlex.join(command)
        return jsonify(command=display)

    def _require_ready_pid(pid):
        snapshot = manager.snapshot()
        if snapshot.get("state") != "ready" or snapshot.get("pid") != pid:
            abort(409, "The running Gufo server changed. Refresh the server state and try again.")

    @app.get("/api/lora-adapters")
    def lora_adapters():
        raw_pid = request.args.get("pid", "")
        if not raw_pid or not raw_pid.isascii() or not raw_pid.isdigit() or int(raw_pid) <= 0:
            raise ValueError("pid: provide the running Gufo server's positive PID.")
        pid = int(raw_pid)
        with action_lock:
            _require_ready_pid(pid)
            try:
                rows = manager.get_lora_adapters(pid)
            except AdapterRequestError as exc:
                return jsonify(error=exc.message), exc.status
            return jsonify(pid=pid, adapters=rows)

    @app.post("/api/lora-adapters")
    def update_lora_adapters():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or set(payload) != {"pid", "adapters"}:
            raise ValueError("Provide the running Gufo server's PID and an explicit adapters array.")
        pid = payload["pid"]
        if type(pid) is not int or pid <= 0:
            raise ValueError("pid: provide a positive whole number.")
        adapters = _validate_live_adapters(payload["adapters"])
        with action_lock:
            _require_ready_pid(pid)
            try:
                acknowledgement = manager.post_lora_adapters(pid, adapters)
            except AdapterRequestError as exc:
                return jsonify(error=exc.message), exc.status
            return jsonify(acknowledgement)

    @app.get("/api/status")
    def status():
        with status_lock:
            return jsonify(manager.snapshot() | {"running": running})

    def record_context(pid):
        """Store only the verified context, for the preset that started this child."""
        nonlocal document
        with action_lock, status_lock:
            snap = manager.snapshot()
            if not pid or snap.get("pid") != pid or not running or snap["state"] not in ("loading", "ready"):
                return True
            if running.get("context_checked"):
                return True
            if snap["state"] != "ready":
                return False
            actual = (snap.get("props") or {}).get("default_generation_settings", {}).get("n_ctx")
            if not actual:
                # The ready check can beat the first /props poll.
                for line in reversed(snap.get("logs", [])):
                    match = re.search(r"event=load_completed kind=text .*?context_tokens=([0-9]+)\b", line)
                    if match:
                        actual = int(match[1])
                        break
            if type(actual) is not int or actual <= 0:
                return False
            launched = running["settings"]
            requested = launched["context"]
            running["requested_context"] = requested
            running["settings"] = {**launched, "context": actual}
            running["context_checked"] = True
            preset_id = running["preset_id"]
            try:
                current = resolved_settings(document, preset_id)
                if (current["model"] != launched["model"] or
                        current["served_model_name"] != launched["served_model_name"] or
                        current["context"] != running["saved_context"]):
                    raise ValueError("The preset or its context changed during startup.")
                if current["context"] != actual:
                    if load_document(config_path) != document:
                        raise ValueError("The preset file changed during startup.")
                    updated = deepcopy(document)
                    find_preset(updated, preset_id)["settings"]["context"] = actual
                    updated["revision"] += 1
                    document = save_document(config_path, updated)
                running["context_update"] = {"id": preset_id, "requested": requested,
                    "actual": actual, "previous": current["context"], "revision": document["revision"]}
                running["modified"] = running["settings"] != resolved_settings(document, preset_id)
                callback = app.config.get("CONTEXT_SAVED")
                if callback:
                    callback()
            except (OSError, ValueError, KeyError) as exc:
                running["context_error"] = str(exc)
                print("Gufo context sync:", exc, flush=True)
            return True

    app.config["RECORD_CONTEXT"] = record_context

    def watch_context(pid):
        while not exit_event.wait(0.25):
            if record_context(pid):
                return

    @app.post("/api/start")
    def start():
        nonlocal running
        with action_lock:
            if shutting_down or exit_event.is_set():
                abort(503, "The launcher is shutting down.")
            if app.config.get("INSTALLING"):abort(409,"Model preparation in progress")
            _assert_idle_for("server")
            payload = request.get_json()
            if not isinstance(payload, dict) or set(payload) != {"settings", "preset_id"}:
                raise ValueError("Provide launch settings and the selected preset.")
            preset = find_preset(document, payload["preset_id"])
            values = validate_settings(payload["settings"])
            if values["port"] == ui_port:
                raise ValueError("The Gufo API and launcher need different ports (defaults: 8080 and 8090).")
            command = build_command(values, check_files=True,
                                    extension_info=inspect_executable(values["executable"]))
            import local_models
            source=values["model"]
            label=local_models.TITLES.get(local_models.key(source),Path(source).stem)
            launch = {"preset_id": preset["id"], "preset_name": preset["name"],"model_label":label,
                      "modified": values != resolved_settings(document, preset["id"]),
                      "settings": values}
            with status_lock:
                manager.kv_ssd_emergency = values["kv_ssd_emergency"]
                manager.qwen4_engine = values["model_family"] == "qwen4_35b_a3b"
                manager.loop_transformer = values["loop_transformer"]
                manager.dynamic_experts = dynamic_experts(values)
                manager.kv_q8 = values["kv_q8"]
                manager.kv_context = values["context"] if values["kv_offload"] else 0
                state = manager.start(command, values["port"], values["served_model_name"], host=values["host"])
                manager.budget_settings = {k: values[k] for k in ("reasoning_budget", "reasoning_effort", "adaptive_reasoning", "think", "model_family", "preserve_thinking")}
                manager.last_budget = None
                launch["saved_context"] = resolved_settings(document, preset["id"])["context"]
                running = launch
                threading.Thread(target=watch_context, args=(state["pid"],), daemon=True).start()
            return jsonify(state | {"running": running})

    @app.post("/api/stop")
    def stop():
        # A model swap still uses the model-only API, including during automatic loading.
        if request.get_json(silent=True) == {"scope":"all"}:
            return exit_launcher()
        with action_lock:
            return jsonify(manager.stop() | {"running": running})

    @app.post("/api/exit")
    def exit_launcher():
        nonlocal shutting_down
        with action_lock:
            configure_lan=request.path=="/api/exit" and request.get_json(silent=True)=={"configure_lan":True}
            if configure_lan:
                if request.remote_addr not in ("127.0.0.1","::1"):abort(403,"Local only")
                if _server_is_active() or app.config.get("INSTALLING") or getattr(manager,"x3_requests",lambda:0)():
                    abort(409,"Stop the model and wait for pending jobs before configuring LAN.")
                app.config["CONFIGURE_LAN"]=True
            setup_mgr.cancel()
            ext_manager.cancel()
            stopped = manager.stop()
            if stopped["state"] != "stopped":
                abort(503, stopped.get("error") or "Gufo is still running; try Stop again.")
            Path(config_path).with_name("manual-stop.flag").touch()
            shutting_down = True
            # Allow the acknowledgement to reach the browser before closing HTTP.
            threading.Timer(0.3, exit_event.set).start()
            return jsonify(stopped=True)

    return app


def create_http_server(app, port):
    from waitress import create_server

    # Keep waitress's transport cap above both Flask limits so over-limit
    # requests reach the operation-specific 413 response, and bodies up to
    # exactly 1 MiB are admitted to the import route.
    return create_server(app, host="127.0.0.1", port=port, threads=4,
                         max_request_body_size=IMPORT_MAX_BYTES * 2,
                         clear_untrusted_proxy_headers=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8090, help="Launcher port (Gufo defaults to 8080)")
    parser.add_argument("--config", type=Path, default=settings_path(), help="Saved launcher settings file")
    parser.add_argument("--no-browser", action="store_true", help="Do not open the browser automatically")
    parser.add_argument("--open-setup", action="store_true", help="Open the browser directly to the Setup view")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be from 1 to 65535")
    manager, ext_manager, exiting, restarting = ProcessManager(), ExtensionJobManager(), threading.Event(), threading.Event()

    def request_restart():
        restarting.set()
        exiting.set()

    setup_manager = SetupJobManager(on_restart_requested=request_restart, on_engine_updated=clear_extensions_cache)
    app = create_app(args.config, manager, exiting, args.port,
                     extension_manager=ext_manager, setup_manager=setup_manager)
    try:
        server = create_http_server(app, args.port)
    except OSError as exc:
        parser.exit(1, f"Cannot open launcher port {args.port}: {exc}\n")
    signal.signal(signal.SIGINT, lambda *_: exiting.set())
    signal.signal(signal.SIGTERM, lambda *_: exiting.set())
    if hasattr(signal, "SIGHUP"):
        # Closing the terminal must still stop the owned engine on POSIX.
        signal.signal(signal.SIGHUP, lambda *_: exiting.set())
    url = f"http://127.0.0.1:{args.port}"
    open_url = f"{url}/?view=setup" if args.open_setup else url
    print(f"Gufo launcher: {url}\nSettings: {args.config}\nCtrl+C stops the launcher and its Gufo server.", flush=True)
    worker = threading.Thread(target=server.run, daemon=True)
    worker.start()
    try:
        if not args.no_browser:
            webbrowser.open(open_url)
        while worker.is_alive() and not exiting.wait(0.5):
            pass
    finally:
        exiting.set()
        setup_manager.cancel()
        ext_manager.cancel()
        manager.stop()
        server.task_dispatcher.shutdown()
        server.close()
    return RESTART_EXIT_CODE if restarting.is_set() else 0


if __name__ == "__main__":
    raise SystemExit(main())
