"""Regression checks for the gateway's bounded in-memory API view."""
import json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from api_activity import Activity, HISTORY, TAIL, Tap

class TestActivity(unittest.TestCase):
    def setUp(self):
        self.monitor=Activity()
        self.c=self.monitor.start('/chat/completions','POST')
        self.tap=Tap(self.c,'text/event-stream; charset=utf-8')

    def test_per_call_reasoning(self):
        opts=dict(model_family='qwen4_35b_a3b',think='on',reasoning_effort='high',reasoning_budget=8192)
        self.c.set_reasoning(dict(reasoning_effort='max',reasoning_budget_tokens=4096),'messages',opts)
        snapshot=self.c.snapshot()
        self.assertEqual(snapshot['reasoning'],dict(requested='max',effective='xhigh',budget=4096,used=None))
        other=self.monitor.start('/responses','POST')
        other.set_reasoning(dict(reasoning=dict(effort='medium')),'input',opts)
        other.parse(dict(type='response.completed',response=dict(usage=dict(output_tokens_details=dict(reasoning_tokens=0)))))
        self.assertEqual(other.snapshot()['reasoning'],dict(requested='medium',effective='high',budget=8192,used=0))
        data=dict(choices=[],usage=dict(completion_tokens=900,completion_tokens_details=dict(reasoning_tokens=432)))
        for b in b'data: '+json.dumps(data).encode()+b'\n\ndata: [DONE]\n\n':
            self.tap.feed(bytes([b]))
        self.assertEqual(self.c.snapshot()['reasoning']['used'],432)
        self.assertIsNone(snapshot['reasoning']['used'])
        self.assertEqual(other.snapshot()['reasoning']['used'],0)

    def test_inheritance_and_disabled(self):
        opts=dict(model_family='qwen4_35b_a3b',think='on',reasoning_effort='xhigh',reasoning_budget=8192)
        self.c.set_reasoning(dict(reasoning_effort=None,reasoning_budget_tokens=-1),'messages',opts)
        self.assertEqual(self.c.snapshot()['reasoning'],dict(requested='template',effective='xhigh',budget=8192,used=None))
        self.c.set_reasoning(dict(thinking=dict(type='disabled')),'messages',opts)
        self.assertEqual(self.c.snapshot()['reasoning'],dict(requested='off',effective='off',budget=0,used=None))
        self.c.set_reasoning(dict(reasoning_effort='PRIVATE'),'messages',opts)
        self.assertNotIn('PRIVATE',str(self.c.snapshot()))
        self.c.set_reasoning(dict(chat_template_kwargs=dict(reasoning_effort='minimal')),'messages',opts)
        self.assertEqual(self.c.snapshot()['reasoning']['effective'],'low')
        self.c.set_reasoning(dict(reasoning_effort='medium'),'messages',dict(opts,model_family='inkling_2_mini'))
        self.assertEqual(self.c.snapshot()['reasoning']['effective'],'medium')

    def test_sse(self):
        chunks=[
          dict(reasoning_content="PRIVATE"),
          dict(content="<thi"),dict(content="nk>PRIVATE</th"),dict(content="ink>Gravità"),
          dict(content=" → 22\n"),dict(tool_calls=[dict(function=dict(name="read",arguments="PRIVATE"))])]
        objects=[dict(choices=[dict(delta=c)]) for c in chunks]
        objects.append(dict(choices=[],usage=dict(prompt_tokens=21,completion_tokens=13)))
        raw=b''.join(b'data: '+json.dumps(x,ensure_ascii=False).encode()+b'\r\n\r\n' for x in objects)
        for b in raw:self.tap.feed(bytes([b]))
        self.tap.feed(b'data: [DONE]\n\n');self.tap.eof()
        d=self.monitor.get()
        self.assertNotIn('PRIVATE',str(d))
        self.assertEqual(d['output'],'Gravità → 22\n')
        self.assertEqual(d['rows'][0]['tools'],['read'])
        self.assertEqual(d['rows'][0]['tokens'],13)
        self.assertEqual(d['rows'][0]['phase'],'running')
        self.c.close(200,'done');self.c.close(200,'cancelled')
        self.assertEqual(self.monitor.get()['rows'][0]['phase'],'done')

    def test_responses(self):
        self.tap.feed(b'data: {"type":"response.output_text.delta","delta":"Hi"}\n\n')
        self.tap.feed(b'data: {"type":"response.completed","response":{"output_text":"Hi","usage":{"output_tokens":8}}}\n')
        self.tap.eof()
        self.assertEqual(self.monitor.get()['output'],'Hi')
        self.assertEqual(self.monitor.get()['rows'][0]['tokens'],8)

    def test_tail_and_history(self):
        tap=Tap(self.c,'application/json')
        tap.feed(json.dumps(dict(choices=[dict(message=dict(content='123'+'b'*TAIL))])).encode())
        tap.eof()
        other=self.monitor.start('/completions','POST')
        other.parse(dict(choices=[dict(text='OK')]))
        other.close(200)
        self.assertEqual(self.monitor.get()['output'],'OK')
        d=self.monitor.get(self.c.id)
        self.assertTrue(d['truncated'])
        self.assertEqual(d['output'],'b'*TAIL)
        for _ in range(HISTORY+1):self.monitor.start('/gufo/search','POST').close(503)
        self.assertEqual(len(self.monitor.get()['rows']),HISTORY)
        self.assertEqual(self.monitor.get(self.c.id)['output'],'')

if __name__=='__main__':unittest.main()
