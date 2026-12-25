"""A newly opened workspace is indexed even when the first file arrives later."""
import tempfile,sys,time,uuid
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'gui')]
import project_service as ps
import project_index as catalog

class Manager:
    def snapshot(self):return dict(state='ready',metrics=dict(requests_processing=1))
    def x3_requests(self):return 1
def wait(check):
    end=time.monotonic()+12
    while not check():
        if time.monotonic()>end:raise AssertionError(service.status())
        time.sleep(.1)
with tempfile.TemporaryDirectory(dir=ROOT/'reports',prefix="index-check-") as directory, \
        patch.object(ps,'checkpoint_ready',return_value=False), \
        patch.object(ps,'bank_active',return_value=False), \
        patch.object(ps,'x2_busy',return_value=False), \
        patch.object(catalog,'db_path',lambda p:Path(directory)/(p.name+'.sqlite')):
    parent=Path(directory)
    a=parent/'nuovo'/'progetto con spazi'
    b=parent/'secondo'
    service=ps.Service(Manager())
    service.prefs.update(auto=True,disabled=[])
    def open_project(path,**args):
        body=dict(root=str(path),action='open',lease=uuid.uuid4().hex)
        return body,service.lease(dict(body,**args))
    try:
        main,ok=open_project(a)
        assert ok['enabled'] and a.is_dir()
        wait(lambda:service.status()['projects'][0].get('chunks')==0)
        assert catalog.db_path(a).exists()
        (a/'demo.ts').write_text('export const indexCheck = 137','utf8')
        wait(lambda:service.status()['projects'][0].get('chunks')==1)
        second,_=open_project(b)
        assert service.status()['current']==str(b)
        service.lease(main)
        assert service.status()['current']==str(b)
        service.lease(dict(main,focus=True))
        assert service.status()['current']==str(a)
        for bad in [parent/'.keys'/ 'secret',parent/'..'/'outside','relative',ROOT/'cache'/'forbidden']:
            try:open_project(bad)
            except (OSError,ValueError):continue
            raise AssertionError('Invalid path accepted')
        blocked=parent/'excluded'
        service.prefs['disabled']=[str(blocked)]
        assert not open_project(blocked)[1]['enabled'] and not blocked.exists()
        assert not open_project(parent/'removed',create=False)[1]['enabled']
        service.close()
        assert not open_project(parent/'paused')[1]['enabled'] and not (parent/'paused').exists()
    finally:service.shutdown()
print("OK · auto-create, empty catalog, first write, focus, exclusions and pause")
