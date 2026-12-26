"""Offline tests for local priority, external discovery and explicit migration."""
from pathlib import Path
import hashlib
import os
import sys
import tempfile
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root), str(root/'gui')]
import model_library as ml
import library_manager as lib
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
    assert ml.locate(files, first) == library/'one.gguf'
    assert ml.locate(files,second)==lm/'two.gguf'
    assert ml.matches(lm/'one.gguf',first['size'],first['sha'])
    assert ml.shards(files,[first,second]) == [lm/'one.gguf', lm/'two.gguf']
    (lm/'one.gguf').write_bytes(b)
    os.utime(lm/'one.gguf', (1000000000,1000000000))
    assert ml.locate(files, first) == library/'one.gguf'
    assert not ml.shards(files,[first,second])
    assert not ml.matches(lm/'one.gguf',first['size'],first['sha'])
    assert (lm/'two.gguf').stat().st_nlink == 1
    (lm/'one.gguf').write_bytes(a)
    (library/'one.gguf').unlink()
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

    (lm/'two.gguf').write_bytes(b)
    testcfg=gufo/'launcher-coding.json'
    doc=presets.new_document(dict(model=str(lm/'one.gguf'),mmproj=str(lm/'two.gguf'),served_model_name='mock'))
    presets.save_document(testcfg,doc)
    old=testcfg.read_bytes()
    ids=[f.stat().st_ino for f in (lm/'one.gguf',lm/'two.gguf')]
    with patch('builtins.input',return_value='no'):
        lib.move_verified(gufo,testcfg,{'mock':stub})
    assert testcfg.read_bytes()==old and (lm/'one.gguf').is_file()
    with patch('builtins.input',return_value='MOVE'),patch.object(presets,'save_document',side_effect=OSError('disk')):
        try:lib.move_verified(gufo,testcfg,{'mock':stub})
        except OSError:pass
        else:raise AssertionError('Expected rollback')
    assert all((lm/n).is_file() for n in ('one.gguf','two.gguf')) and old==testcfg.read_bytes()
    with patch('builtins.input',return_value='MOVE'):
        lib.move_verified(gufo,testcfg,{'mock':stub})
    updated=presets.load_document(testcfg)['presets'][0]['settings']
    for i,field in enumerate(['model','mmproj']):
        f=Path(updated[field])
        assert f.parent==library/'mock' and f.stat().st_ino==ids[i] and f.stat().st_nlink==1
        assert not (lm/f.name).exists()
    assert ml.locate(ml.inventory(),first)==library/'mock/one.gguf'

print('PASS: direct paths, no writes or downloads, stale checksum rejection, complete shards')
