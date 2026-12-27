"""Named launch configurations with explicit, atomic persistence."""

from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
import uuid

from settings import validate_settings


LAUNCHER_FIELDS = ("executable", "models_dir", "host", "port")
MAX_PRESETS = 100

# Optional per-template overrides. Absent keys keep the previous behavior.
PLUGIN_FLAGS = ("targeted", "page_reads", "dedup", "restore_request", "handoff",
                "pause_reads", "pause_search", "check_once", "progress_hint",
                "npu_required", "npu_rules", "npu_pages", "npu_prefetch")
FLAGS = (*PLUGIN_FLAGS, "script_hint", "repeat_hint", "review_hint", "tool_stop",
         "text_loop", "reasoning_loop", "near_match", "recover", "retry_tuning",
         "tune_temperature", "tune_min_p", "tune_repeat_penalty", "tune_repeat_last_n",
         "clean_context", "retry_prefix", "halve", "quarter", "summary_cap",
         "release_lm", "inspect_prompt", "write_guard", "preview_write")
CONTROL_DEFAULTS = {k: k != "write_guard" for k in FLAGS}
RANGES = {"tool_cycles": (4,4,12), "stream_cycles": (4,3,8), "attempts": (3,1,3),
          "retry_output": (1536,64,8192), "retry_reasoning": (512,0,8192),
          "page_lines": (120,1,1000), "focus_lines": (48,1,1000),
          "summary_tokens": (1024,64,8192)}
CONTROL_DEFAULTS.update({k:v[0] for k,v in RANGES.items()})


def checked_controls(values):
    if not isinstance(values,dict) or set(values)-CONTROL_DEFAULTS.keys():
        raise ValueError("Invalid template controls")
    for k,v in values.items():
        if k in RANGES:
            _,lo,hi=RANGES[k]
            if type(v) is int and lo<=v<=hi:continue
        elif type(v) is bool:continue
        raise ValueError("Invalid template control "+k)
    return dict(values)


def client_controls(values):
    return {k:values.get(k,CONTROL_DEFAULTS[k]) for k in (*PLUGIN_FLAGS,"page_lines","focus_lines")}

EXPORT_FORMAT = "gufo-presets"


def new_document(settings=None):
    values = validate_settings({} if settings is None else settings)
    return {"version": 2, "revision": 0,
            "launcher": {key: values[key] for key in LAUNCHER_FIELDS},
            "selected_preset": "default",
            "presets": [{"id": "default", "name": "Default",
                         "settings": {key: value for key, value in values.items() if key not in LAUNCHER_FIELDS}}]}


def find_preset(document, preset_id):
    for preset in document["presets"]:
        if preset["id"] == preset_id:
            return preset
    raise ValueError("The selected preset no longer exists. Reload the launcher.")


def resolved_settings(document, preset_id=None):
    preset = find_preset(document, preset_id or document["selected_preset"])
    return validate_settings(preset["settings"] | document["launcher"])


def validate_name(name):
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80 or any(ord(c) < 32 for c in name):
        raise ValueError("Preset name: enter 1 to 80 characters on one line.")
    return name.strip()


def checked_prompt(value):
    if not isinstance(value,dict):raise ValueError('Invalid template prompt.')
    main=value.copy()
    negative=main.pop('negative',None)
    result=_prompt_field(main)
    if 'negative' in value:result['negative']=_prompt_field(negative)
    return result


def _prompt_field(value):
    if not isinstance(value,dict) or set(value)!={'enabled','text'}:
        raise ValueError('Invalid template prompt.')
    text=value['text']
    if (type(value['enabled'])!=bool or not isinstance(text,str) or len(text)>8000 or
            '\0' in text or (value['enabled'] and not text.strip())):
        raise ValueError('Enter the prompt or disable it. Maximum 8000 characters.')
    return dict(enabled=value['enabled'],text=text)


