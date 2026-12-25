"""Offline regression tests for direct, read-only reuse of LM Studio assets."""
from pathlib import Path
import hashlib
import os
import sys
import tempfile
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root), str(root/'gui')]
import model_library as ml
import prepare_models as pm
import select_model as menu
import suite_links as links
import local_models
import presets


def item(name, body):
    return dict(url='https://huggingface.co/example/model/resolve/main/'+name,
                size=len(body), sha=hashlib.sha256(body).hexdigest())


with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp)
    lm = base/'lm studio'
    gufo = base/'Gufo Suite'
    library = gufo/'models'
    lm.mkdir()
    library.mkdir(parents=True)
    os.environ['GUFO_LM_MODELS'] = str(lm)
    ml.ROOT = gufo
    a = b'GGUF-verified-a'
    b = b'GGUF-verified-b'
    first = item('one.gguf', a)
    second = item('two.gguf', b)
    (library/'one.gguf').write_bytes(a)
    (lm/'one.gguf').write_bytes(a)
    (lm/'two.gguf').write_bytes(b)
    files = ml.inventory(library)
    assert ml.locate(files, first) == lm/'one.gguf'
    assert ml.shards(files,[first,second]) == [lm/'one.gguf', lm/'two.gguf']
    (lm/'one.gguf').write_bytes(b)
    os.utime(lm/'one.gguf', (1000000000,1000000000))
    assert ml.locate(files, first) == library/'one.gguf'
    assert not ml.shards(files,[first,second])
    assert (lm/'two.gguf').stat().st_nlink == 1
    (lm/'one.gguf').write_bytes(a)
    stub = dict(name='Mock', recipe=None, files=[first,second], model='mock', vision=False)
    menu.ROOT=gufo
    pm.legacy=base/'legacy/download'
    doc={'revision':0,'presets':[dict(id='mock',settings=dict(
        served_model_name='mock',model=str(lm/'one.gguf'),mmproj=''))]}
    with patch.dict(menu.CATALOG, {'tbrill':stub}), patch.object(links,'initial_config'), \
         patch.object(links,'discover'), patch.object(presets,'load_document',return_value=doc), \
         patch.object(presets,'save_document'), patch.object(pm,'fetch',side_effect=AssertionError('unexpected download')):
        menu.install('tbrill')
        assert not (library/'tbrill').exists()
        (lm/'two.gguf').unlink()
        try:
            menu.install('tbrill')
        except ValueError as exc:
            assert 'Incomplete TBrill' in str(exc)
        else:
            raise AssertionError('Incomplete LM Studio pair accepted')
    assert (lm/'one.gguf').read_bytes()==a and (lm/'one.gguf').stat().st_nlink==1

print('PASS: direct paths, no writes or downloads, stale checksum rejection, complete shards')
