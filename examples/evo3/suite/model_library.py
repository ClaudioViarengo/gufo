"""Prefer verified Gufo files, then optional external libraries. Only Gufo's own cache stores validation metadata."""
from pathlib import Path
import hashlib
import json
import os
import tempfile

ROOT = Path(__file__).resolve().parent


def lm_root():
    custom = os.environ.get('GUFO_LM_MODELS')
    return Path(custom).expanduser().resolve() if custom else Path.home()/'.lmstudio/models'


def inventory(*folders):
    files = {}
    # Keep automatic external discovery without replacing a local installation.
    for folder in dict.fromkeys((ROOT/'models',ROOT/'download',*folders,lm_root())):
        if folder.is_dir():
            for p in sorted(folder.rglob('*.gguf')):
                files.setdefault(p.name, []).append(p)
    return files


def fingerprint(st):
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]


def matches(path, size, expected):
    try:
        stamp = fingerprint(path.stat())
        if stamp[2] != size or not path.is_file():
            return False
        key = hashlib.sha256(os.fsencode(str(path.resolve()))).hexdigest()
        entry = ROOT/'cache'/'verified-gguf'/(key+'.json')
        try:
            if json.loads(entry.read_bytes()) == [stamp, expected]:
                return True
        except (ValueError, OSError):
            pass
        print('SHA-256 |', path.name, flush=True)
        with path.open('rb') as src:
            if src.read(4) != b'GGUF':
                return False
            src.seek(0)
            actual = hashlib.file_digest(src, 'sha256').hexdigest()
        if actual != expected or fingerprint(path.stat()) != stamp:
            return False
        try:
            entry.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=entry.parent, delete=False) as dst:
                dst.write(json.dumps([stamp, actual]).encode())
            Path(dst.name).replace(entry)
        except OSError:
            pass
        return True
    except OSError:
        return False


def locate(files, item):
    name = item['url'].rsplit('/', 1)[-1]
    return next((p for p in files.get(name, ()) if matches(p, item['size'], item['sha'])), None)


def shards(files, parts):
    """Only a complete pair in the same directory can be passed to the engine."""
    names = [f['url'].rsplit('/', 1)[-1] for f in parts]
    for first in files.get(names[0], ()):
        paths = [first.with_name(name) for name in names]
        if all(matches(p, f['size'], f['sha']) for p, f in zip(paths, parts)):
            return paths
    return []
