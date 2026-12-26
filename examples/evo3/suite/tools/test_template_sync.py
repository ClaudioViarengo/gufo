"""Simulate template discovery over the paired HTTPS catalog in a disposable client profile."""
import json,sys,tempfile,runpy
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root),str(root/'gui'),str(root/'search-packages'),str(root/'tls-packages')]
import lan,context_sync as cs,local_models,presets
app=SimpleNamespace(**runpy.run_path(str(root/'gufo-coding.py'),run_name='test_app'))
with tempfile.TemporaryDirectory() as tmp,patch.object(lan,'ROOT',Path(tmp)),patch.object(lan,'PAIR',Path(tmp)/'pair.json'),patch.object(lan,'PORT',0):
 t=Path(tmp)
 app.root=app.suite_links.CONFIG=t
 cfg=t/'launcher-coding.json'
 doc=presets.new_document(dict(model=str(Path(__file__).resolve()),served_model_name='demo',context=65536))
 doc['presets'][0]['name']='Revisione'
 presets.save_document(cfg,doc)
 key='template-1234567890abcdef'
 profile=t/'opencode.json'
 profile.write_text(json.dumps({'providers':{'gufo-evox3':{'name':app.label,'settings':{'baseURL':'http://127.0.0.1:18090/v1'},'models':{'demo':{'name':'old','limit':{'context':65536}}}}}}))
 data=lan.pair('127.0.0.1')
 web=lan.serve(None,lan.catalog,'test')
 lan.PORT=web.server_port
 remote=lan.Remote(data)
 try:
  model=doc['presets'][0]['settings']|dict(served_model_name=key,context=131072)
  doc['presets'].append(dict(id='two',name='Sviluppo web',settings=model,prompt=dict(enabled=True,text='SERVER ONLY')))
  presets.save_document(cfg,doc)
  cs.adjust(app,remote)
  models=cs.profile(app)[-1]
  assert [v['id'] for v in models[key]['variants']]==['Default (Template)','auto','minimal','low','medium','high','xhigh','max']
  assert models[key]['variants'][0]['body']['reasoning_effort'] is None
  assert models[key]['variants'][-1]['body']['reasoning_effort']=='max'
  assert not cs.adjust(app,remote)[1]
  assert models['demo']['name']=='Revisione' and models[key]['name']=='Sviluppo web'
  assert models[key]['limit']['context']==131072 and 'SERVER ONLY' not in profile.read_text()
  doc['presets'][1]['name']='Debug JS'
  presets.save_document(cfg,doc)
  cs.adjust(app,remote)
  assert cs.profile(app)[-1][key]['name']=='Debug JS'
  doc['presets'][1]['settings'].update(think='off',reasoning_effort='auto')
  presets.save_document(cfg,doc)
  assert cs.adjust(app,remote)[1]
  assert [v['id'] for v in cs.profile(app)[-1][key]['variants']]==['Default (Template)']
  doc['presets'].pop()
  presets.save_document(cfg,doc)
  cs.adjust(app,remote)
  assert key not in cs.profile(app)[-1]
  print('PASS HTTPS template discovery, rename, delete, limits and prompt isolation')
 finally:
  web.shutdown();web.server_close()
