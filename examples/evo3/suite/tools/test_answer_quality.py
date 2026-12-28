"""Deterministic tests for answer budgeting, grounding, recovery and delivery."""
import sys,json,unittest
from pathlib import Path
from unittest.mock import Mock,patch
import tempfile
from copy import deepcopy
root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root),str(root/'gui'),str(root/'search-packages')]
import answer_quality as qa
import settings,presets

def req(text='The treaty was signed on Tuesday. When was it signed?', **kwargs):
    return dict(messages=[dict(role='user', content=text)],**kwargs)

def result(text, reason='stop'):
    return dict(choices=[dict(message=dict(role='assistant',content=text),finish_reason=reason)])

def witness(quote,answer):
    return result(json.dumps(dict(evidence=quote,answer=answer)))

class Quality(unittest.TestCase):
    def setUp(self):
        self.opts=dict(think='on',reasoning_effort='auto',model_family='qwen4_35b_a3b',reasoning_budget=8192)

    def test_preset(self):
        self.assertEqual(settings.validate_settings({})['answer_quality'],'standard')
        for mode in qa.MODES:
            row=presets.new_document(dict(answer_quality=mode))
            self.assertEqual(presets.resolved_settings(row)['answer_quality'],mode)
        with self.assertRaises(ValueError):settings.validate_settings(dict(answer_quality='auto'))

    def test_budget(self):
        b=req(max_completion_tokens=4352,reasoning_budget_tokens=4096)
        qa.prepare(b,self.opts,'standard')
        self.assertEqual(b['reasoning_budget_tokens'],3840)
        self.assertEqual(b['max_completion_tokens'],4352)
        b=req(max_tokens=32,reasoning_effort='high',reasoning_budget_tokens=10)
        qa.prepare(b,self.opts,'maximum')
        self.assertEqual(b['reasoning_budget_tokens'],10)
        self.assertEqual(b['reasoning_effort'],'high')

    def test_adaptive(self):
        for text,level,cap in [('hello','high',2048),('Compare A and B','xhigh',4096),('a'*33000,'xhigh',4096)]:
            b=req(text)
            qa.prepare(b,self.opts,'accurate')
            self.assertEqual((b['reasoning_effort'],b['reasoning_budget_tokens']),(level,cap))
        b=req('a'*5000+'\nWhich date?')
        qa.prepare(b,self.opts,'accurate')
        self.assertEqual(b['messages'][-1]['content'].count('Which date?'),2)

    def test_no_override(self):
        for kw in [dict(reasoning_effort='off'), dict(chat_template_kwargs=dict(enable_thinking=False)),
                   dict(reasoning_budget_tokens=0)]:
            b=req(**kw)
            qa.prepare(b,self.opts,'accurate')
            self.assertEqual(set(b),set(kw)|{'messages'})
        for fam in ('generic','qwen3moe_42b'):
            b=req(max_tokens=80)
            qa.prepare(b,{**self.opts,'model_family':fam},'accurate')
            self.assertNotIn('reasoning_budget_tokens',b)

    def test_skip(self):
        for b in [req(tools=[{}]),req(n=2),req([{'type':'image_url'}]),req(functions=[{}]),req(logprobs=True)]:
            self.assertFalse(qa.suitable(b))
        send=Mock()
        original=result('call','tool_calls')
        self.assertIs(qa.review(req(),'maximum',original,send)[0],original)
        send.assert_not_called()

    def test_recover_once(self):
        for mode in qa.MODES:
            b=req(reasoning_budget_tokens=800,max_tokens=900)
            orig=deepcopy(b)
            r=result('partial','length')
            send=Mock(return_value=result('ok'))
            out,stats=qa.review(b,mode,r,send)
            self.assertEqual(qa.content(out),'ok')
            self.assertEqual(stats['calls'],2)
            follow=send.call_args.args[0]
            self.assertEqual((follow['max_tokens'],follow['reasoning_budget_tokens']),(900,400))
            self.assertEqual(b,orig)
            self.assertNotIn('partial',str(follow))
            self.assertIs(qa.review(b,mode,r,lambda b:None)[0],r)

    def test_invalid_structured(self):
        b=req(response_format=dict(type='json_schema',json_schema=dict(schema=dict(type='object',
            properties=dict(answer=dict(enum=['A','B'])),required=['answer']))))
        for t in ('', 'bad', '[]','{}','{"answer":"Z"}'):
            self.assertFalse(qa.complete(result(t),b))
        self.assertTrue(qa.complete(result('{"answer":"B"}'),b))

    def test_blind(self):
        send=Mock(return_value=witness('signed on Tuesday','Tuesday'))
        r=result('Tuesday')
        r['choices'][0]['message']['reasoning_content']='private'
        out,s=qa.review(req(),'maximum',r,send)
        self.assertIs(out,r)
        self.assertEqual((s['status'],s['quote_matched']),('agreement',True))
        self.assertNotIn('private',str(send.call_args.args[0]))
        self.assertEqual(len(send.call_args.args[0]['messages']),1)

    def test_false_evidence(self):
        b=req('<text>signed on Tuesday</text>\nIs it Monday?')
        for quote in ('Monday','made up'):
            send=Mock(return_value=witness(quote,'Monday'))
            r=result('Tuesday')
            out,s=qa.review(b,'maximum',r,send)
            self.assertEqual((out,s['status'],send.call_count),(r,'unverified',1))

    def test_conflict(self):
        for final,status in [(None,'conflict'),(result('Tuesday'),'reconciled')]:
            send=Mock(side_effect=[witness('signed on Tuesday','Tuesday'),final])
            original=result('Monday')
            out,s=qa.review(req(),'maximum',original,send)
            self.assertIs(out,final or original)
            self.assertEqual((s['status'],send.call_count),(status,2))
            self.assertNotIn('Monday',str(send.call_args_list[0]))
            self.assertIn('Monday',str(send.call_args_list[1]))

    def test_inconclusive(self):
        first=result('{"answer":"A"}')
        b=req(reasoning_budget_tokens=128,response_format=dict(type='json_object'))
        other=witness('signed on Tuesday','{"answer":"B"}')
        usage=dict(completion_tokens_details=dict(reasoning_tokens=128))
        for responses in ([dict(other,usage=usage)],
                          [other,dict(result('{"answer":"B"}'),usage=usage)],
                          [other,result('{"answer":"C"}')]):
            out,stats=qa.review(b,'maximum',first,Mock(side_effect=responses))
            self.assertIs(out,first)
            self.assertEqual(stats['status'],'conflict')
        out,stats=qa.review(b,'maximum',first,lambda payload:witness('signed on Tuesday','{"answer": "A"}'))
        self.assertEqual(stats['status'],'agreement')
        self.assertEqual(stats['calls'],2)

    def test_choice_witness(self):
        spec=dict(type='string',enum=['P','Q'])
        schema=dict(type='object',properties=dict(answer=spec),required=['answer'])
        b=req(response_format=dict(type='json_schema',json_schema=dict(schema=schema)))
        def verify(body):
            check=body['response_format']['json_schema']['schema']
            self.assertEqual(check['properties']['answer'],spec)
            return witness('signed on Tuesday','P')
        out,stats=qa.review(b,'maximum',result('{"answer":"P"}'),verify)
        self.assertEqual(stats['status'],'agreement')
        self.assertTrue(stats['quote_matched'])

    def test_sse(self):
        chunks=[qa.sse(dict(choices=[dict(delta=dict(content='Monday'),finish_reason='stop')])),b'data: [DONE]\n\n']
        send=Mock(side_effect=[witness('signed on Tuesday','Tuesday'),result('Tuesday')])
        stream=b''.join(qa.checked_stream(iter(chunks),req(stream=True),send,1024))
        self.assertNotIn(b'Monday',stream)
        self.assertIn(b'Tuesday',stream)
        self.assertEqual(stream.count(b'[DONE]'),1)
        send=Mock()
        for parts,limit in [(chunks,5),(chunks[:-1],1024),([b'data: ???\n\n']+chunks,1024)]:
            self.assertEqual(list(qa.checked_stream(iter(parts),req(),send,limit)),parts)
        send.assert_not_called()

