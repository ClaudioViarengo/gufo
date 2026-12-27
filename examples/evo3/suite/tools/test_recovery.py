"""Offline recovery tests. Only synthetic prompts and simulated native streams."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import recovery as rec
from api_activity import Call,StreamCycle


def sse(content,finish=None):
    item=dict(choices=[dict(index=0,delta=dict(content=content),finish_reason=finish)])
    return b'data: '+json.dumps(item).encode()+b'\n\n'


class Tests(unittest.TestCase):
    def setUp(self):
        self.body=dict(model='demo',messages=[dict(role='user',content='Compare two unit test results')],tools=[{}],stream=True)
        self.call=Call('/v1/chat/completions','POST')
        self.call.model='demo'
        self.call.loop_info={}
        self.phrase=' '.join('sample'+str(i) for i in range(24))+' '
        self.call.text('A useful observation from the previous test. '+self.phrase*5)
        self.assertTrue(self.call.repeated)
        self.manager=Mock()
        self.manager.snapshot.return_value={'pid':7}
        self.args=(self.body,self.call,self.manager,7,18080,{})
        self.http=patch.object(rec.http.client,'HTTPConnection').start()
        self.addCleanup(patch.stopall)
        self.conn=self.http.return_value
        self.response=self.conn.getresponse.return_value
        self.response.status=200
        self.response.getheader.return_value='text/event-stream'

    def test_limit(self):
        self.response.read1.side_effect=[sse(self.phrase*4)]*3
        chunks=b''.join(rec.finish_stream(*self.args))
        self.assertEqual(self.http.call_count,3)
        self.assertEqual(chunks.count(b'[DONE]'),1)
        self.assertEqual(self.call.loop_info['state'],'exhausted')
        self.assertNotIn(b'sample',chunks)

    def test_resume_on_third(self):
        self.response.read1.side_effect=[sse(self.phrase*4)]*2+[sse('New evidence','stop')+b'data: [DONE]\n\n']
        chunks=b''.join(rec.finish_stream(*self.args))
        self.assertEqual(self.call.loop_info['state'],'resumed')
        self.assertEqual(self.call.loop_info['attempt'],3)
        self.assertEqual(chunks.count(b'New evidence'),1)
        self.assertEqual(chunks.count(b'[DONE]'),1)
        for sent in self.conn.request.call_args_list:
            payload=json.loads(sent.kwargs['body'])
            self.assertNotIn('sample',str(payload))
            self.assertNotIn('tools',payload)
            self.assertIn('A useful',str(payload))
            self.assertEqual(payload['repeat_last_n'],2048)
        self.assertNotIn('temperature',self.body)
        self.assertEqual(len(self.body['messages']),1)

    def test_changed_words(self):
        stream=StreamCycle()
        for i in range(4):period=stream.feed(self.phrase.replace('sample4','item'+str(i)))
        self.assertEqual(period,24)
        self.assertIsNone(StreamCycle().feed(' '.join(str(i) for i in range(2400))))

    def test_no_retry(self):
        for change in (dict(tool_choice='required'),dict(n=2),dict(messages=[dict(role='user',content='DRM')])):
            self.assertFalse(rec.eligible(dict(self.body,**change),self.call))
        self.call.tools=['write']
        list(rec.finish_stream(*self.args))
        self.assertEqual(self.http.call_count,0)

    def test_excluded_text_closes_without_replay(self):
        self.call.stream_checks['text'].excluded=True
        chunks=b''.join(rec.finish_stream(*self.args))
        self.assertEqual(self.http.call_count,0)
        self.assertEqual(self.call.loop_info['reason'],'protected_media')
        self.assertEqual(self.call.loop_info['attempt'],0)
        self.assertIn(b'Non ho completato',chunks)
        self.assertNotIn(b'sample',chunks)
        self.assertEqual(chunks.count(b'[DONE]'),1)

    def test_excluded_history_json(self):
        self.body["messages"]=[dict(role="user",content="DRM")]
        result=json.loads(b''.join(rec.finish_json(b'{"choices":[]}',*self.args)))
        self.assertEqual(self.http.call_count,0)
        self.assertEqual(result["choices"][0]["message"]["content"],self.call.output)
        self.assertNotIn("sample",self.call.output)
        self.assertIn("Non ho completato",self.call.output)

    def test_no_prose_for_structured_output(self):
        self.body["response_format"]={"type":"json_object"}
        raw=b'{"choices":[]}'
        self.assertEqual(b''.join(rec.finish_json(raw,*self.args)),raw)
        self.assertEqual(self.call.loop_info["reason"],"response_contract")
        self.assertFalse(self.http.called)

    def test_partial_retry_is_discarded(self):
        self.response.read1.side_effect=[sse('Partial draft'),b'',sse('Verified conclusion','stop')+b'data: [DONE]\n\n']
        chunks=b''.join(rec.finish_stream(*self.args))
        self.assertEqual(self.http.call_count,2)
        self.assertEqual(self.call.loop_info['state'],'resumed')
        self.assertNotIn(b'Partial draft',chunks)
        self.assertEqual(chunks.count(b'Verified conclusion'),1)
        self.assertEqual(chunks.count(b'[DONE]'),1)

    def test_json(self):
        self.response.read1.side_effect=[sse('Success','stop')+b'data: [DONE]\n\n']
        raw=b''.join(rec.finish_json(b'{"choices":[]}',*self.args))
        self.assertEqual(json.loads(raw)['choices'][0]['message']['content'],'Success')
        self.assertEqual(self.call.output,'Success')

    def test_cancel(self):
        gen=rec.finish_stream(*self.args)
        next(gen)
        gen.close()
        self.assertFalse(self.http.called)

    def test_timeout(self):
        self.response.read1.side_effect=TimeoutError()
        self.assertTrue(b''.join(rec.finish_stream(*self.args)).endswith(b'[DONE]\n\n'))
        self.assertEqual(self.call.loop_info['state'],'failed')
        self.assertEqual(self.http.call_count,1)
        self.conn.close.assert_called_once()

if __name__=='__main__':unittest.main()
