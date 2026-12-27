import json,tempfile,threading,unittest,sys,uuid
from pathlib import Path
from unittest.mock import patch,Mock
root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root),str(root/'gui'),str(root/'search-packages')]
import gufo_api,server,presets


class GatewayReplay(unittest.TestCase):
    def test_focus(self):
        for bad in (None, '', ['q'], 'missing', 'x'*8193):
            with self.assertRaises(gufo_api.Problem):
                gufo_api.focus_question(dict(gufo_focus_question=bad,
                    messages=[dict(role='user',content='Document. q')]), 'messages')
        for role in ('system','tool','assistant'):
            with self.assertRaises(gufo_api.Problem):
                gufo_api.focus_question(dict(gufo_focus_question='q',
                    messages=[dict(role=role,content='q')]), 'messages')
        original='Document. Question?'
        body=dict(messages=[dict(role='user',content=original)])
        self.assertFalse(gufo_api.focus_question(body, 'messages'))
        self.assertEqual(body['messages'][0]['content'],original)
        body['gufo_focus_question']='Question?'
        self.assertTrue(gufo_api.focus_question(body, 'messages'))
        self.assertNotIn('gufo_focus_question',body)
        self.assertTrue(body['messages'][0]['content'].startswith('Read with this question in mind: Question?'))
        self.assertTrue(body['messages'][0]['content'].endswith(original))

    def test_sse(self):
        with tempfile.TemporaryDirectory() as tmp,patch('evo_perf.mount'),patch.object(gufo_api.http.client,'HTTPConnection') as conn:
            cfg=Path(tmp)/'launcher-coding.json'
            settings=dict(model=str(Path(__file__).resolve()),served_model_name='demo',
                          model_family='qwen4_35b_a3b',preserve_thinking='on')
            presets.save_document(cfg,presets.new_document(settings))
            manager=Mock()
            manager.budget_settings=settings|dict(think='on')
            manager.snapshot.return_value=dict(pid=123,state='ready',model_name='demo',base_url='http://127.0.0.1:12345')
            gui=server.create_app(cfg,manager,threading.Event())
            api=gufo_api.gateway(gui,manager,cfg,'test',lambda:None)
            stream=conn.return_value.getresponse.return_value
            stream.status=200
            stream.getheader.return_value='text/event-stream'
            headers={'Authorization':'Bearer test','X-Gufo-Chat':str(uuid.uuid4()),'X-Gufo-Progress':'primary/0'}
            frames=b'data: {"choices":[{"delta":{"reasoning_content":"synthetic"}}]}\n\ndata: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
            def send(messages,head,**kw):
                stream.read1.side_effect=[frames[:7],frames[7:],b'']
                result=api.test_client().post('/chat/completions',headers=head,
                    json=dict(model='demo',messages=messages,stream=True,**kw))
                self.assertEqual(result.data,frames)
                self.assertNotIn('X-Gufo-Chat',conn.return_value.request.call_args.kwargs['headers'])
                return json.loads(conn.return_value.request.call_args.kwargs['body'])['messages']
            start=[dict(role='user',content='a')]
            more=start+[dict(role='assistant',content='ok'),dict(role='user',content='b')]
            self.assertEqual(send(start,headers),start)
            self.assertEqual(send(more,headers|{'X-Gufo-Chat':str(uuid.uuid4())}),more)
            self.assertEqual(send(more,headers|{'X-Gufo-Progress':'decision/0'}),more)
            self.assertEqual(send(more,headers,chat_template_kwargs=dict(preserve_thinking=False)),more)
            self.assertEqual(send(more,headers)[1]['reasoning_content'],'synthetic')
            rejected=Mock(status=400)
            rejected.read.return_value=b'{"error":{"code":"context_length_exceeded"}}'
            conn.return_value.getresponse.side_effect=[rejected,stream,stream]
            self.assertEqual(send(more,headers),more)
            retried=conn.return_value.request.call_args_list[-2]
            self.assertIn('reasoning_content',json.loads(retried.kwargs['body'])['messages'][1])
            manager.budget_settings['preserve_thinking']='off'
            self.assertEqual(send(more,headers),more)


if __name__=='__main__':unittest.main()
