"""Cataloghi locali interrogati al momento della selezione."""
import json
import hashlib
import uuid
import urllib.error
import os
from pathlib import Path
import subprocess as sp
import time
import urllib.request
import benchmark as b
from diagnostica_gpu import GufoGui

HOME=Path.home()
import gufo_produzione as prod
LEVELS=('auto','minimal','low','medium','high','xhigh','max')


def cli():
    base=Path(os.environ['APPDATA'])/'rune-opencode.stable/cli'
    options=list(base.glob('*/opencode-cli.exe'))
    if not options:
        raise ValueError('CLI OpenCode assente. Apri OpenCode Desktop per installarla.')
    return max(options,key=lambda p:p.stat().st_mtime)


def ensure_gui(check):
    check()
    try:
        GufoGui()
        return
    except OSError:
        pass
    target=prod.current
    # Studio starts the gateway explicitly, even when a benchmark is already queued.
    sp.Popen(target.launch(),cwd=target.root,creationflags=sp.CREATE_NO_WINDOW,
             env=dict(os.environ,GUFO_X3_HEADLESS='1'))
    for _ in range(35):
        check()
        time.sleep(1)
        try:
            GufoGui()
            return
        except OSError:
            pass
    raise RuntimeError(f'La GUI {target.version} sulla porta {target.port} non risponde.')


def describe(provider,key,label,context,arch='',spec=''):
    name=(key+' '+label+' '+arch).lower()
    turbo=any(t in name for t in ('deckard','tbrill','turbo-brilliance'))
    levels=list(LEVELS)
    if 'total-recall' in name or 'qwen3moe_42b' in name:
        levels=['auto']
    elif 'qwen38_27b' in name or 'turbofcfusion' in name or 'turbo-fable' in name:
        levels=['auto','low','medium','xhigh']
    elif 'qwen4' in name:
        levels=['auto','low','high','xhigh']
    return dict(id=provider+'/'+key,engine='Gufo' if provider in prod.BACKENDS else 'Vulkan',
                name=label or key,context=context or 0,spec=spec,levels=levels,turbo=turbo)


def available_modes(settings, families):
    family=families.get(settings['model_family'],{})
    modes=['off']
    for mode in family.get('speculative',[]):
        if mode not in ('mtp','dflash2'):continue
        path=settings.get({'mtp':'mtp_model','dflash2':'dflash_model'}[mode])
        if (path and Path(path).is_file()) or (not path and mode in family.get('optional_draft_modes',[])):
            modes.append(mode)
    return modes


def create_preset(a):
    ensure_gui(lambda:None)
    gui=GufoGui()
    state=gui.request('settings')
    doc=state['document']
    base=next((p for p in doc['presets'] if p['id']==a.get('presetId')),None)
    if not base or prod.current.provider+'/'+base['settings']['served_model_name']!=prod.current.model(a.get('model','')):
        raise ValueError('Preset di origine cambiato. Aggiorna elenco.')
    name=str(a.get('name','')).strip()
    if not 1<=len(name)<=80 or any(p['name'].casefold()==name.casefold() for p in doc['presets']):
        raise ValueError('Usa un nome di preset nuovo, da 1 a 80 caratteri.')
    v=base['settings'] | doc['launcher']
    context=a.get('context')
    if type(context)!=int or not 0<=context<=2**32-1:
        raise ValueError('Il contesto deve essere un numero intero positivo o zero.')
    if v['model_family']=='qwen3moe_42b' and context>262144:
        raise ValueError('Total Recall supporta al massimo 262144 token su questa GPU.')
    mode=a.get('spec')
    if mode not in available_modes(v,state['families']):
        raise ValueError('Speculazione non disponibile per questo preset.')
    # A model key must resolve to just one saved preset, including in OpenCode.
    api_name=v['served_model_name']+'-'+uuid.uuid4().hex[:12]
    v.update(context=context,speculative=mode,served_model_name=api_name)
    try:
        saved=gui.request('presets',dict(action='create',name=name,settings=v,revision=doc['revision']))['document']
    except urllib.error.HTTPError as ex:
        try:message=json.load(ex).get('error')
        except ValueError:message=None
        raise ValueError(message or 'Salvataggio non riuscito. Aggiorna elenco.') from ex
    return saved['selected_preset']


