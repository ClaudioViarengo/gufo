"""Local-only Gufo preset discovery. No model downloads or external engines."""
from pathlib import Path
import hashlib
import shutil
import models
models.MODEL_FAMILIES['qwen3moe_42b'] = dict(
    label='Qwen3 Coder 42B', speculative=('off',), text_only=True,
    reasoning_effort=('auto',), defaults=dict(think='off',cache_ram_off=True,
    reasoning_effort='auto',context=32768),
    hint='Total Recall Q5_K_S | Text only, live KV, up to 262144 tokens.')
import presets

ROOT=Path(__file__).resolve().parent
STANDARD='Qwen4-35B-A3B-Multilingual-Fix-Q6_K'
ATOMIC='Qwen4-35B-A3B-Uncensored-Multilingual-Fix-AD-Q6_K'
TURBO='Qwen3.8-27B-TurboFCFusion-735-882-Here-Uncen-NEO-CODER-MAX-MTP-Q6_K'
INKLING='Inkling-2-Mini-Q8_0'
INKLING_DRAFT='Inkling-2-Mini-DFlash2-Q4_K_M.gguf'
models.MODEL_FAMILIES['inkling_2_mini'].update(
    speculative=('off','dflash2'),
    hint='Inkling 2 Mini Q8_0 | DFlash2 opzionale, Vision BF16, ragionamento High.',
    projector_hint='Usa mmproj-Inkling-2-Mini-BF16.gguf della stessa cartella.')
TBRILL='Qwen4-35B-A3B-TBrill-2.0-200x-Q6_K'
SHARDS=(29548509600,14080315584)
DECKARD='Qwen4-35B-A3B-Deckard-5ds-CP1-R2-cp154-Q4_K_M'
CODER='Qwen3-Coder-42B-A3B-Instruct-TOTAL-RECALL-MASTER-CODER-M-1million-ctx.i1-Q5_K_S'
TITLES={INKLING:'Inkling 2 Mini Q8_0',TBRILL:'Qwen4 35B TBrill 2.0 200x Q6_K',STANDARD:'Qwen4 35B Standard Q6_K',ATOMIC:'Qwen4 35B Uncensored AD Q6_K',
        TURBO:'Qwen3.8 27B Turbo Fable Q6_K', DECKARD:'Qwen4 35B Deckard Q4_K_M',
        CODER:'Qwen3 Coder 42B Total Recall Q5_K_S'}
SIZES={INKLING:27820099168,TBRILL:SHARDS[0],TURBO:24033703456,DECKARD:36078433408,CODER:29236815104}
FAMILIES={TBRILL:'qwen4_35b_a3b',TURBO:'qwen38_27b',DECKARD:'qwen4_35b_a3b',CODER:'qwen3moe_42b',INKLING:'inkling_2_mini'}

def key(path):
    name=Path(path).stem
    if name==TBRILL+'-00001-of-00002':return TBRILL
    return STANDARD if name==STANDARD+'-Standard' else name

def valid_model(p):
    k=key(p)
    if k not in SIZES:return False
    parts=[(p,SIZES[k])]
    if k==TBRILL:
        if p.stem!=k+'-00001-of-00002':return False
        parts.append((p.with_name(k+'-00002-of-00002.gguf'),SHARDS[1]))
    try:
        for part,size in parts:
            if part.stat().st_size!=size:return False
            with part.open('rb') as f:
                if f.read(4)!=b'GGUF':return False
    except OSError:return False
    return True

def inventory(extra=()):
    found={}
    for folder in (ROOT/'models',*extra,Path.home()/'.lmstudio/models'):
        if not folder.is_dir():continue
        for p in sorted(folder.rglob('*.gguf')):
            k=key(p)
            if k not in found and valid_model(p):found[k]=p
    return found

