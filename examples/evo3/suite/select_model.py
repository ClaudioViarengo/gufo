"""Interactive model selection and resumable GGUF installation."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
CATALOG = json.loads((ROOT / "catalog.json").read_bytes())


def choose():
    print("\nGufo EVO-X3  |  Choose a model. Local Gufo files first, then verified LM Studio files.")
    print(" 0  Skip download and detect local models")
    print(" M  Move verified external components used by Gufo into its own library")
    for number, item in enumerate(CATALOG.values(), 1):
        gb = sum(f["size"] for f in item["files"]) / 1e9
        mode = "Vision" if item["vision"] else "Text"
        space = "  |  allow 175 GB for conversion" if item["recipe"] else ""
        print(f" {number}  {item['name']:<36} {mode:6}  up to {gb:5.1f} GB{space}")
    while True:
        answer = input(f"Select 0-{len(CATALOG)} or M > ").strip()
        if answer.lower()=="m":return "move"
        if answer == "0":
            return "skip"
        if answer in map(str, range(1, len(CATALOG) + 1)):
            key = list(CATALOG)[int(answer) - 1]
            for repo in dict.fromkeys(f["url"].split("/resolve/")[0] for f in CATALOG[key]["files"]):
                print(repo)
            if input("Reuse local files and download only missing assets under the publishers' terms? [y/N] ").strip().lower() in ("y", "yes", "s", "si"):
                return key


def install(key):
    sys.path[:0] = [str(ROOT), str(ROOT / "gui"), str(ROOT / "search-packages")]
    import model_library as ml
    import hybrid
    import prepare_models as pm
    import suite_links
    import local_models
    import presets

    suite_links.initial_config()
    if key == 'move':
        if hybrid.occupied(18090):raise RuntimeError('Close Gufo before moving models.')
        config=ROOT/'launcher-coding.json'
        suite_links.discover(config)
        import library_manager
        library_manager.move_verified(ROOT,config,CATALOG)
        suite_links.discover(config)
        return
    if key == 'skip':
        print('Checking local libraries. First-time SHA-256 verification may take several minutes.', flush=True)
        suite_links.discover(ROOT/'launcher-coding.json')
        return
    item = CATALOG[key]
    if item["recipe"]:
        kind = item["recipe"]
        library = ml.lm_root()
        pm.prepare(kind, pm.find_local(kind, library), library)
    else:
        pm.cache = ROOT / "models" / key
        files = ml.inventory(ROOT/"models", ROOT/"download", pm.legacy.parent/"models", pm.legacy)
        assets = item["files"]
        if key == "tbrill":
            if ml.shards(files, assets[:2]):
                assets = assets[2:]
            else:
                for part in assets[:2]:
                    found = ml.locate(files, part)
                    if found and found.parent != pm.cache:
                        raise ValueError("Incomplete TBrill pair. Restore both shards in the same LM Studio folder.")
        for f in assets:
            found = ml.locate(files, f)
            if found:
                print("Reusing", found, flush=True)
            else:
                pm.fetch(f)
    config = ROOT / "launcher-coding.json"
    suite_links.discover(config)
    doc = presets.load_document(config)
    row = next((p for p in doc["presets"] if p["settings"]["served_model_name"] == item["model"]), None)
    if not row or not Path(row["settings"]["model"]).is_file() or hybrid.accepts_images(row["settings"]) != item["vision"]:
        raise RuntimeError("Model or matching projector not detected. Check the models folder.")
    doc["selected_preset"] = row["id"]
    doc["revision"] += 1
    presets.save_document(config, doc)
    print("Ready:", item["name"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=["skip", "move", *CATALOG])
    choice = parser.parse_args().model or choose()
    install(choice)