def gufo_models():
    target=prod.current
    if not prod.CONFIG.exists():return
    cfg=target.settings()
    req=urllib.request.Request(cfg['baseURL']+'/models',headers={'Authorization':'Bearer '+cfg['apiKey']})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=6) as res:
            ids=[i['id'] for i in json.load(res)['data']]
        state=GufoGui().request('settings')
        doc=state['document']
        families=state['families']
    except OSError:
        families={}
        doc=json.loads((target.root/'launcher-coding.json').read_text(encoding='utf-8-sig'))
        ids=[r['settings']['served_model_name'] for r in doc['presets']
             if Path(r['settings'].get('model','')).is_file() and r['settings'].get('served_model_name')]
    presets={p['settings'].get('served_model_name'):p for p in doc['presets']}
    for key in ids:
        p=presets.get(key,{})
        v=p.get('settings',{})
        if not v or any(w in key.lower() for w in ('embed','mmproj')):continue
        group=os.path.normcase(os.path.realpath(v['model']))+'|'+v['model_family']
        m=describe(target.provider,key,p['name'],v.get('context'),v['model_family'],v.get('speculative',''))
        family=families.get(v['model_family'],{})
        m['aliases']=family.get('reasoning_aliases',{})
        if family.get('reasoning_effort'):
            m['levels']=list(family['reasoning_effort'])
        if v.get('think')=='off':m['levels']=['auto']
        current=v.get('reasoning_effort','auto')
        if current=='auto':current=family.get('reasoning_default','auto')
        m.update(group=hashlib.sha256(group.encode()).hexdigest()[:20],presetId=p['id'],
                 current=p['id']==doc['selected_preset'],modes=available_modes(v,families) if families else [],
                 budgetBase=v.get('reasoning_budget',-1),adaptive=v.get('adaptive_reasoning',False),
                 presetEffort='off' if v.get('think')=='off' else m['aliases'].get(current,current))
        yield m


def lm_models():
    if not b.lms.is_file():return
    result=sp.run([b.lms,'ls','--json'],capture_output=True,timeout=20,
                  stdin=sp.DEVNULL,creationflags=sp.CREATE_NO_WINDOW,check=True)
    for row in json.loads(result.stdout):
        if row.get('type')!='llm' or row.get('deviceIdentifier'):
            continue
        key=row.get('modelKey')
        if not key or key.startswith('-'):
            continue
        label=row.get('displayName') or key
        quant=(row.get('quantization') or {}).get('name')
        yield describe('lmstudio',key,label+(' · '+quant if quant else ''),
                       None,row.get('architecture',''))


def discover(previous=()):
    models={}
    warnings=[]
    for engine,source in (('Gufo',gufo_models),('Vulkan',lm_models)):
        try:
            for model in source():
                models[model['id']]=model
        except Exception as exc:
            warnings.append(f'{engine} non raggiungibile. Controlla il servizio e aggiorna il catalogo. ({type(exc).__name__})')
            for item in previous:
                if item['engine']==engine and (engine!='Gufo' or item['id'].startswith(prod.current.provider+'/')):
                    models[item['id']]=dict(item,offline=True)
    return list(models.values()),warnings


def effort(model,level):
    if level not in LEVELS:
        raise ValueError('Livello non riconosciuto')
    level=model.get('aliases',{}).get(level,level)
    if level in model['levels']:
        return level
    if level=='high' and 'medium' in model['levels']:
        return 'medium'
    if model['levels']==['auto']:
        return 'n/a'
    raise ValueError(model['name']+' non supporta '+level+'. Scegli Auto o un altro livello.')
