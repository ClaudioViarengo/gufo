"""Integration checks with a simulated Studio queue. No chat requests or real queue changes."""
import sys,tempfile,time,uuid,contextlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'gui')]
import hybrid as h
import project_service as ps
import project_index as catalog
import semantic
import evo_bench

class Manager:
    measuring=False
    def snapshot(self):
        return {'state':'ready','metrics':{'requests_processing':1,'requests_deferred':3}}
    def x3_bench(self):return self.measuring
    def x3_requests(self):return 4

def wait_for(predicate,seconds=25):
    deadline=time.monotonic()+seconds
    while not predicate():
        if time.monotonic()>deadline:raise TimeoutError(service.status())
        time.sleep(.04)

def request(label):
    start=time.monotonic()
    hits=service.prefetch('cameraThresholdValue' if label in ('NPU with four simulated chat requests','warm NPU','after edit') else 'cameraThresholdValue '+label,str(project),lease)
    ms=round((time.monotonic()-start)*1000,1)
    print(label,'ms',ms,'hits',len(hits),flush=True)
    return hits,ms

def simulated(directory):
    return original(directory)
with tempfile.TemporaryDirectory(dir=ROOT/'reports',prefix='test-npu-') as name,contextlib.ExitStack() as stack:
    temp=Path(name)
    project=temp/'GUFO-Produzione-isolated/Studio/prove/T-123456abcdef/progetto'
    project.mkdir(parents=True)
    state=project.parents[2]/'stato.json'
    manager=Manager()
    original=ps.bank_active
    for status in ('coda','avvio','attivo'):
        h.write(state,dict(jobs=[dict(state=status,engine='Gufo')]))
        assert original(temp)
    lease=uuid.uuid4().hex
    stack.enter_context(patch.object(ps,'bank_active',lambda:simulated(temp)))
    stack.enter_context(patch.object(catalog,'db_path',lambda _:temp/'isolated.sqlite'))
    service=ps.Service(manager)
    stack.callback(service.shutdown)
    service.prefs=dict(service.prefs,auto=True,prefetch=True,disabled=[])
    service.lease(dict(action='open',root=str(project),lease=lease))
    hits,ms=request('empty')
    assert not hits and ms<500
    wait_for(lambda:service.status()['projects'][0].get('chunks')==0)
    assert service.status()['bank'] and not service.busy()
    hits,ms=request('no files')
    assert not hits and ms<500
    if '--npu' in sys.argv:
        assert not ps.listening(semantic.PORT)
        (project/'demo.ts').write_text('export const cameraThresholdValue = 179;','utf8')
        wait_for(lambda:service.status()['projects'][0].get('vectors')==1 and not service.io.locked())
        print('Ready',service.encoder.running(),service.busy(foreground=True),service.status()['projects'][0]['message'])
        assert service.encoder.ready.is_set()
        hits,ms=request('NPU with four simulated chat requests')
        assert hits and '179' in hits[0]['text'] and service.last_search['npu'] and service.last_search['faiss']
        hits,ms=request('warm NPU')
        assert hits and service.last_search['cached'] and not service.last_search['npu']
        direct=service.retrieve('cameraThresholdValue',str(project),lease)
        assert direct['source']=='npu' and direct['results'][0]['line']==1 and direct['results'][0]['limit']==1
        assert service.last_search['kind']=='tool'
        (project/'demo.ts').write_text('export const cameraThresholdValue = 486;','utf8')
        assert all('179' not in x['text'] for x in service.prefetch('cameraThresholdValue',str(project),lease))
        wait_for(lambda:not service.projects[project].dirty and service.status()['projects'][0].get('vectors')==1 and not service.io.locked())
        hits,ms=request('after edit')
        assert hits and not service.last_search['cached'] and '486' in hits[0]['text']
        with service.io:
            hits,ms=request('busy encoder')
            assert hits and ms<500 and not service.last_search['npu']
            service.encoder.ready.clear()
            hits,ms=request('encoder warming up')
            assert hits and ms<500 and not service.last_search['npu']
            service.encoder.ready.set()
        with patch.object(evo_bench,'ram',lambda:{'avail':1}):
            assert 'memoria' in service.busy()
            hits,ms=request('low memory')
            assert hits and ms<500 and not service.last_search['npu']
    with ThreadPoolExecutor(max_workers=5) as pool:
        assert not any(pool.map(lambda i:service.measuring(),range(200)))
    manager.measuring=True
    assert 'benchmark' in service.busy()
    hits,ms=request('native benchmark')
    assert not hits and ms<500
    manager.measuring=False
    h.write(state,dict(jobs=[dict(state='fermato')]))
    service.next_check=0
    assert not original(temp)
    assert not service.busy(), 'OpenCode lease is active'
    service.lease(dict(action='close',lease=lease))
    assert service.busy()=='Pausa durante la generazione'
    print('OK')
