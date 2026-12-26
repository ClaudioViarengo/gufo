"""Exercise project removal and expiry only against disposable fixtures."""
from pathlib import Path
from unittest.mock import patch,Mock
import sys,tempfile,os,time,threading
from types import SimpleNamespace
root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root),str(root/'gui'),str(root/'search-packages'),str(root/'tls-packages')]
import lan,retention as rt,api_activity as aa
from project_service import RemoteStats

with tempfile.TemporaryDirectory() as temp:
    d=Path(temp)
    old=d/'old'/'web'
    new=d/'new'/'web'
    old.mkdir(parents=True)
    new.mkdir(parents=True)
    source=old/'code.py'
    source.write_text('keep')
    stats=RemoteStats()
    history=rt.History(stats)
    history.activity=aa.Activity()
    with patch.object(lan,'ROOT',d),patch.object(lan,'PAIR',d/'pair.json'),patch.object(lan,'PORT',0):
        pair=lan.pair('127.0.0.1')
        server=lan.serve(SimpleNamespace(history=history),lambda:{},'test')
        lan.PORT=server.server_port
        try:
            remote=lan.Remote(pair)
            registry=rt.ClientProjects(d/'ids.json',remote)
            registry.reconcile({'a':old.parent,'b':new})
            a,b=registry.key(old),registry.key(new)
            assert a!=b and a!=rt.ClientProjects(d/'other.json',remote).key(old)
            for key in [a,b]:
                history.touch(key)
                row=history.activity.start('/chat/completions','POST')
                row.project=key
                row.text('private')
                stats.record('127.0.0.1','tool',1,.01,True,key)
            registry.reconcile({'a':old.parent,'b':new})
            registry.reconcile({'b':new})
            registry.reconcile(None)
            registry.reconcile({'b':new})
            assert not registry.data['pending']
            registry.reconcile({'b':new})
            assert registry.data['pending']==[a]
            with patch.object(remote,'request',side_effect=OSError('offline')):
                try:registry.flush()
                except OSError:pass
            again=rt.ClientProjects(d/'ids.json',remote)
            assert again.retired(old) and again.key(old) is None
            again.flush()
            assert not again.data['pending'] and set(history.seen)=={b}
            assert [r.project for r in history.activity.rows]==[b]
            assert len(stats.snapshot()['recent'])==1 and b not in str(stats.snapshot())
            assert source.read_text()=='keep'
            remote.request(rt.FORGET,dict(project=a))
            try:remote.request(rt.FORGET,dict(project='../escape'))
            except RuntimeError as err:assert '400' in str(err)
            else:raise AssertionError()
            last=history.seen[b]
            history.touch(b,False)
            history.sweep(last+rt.TTL)
            assert b in history.seen
            history.sweep(last+rt.TTL+1)
            assert not history.seen and not history.activity.rows and not stats.snapshot()['recent']
        finally:
            server.shutdown()
            server.server_close()
    cache=d/'cache'
    cache.mkdir()
    x=cache/('1'*64+'.hybrid.sqlite')
    y=cache/('2'*64+'.hybrid.sqlite')
    untouched=cache/'unrelated.sqlite'
    for f in (x,y,untouched,Path(str(x)+'-wal')):f.write_bytes(b'fixture')
    age=rt.IndexAge(cache)
    age.sweep(time.time(),set())
    marker=x.with_suffix('.queried')
    now=marker.stat().st_mtime
    age.sweep(now+rt.TTL,set())
    assert x.exists()
    os.utime(y.with_suffix('.queried'),(now+50,now+50))
    age.sweep(now+rt.TTL+1,{x.name})
    assert x.exists()
    age.sweep(now+rt.TTL+2,set())
    assert not x.exists() and not Path(str(x)+'-wal').exists()
    assert y.exists() and untouched.exists() and source.is_file()
    print('PASS: archived snapshot, deletion, TLS retry, client isolation, 14-day boundary, busy indexes and unrelated files')
