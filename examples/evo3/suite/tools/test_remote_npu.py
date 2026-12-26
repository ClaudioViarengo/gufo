from pathlib import Path
import sys
import tempfile
import uuid
from types import SimpleNamespace
from unittest.mock import patch

root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root),str(root/'gui'),str(root/'search-packages')]
import lan
from lan import ps,h


def exercise(remote,folder):
    project=folder/'workspaces'
    base=project/'approved'
    child=base/'src'/'nested'
    child.mkdir(parents=True)
    (base/'.gitignore').write_text('src/nested/private.js\nignored/\n')
    (child/'private.js').write_text('const privateTest = 13')
    (child/'game.js').write_text('function drawSnake(){return "green"}')
    other=folder/'approved-copy'
    other.mkdir()
    disabled=base/'disabled'
    (disabled/'child').mkdir(parents=True)
    h.write(folder/'progetto.json',dict(auto=True,prefetch=True,disabled=[str(disabled)],
            root='',max_files=1500,max_chunks=5000,top_k=5))
    with patch.object(h,'ROOT',folder),patch.object(ps,'OPTIONS',folder/'progetto.json'),patch.object(ps.catalog,'client_roots',(base,)):
        service=lan.ClientIndex(SimpleNamespace(roots=(base,),automatic=True,automatic_roots=set()),encoder=lan.RemoteEncoder(remote))
        try:
            assert service.allowed(base) and service.allowed(child)
            for path in (other,project,disabled/'child',base/'node_modules',base/'ignored'/'test'):
                assert not service.lease(dict(root=str(path),lease=uuid.uuid4().hex,action='open'))['enabled'],path
            assert not (base/'ignored').exists()
            auto=dict(root=str(other),lease=uuid.uuid4().hex)
            assert not service.lease(dict(auto,action='open'))['enabled']
            assert service.lease(dict(auto,action='open',gufo=True))['enabled']
            assert service.allowed(other) and not service.allowed(project)
            assert not service.lease(dict(root=str(disabled/'child'),lease=uuid.uuid4().hex,action='open',gufo=True))['enabled']
            service.lease(dict(auto,action='close'))
            service.reconcile()
            assert not service.allowed(other)
            lease=dict(root=str(child),lease=uuid.uuid4().hex)
            assert service.lease(dict(lease,action='open'))['enabled']
            for flags in ({'guard':True},{},{'prefetch':True}):
                answer=service.lookup(dict(lease,query='drawSnake',**flags))
                assert answer['source']=='npu' and answer['faiss']==1,answer
                assert {r['path'] for r in answer['results']}=={'game.js'}
            with patch.object(service.hot,'find',side_effect=ImportError('FAISS unavailable')):
                result=service.lookup(dict(lease,query='drawSnake'))
                assert result['source']=='npu' and result['exact']==1 and not result['faiss'],result
                assert result['results'][0]['path']=='game.js'
            empty=base/'empty'
            empty.mkdir()
            empty_request=dict(root=str(empty),lease=uuid.uuid4().hex)
            assert service.lease(dict(empty_request,action='open'))['enabled']
            result=service.lookup(dict(empty_request,query='project overview'))
            assert result['source']=='npu' and result['empty_index'] and not result['results'],result
            with patch.object(service.encoder,'embed',side_effect=TimeoutError()):
                failed=service.lookup(dict(empty_request,query='project overview'))
                assert failed.get('reason')=='embedding_failed' and not failed['npu'],failed
            service.lease(dict(lease,action='close'))
            assert not service.lookup(dict(lease,query='drawSnake'))['npu']
        finally:
            service.shutdown()


if __name__=='__main__':
    seen=[]
    def request(path,data,timeout):
        seen.append(data['trigger'])
        return dict(revision=lan.semantic.REVISION,vectors=[[1.0]+[0.]*(lan.semantic.DIM-1) for t in data['input']])
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp:
        exercise(SimpleNamespace(request=request),Path(tmp))
    assert seen==['index','guard','tool','prefetch','tool','tool'],seen
    print('PASS nested root, exclusions, inherited gitignore, lease expiry and remote triggers')
