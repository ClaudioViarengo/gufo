"""Interactive model selection and resumable GGUF installation."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
CATALOG = json.loads((ROOT / "catalog.json").read_bytes())


def choose():
    print("\nGufo EVO-X3  |  Choose a model to download from Hugging Face")
    print(" 0  Skip download and detect local models")
    for number, item in enumerate(CATALOG.values(), 1):
        gb = sum(f["size"] for f in item["files"]) / 1e9
        mode = "Vision" if item["vision"] else "Text"
        space = "  |  allow 175 GB for conversion" if item["recipe"] else ""
        print(f" {number}  {item['name']:<36} {mode:6}  {gb:5.1f} GB{space}")
    while True:
        answer = input("Select 0-7 > ").strip()
        if answer == "0":
            return "skip"
        if answer in map(str, range(1, len(CATALOG) + 1)):
            key = list(CATALOG)[int(answer) - 1]
            for repo in dict.fromkeys(f["url"].split("/resolve/")[0] for f in CATALOG[key]["files"]):
                print(repo)
            if input("Download under the publishers' model terms? [y/N] ").strip().lower() in ("y", "yes", "s", "si"):
                return key


def install(key):
    sys.path[:0] = [str(ROOT), str(ROOT / "gui"), str(ROOT / "search-packages")]
    import hybrid
    import prepare_models as pm
    import suite_links
    import local_models
    import presets

    item = CATALOG[key]
    suite_links.initial_config()
    if item["recipe"]:
        kind = item["recipe"]
        library = Path.home() / ".lmstudio/models"
        pm.prepare(kind, pm.find_local(kind, library), library)
    else:
        pm.cache = ROOT / "models" / key
        for f in item["files"]:
            pm.fetch(f)
    config = ROOT / "launcher-coding.json"
    suite_links.discover(config)
    doc = presets.load_document(config)
    row = next((p for p in doc["presets"] if p["settings"]["served_model_name"] == item["model"]), None)
    if not row or hybrid.accepts_images(row["settings"]) != item["vision"]:
        raise RuntimeError("Model or matching projector not detected. Check the models folder.")
    doc["selected_preset"] = row["id"]
    doc["revision"] += 1
    presets.save_document(config, doc)
    print("Ready:", item["name"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=["skip", *CATALOG])
    choice = parser.parse_args().model or choose()
    if choice != "skip":
        install(choice)
