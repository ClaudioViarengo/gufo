"""Run from a staged server distribution. Uses only loopback and temporary credentials."""
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import lan
sys.path.insert(0,str(lan.ROOT/'tls-packages'))


class Upstream(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        assert self.headers['Authorization']=='Bearer server-secret'
        assert self.path==lan.CHAT
        assert self.headers['X-Gufo-Remote']=='1'
        assert self.headers['X-Gufo-Project']==project
        assert 'X-Gufo-Lease' not in self.headers
        body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        assert body['stream'] and body['messages'][0]['content']=='Hello'
        self.send_response(200)
        self.send_header('Content-Type','text/event-stream')
        self.end_headers()
        self.wfile.write(b'data: first\n\n')
        self.wfile.flush()
        assert received.wait(5)
        self.wfile.write(b'data: [DONE]\n\n')


def start(web):
    threading.Thread(target=web.serve_forever,daemon=True).start()
    return web


received=threading.Event()
with tempfile.TemporaryDirectory() as tmp, patch.object(lan,'ROOT',Path(tmp)), \
        patch.object(lan,'PAIR',Path(tmp)/'pair.json'), patch.object(lan,'PORT',0):
    data=lan.pair('127.0.0.1')
    engine=start(ThreadingHTTPServer(('127.0.0.1',0),Upstream))
    encoder=SimpleNamespace(ensure=lambda *args:None,
        embed=lambda texts:[[1.]+[0.]*(lan.semantic.DIM-1) for t in texts])
    index=SimpleNamespace(remote_stats=lan.ps.RemoteStats(),manager=None,io=threading.Lock(),encoder=encoder)
    server=lan.serve(index,lambda:dict(models={}), 'server-secret')
    server.gateway=engine.server_port
    lan.PORT=server.server_port
    remote=lan.Remote(data)
    project=lan.secrets.token_hex(32)
    index.history=lan.retention.History(index.remote_stats)
    client_index=SimpleNamespace(token='search-key',sessions={'current':(Path(tmp),lan.time.monotonic()+120)},project_key=lambda root:project)
    local=start(lan.Network('127.0.0.1',0,'local-secret',remote=remote,index=client_index))
    try:
        try:lan.Remote(dict(data,token='A'*64)).request(lan.PROFILE)
        except RuntimeError as err:assert '401' in str(err)
        else:raise AssertionError('Invalid token accepted')
        for path in [lan.PROJECT,lan.SEARCH,'/api/status','/v1/gufo/load','/v1/gufo/unload']:
            try:remote.request(path,{'value':1})
            except RuntimeError as err:assert '404' in str(err)
            else:raise AssertionError(path)
        encoder_client=lan.RemoteEncoder(remote)
        assert len(encoder_client.embed(['a','b']))==2
        for trigger in ('tool','guard','prefetch'):
            encoder_client.trigger.kind=trigger
            encoder_client.embed(['task: code retrieval | query: private-text'])
        remote.request(lan.EMBED,dict(input=['task: code retrieval | query: private-text'],revision=lan.semantic.REVISION))
        stats=index.remote_stats.snapshot()
        assert stats['counts']==dict(tool=1,guard=1,prefetch=1,legacy=1,index=1,error=0)
        assert 'private-text' not in json.dumps(stats)
        encoder_client.trigger.project=project
        encoder_client.trigger.kind='guard'
        encoder_client.embed(['task: code retrieval | query: synthetic'])
        assert len(index.remote_stats.snapshot()['recent'])==6
        remote.request(lan.retention.FORGET,dict(project=project))
        assert len(index.remote_stats.snapshot()['recent'])==5
        conn=http.client.HTTPConnection('127.0.0.1',local.server_port,timeout=10)
        conn.request('POST',lan.CHAT,json.dumps(dict(stream=True,messages=[dict(content='Hello')])),
                     {'Authorization':'Bearer local-secret','X-Gufo-Lease':'current'})
        response=conn.getresponse()
        assert response.status==200 and response.readline()==b'data: first\n'
        received.set()
        assert response.read().endswith(b'data: [DONE]\n\n')
        conn.close()
        print('PASS: HTTPS, scoped API, embeddings, incremental SSE streaming')
    finally:
        received.set()
        for service in (local,server,engine):
            service.shutdown()
            service.server_close()
