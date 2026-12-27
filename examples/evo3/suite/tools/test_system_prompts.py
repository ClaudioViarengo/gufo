"""Exercise named templates, the HTTPS catalog and prompt routing without a model process."""
import json,re,sys,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch,Mock
root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root),str(root/'gui'),str(root/'search-packages')]
import gufo_api,server,system_prompts,presets,local_models,lan

class Templates(unittest.TestCase):
    def test_gateway(self):
        with tempfile.TemporaryDirectory() as tmp,patch('evo_perf.mount'),patch.object(lan,'ROOT',Path(tmp)):
            cfg=Path(tmp)/'launcher-coding.json'
            doc=presets.new_document(dict(model=str(Path(__file__).resolve()),served_model_name='alpha'))
            presets.save_document(cfg,doc)
            manager=Mock()
            manager.budget_settings={}
            gui=server.create_app(cfg,manager,threading.Event())
            import retention,project_service
            history=retention.History(project_service.RemoteStats())
            gui.extensions['x3_index']=Mock(history=history,token="search")
            api=gufo_api.gateway(gui,manager,cfg,'test',lambda:None)
            cl=gui.test_client()
            token=re.search('name="gufo-token" content="([^"]+)"',cl.get('/').text)[1]
            headers={'X-Gufo-Token':token,'X-Gufo-Templates':'1'}
            local={'X-Gufo-Token':token}
            auth={'Authorization':'Bearer test'}
            def change(action,**kw):
                nonlocal doc
                result=cl.post('/api/presets',headers=headers,json=dict(action=action,revision=doc['revision'],id=doc['selected_preset'],**kw))
                self.assertEqual(result.status_code,200,result.json)
                doc=result.json['document']
            settings=presets.resolved_settings(doc)
            change('save',settings=settings,prompt=dict(enabled=True,text='Prima regola'))
            change('create',name='Sviluppo web',settings=settings,npu_search=False,prompt=dict(enabled=True,text='Seconda regola'))
            key=doc['presets'][-1]['settings']['served_model_name']
            self.assertTrue(key.startswith('template-'))
            self.assertNotIn('regola',cl.get('/api/settings',headers=local).text)
            self.assertNotIn('regola',cl.get('/api/presets/export',headers=local).text)
            self.assertIn('regola',cl.get('/api/presets/export',headers=headers).text)
            remote=lan.catalog()
            self.assertTrue(lan.search_policy(remote,'alpha'))
            self.assertFalse(lan.search_policy(remote,key))
            self.assertFalse(lan.search_policy(remote,'Sviluppo web'))
            self.assertTrue(lan.search_policy(dict(models={key:[]}),key))
            self.assertFalse(api.test_client().post('/gufo/project',headers=auth,json=dict(action='policy',model=key)).json['npu_search'])
            doc=presets.load_document(cfg)
            self.assertFalse(presets.import_presets(doc,dict(data=presets.export_presets(doc),revision=doc['revision']))['presets'][-1]['npu_search'])
            with self.assertRaises(ValueError):
                presets.change_preset(doc,dict(action='save',id=doc['selected_preset'],settings=settings,revision=doc['revision'],npu_search='false'))
            self.assertEqual(remote['names'][key],'Sviluppo web')
            self.assertNotIn('regola',str(remote))
            models=api.test_client().get('/models',headers=auth).json['data']
            self.assertEqual(models[1]['id'],'Sviluppo web')
            self.assertNotIn('regola',str(models))
            self.assertNotIn(str(tmp),str(models))
            with patch.object(gufo_api.http.client,'HTTPConnection') as conn,patch.object(gufo_api.adaptive,'apply',return_value=None):
                stream=conn.return_value.getresponse.return_value
                stream.status=200
                stream.getheader.return_value='application/json'
                manager.budget_settings=dict(think='on',model_family='qwen4_35b_a3b',reasoning_effort='xhigh',reasoning_budget=8192)
                def forward(name,route='chat/completions'):
                    manager.snapshot.return_value=dict(pid=123,state='ready',model_name='alpha' if name=='alpha' else key,base_url='http://127.0.0.1:12345')
                    stream.read1.side_effect=[b'{}',b'']
                    payload=dict(model=name,messages=[dict(role='system',content='OpenCode'),dict(role='user',content='test')]) if route=='chat/completions' else dict(model=name,input='test',instructions='original')
                    response=api.test_client().post('/'+route,json=payload,headers=auth)
                    self.assertEqual(response.data,b'{}')
                    return json.loads(conn.return_value.request.call_args.kwargs['body'])
                self.assertEqual(forward('alpha')['messages'][0]['content'],'OpenCode\n\nPrima regola')
                out=forward('Sviluppo web')
                self.assertEqual(out['messages'][0]['content'],'OpenCode\n\nSeconda regola')
                self.assertEqual(out['model'],key)
                self.assertEqual(forward(key,'responses')['instructions'],'original\n\nSeconda regola')
                url='/api/effective-instructions?template='+doc['selected_preset']
                self.assertEqual(cl.get(url,headers=local).status_code,403)
                ids=cl.get(url,headers=headers).json['rows']
                self.assertTrue(ids)
                trace=cl.get(url+'&id='+ids[0]['id'],headers=headers).json['requests'][0]
                self.assertEqual(trace['parts'],[dict(role='instructions',content='original\n\nSeconda regola')])
                self.assertNotIn('Seconda regola',cl.get('/api/performance/activity',headers=local).text)
                history_msgs=[dict(role='user',content='test')]
                for i in range(40):
                    fn=dict(name='execute' if i%2 else 'shell',arguments=json.dumps(dict(index=i%10)))
                    history_msgs.extend([dict(role='assistant',tool_calls=[dict(id=str(i),function=fn)]),
                        dict(role='tool',tool_call_id=str(i),content=str(i%10))])
                def cycle(msgs):
                    stream.read1.side_effect=[b'{}',b'']
                    return api.test_client().post('/chat/completions',json=dict(model=key,messages=msgs,tool_choice='required',parallel_tool_calls=True,tools=[dict(type='function',function=dict(name='shell'))]),headers=auth)
                for n,state in [(10,'clear'),(20,'watch'),(30,'review')]:
                    self.assertEqual(cycle(history_msgs[:1+n*2]).data,b'{}')
                    self.assertEqual(manager.last_loop['state'],state)
                self.assertIn(b'GUFO detected',conn.return_value.request.call_args.kwargs['body'])
                count=conn.return_value.request.call_count
                self.assertEqual(cycle(history_msgs).data,b'{}')
                self.assertEqual(conn.return_value.request.call_count,count+1)
                sent=json.loads(conn.return_value.request.call_args.kwargs['body'])
                self.assertIn('GUFO anti-loop',sent['messages'][0]['content'])
                self.assertEqual(sent['tool_choice'],'none')
                self.assertEqual(sent['max_tokens'],1536)
                row=cl.get('/api/performance/activity',headers=local).json['rows'][0]
                self.assertEqual(row['reasoning'],dict(requested='template',effective='xhigh',budget=512,used=None))
                self.assertLessEqual(sent['reasoning_budget_tokens'],512)
                self.assertNotIn('parallel_tool_calls',sent)
                self.assertEqual(cl.get('/api/performance/activity',headers=local).json['rows'][0]['loop_info']['state'],'stop')
                self.assertEqual(cycle(history_msgs+[dict(role='user',content='next')]).data,b'{}')
                self.assertEqual(manager.last_loop['state'],'clear')
                self.assertEqual(json.loads(conn.return_value.request.call_args.kwargs['body'])['tool_choice'],'required')
                history_msgs[-1]['content']='changed'
                self.assertEqual(cycle(history_msgs).data,b'{}')
                self.assertEqual(manager.last_loop['state'],'progress')
                sent=json.loads(conn.return_value.request.call_args.kwargs['body'])
                self.assertEqual(sent['tool_choice'],'required')
                self.assertTrue(sent['parallel_tool_calls'])
                self.assertNotIn('max_tokens',sent)
                self.assertIn('alternative hypothesis',sent['messages'][0]['content'])
                self.assertIn('different outcomes',sent['messages'][0]['content'])
                self.assertIn('verification script',sent['messages'][0]['content'])
                stream.getheader.return_value='text/event-stream'
                for channel in ('content','reasoning_content'):
                    phrase=' '.join('token'+str(i) for i in range(16))+' '
                    frame=b'data: '+json.dumps(dict(id='chatcmpl-demo',choices=[dict(index=0,delta={channel:phrase})])).encode()+b'\n\n'
                    success=b'data: {"choices":[{"index":0,"delta":{"content":"Recovered answer"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
                    stream.read1.side_effect=[frame[:15],frame[15:],frame,frame,frame+b'data: {"id":',success]
                    result=api.test_client().post('/chat/completions',json=dict(model=key,messages=[dict(role='user',content='test')],stream=True),headers=auth)
                    raw=result.data
                    self.assertEqual(result.status_code,200)
                    self.assertTrue(raw.endswith(b'data: [DONE]\n\n'))
                    frames=[json.loads(line[6:]) for line in raw.splitlines() if line.startswith(b'data: {')]
                    self.assertEqual(frames[-1]['choices'][0]['finish_reason'],'stop')
                    self.assertEqual(len(frames),5)
                    self.assertEqual(manager.last_loop['state'],'resumed')
                    self.assertEqual(manager.last_loop['attempt'],1)
                    self.assertEqual(frames[-2]['choices'][0]['delta']['content'].strip(),'Recovered answer')
                    self.assertEqual(manager.last_loop['channel'],'text' if channel=='content' else 'reasoning')
                    if channel=='reasoning_content':
                        self.assertNotIn('token0',cl.get('/api/performance/activity',headers=local).text)
                stream.getheader.return_value='application/json'
                pair=dict(enabled=True,text='è'*8000,negative=dict(enabled=True,text='界'*8000))
                change('save',settings=presets.resolved_settings(doc),prompt=pair)
                self.assertEqual(presets.load_document(cfg)['presets'][-1]['prompt'],pair)
                expected='è'*8000+'\n\nAvoid the following behaviors and content:\n'+'界'*8000
                self.assertEqual(forward(key)['messages'][0]['content'],'OpenCode\n\n'+expected)
                self.assertEqual(forward(key,'responses')['instructions'],'original\n\n'+expected)
                self.assertEqual(forward('alpha')['messages'][0]['content'],'OpenCode\n\nPrima regola')
                self.assertNotIn('negative',cl.get('/api/settings',headers=local).text)
                self.assertNotIn('negative',cl.get('/api/presets/export',headers=local).text)
                change('rename',name='Debug')
                self.assertEqual(lan.catalog()['names'][key],'Debug')
                change('save',settings=presets.resolved_settings(doc),prompt=dict(enabled=False,text='inattivo'))
                self.assertEqual(forward('Debug')['messages'][0]['content'],'OpenCode')
                auth.update({'X-Gufo-Remote':'1','X-Gufo-Project':'a'*64})
                body=forward('Debug')
                assert not body['cache_persist'] and not body['cache_capture']
                assert history.activity.rows[0].project=='a'*64
                history.forget('a'*64)
                assert all(row.project is None for row in history.activity.rows)
                manager.stop.assert_not_called()

    def test_script_supervision(self):
        import adaptive
        messages=[]
        def outcome(value):
            key=str(len(messages))
            messages.extend([dict(type='function_call',name='shell',arguments='{"command":"test"}',call_id=key),
                             dict(type='function_call_output',call_id=key,output=value)])
            return adaptive.tool_cycle(messages)
        tools=[dict(type='function',name='shell')]
        self.assertIn('verification script',adaptive.supervision(outcome('A'),tools))
        self.assertEqual(outcome('B')['state'],'script')
        for result in ('A','B')*8:
            self.assertEqual(outcome(result)['state'],'progress')
        for _ in range(3):loop=outcome('B')
        self.assertEqual(loop['state'],'stop')
        self.assertEqual(outcome('C')['state'],'progress')
        messages.append(dict(role='user',content='New task'))
        self.assertEqual(outcome('C')['state'],'clear')
        self.assertEqual(adaptive.supervision(adaptive.tool_cycle([]),[]),'')

    def test_prompt_limits(self):
        off=dict(enabled=False,text='old')
        on=dict(enabled=True,text='avoid repetition')
        self.assertEqual(system_prompts.instructions(dict(**off,negative=on)),
                         'Avoid the following behaviors and content:\navoid repetition')
        self.assertEqual(system_prompts.instructions(dict(**on,negative=off)),on['text'])
        for bad in [dict(enabled=True,text=' '),dict(enabled=False,text='x'*8001),None]:
            with self.assertRaises(ValueError):presets.checked_prompt(bad)
            with self.assertRaises(ValueError):presets.checked_prompt(dict(**off,negative=bad))

    def test_images(self):
        img=dict(type='image_url',image_url=dict(url='data:image/png;base64,abc'))
        body=dict(messages=[dict(role='user',content=[img])])
        system_prompts.inject(body,'messages','example')
        self.assertEqual(body['messages'][1]['content'],[img])
        self.assertEqual(body['messages'][0],dict(role='system',content='example'))

if __name__=='__main__':unittest.main()
