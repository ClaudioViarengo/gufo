"""Local integration test of the budget forwarded by the Gufo API. No model loads."""
import sys,json,time,threading,tempfile
from pathlib import Path
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root),str(root/'gui'),str(Path(sys.argv[1])),str(Path(sys.argv[1]).parent)]
import runpy
runpy.run_path(str(root/'gufo-coding.py'),run_name='verify_controls')
import adaptive,gufo_api,hybrid,progresso,budget_studio
from flask import Flask
model='Qwen4-35B-A3B-TBrill-2.0-200x-Q6_K'
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def do_POST(self):
        self.server.body=json.loads(self.rfile.read(int(self.headers['content-length'])))
        self.send_response(200)
        self.send_header('Content-type','application/json')
        self.end_headers()
        self.wfile.write(b'{}')
class Manager:
    budget_settings=dict(think='on',reasoning_budget=8192,adaptive_reasoning=True)
    def snapshot(self):
        return {'pid':1,'state':'ready','model_name':model,'base_url':f'http://127.0.0.1:{server.server_port}/v1'}
with tempfile.TemporaryDirectory() as name,ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
    threading.Thread(target=server.serve_forever,daemon=True).start()
    gui=Flask(__name__)
    gui.add_url_rule('/','home',lambda:'<meta name="gufo-token" content="demo">')
    for route in ['start','stop','save','exit_launcher']:gui.add_url_rule('/'+route,route,lambda:'ok')
    manager=Manager()
    config=Path(name)/'launcher-coding.json'
    presets=gufo_api.presets
    presets.save_document(config,presets.new_document(dict(model=str(Path(__file__).resolve()),served_model_name=model)))
    api=gufo_api.gateway(gui,manager,config,'demo',lambda:None)
    job=dict(id='T-mock',model='gufo-evox3/'+model,budget=dict(mode='adaptive',base=8192))
    steps=progresso.Guard(Path(name),time.time())
    budget=budget_studio.Budget(job)
    budget.file=adaptive.STUDIO=Path(name)/'budget.json'
    def send(limit,bank=True,messages=None,requested=-1,signal=None,**extra):
        body=dict(messages=messages or [dict(role='user',content='demo')],model=model,max_tokens=None,reasoning_budget_tokens=requested)
        body.update(extra)
        if bank:body['gufo_budget_job']=job['id']
        with api.test_client() as client:
            response=client.post('/chat/completions',json=body,headers={'Authorization':'Bearer demo',**({'X-Gufo-Progress':signal} if signal else {})})
            assert response.get_json()=={},response.data
            assert server.body['reasoning_budget_tokens']==limit,server.body['reasoning_budget_tokens']
            assert 'gufo_budget_job' not in server.body and server.body['max_tokens']==(1536 if limit==512 else None)
    def tool(n,tool='read'):
        steps.event(dict(type='tool_use',part=dict(tool=tool,state=dict(status='completed',input={'path':str(n%3)}))))
        steps.event(dict(type='step_finish',part=dict(reason='tool-calls')))
        budget.send(steps)
    budget.send()
    send(8192)
    for i in range(6):tool(i)
    send(4096)
    for i in range(6,16):tool(i)
    send(2048)
    send(1000,requested=1000)
    tool(17,'edit')
    send(8192)
    msgs=[]
    def pair(i,tool):
        msgs.extend([{'role':'assistant','tool_calls':[{'id':str(i),'function':{'name':tool,'arguments':'{}'}}]},
                     {'role':'tool','tool_call_id':str(i),'content':'ok'}])
    for i in range(16):pair(i,'read')
    send(512,False,msgs)
    # Isolate the adaptive tier from the independent four-cycle tool stop.
    doc=presets.load_document(config)
    doc['presets'][0]['controls']={'tool_stop':False}
    presets.save_document(config,doc)
    send(2048,False,msgs)
    pair(17,'write')
    send(8192,False,msgs)
    budget.spec=dict(mode='fixed',base=6000)
    for i in range(20):tool(i)
    send(6000)
    send(6000,signal='compaction/2')
    budget.close()
    manager.budget_settings.update(preserve_thinking='off',model_family='qwen4_35b_a3b')
    pair_messages=[{'role':'user','content':'question'},
        {'role':'assistant','content':'visible','reasoning_content':'filler',
         'tool_calls':[{'id':'one','function':{'name':'read','arguments':'{}'}}]},
        {'role':'tool','tool_call_id':'one','content':'result'}]
    send(8192,False,pair_messages)
    assert server.body['messages']==pair_messages
    send(4096,False,pair_messages,signal='primary/1')
    assert server.body['messages'][1].get('reasoning_content') is None
    assert server.body['messages'][1]['content']=='visible' and server.body['messages'][2]==pair_messages[2]
    send(1024,False,pair_messages,signal='compaction/2')
    send(2048,False,pair_messages,signal='decision/2')
    send(2048,False,pair_messages,signal='primary/2',chat_template_kwargs=dict(preserve_thinking=True))
    assert server.body['messages']==pair_messages
    send(8192,False,pair_messages,signal='unknown/2')
    assert server.body['messages']==pair_messages
    manager.budget_settings['preserve_thinking']='on'
    send(8192,False,pair_messages,signal='primary/0')
    assert server.body['messages']==pair_messages
    assert not budget.file.exists()
    manager.budget_settings['think']='off'
    send(-1,False,msgs)
    server.shutdown()
    print('OK · adaptive 8192 → 4096 → 2048 → 8192, fixed, lower override, disabled, unlimited output')
