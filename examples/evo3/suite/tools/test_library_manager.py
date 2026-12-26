"""Offline and non-destructive library tests. Only synthetic files in a temporary directory."""
import hashlib,io,os,sys,tempfile
from pathlib import Path
from unittest.mock import patch
src=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(src))
import library_manager as lib, transfers as tr, model_library as ml

with tempfile.TemporaryDirectory() as d:
    root=Path(d).resolve()
    ml.ROOT=root
    external=root/'lm'
    os.environ['GUFO_LM_MODELS']=str(external)
    external.mkdir()
    folder=root/'models'/'demo'
    folder.mkdir(parents=True)
    data=b'GGUF'+b'abcd'*4096
    def asset(name):
        return dict(url='https://huggingface.co/test/project/resolve/tag/'+name,size=len(data),sha=hashlib.sha256(data).hexdigest())
    a=folder/'demo.gguf'
    shared=folder/'draft.gguf'
    vision=external/'mmproj.gguf'
    other=external/'other.gguf'
    for f in (a,shared,vision,other):f.write_bytes(data)
    item=dict(model='demo',recipe=None,files=[asset(f.name) for f in (a,shared,vision)])
    def row(name,p):
        return dict(name=name,settings=dict(model=str(p),served_model_name=name,dflash_model=str(shared),mmproj=str(vision)))
    doc=dict(presets=[row('demo',a),row('template-2',a),row('other',other)])
    view=lib.describe(root,doc,'demo',item,[dict(model='template-2',rows=[dict(decode=45)])])
    assert view['reclaim']==len(data) and view['local']==len(data)*2 and view['external']==len(data)
    assert view['benchmark']['rows'][0]['decode']==45 and len(view['templates'])==2
    alias=external/'linked.gguf'
    alias.hardlink_to(a)
    assert not lib.components(root,doc,'demo',item)[2]
    alias.unlink()
    a.write_bytes(b'GGUF'+b'x'*(len(data)-4))
    try:lib.remove(root,doc,'demo',item)
    except ValueError:pass
    else:raise AssertionError('modified asset accepted')
    assert a.is_file()
    a.write_bytes(data)
    lib.remove(root,doc,'demo',item)
    assert not a.exists() and shared.exists() and vision.exists() and other.exists()
    assert len(doc['presets'])==3
    part=folder/'item.part'
    class Reply(io.BytesIO):
        status=200
        url='https://huggingface.co/test'
        headers={}
        def read(self,n):
            if self.status==200:
                tr.pause()
                return super().read(27)
            return super().read(n)
    with patch('urllib.request.urlopen',return_value=Reply(data)):
        try:tr.download(Reply.url,part,len(data))
        except tr.Paused:pass
        else:raise AssertionError('did not pause')
    assert part.read_bytes()==data[:27]
    with patch('urllib.request.urlopen',return_value=Reply(data)):
        try:tr.download(Reply.url,part,len(data))
        except ValueError:pass
        else:raise AssertionError('invalid range accepted')
    resumed=Reply(data[27:]);resumed.status=206
    resumed.headers={'Content-Range':f'bytes 27-{len(data)-1}/{len(data)}'}
    with patch('urllib.request.urlopen',return_value=resumed) as req:
        tr.download(Reply.url,part,len(data))
        assert req.call_args.args[0].get_header('Range')=='bytes=27-'
    assert part.read_bytes()==data and tr.status() is None
    print('PASS storage, templates, benchmark, external, shared, links, SHA-256, pause and range resume')