def validate_document(document):
    if not isinstance(document, dict) or document.get("version") != 2:
        raise ValueError("Unsupported launcher settings version.")
    if set(document) != {"version", "revision", "launcher", "selected_preset", "presets"}:
        raise ValueError("Invalid launcher settings document.")
    if type(document["revision"]) is not int or document["revision"] < 0:
        raise ValueError("Invalid launcher settings revision.")
    launcher = document["launcher"]
    # Existing version-2 documents predate the configurable bind address.
    if isinstance(launcher, dict):
        launcher = {"host": "127.0.0.1"} | launcher
    if not isinstance(launcher, dict) or set(launcher) != set(LAUNCHER_FIELDS):
        raise ValueError("Invalid shared launcher settings.")
    presets = document["presets"]
    if not isinstance(presets, list) or not 1 <= len(presets) <= MAX_PRESETS:
        raise ValueError(f"Keep between 1 and {MAX_PRESETS} presets.")
    result = deepcopy(document)
    ids, names = set(), set()
    for preset in result["presets"]:
        if not isinstance(preset, dict) or set(preset)-{"prompt","npu_search","controls"} != {"id", "name", "settings"}:
            raise ValueError("Invalid preset.")
        if type(preset.get("npu_search",True)) is not bool:raise ValueError("Invalid NPU search setting.")
        if "controls" in preset:checked_controls(preset["controls"])
        if "prompt" in preset:preset["prompt"]=checked_prompt(preset["prompt"])
        preset_id = preset["id"]
        if not isinstance(preset_id, str) or not preset_id or len(preset_id) > 80 or preset_id in ids:
            raise ValueError("Invalid or duplicate preset identity.")
        ids.add(preset_id)
        preset["name"] = validate_name(preset["name"])
        if preset["name"].casefold() in names:
            raise ValueError("Choose a unique preset name.")
        names.add(preset["name"].casefold())
        values = preset["settings"]
        if not isinstance(values, dict) or set(values) & set(LAUNCHER_FIELDS):
            raise ValueError("Preset contains shared launcher settings.")
        values = validate_settings(values | launcher)
        preset["settings"] = {key: value for key, value in values.items() if key not in LAUNCHER_FIELDS}
        result["launcher"] = {key: values[key] for key in LAUNCHER_FIELDS}
    for row in result["presets"]:
        if any(other["id"]!=row["id"] and row["name"]==other["settings"]["served_model_name"] for other in result["presets"]):
            raise ValueError("Choose a template name distinct from other API identifiers.")
    find_preset(result, document["selected_preset"])
    return result


def load_document(path):
    if not path.exists():
        return new_document()
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(document, dict) and document.get("version") == 1:
            return new_document(validate_settings(document["settings"]))
        return validate_document(document)
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"Cannot read saved settings at {path}: {exc}") from exc


def save_document(path, document):
    document = validate_document(document)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix="launcher-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(document, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        if path.exists():
            original = path.read_bytes()
            try:
                validate_document(json.loads(original))
                needs_backup = False
            except (ValueError, KeyError, TypeError):
                needs_backup = True
            if needs_backup:
                # Never replace a previous migration/recovery backup.
                backup = path.with_name(path.name + ".bak")
                try:
                    stream = backup.open("xb")
                except FileExistsError:
                    pass
                else:
                    try:
                        with stream:
                            stream.write(original)
                            stream.flush()
                            os.fsync(stream.fileno())
                    except OSError:
                        backup.unlink(missing_ok=True)
                        raise
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return document


def export_presets(document):
    """Portable backup of every saved preset. Shared launcher paths and ports stay behind."""
    return {"format": EXPORT_FORMAT, "version": 1,
            "presets": [{k:deepcopy(v) for k,v in preset.items() if k!="id"}
                        for preset in document["presets"]]}


def unique_name(name, taken):
    candidate, number = name, 1
    while candidate.casefold() in taken:
        number += 1
        suffix = f" ({number})"
        candidate = name[:80 - len(suffix)].rstrip() + suffix
    return candidate


