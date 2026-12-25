"""Offline checks for image-capable profiles and projector identity. No model loads."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile

root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root),str(root/'gui')]
import hybrid as h
import suite_links as links
import local_models as lm

specs=json.loads((root/'vision-projectors.json').read_bytes())
assert set(specs)=={lm.INKLING,lm.TBRILL,lm.TURBO,lm.STANDARD,lm.ATOMIC}
with tempfile.TemporaryDirectory() as tmp:
    folder=Path(tmp)
    links.ml.ROOT=folder
    path=folder/'mmproj-BF16.gguf'
    bad=folder/'other'/path.name
    bad.parent.mkdir()
    path.write_bytes(b'GGUF-vision-test-1')
    bad.write_bytes(b'GGUF-vision-test-2')
    checksum=hashlib.sha256(path.read_bytes()).hexdigest()
    rules={'model':dict(file=path.name,size=path.stat().st_size,sha256=checksum)}
    assert links.verified_projector('model',bad.parent,{},rules) is None
    assert links.verified_projector('model',bad.parent,{path.name:[bad,path]},rules)==path
    assert links.verified_projector('other',folder,{path.name:[path]},rules) is None
    for family in ['qwen4_35b_a3b','qwen38_27b','inkling_2_mini','qwen3moe_42b']:
        v={'model_family':family,'mmproj':str(path),'speculative':'off'}
        row={'id':'p','settings':v}
        enabled=family!='qwen3moe_42b'
        assert h.accepts_images(v)==enabled
        assert h.mode_for(row,{})==('prefill_vision' if enabled else 'prefill')
        assert h.mode_for(row,{'p':'gpu'})=='gpu'
        assert h.mode_for(row,{'p':'prefill'})=='prefill'
        v['mmproj']=''
        assert not h.accepts_images(v)
        assert h.mode_for(row,{'p':'prefill_vision'})=='prefill'
    assert h.default_stage(['gpu'])=='gpu'
print('OK · combined stage, text-only fallback, manual selections, projector checksums')
