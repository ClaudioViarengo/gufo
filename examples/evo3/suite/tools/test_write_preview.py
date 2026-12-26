"""Local monitor regression checks. No requests to the running server."""
import json,re,sys,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch,Mock
root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root),str(root/'gui'),str(root/'search-packages')]
from api_activity import Activity, Tap
from write_preview import LIMIT
import server,gufo_api


class TestWrite(unittest.TestCase):
    def setUp(self):
        self.monitor=Activity()
        self.c=self.monitor.start('/chat/completions','POST')
        self.tap=Tap(self.c,'text/event-stream')

    def chunk(self,part,name=None,i=0):
        fn=dict(arguments=part)
        if name:fn['name']=name
        delta=dict(tool_calls=[dict(index=i,function=fn)])
        self.tap.feed(b'data: '+json.dumps(dict(choices=[dict(delta=delta)])).encode()+b'\n\n')

    def view(self):
        return self.monitor.preview(self.c.id)['writes'][0]

    def test_fragmented(self):
        text='a"b\\c\nà🦉 <script>'
        args=json.dumps(dict(filePath='web/game.js',other=dict(content='hidden'),content=text))
        for i,c in enumerate(args[:-2]):self.chunk(c,'write' if not i else None)
        self.assertEqual(self.view()['content'],text)
        self.assertEqual(self.view()['path'],'web/game.js')
        self.assertFalse(self.view()['complete'])
        self.chunk(args[-2:])
        self.assertTrue(self.view()['complete'])
        self.chunk('{"content":"not for the preview"}','shell',1)
        self.assertEqual(len(self.monitor.preview(self.c.id)['writes']),1)
        self.assertNotIn('game.js',str(self.monitor.get()))
        self.assertNotIn('script',str(self.monitor.get()))

    def test_loop(self):
        self.chunk('{"content":"','write')
        for _ in range(20):self.chunk('abcdefgh'*256)
        self.assertTrue(self.view()['loop'])
        self.assertEqual(len(self.view()['content']),LIMIT)
        self.assertFalse(self.c.prevent_loop())
        self.c.guard=True
        self.assertTrue(self.c.prevent_loop())
        self.assertEqual(self.c.finish,'write_loop')

    def test_nonloop(self):
        self.c.guard=True
        self.chunk('{"content":"','write')
        for i in range(35):
            self.chunk(('test'+str(i)+' ')*500)
            self.assertFalse(self.c.prevent_loop())

    def test_endpoints(self):
        with tempfile.TemporaryDirectory() as tmp,patch('evo_perf.mount'),patch.object(gufo_api,'Activity',return_value=self.monitor):
            manager=Mock()
            app=server.create_app(Path(tmp)/'config.json',manager,threading.Event())
            gufo_api.gateway(app,manager,None,'fake',lambda:None)
            cl=app.test_client()
            token=re.search('name="gufo-token" content="([^"]+)"',cl.get('/').text)[1]
            headers={'X-Gufo-Token':token}
            path='/api/performance/write?id='+self.c.id
            self.chunk('{"content":"HELLO','write')
            self.assertEqual(cl.get(path).status_code,403)
            self.assertEqual(cl.get(path,headers=headers,environ_base={'REMOTE_ADDR':'192.0.2.1'}).status_code,403)
            self.assertNotIn(b'HELLO',cl.get('/api/performance/activity',headers=headers).data)
            self.assertEqual(cl.get(path,headers=headers).json['writes'][0]['content'],'HELLO')
            self.assertTrue(cl.post(path,json=dict(enabled=True),headers=headers).json['enabled'])
            self.assertFalse(self.c.guard)

    def test_gateway_only_cuts_repetitive_stream_when_armed(self):
        def frame(text):
            fn=dict(name='write',arguments=text)
            obj=dict(choices=[dict(delta=dict(tool_calls=[dict(index=0,function=fn)]))])
            return b'data: '+json.dumps(obj).encode()+b'\n\n'
        blocks=[frame('{"content":"')]+[frame('abcd'*512)]*12+[frame('"}'),b'data: [DONE]\n\n']
        manager=Mock()
        manager.snapshot.return_value=dict(pid=123,state='ready',model_name='mock',base_url='http://127.0.0.1:12345')
        manager.budget_settings={}
        doc=dict(presets=[dict(id='mock')])
        settings=dict(model=__file__,served_model_name='mock')
        with tempfile.TemporaryDirectory() as tmp,patch('evo_perf.mount'),patch.object(gufo_api,'Activity',return_value=self.monitor):
            app=server.create_app(Path(tmp)/'config.json',manager,threading.Event())
            api=gufo_api.gateway(app,manager,None,'fake',lambda:None)
            cl=app.test_client()
            token=re.search('name="gufo-token" content="([^"]+)"',cl.get('/').text)[1]
            with patch.object(gufo_api.presets,'load_document',return_value=doc),patch.object(gufo_api.presets,'resolved_settings',return_value=settings),patch.object(gufo_api.http.client,'HTTPConnection') as conn,patch.object(gufo_api.adaptive,'apply',return_value=None):
                stream=conn.return_value.getresponse.return_value
                stream.status=200
                stream.getheader.return_value='text/event-stream'
                for enabled in (False,True,False):
                    stream.read1.side_effect=blocks+[b'']
                    cl.post('/api/performance/write',json={'enabled':enabled},headers={'X-Gufo-Token':token})
                    result=api.test_client().post('/chat/completions',json=dict(model='mock',messages=[],stream=True),headers={'Authorization':'Bearer fake'}).data
                    if enabled:
                        self.assertIn(b'write_loop',result)
                        self.assertNotIn(b'[DONE]',result)
                    else:self.assertEqual(result,b''.join(blocks))
                    self.assertEqual(manager.x3_requests(),0)
                manager.stop.assert_not_called()

if __name__=='__main__':unittest.main()