def import_presets(document, request):
    """Return a validated copy with the file's presets appended. Existing presets never change."""
    if not isinstance(request, dict) or set(request) != {"data", "revision"}:
        raise ValueError("Invalid preset import request.")
    if type(request["revision"]) is not int or request["revision"] != document["revision"]:
        raise ValueError("Presets changed in another tab. Reload before importing.")
    data = request["data"]
    if (not isinstance(data, dict) or data.get("format") != EXPORT_FORMAT or data.get("version") != 1
            or set(data) != {"format", "version", "presets"}):
        raise ValueError("This is not a Gufo preset backup file.")
    incoming = data["presets"]
    if not isinstance(incoming, list) or not 1 <= len(incoming) <= MAX_PRESETS:
        raise ValueError(f"Keep between 1 and {MAX_PRESETS} presets.")
    result = deepcopy(document)
    if len(result["presets"]) + len(incoming) > MAX_PRESETS:
        raise ValueError(f"Importing {len(incoming)} presets would exceed the limit of {MAX_PRESETS}.")
    names = {preset["name"].casefold() for preset in result["presets"]}
    for item in incoming:
        if not isinstance(item, dict) or set(item)-{"prompt","npu_search","controls"} != {"name", "settings"}:
            raise ValueError("Invalid preset in the backup file.")
        name = validate_name(item["name"])
        if not isinstance(item["settings"], dict):
            raise ValueError(f'Preset "{name}": invalid settings.')
        try:
            values = validate_settings({key: value for key, value in item["settings"].items()
                                        if key not in LAUNCHER_FIELDS})
        except ValueError as exc:
            raise ValueError(f'Preset "{name}": {exc}') from exc
        name = unique_name(name, names)
        names.add(name.casefold())
        if any(p["settings"]["served_model_name"]==values["served_model_name"] for p in result["presets"]):
            values["served_model_name"]="template-"+uuid.uuid4().hex[:16]
        result["presets"].append({"id": uuid.uuid4().hex, "name": name,
                                  **({"controls":checked_controls(item["controls"])} if "controls" in item else {}),
                                  **({"npu_search":item["npu_search"]} if "npu_search" in item else {}),
                                  **({"prompt":checked_prompt(item["prompt"])} if "prompt" in item else {}),
                                  "settings": {key: value for key, value in values.items()
                                               if key not in LAUNCHER_FIELDS}})
    result["revision"] += 1
    return validate_document(result)


def change_preset(document, request):
    """Return a validated copy. The caller persists it before replacing live state."""
    if not isinstance(request, dict) or set(request) - {"action", "id", "name", "settings", "revision", "prompt", "npu_search", "controls"}:
        raise ValueError("Invalid preset request.")
    if type(request.get("revision")) is not int or request["revision"] != document["revision"]:
        raise ValueError("Presets changed in another tab. Reload before saving.")
    result = deepcopy(document)
    action = request.get("action")
    if action == "create":
        preset = {"id": uuid.uuid4().hex, "name": validate_name(request.get("name")), "settings": {}}
        result["presets"].append(preset)
    else:
        preset = find_preset(result, request.get("id"))
    if action in ("save", "create"):
        values = validate_settings(request.get("settings"))
        if "npu_search" in request:preset["npu_search"]=request["npu_search"]
        if "controls" in request:preset["controls"]=checked_controls(request["controls"])
        if "prompt" in request:preset["prompt"]=checked_prompt(request["prompt"])
        # Every saved profile is independently addressable by OpenCode.
        api = values["served_model_name"]
        occupied = {p["settings"]["served_model_name"] for p in result["presets"]
                    if p["id"] != preset["id"]}
        if api in occupied:
            if action != "create":
                raise ValueError("Scegli un nome API diverso per ogni preset.")
            values["served_model_name"] = "template-" + preset["id"][:16]
            values["cache_disk_dir"] = str(Path(values["cache_disk_dir"]).parent / preset["id"])
        result["launcher"] = {key: values[key] for key in LAUNCHER_FIELDS}
        preset["settings"] = {key: value for key, value in values.items() if key not in LAUNCHER_FIELDS}
        result["selected_preset"] = preset["id"]
    elif action == "select":
        result["selected_preset"] = preset["id"]
    elif action == "rename":
        preset["name"] = validate_name(request.get("name"))
    elif action == "delete":
        if len(result["presets"]) == 1:
            raise ValueError("Keep at least one preset.")
        result["presets"].remove(preset)
        if result["selected_preset"] == preset["id"]:
            result["selected_preset"] = result["presets"][0]["id"]
    else:
        raise ValueError("Unknown preset action.")
    result["revision"] += 1
    return validate_document(result)
