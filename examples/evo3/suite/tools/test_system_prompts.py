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
            gui.extensions['x3_index']=Mock(history=history)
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
            change('create',name='Sviluppo web',settings=settings,prompt=dict(enabled=True,text='Seconda regola'))
            key=doc['presets'][-1]['settings']['served_model_name']
            self.assertTrue(key.startswith('template-'))
            self.assertNotIn('regola',cl.get('/api/settings',headers=local).text)
            self.assertNotIn('regola',cl.get('/api/presets/export',headers=local).text)
            self.assertIn('regola',cl.get('/api/presets/export',headers=headers).text)
            remote=lan.catalog()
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

    def test_images(self):
        img=dict(type='image_url',image_url=dict(url='data:image/png;base64,abc'))
        body=dict(messages=[dict(role='user',content=[img])])
        system_prompts.inject(body,'messages','example')
        self.assertEqual(body['messages'][1]['content'],[img])
        self.assertEqual(body['messages'][0],dict(role='system',content='example'))

if __name__=='__main__':unittest.main()
