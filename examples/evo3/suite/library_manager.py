"""Catalog accounting and removal of verified, unshared Gufo components."""
import json,shutil,time,urllib.request,re
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import model_library as ml

def read(path,default):
    try:return json.loads(path.read_bytes())
    except (ValueError,OSError):return default

def files(v):
    for k in ('model','dflash_model','mmproj','mtp_model','dspark_model'):
        if not v.get(k):continue
        p=Path(v[k])
        if p.is_file():yield p
        if k=='model' and p.name.endswith('-00001-of-00002.gguf'):
            q=p.with_name(p.name.replace('-00001-of-','-00002-of-'))
            if q.is_file():yield q

def owned(root,p):
    try:
        return (p.is_absolute() and p.resolve()==p and p.is_relative_to(root/'models')
                and not p.is_relative_to(ml.lm_root()) and p.is_file() and p.stat().st_nlink==1)
    except OSError:return False

def expected(item):
    import prepare_models as pm
    result={(f['url'].split('/')[-1],f['size']):f['sha'] for f in item['files']}
    if item['recipe']:
        name,_,_,size,digest,*_=pm.variants[item['recipe']]
        result[name,size]=digest
        if item['recipe']=='Uncensored':result[pm.vision_name,902822048]=pm.vision_hash
    return result

def group(doc,item):
    rows=doc['presets']
    base=next((r for r in rows if r['settings']['served_model_name']==item['model']),None)
    if not base or not base['settings']['model']:return []
    return [r for r in rows if Path(r['settings']['model'])==Path(base['settings']['model'])]

def components(root,doc,key,item):
    rows=group(doc,item)
    refs={p for row in doc['presets'] if row not in rows for p in files(row['settings'])}
    assets={p for row in rows for p in files(row['settings'])}
    specs=expected(item)
    exclusive={}
    for p in assets-refs:
        if not owned(root,p):continue
        rel=p.relative_to(root/'models')
        if len(rel.parts)>2 or (len(rel.parts)==2 and rel.parts[0].lower() not in (key,'sources')):continue
        digest=specs.get((p.name,p.stat().st_size))
        if digest:exclusive[p]=digest
    return rows,assets,exclusive

def remove(root,doc,key,item):
    rows,assets,plan=components(root,doc,key,item)
    if not plan:raise ValueError('No exclusive Gufo components')
    for p,digest in plan.items():
        if not ml.matches(p,p.stat().st_size,digest):
            raise ValueError('Unrecognized file preserved')
    if components(root,doc,key,item)[2]!=plan:raise ValueError('Library changed')
    for p,digest in plan.items():
        if not owned(root,p) or not ml.matches(p,p.stat().st_size,digest):raise ValueError('File changed')
        p.unlink()

def unique_size(paths):
    sizes={}
    for p in paths:
        try:
            st=p.stat()
            sizes[st.st_dev,st.st_ino]=st.st_size
        except OSError:pass
    return sum(sizes.values())

def describe(root,doc,key,item,history):
    rows,assets,plan=components(root,doc,key,item)
    names={row['settings']['served_model_name'] for row in rows}
    local={p for p in assets if owned(root,p)}
    labels={item["model"]+".gguf","mmproj-AtomicChat-Qwen4-BF16.gguf"}
    def origin(p):
        if p.is_relative_to(ml.lm_root()):return "LM Studio"
        if p not in local:return "External"
        if item['recipe'] and p.name in labels:return "Gufo"
        return "Hugging Face"
    parts=[dict(kind="Vision" if p.name.startswith("mmproj") else "DFlash2" if "-DFlash2-" in p.name else "GGUF",
                source=origin(p),size=p.stat().st_size,exclusive=p in plan) for p in sorted(assets)]
    sources=[]
    if any(p.is_relative_to(ml.lm_root()) for p in assets):sources.append('LM Studio')
    if local:
        if item['recipe'] and any(p.name==item['model']+'.gguf' for p in local):sources.append('Gufo')
        if any(f['url'].split('/')[-1] in {p.name for p in local} for f in item['files']):sources.append('Hugging Face')
    if any(not p.is_relative_to(ml.lm_root()) for p in assets-local):sources.append('External')
    last=next((v for v in reversed(history) if v.get('model') in names and v.get('rows')),None)
    partial=0
    for f in item['files']:
        p=root/'models'/('sources' if item['recipe'] else key)/(f['url'].split('/')[-1]+'.part')
        if p.is_file():partial+=p.stat().st_size
    return dict(parts=parts,local=unique_size(local),external=unique_size(assets-local),reclaim=unique_size(plan),
                sources=sources,templates=[r['name'] for r in rows],api_ids=sorted(names),
                partial=partial,benchmark=last)