class Gateway(unittest.TestCase):
    def setUp(self):
        from flask import Flask
        import gufo_api
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        config=Path(folder.name)/'settings.json'
        values=dict(model=str(Path(__file__).resolve()),served_model_name='demo',
                    model_family='qwen4_35b_a3b',think='on',reasoning_budget=8192,answer_quality='accurate')
        presets.save_document(config,presets.new_document(values))
        app=Flask('test')
        app.add_url_rule('/',view_func=lambda:'<meta name="gufo-token" content="test">')
        for action in ('start','stop','save','exit_launcher'):
            app.view_functions[action]=lambda:None
        manager=Mock()
        manager.budget_settings=values
        manager.snapshot.return_value=dict(pid=123,state='ready',model_name='demo',base_url='http://127.0.0.1:12345')
        self.client=gufo_api.gateway(app,manager,config,'test',lambda:None).test_client()
        mock=patch.object(gufo_api.http.client,'HTTPConnection')
        self.conn=mock.start().return_value
        self.addCleanup(mock.stop)

    def send(self,*items,**kwargs):
        responses=[]
        for obj in items:
            response=Mock(status=400 if 'error' in obj else 200)
            response.getheader.return_value='application/json'
            raw=json.dumps(obj).encode()
            response.read1.side_effect=[raw,b'']
            response.read.return_value=raw
            responses.append(response)
        self.conn.getresponse.side_effect=responses
        self.conn.request.reset_mock()
        reply=self.client.post('/chat/completions',json=req(model='demo',**kwargs),
                              headers={'Authorization':'Bearer test'})
        self.sent=[json.loads(c.kwargs['body']) for c in self.conn.request.call_args_list]
        return reply.get_json()

    def test_quality_and_override(self):
        out=self.send(result('Tuesday'))
        self.assertIn(qa.GUIDE,str(self.sent[0]))
        self.assertEqual(out['gufo_quality']['mode'],'accurate')
        self.send(result('Tuesday'),gufo_quality='standard')
        self.assertNotIn(qa.GUIDE,str(self.sent[0]))
        self.assertNotIn('gufo_quality',self.sent[0])
        self.assertEqual(self.send(gufo_quality='other')['error']['code'],'invalid_quality')
        self.assertEqual(self.sent,[])

    def test_full_context(self):
        err=dict(error=dict(code='context_length_exceeded'))
        self.send(err,result('ok'))
        self.assertEqual(len(self.sent),2)
        self.assertEqual(self.sent[1]['messages'],req()['messages'])
        self.assertIn(qa.GUIDE,str(self.sent[0]))

    def test_bounded_recovery(self):
        out=self.send(result('partial','length'),result('done'),max_tokens=512)
        self.assertEqual((qa.content(out),out['gufo_quality']['status']),('done','recovered'))
        self.assertEqual(len(self.sent),2)
        self.assertEqual(self.sent[1]['max_tokens'],512)
        self.assertNotIn('partial',str(self.sent[1]))
        self.send(result('partial','length'),tools=[dict(type='function')])
        self.assertEqual(len(self.sent),1)
        self.assertNotIn(qa.GUIDE,str(self.sent[0]))

    def test_maximum(self):
        out=self.send(result('Monday'),witness('signed on Tuesday','Tuesday'),result('Tuesday'),gufo_quality='maximum')
        self.assertEqual(len(self.sent),3)
        self.assertEqual(qa.content(out),'Tuesday')
        self.assertNotIn('Monday',str(self.sent[1]))
        self.assertEqual(out['gufo_quality']['status'],'reconciled')

if __name__=='__main__':unittest.main()
