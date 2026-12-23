"""Prepare only the verified Multilingual Fix releases, without starting Gufo."""
import json, argparse, hashlib, os, shutil, subprocess, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root))
import launcher as app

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
    print('SHA-256 |',path.name,flush=True)
    with path.open('rb') as stream:
        if hashlib.file_digest(stream,'sha256').hexdigest() != expected:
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

def companion(folder,name):
    return next((d/name for d in (folder,legacy,library) if (d/name).is_file()),library/name)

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
    name,source_size,_,size,*_=variants[kind]
    candidates=[library/kind/name,legacy/name,library/name,directory/name]
    candidates.extend(sorted(directory.rglob(name)) if directory.is_dir() else [])
    return next((p for p in candidates if p.is_file() and p.stat().st_size in (source_size,size)),None)

def find_vision(kind,path,directory):
    projector=variants[kind][-2]
    if kind=='Uncensored':
        for parent in (library/kind,legacy):
            if (parent/vision_name).is_file():
                return verify(parent/vision_name,vision_hash)
    candidates=([path.parent/projector] if path else [])+[library/kind/projector,cache/projector,library/projector]
    if directory.is_dir():
        candidates.extend(sorted(directory.rglob(projector)))
    for p in dict.fromkeys(candidates):
        if p.is_file() and p.stat().st_size==sources[kind][-1]['size']:
            try:
                return verify(p,variants[kind][-1])
            except ValueError:
                print('Ignoring mismatched projector:',p)
    return fetch(sources[kind][-1])

def prepare(kind,path,directory):
    name,source_size,source_hash,size,digest,projector,phash=variants[kind]
    folder=library/kind
    target=folder/name
    if path and path.stat().st_size==size:
        model=verify(path,digest)
    elif path:
        verify(path,source_hash)
        cached=legacy/name
        if not target.exists() and cached.is_file():
            model=verify(cached,digest)
        else:
            model=materialize(target,size,digest,kind,path)
    else:
        sys.path.insert(0,str(root/'model-tools-evo2.2'))
        import multilingual
        items=sources[kind][:-1]+sources['Fix']
        needed=source_size+size+2500000000
        paths=[]
        for item in items:
            filename=item['url'].rsplit('/',1)[1]
            p=cache/filename
            matches=[p,library/filename]
            if directory.is_dir():
                matches.extend(directory.rglob(filename))
            local=next((x for x in matches if x.is_file() and x.stat().st_size==item['size']),None)
            paths.append(local)
            if not local:
                partial=p.with_suffix('.gguf.part')
                needed+=max(0,item['size']-(partial.stat().st_size if partial.exists() else 0))
        if shutil.disk_usage(library).free<needed:
            raise OSError(f'Allow {needed/1e9:.1f} GB free for {kind} including temporary files')
        files=[verify(p,item['sha']) if p else fetch(item) for p,item in zip(paths,items)]
        with tempfile.TemporaryDirectory(dir=library) as work:
            fixed=Path(work)/name
            multilingual.build(kind,files[:-1],files[-1],fixed)
            verify(fixed,source_hash)
            model=materialize(target,size,digest,kind,fixed)
    vision=find_vision(kind,path,directory)
    if kind=='Uncensored' and vision.name!=vision_name:
        vision=materialize(folder/vision_name,902822048,vision_hash,'Vision',vision)
    draft_file=companion(path.parent if path else model.parent,draft)
    draft_path=verify(draft_file,draft_hash) if draft_file.is_file() else fetch(
        dict(url=draft_url,size=240356608,sha=draft_hash))
    save(kind,model,draft_path,vision)


def save(kind,model,draft_path,vision):
    doc=app.presets.load_document(app.settings_file)
    key='qwen4-'+kind.lower()+'-q6'
    entry=next((x for x in doc['presets'] if x['id']==key),None)
    if entry is None:
        entry=dict(id=key,name='Qwen4 35B '+kind+' Q6_K',settings=dict(
            context=262144,max_tokens=-1,reasoning_budget=-1,preserve_thinking='off',
            served_model_name=key))
        doc['presets'].append(entry)
    entry['settings'].update(model_family='qwen4_35b_a3b',model=str(model),
        speculative='dflash2',dflash_model=str(draft_path),mmproj=str(vision))
    doc['selected_preset']=key
    doc['revision']+=1
    app.presets.save_document(app.settings_file,app.presets.validate_document(doc))
    print('Preset ready |',entry['name'],'| DFlash2 + Vision')
    app.refresh_profile()

def main():
    parser=argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group()
    group.add_argument('--model',type=Path)
    group.add_argument('--download',choices=['standard','uncensored','both'],type=str.lower)
    parser.add_argument('--directory',type=Path,default=Path.home()/'.lmstudio/models')
    args=parser.parse_args()
    if args.model:
        path=args.model.resolve(strict=True)
        for kind,(_,s,_,t,*_) in variants.items():
            if path.stat().st_size in (s,t):
                prepare(kind,path,args.directory.resolve())
                return
        raise ValueError('Unsupported GGUF size')
    directory=args.directory.resolve()
    rows=[(k,find_local(k,directory),directory) for k in variants]
    if args.download:
        for row in rows:
            if args.download in ('both',row[0].lower()):prepare(*row)
        return
    print('Qwen4 35B | Multilingual Fix + DFlash2 + Vision')
    for i,(kind,path,_) in enumerate(rows,1):
        info=f'local {path.stat().st_size/1e9:.2f} GB' if path else (
            f'Hugging Face {sum(x["size"] for x in sources[kind])/1e9:.2f} GB')
        print(f'{i:2}) {kind:10} Q6_K | {info}')
    print('Missing files download automatically. Allow 166 GB free per fresh setup.')
    while True:
        answer=input('Number / D 1 details / A both / Enter skip: ').strip().lower()
        if not answer:return
        if answer=='a':
            for row in rows:prepare(*row)
            return
        index=answer.removeprefix('d').strip()
        if index in ('1','2'):
            row=rows[int(index)-1]
            if answer.startswith('d'):
                print(row[1] or '\n'.join(x['url'] for x in sources[row[0]]))
            else:
                prepare(*row)
                return

if __name__=='__main__':
    try:main()
    except (ValueError,OSError,subprocess.CalledProcessError,EOFError) as error:
        sys.exit('Model preparation stopped: '+str(error))