def storage(root):
    paths=[p for p in (root/'models').rglob('*') if owned(root,p)]
    return dict(weights=unique_size([p for p in paths if p.suffix=='.gguf']),
                partial=unique_size([p for p in paths if p.suffix=='.part']),
                embedding=unique_size([p for p in (root/'embeddinggemma-2').rglob('*') if p.is_file() and p.stat().st_nlink==1]),
                free=shutil.disk_usage(root).free)

def fetch_json(url):
    with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'Gufo-Suite'}),timeout=12) as res:
        if not res.url.startswith('https://'):raise ValueError('HTTPS required')
        return json.loads(res.read(8000000))

def updates(catalog,version):
    repos={}
    for item in catalog.values():
        for f in item['files']:
            repo=f['url'].split('/resolve/')[0].removeprefix('https://huggingface.co/')
            repos[repo]=None
    def load(repo):
        try:
            data=fetch_json('https://huggingface.co/api/models/'+repo+'?blobs=true')
            repos[repo]={f['rfilename']:f.get('lfs',{}).get('sha256') for f in data['siblings']}
        except Exception:pass
    with ThreadPoolExecutor(4) as pool:list(pool.map(load,repos))
    result={}
    for key,item in catalog.items():
        states=[]
        for f in item['files']:
            repo,rest=f['url'].removeprefix('https://huggingface.co/').split('/resolve/')
            digest=(repos[repo] or {}).get(rest.split('/',1)[1])
            states.append('unknown' if not digest else 'changed' if digest!=f['sha'] else 'same')
        result[key]='changed' if 'changed' in states else 'unknown' if 'unknown' in states else 'same'
    latest=None
    def parts(v):
        values=tuple(map(int,re.findall(r'\d+',v)))
        return values if len(values)>3 else values+(10**9,)
    try:
        releases=fetch_json('https://api.github.com/repos/ClaudioViarengo/gufo/releases?per_page=30')
        tags=[x['tag_name'] for x in releases if not x['draft'] and re.fullmatch(r'v\d+\.\d+\.\d+(?:-rc\.\d+)?',x['tag_name'])]
        latest=max(tags,key=parts)
    except Exception:pass
    return dict(at=int(time.time()),models=result,latest=latest,newer=bool(latest and parts(latest)>parts(version)))

def move_verified(root,config,catalog):
    """Explicit, same-volume move of active catalog components. Never copy or link weights."""
    import presets
    original=config.read_bytes()
    doc=presets.load_document(config)
    external=ml.lm_root().resolve()
    library=root/'models'
    if library.resolve()!=library or library.is_relative_to(external) or external.is_relative_to(library):
        raise ValueError('Model libraries must be separate local folders')
    library.mkdir(exist_ok=True)
    plan={}
    signatures={}
    for key,item in catalog.items():
        specs=expected(item)
        for row in group(doc,item):
            for src in files(row['settings']):
                if not src.is_relative_to(external) or src in plan:continue
                dst=library/(item['recipe'] or key)/src.name
                initial=ml.fingerprint(src.stat())
                digest=specs.get((src.name,initial[2]))
                if (src.resolve()!=src or src.stat().st_nlink!=1 or not digest
                    or dst.parent.resolve()!=dst.parent or dst.exists() or dst.is_symlink()
                    or initial[0]!=library.stat().st_dev or not ml.matches(src,initial[2],digest)):
                    raise ValueError('Cannot safely move '+str(src))
                if dst in plan.values():raise ValueError('Conflicting destination '+str(dst))
                plan[src]=dst
                signatures[src]=initial
    if not plan:
        print('No external catalog components to move.')
        return
    for src,dst in plan.items():print(src,' -> ',dst)
    print('These files will leave the LM Studio library. Close the models in both apps first.')
    if input('Type MOVE to confirm > ').strip()!='MOVE':return
    for row in doc['presets']:
        v=row['settings']
        for field in ('model','mmproj','dflash_model','mtp_model','dspark_model'):
            path=Path(v.get(field) or '.')
            if path in plan:v[field]=str(plan[path])
    doc['revision']+=1
    presets.validate_document(doc)
    if config.read_bytes()!=original:raise RuntimeError('Configuration changed')
    moved=[]
    try:
        for src,dst in plan.items():
            dst.parent.mkdir(exist_ok=True)
            if (src.resolve()!=src or src.stat().st_nlink!=1 or ml.fingerprint(src.stat())!=signatures[src]
                or dst.resolve()!=dst or dst.exists() or dst.is_symlink()):
                raise RuntimeError('Component changed before transfer')
            src.rename(dst)
            moved.append((src,dst))
        if config.read_bytes()!=original:raise RuntimeError('Configuration changed')
        presets.save_document(config,doc)
    except Exception:
        for src,dst in reversed(moved):
            if not src.exists() and ml.fingerprint(dst.stat())[:2]==signatures[src][:2]:dst.rename(src)
        raise
    print('Moved',len(moved),'verified components.')
