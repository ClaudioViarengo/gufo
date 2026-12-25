"""Run with Python 3.12+ from the source tree, no network or device required."""
import contextlib
import io
import json
from pathlib import Path
import sys
from unittest.mock import patch

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root))
import select_model as menu

specs = json.loads((root / "suite" / "vision-projectors.json").read_bytes())
assert len(menu.CATALOG) == 7
assert {v["model"] for v in menu.CATALOG.values() if v["vision"]} == set(specs)
for i, (key, entry) in enumerate(menu.CATALOG.items(), 1):
    with patch("builtins.input", side_effect=["8", str(i), "s"]), contextlib.redirect_stdout(io.StringIO()):
        assert menu.choose() == key
    for f in entry["files"]:
        assert f["url"].startswith("https://huggingface.co/")
        assert len(f["url"].split("/resolve/")[1].split("/")[0]) == 40
        assert f["size"] > 0 and len(bytes.fromhex(f["sha"])) == 32
    if entry["vision"] and not entry["recipe"]:
        assert specs[entry["model"]]["sha256"] in {f["sha"] for f in entry["files"]}
with patch("builtins.input", side_effect=["1", "n", "0"]), contextlib.redirect_stdout(io.StringIO()):
    assert menu.choose() == "skip"
print("PASS: 7 menu entries, confirmation, skip, pinned downloads and vision catalog")
