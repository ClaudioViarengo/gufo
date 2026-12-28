"""Offline checks for independent template controls and legacy preset loading."""
import sys
import tempfile
import unittest
from pathlib import Path

root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root),str(root/'gui'),str(root/'search-packages')]
import command
import presets
import settings


class MemoryTests(unittest.TestCase):
    def test_loop_compatibility(self):
        self.assertEqual(self.values['loop_transformer'], 'off')
        for loop in ('light', 'balanced', 'deep', 'adaptive'):
            row = self.values | dict(loop_transformer=loop, speculative='dflash2')
            self.assertEqual(settings.validate_settings(row)['loop_transformer'], loop)
            for override in (dict(sessions=2), dict(model_family='generic'),
                             dict(speculative='mtp'), dict(loop_transformer='unknown')):
                with self.assertRaises(ValueError):
                    settings.validate_settings(row | override)

    def setUp(self):
        self.values=settings.validate_settings(dict(model_family='qwen4_35b_a3b',
            context=400000,model=str(root/'test.gguf'),sessions=1,cache_disk=True,
            cache_disk_dir=str(root/'test-cache'),served_model_name='demo'))

    def test_default_and_independent_flags(self):
        self.assertFalse(self.values['kv_offload'] or self.values['kv_q8'] or self.values['dynamic_memory'])
        for offload in (False,True):
            for dynamic in (False,True):
                v=self.values|dict(kv_offload=offload,dynamic_memory=dynamic)
                cmd=command.build_command(v)
                self.assertEqual('--cache-disk' in cmd,not offload)
                self.assertEqual('--cache-ram-reserve-bytes' in cmd,dynamic)
                self.assertEqual(cmd[cmd.index('--context')+1],'400000')
                if dynamic:self.assertEqual(cmd[cmd.index('--cache-ram-reserve-bytes')+1],str(6<<30))
                if offload or dynamic:
                    self.assertEqual(cmd[cmd.index('--cache-ram-bytes')+1],'off' if offload else str(4<<30))

    def test_weight_policy(self):
        for ctx in (260000,400000,400001,500000,600000):
            v=settings.validate_settings(self.values|dict(weight_offload=True,context=ctx))
            self.assertTrue(settings.dynamic_experts(v))
            self.assertFalse(v['kv_q8'] or v['kv_offload'])
            self.assertNotIn('--cache-disk',command.build_command(v))
            self.assertFalse(settings.dynamic_experts(v|dict(weight_offload=False)))
            self.assertFalse(settings.dynamic_experts(v|dict(kv_q8=True)))
        with self.assertRaises(ValueError):
            settings.validate_settings(self.values|dict(weight_offload=True,sessions=2))

    def test_long_context_expert_policy(self):
        from launcher_process import dynamic_expert_environment
        for context in (8192, 260000, 500000, 516096, 516097, 600000, 600001,
                        800000, 900000, 1000000):
            values = settings.validate_settings(self.values | dict(
                context=context, weight_offload=True, kv_offload=False))
            args = command.build_command(values)
            case = int(args[args.index("--context") + 1])
            self.assertEqual(case, context)
            env = dynamic_expert_environment(case)
            self.assertEqual(env["GUFO_DYNAMIC_EXPERTS"], "1")
            self.assertEqual(env["GUFO_EXPERT_LAYERS"],
                             "17" if context > 600000 else "9")
            self.assertEqual(env.get("GUFO_EXPERT_GPU_ROWS"),
                             "516096" if context > 516096 else None)
            self.assertNotIn("GUFO_KV_OFFLOAD_DIR", env)
            self.assertNotIn("GUFO_KV_Q8", env)

    def test_runtime_experts(self):
        from io import StringIO
        from types import SimpleNamespace
        from launcher_process import ProcessManager
        manager = ProcessManager()
        manager.dynamic_experts = True
        def emit(text):
            child = SimpleNamespace(stdout=StringIO(text), pid=42, poll=lambda: None)
            manager.process = child
            manager._read_output(child)
            return manager.snapshot()
        state = emit("[experts] layers=0 tokens=0 kv_rows=0 freed_bytes=0\n"
                     "[kv] plan=resident gpu_tokens=600000 context=600000\n")
        self.assertEqual(state["kv_gpu_rows"], 0)
        state = emit("[experts] layers=3 tokens=400100 kv_rows=430000 freed_bytes=1321205760 fetched=120 evicted=120 hits=60\n")
        self.assertEqual(state["expert_layers"], 3)
        self.assertEqual(state["expert_stats"]["evicted"], 120)
        self.assertEqual(state["kv_gpu_rows"], 430000)
        state = emit("[expert_cache] fetched=125 evicted=125 hits=72 predicted=8 useful=6 dma=320\n")
        self.assertEqual(state["expert_stats"]["predicted"], 8)
        self.assertEqual(state["expert_stats"]["useful"], 6)
        self.assertEqual(state["expert_stats"]["dma"], 320)
        self.assertEqual(state["expert_stats"]["hits"], 72)
        self.assertEqual(state["kv_gpu_rows"], 430000)
        state = emit("[experts] layers=0 tokens=4096 kv_rows=32768 freed_bytes=0\n")
        self.assertEqual(state["expert_layers"], 0)
        self.assertEqual(state["expert_stats"]["freed_bytes"], 0)

    def test_legacy_and_roundtrip(self):
        d=presets.new_document(self.values)
        old=d['presets'][0]['settings']
        for k in ('weight_offload','kv_offload','kv_q8','dynamic_memory','memory_reserve_gib'):old.pop(k)
        doc=presets.validate_document(d)
        self.assertFalse(presets.resolved_settings(doc)['kv_offload'])
        edited=presets.change_preset(doc,dict(action='create',name='Offload',
            revision=doc['revision'],settings=self.values|dict(kv_offload=True,dynamic_memory=True,memory_reserve_gib=7)))
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'launcher.json'
            presets.save_document(p,edited)
            a,b=presets.load_document(p)['presets']
            self.assertFalse(a['settings']['kv_offload'])
            self.assertTrue(b['settings']['kv_offload'] and b['settings']['dynamic_memory'])
            self.assertEqual(b['settings']['memory_reserve_gib'],7)

    def test_q8_independent(self):
        for offload in (False,True):
            v=self.values|dict(kv_q8=True,kv_offload=offload)
            doc=presets.new_document(v)
            saved=presets.resolved_settings(doc)
            self.assertTrue(saved['kv_q8'])
            self.assertEqual(saved['kv_offload'],offload)
            cmd=command.build_command(saved)
            self.assertNotIn('--cache-disk',cmd)
            self.assertEqual(cmd[cmd.index('--cache-ram-bytes')+1],'off')
        for bad in (dict(sessions=2),dict(model_family='inkling_2_mini'),dict(context=0)):
            with self.assertRaises(ValueError):
                settings.validate_settings(self.values|dict(kv_q8=True)|bad)

    def test_rejections(self):
        for bad in (dict(sessions=2),dict(context=0),dict(model_family='inkling_2_mini'),
                    dict(memory_reserve_gib=0),dict(dynamic_memory='true')):
            with self.assertRaises(ValueError):
                settings.validate_settings(self.values|dict(kv_offload=True)|bad)

if __name__=='__main__':unittest.main()