def sync(config,extra=(),save=True):
    doc=presets.load_document(config)
    old=doc['presets']
    found=inventory(extra)
    for r in old:
        path=Path(r['settings']['model'])
        if valid_model(path):found[key(path)]=path
    rows=[]
    for row in old:
        p=Path(row['settings'].get('model',''))
        if not p.is_file() or 'embed' in p.name.lower() or p.name.lower().startswith(('mmproj','nomic-')):
            continue
        if key(p) in SIZES:continue
        rows.append(row)
    for k,family in FAMILIES.items():
        p=found.get(k)
        if not p:continue
        # Keep each named preset, even when several use the same GGUF.
        matching=[x for x in old if key(x['settings'].get('model',''))==k]
        row=matching[0] if matching else None
        if row is None:
            row=dict(id='evo-'+hashlib.sha256(str(p).encode()).hexdigest()[:16],
                     name=TITLES[k],settings=dict(context=32768 if k!=DECKARD else 65536,
                     served_model_name=k,max_tokens=-1,reasoning_budget=-1,
                     preserve_thinking='off',speculative='off',think='on'))
            if k==TBRILL:
                draft=ROOT/'download/Qwen4-35B-A3B-DFlash2-Q4_K_M.gguf'
                row['settings'].update(context=65536,reasoning_effort='high',cache_ram_gib=0,
                                       cache_ram_off=False,speculative='dflash2' if draft.is_file() else 'mtp',
                                       dflash_model=str(draft) if draft.is_file() else '')
            if k==INKLING:
                draft=ROOT/'download'/INKLING_DRAFT
                available=draft.is_file() and draft.stat().st_size==300207584
                row['settings'].update(context=65536,reasoning_effort='high',cache_ram_gib=0,
                    cache_ram_off=False,temperature=1.0,top_k=0,top_p=1.0,min_p=0.0,
                    speculative='dflash2' if available else 'off',
                    dflash_model=str(draft) if available else '')
        if k==INKLING:
            proj=p.parent/'mmproj-Inkling-2-Mini-BF16.gguf'
            row['settings']['mmproj']=str(proj) if proj.is_file() else ''
        if k==TBRILL:
            proj=p.parent/'mmproj-Qwen4-35B-A3B-BF16.gguf'
            row['settings']['mmproj']=str(proj) if proj.is_file() else ''
        v=row['settings']
        if k==CODER:
            v.update(cache_ram_off=True,think='off',speculative='off',reasoning_effort='auto')
        if k==TURBO and (v.get('model_family')!=family or (v.get('mmproj') and not Path(v['mmproj']).is_file())):
            proj=p.parent/'mmproj-F32.gguf'
            v['mmproj']=str(proj) if proj.is_file() else ''
            v['preserve_thinking']='off'
        v.update(model=str(p),model_family=family)
        rows.append(row)
        for other in matching[1:]:
            path=Path(other['settings']['model'])
            if valid_model(path):
                rows.append(other)
    if not rows:
        rows=presets.new_document(doc['launcher'])['presets']
    doc['presets']=rows
    if doc['selected_preset'] not in {x['id'] for x in rows}:doc['selected_preset']=rows[0]['id']
    local=ROOT/'gufo-0.44.0/gufo-local.exe'
    if local.is_file():doc['launcher']['executable']=str(local)
    if (ROOT/'models').is_dir():doc['launcher']['models_dir']=str(ROOT/'models')
    doc=presets.validate_document(doc)
    if save and (ROOT/'turbo').is_dir():
        marker=ROOT/'turbo/tbrill-model.txt'
        expected=str(found.get(TBRILL,'')).encode('utf8')
        if not marker.exists() or marker.read_bytes()!=expected:
            marker.write_bytes(expected)
    if save and doc!=presets.load_document(config):
        doc['revision']+=1
        presets.save_document(config,doc)
    if save and (ROOT/"gufo-0.44.0/gufo-local.exe").is_file():
        allowed={'generic',*(r['settings']['model_family'] for r in rows)}
        for family in tuple(models.MODEL_FAMILIES):
            if family not in allowed:models.MODEL_FAMILIES.pop(family)
    return doc,found

def menu(config,argv):
    import argparse
    parser=argparse.ArgumentParser()
    for flag in ('list','plan','defaults','install'):parser.add_argument('--'+flag,action='store_true')
    for flag in ('context','port','guiport'):parser.add_argument('--'+flag,type=int)
    for flag in ('model','mode','reasoning'):parser.add_argument('--'+flag)
    parser.add_argument('--folder',action='append',type=Path,default=[])
    a=parser.parse_args(argv)
    doc,found=sync(config,a.folder,False)
    rows=[r for r in doc['presets'] if Path(r['settings']['model']).is_file()]
    width=max(16,min(50,shutil.get_terminal_size((80,24)).columns-29))
    print('Gufo EVO | LLM locali | Radeon 8060S')
    for i,r in enumerate(rows,1):
        p=Path(r['settings']['model'])
        name=r['name'] if len(r['name'])<=width else r['name'][:width-2]+'..'
        mode=r['settings']['speculative']
        print(f'{i:2}) {name:<{width}} {(sum(SHARDS) if key(p)==TBRILL else p.stat().st_size)/1e9:5.2f} GB  {mode}')
    if a.list or not rows:return None
    if a.model:
        row=next((r for r in rows if a.model in (r['id'],r['name'],r['settings']['served_model_name'],r['settings']['model']) or key(a.model)==key(r['settings']['model'])),None)
        if not row:raise ValueError('Modello locale non disponibile')
    elif a.defaults or a.plan or a.install:
        row=next(r for r in rows if r['id']==doc['selected_preset'])
    else:
        while True:
            answer=input('Numero / D 1 dettagli / X esci: ').strip().lower()
            if answer=='x':return None
            n=answer.removeprefix('d').strip()
            if not n.isdecimal() or not 1<=int(n)<=len(rows):continue
            row=rows[int(n)-1]
            if answer.startswith('d'):print(row['settings']['model']);continue
            break
    v=row['settings']
    if a.context:v['context']=a.context
    if key(v['model'])==CODER and v['context']>262144:
        raise ValueError('Total Recall: massimo 262144 token su questa GPU')
    if a.mode:v['speculative']=a.mode
    if a.reasoning:
        v['think']='off' if a.reasoning=='off' else 'on'
        if a.reasoning!='off':v['reasoning_effort']=a.reasoning
    if a.port:doc['launcher']['port']=a.port
    doc['selected_preset']=row['id']
    doc['revision']+=1
    doc=presets.validate_document(doc)
    print(row['name'],v['context'],v['speculative'])
    if a.plan:return None
    presets.save_document(config,doc)
    sync(config,a.folder)
    return row['id'],presets.resolved_settings(doc),a.guiport or 8090,a.install
