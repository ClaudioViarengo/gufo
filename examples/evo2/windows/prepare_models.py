"""Prepare only the verified Multilingual Fix releases, without starting Gufo."""
import argparse, hashlib, os, shutil, subprocess, sys, tempfile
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

def materialize(target, size, digest, variant=None, source=None):
    if target.exists():
        return verify(target,digest)
    target.parent.mkdir(exist_ok=True,parents=True)
    if shutil.disk_usage(target.parent).free < size + 128*1024**2:
        raise OSError(f'Need {size/1e9+0.14:.2f} GB free for {target.name}')
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        out=Path(temp)/target.name
        if source:
            subprocess.run([system/'WindowsPowerShell/v1.0/powershell.exe','-NoProfile',
                            '-ExecutionPolicy','Bypass','-File',root/'Convert-Qwen.ps1',
                            source,out,variant],check=True)
        else:
            subprocess.run([system/'curl.exe','-fLsS','--retry','3','--proto','=https',
                            '--proto-redir','=https','-o',out,draft_url],check=True)
        verify(out,digest).rename(target)  # Windows refuses to replace an existing file
    return target

def companion(folder,name):
    return next((d/name for d in (folder,legacy,library) if (d/name).is_file()),library/name)

def prepare(kind,path):
    name,source_size,source_hash,size,digest,projector,phash=variants[kind]
    folder=library/kind
    target=folder/name
    if path.stat().st_size==size:
        model=verify(path,digest)
    elif path.stat().st_size==source_size:
        verify(path,source_hash)
        cached=legacy/name
        if not target.exists() and cached.is_file():
            model=verify(cached,digest)
        else:
            model=materialize(target,size,digest,kind,path)
    else:
        raise ValueError('Unsupported file size: '+str(path))
    draft_path=materialize(companion(path.parent,draft),240356608,draft_hash)
    vision=path.parent/projector
    if kind=='Uncensored' and (folder/vision_name).exists():
        vision=verify(folder/vision_name,vision_hash)
    elif vision.is_file():
        verify(vision,phash)
        if kind=='Uncensored':
            vision=materialize(folder/vision_name,902822048,vision_hash,'Vision',vision)
    elif kind=='Uncensored' and (legacy/vision_name).is_file():
        vision=verify(legacy/vision_name,vision_hash)
    else:
        raise ValueError('Missing matching Vision file: '+str(vision)+
                         '. Place it beside the selected model and retry Models.cmd.')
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
    parser.add_argument('--model',type=Path)
    parser.add_argument('--directory',type=Path,default=Path.home()/'.lmstudio/models')
    args=parser.parse_args()
    if args.model:
        path=args.model.resolve(strict=True)
        for kind,(_,s,_,t,*_) in variants.items():
            if path.stat().st_size in (s,t):
                prepare(kind,path)
                return
        raise ValueError('Unsupported GGUF size')
    candidates=[]
    for kind,(name,*_) in variants.items():
        paths=sorted(args.directory.resolve().rglob(name))
        if not paths:
            paths=[d/name for d in (library/kind,legacy) if (d/name).is_file()]
        candidates.extend((kind,path) for path in paths)
    if not candidates:
        print('No supported Qwen4 Q6_K found. Run Models.cmd later.')
        return
    print('Qwen4 35B | DFlash2 + Vision | Allow 56 GB free per new copy')
    for i,(kind,path) in enumerate(candidates,1):
        print(f'{i:2}) {kind:10} Q6_K  {path.stat().st_size/1e9:5.2f} GB')
    while True:
        answer=input('Number / D 1 details / A all / Enter skip: ').strip().lower()
        if not answer:return
        if answer=='a':
            for row in candidates:prepare(*row)
            return
        index=answer.removeprefix('d').strip()
        if index.isdecimal() and 1<=int(index)<=len(candidates):
            row=candidates[int(index)-1]
            if answer.startswith('d'):print(row[1])
            else:
                prepare(*row)
                return

if __name__=='__main__':
    try:main()
    except (ValueError,OSError,subprocess.CalledProcessError,EOFError) as error:
        sys.exit('Model preparation stopped: '+str(error))
