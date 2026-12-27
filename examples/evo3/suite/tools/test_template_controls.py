"""Template control regression tests. No active launcher or inference process."""
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root),str(root/'gui')]
import presets,adaptive,recovery
from api_activity import Call, Activity

class TestControls(unittest.TestCase):
    def test_isolation_and_roundtrip(self):
        doc=presets.new_document(dict(model=str(Path(__file__).resolve()),served_model_name='demo'))
        v=presets.resolved_settings(doc)
        overrides=dict(presets.CONTROL_DEFAULTS,script_hint=False,attempts=1,npu_required=False,page_lines=220)
        def apply(action,**args):
            nonlocal doc
            doc=presets.change_preset(doc,dict(action=action,id=doc['selected_preset'],revision=doc['revision'],settings=presets.resolved_settings(doc),**args))
        apply('save',controls=overrides)
        apply('create',name='copy',controls=overrides)
        apply('save',controls=dict(overrides,attempts=2,script_hint=True))
        self.assertEqual(doc['presets'][0]['controls'],overrides)
        self.assertEqual(doc['presets'][1]['controls']['attempts'],2)
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.json'
            presets.save_document(path,doc)
            self.assertEqual(doc,presets.load_document(path))
        more=presets.import_presets(doc,dict(data=presets.export_presets(doc),revision=doc['revision']))
        self.assertEqual(more['presets'][-2]['controls'],overrides)
        self.assertEqual(more['presets'][-1]['controls']['attempts'],2)
        self.assertEqual(more['presets'][:2],doc['presets'])
        for bad in (dict(attempts=4),dict(attempts=True),dict(recover=1),dict(other=False)):
            with self.assertRaises(ValueError):presets.checked_controls(bad)

    def test_client_and_prompts(self):
        policy=presets.client_controls(dict(script_hint=False,page_lines=420))
        self.assertNotIn('script_hint',policy)
        self.assertEqual(policy['page_lines'],420)
        self.assertFalse(adaptive.supervision(dict(state='clear'),[dict(name='shell')],dict(script_hint=False)))
        capture=Activity()
        call=capture.start('/chat/completions','POST')
        call.template_id='alpha'
        original=dict(messages=[dict(role=r,content=r) for r in ('system','user','tool','developer')])
        call.capture_instructions(original)
        self.assertEqual(capture.system_history('alpha')['rows'],[])
        call.controls={'inspect_prompt':True}
        call.capture_instructions(original)
        call.capture_instructions(recovery.prepare(original,1,''),1)
        self.assertEqual(capture.system_history('beta',call.id)['rows'],[])
        items=capture.system_history('alpha',call.id)['requests']
        self.assertEqual(items[0]['parts'],[original['messages'][i] for i in [0,3]])
        self.assertIn(recovery.STEPS[0],items[1]['parts'][0]['content'])
        self.assertNotIn('parts',capture.get()['rows'][0])

    def test_channels(self):
        words=' '.join('word'+str(i) for i in range(16))+' '
        c=Call('/v1/chat/completions','POST')
        c.loop_info={}
        c.controls=dict(text_loop=False,stream_cycles=5)
        c.scan('text',words*6)
        c.scan('reasoning',words*4)
        self.assertIsNone(c.repeated)
        c.scan('reasoning',words)
        self.assertEqual(c.repeated['cycles'],5)
        self.assertEqual(c.repeated['state'],'reasoning')

if __name__=='__main__':unittest.main()
