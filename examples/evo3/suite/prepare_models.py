"""Prepare only the verified Multilingual Fix releases, without starting Gufo."""
import model_library as ml
import json, argparse, hashlib, os, shutil, subprocess, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root))
sys.path.insert(0,str(root/'search-packages'))

legacy = Path(os.environ['LOCALAPPDATA'])/'Gufo-EVO-X2/download'
library = root/'models'
draft = 'Qwen4-35B-A3B-DFlash2-Q4_K_M.gguf'
draft_url = ('https://huggingface.co/gufo-org/Qwen4-35B-A3B-DFlash2-GGUF/'
             'resolve/66d7eb473e4a26ce6331e7cf78a2551b439e341a/'+draft)
draft_hash = 'a03cca1d7211e663fd032689fe8c128c7d7e8cb47f19632747875fa75cee0cac'
variants = {
    'Standard': ('Qwen4-35B-A3B-Multilingual-Fix-Q6_K.gguf',
                 51908696576, '0c898599a4d85a114bb7d5b86d8910a3bf8a53ff5a1fec1c45206dfff3ced6bc',
                 51452973888, '666b7189f2f5d9deef15a4a19de3f905747f55b38b079b69a4214784af6a7988',
                 'mmproj-Qwen4-35B-A3B-BF16.gguf',
                 'af28c20c2a8a0f2f1779f0bef109178724cac9c6c257e17d2e178c217c55e26a'),
    'Uncensored': ('Qwen4-35B-A3B-Uncensored-Multilingual-Fix-AD-Q6_K.gguf',
                   54618952000, '40e0325b0925d6a7ac7ed5a11d8ae19d21462301bd9894759c7cf2aa671dc66f',
                   54142177600, '88927d69e102cfbaa34acd4f0244dc9656d32df7f7bab4684f51a84d486e3aad',
                   'mmproj-Qwen4-35B-A3B-F16.gguf',
                   '2cbab98319622627295d8bc182e79e504e5417c868633119fe1c0037561f1855')
}
vision_name = 'mmproj-AtomicChat-Qwen4-BF16.gguf'
vision_hash = '06ed7d1198e9ab9d6dacbb87ef6c6a1a6076cba03e53602d69eca56213ef780a'
system = Path(os.environ['SystemRoot'])/'System32'

def verify(path, expected):
    if not ml.matches(path,path.stat().st_size,expected):
        raise ValueError(f'Unsupported or damaged file: {path}')
    return path

def materialize(target, size, digest, variant, source):
    if target.exists():
        return verify(target,digest)
    target.parent.mkdir(exist_ok=True,parents=True)
    if shutil.disk_usage(target.parent).free < size + 128*1024**2:
        raise OSError(f'Need {size/1e9+0.14:.2f} GB free for {target.name}')
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        out=Path(temp)/target.name
        subprocess.run([system/'WindowsPowerShell/v1.0/powershell.exe','-NoProfile',
                            '-ExecutionPolicy','Bypass','-File',root/'Convert-Qwen.ps1',
                            source,out,variant],check=True)
        verify(out,digest).rename(target)  # Windows refuses to replace an existing file
    return target

sources=json.loads((root/'huggingface.json').read_text('utf-8-sig'))
cache=library/'sources'

def fetch(item):
    url=item['url']
    if not url.startswith('https://huggingface.co/') or not url.endswith('.gguf'):
        raise ValueError('Invalid download URL')
    cache.mkdir(parents=True,exist_ok=True)
    target=cache/url.rsplit('/',1)[1]
    if target.exists():
        return verify(target,item['sha'])
    partial=target.with_suffix('.gguf.part')
    received=partial.stat().st_size if partial.exists() else 0
    size=item['size']
    if received>size:
        raise ValueError('Oversized partial file: '+str(partial))
    if received<size:
        if shutil.disk_usage(cache).free<size-received+128*1024**2:
            raise OSError('Insufficient disk space for '+target.name)
        print(f'Hugging Face | {target.name} | {(size-received)/1e9:.2f} GB',flush=True)
        subprocess.run([system/'curl.exe','-fL','--progress-bar','--retry','3',
                        '--proto','=https','--proto-redir','=https','-C','-',
                        '-o',partial,url],check=True)
    if partial.stat().st_size!=size:
        raise ValueError('Incomplete download. Run Models.cmd again.')
    try:
        verify(partial,item['sha'])
    except ValueError:
        partial.rename(partial.with_name(partial.name+'.bad-'+os.urandom(4).hex()))
        raise
    partial.rename(target)
    return target

def find_local(kind,directory):
    name,source_size,source_hash,size,digest,*_=variants[kind]
    files=ml.inventory(directory,library,root/'download',legacy)
    # A ready conversion takes precedence over its unconverted source.
    for length,expected in [(size,digest),(source_size,source_hash)]:
        path=ml.locate(files,dict(url=name,size=length,sha=expected))
        if path:return path
    return None

def find_vision(kind,path,directory):
    files=ml.inventory(directory,library,root/'download',legacy)
    if kind=='Uncensored':
        converted=ml.locate(files,dict(url=vision_name,size=902822048,sha=vision_hash))
        if converted:return converted
    item=sources[kind][-1]
    return ml.locate(files,item) or fetch(item)

def prepare(kind,path,directory):
    name,source_size,source_hash,size,digest,projector,phash=variants[kind]
    folder=library/kind
    target=folder/name
    if path and path.stat().st_size==size:
        model=verify(path,digest)
    elif path:
        verify(path,source_hash)
        model=materialize(target,size,digest,kind,path)
    else:
        import multilingual
        items=sources[kind][:-1]+sources['Fix']
        needed=source_size+size+2500000000
        paths=[]
        available=ml.inventory(directory,library,root/'download',legacy)
        for item in items:
            p=cache/item['url'].rsplit('/',1)[1]
            local=ml.locate(available,item)
            paths.append(local)
            if not local:
                partial=p.with_suffix('.gguf.part')
                needed+=max(0,item['size']-(partial.stat().st_size if partial.exists() else 0))
        if shutil.disk_usage(library).free<needed:
            raise OSError(f'Allow {needed/1e9:.1f} GB free for {kind} including temporary files')
        files=[]
        downloaded=[]
        for existing,item in zip(paths,items):
            if existing:
                files.append(existing)
                continue
            target_input=cache/item['url'].rsplit('/',1)[1]
            fresh=not target_input.exists()
            source=fetch(item)
            files.append(source)
            if fresh and source==target_input:
                downloaded.append((source,ml.fingerprint(source.stat())))
        with tempfile.TemporaryDirectory(dir=library) as work:
            fixed=Path(work)/name
            multilingual.build(kind,files[:-1],files[-1],fixed)
            verify(fixed,source_hash)
            model=materialize(target,size,digest,kind,fixed)
        # Only discard inputs downloaded by this preparation after the output passed SHA-256.
        for source,stamp in downloaded:
            if source.is_file() and not source.is_symlink() and source.resolve().is_relative_to(library.resolve()) and ml.fingerprint(source.stat())==stamp:
                source.unlink()
    vision=find_vision(kind,path,directory)
    if kind=='Uncensored' and vision.name!=vision_name:
        vision=materialize(folder/vision_name,902822048,vision_hash,'Vision',vision)
    item=dict(url=draft_url,size=240356608,sha=draft_hash)
    draft_path=ml.locate(ml.inventory(directory,library,root/'download',legacy),item) or fetch(item)
    return model,draft_path,vision
