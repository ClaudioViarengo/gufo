"""Run with the bundled client Python. No live OpenCode profile or network required."""
from pathlib import Path
import json
import runpy
import sys
import tempfile
import threading
from types import SimpleNamespace
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root),str(root/'gui'),str(root/'search-packages')]
import context_sync as cs
import lan

app = SimpleNamespace(**runpy.run_path(str(root/'gufo-coding.py'),run_name='test_client'))
key = 'Test-Model'
info = dict(models={key:[262144,-1,True]},revision=lan.semantic.REVISION)
remote = SimpleNamespace(request=lambda path:info)
with tempfile.TemporaryDirectory() as tmp:
    app.root = app.suite_links.CONFIG = Path(tmp)
    path = app.root/'opencode.jsonc'
    original = {'providers':{'gufo-evox3':{'name':app.label,
                'settings':{'baseURL':'http://127.0.0.1:18090/v1','apiKey':'dummy'},
                'models':{key:{'name':'Test','limit':{'context':65536},'custom':True}}},
                'other':{'untouched':True}}, 'model':'gufo-evox3/'+key}
    path.write_text('// comment\n'+json.dumps(original),'utf-8-sig')
    before = path.read_bytes()
    rows,changed = cs.adjust(app,remote)
    assert changed and rows[key]==(65536,262144)
    saved = cs.profile(app)
    assert saved[-1][key]['limit']==dict(context=262144,input=262144,output=262144)
    assert saved[-1][key]['custom'] and path.read_text('utf-8-sig').startswith('// comment')
    assert saved[2]['providers']['other']=={'untouched':True}
    assert not cs.adjust(app,remote)[1]
    backups=list(app.root.glob('*.bak'))
    assert len(backups)==1 and backups[0].read_bytes()==before
    info['models'][key]=[131072,4096,True]
    recovered=threading.Event()
    calls=[]
    def retry(route):
        assert route==lan.PROFILE
        calls.append(route)
        if len(calls)==1:raise OSError('offline')
        return info
    def cli(reload=False):
        if reload:recovered.set()
        return {key:131072 if reload else 262144}
    with patch.object(cs,'opencode',side_effect=cli):
        stop=cs.watch(app,SimpleNamespace(request=retry),interval=.05)
        try:assert recovered.wait(4)
        finally:stop.set()
    assert len(calls)>=2
    assert cs.profile(app)[-1][key]['limit']==dict(context=131072,input=131072,output=4096)
    with patch.object(cs,'opencode',return_value={}):
        cs.verify(app,remote)
    summary=(app.root/'Verifica-contesto.txt').read_text('utf8')
    assert 'non disponibile' in summary and 'dummy' not in summary
    unchanged=path.read_bytes()
    for bad in [dict(info,revision='invalid'),dict(info,models={key:[-1,1024,True]})]:
        try:cs.adjust(app,SimpleNamespace(request=lambda route:bad))
        except ValueError:pass
        else:raise AssertionError('bad catalog')
        assert path.read_bytes()==unchanged
    print('PASS: sync, reload, offline retry, validation, JSONC, backup, diagnostics')
