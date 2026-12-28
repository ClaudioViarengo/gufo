"""Configuration generated locally. No credentials or machine paths are shipped."""
import os,sys,json,hashlib,shutil,subprocess,re,tempfile,threading,time
import model_library as ml
import transfers, library_manager as lib
from pathlib import Path
from types import SimpleNamespace
from flask import request,jsonify

ROOT=Path(__file__).resolve().parent
PORTABLE=(ROOT/'suite.json').is_file()
HOME=Path.home()
CONFIG=HOME/'.config/opencode'
DESKTOP=Path(os.environ['LOCALAPPDATA'])/'Programs/ai.opencode.desktop/opencode-desktop.exe'
X2=Path(os.environ['LOCALAPPDATA'])/'Gufo-EVO-X2'
PROJECTS=HOME/'Documents/OpenCode'
BANK=ROOT/'Banco'/'Studio'
BUNDLE_VERSION='3.0.0-rc.18'

def bank_file():
    if PORTABLE:return BANK/'studio.py'
    return next(iter(sorted(PROJECTS.glob('GUFO-Produzione-*/Studio/studio.py'),reverse=True)),None)

def atomic(path,text):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.'+os.urandom(6).hex()+'.tmp')
    try:
        tmp.write_text(text,'utf8',newline='\n')
        tmp.replace(path)
    finally:tmp.unlink(missing_ok=True)

def initial_config():
    import hybrid as h
    for folder in ('cache','models','reports','rollback','opencode','download'):
        (ROOT/folder).mkdir(exist_ok=True)
    for path,doc in [(ROOT/'progetto.json',dict(auto=True,prefetch=True,disabled=[],root='',max_files=1500,max_chunks=5000,top_k=5)),
                     (ROOT/'hybrid.json',{}),(BANK/'stato.json',dict(external=False,paused=False,jobs=[],prompts={},removedReports=[]))]:
        if not path.exists():h.write(path,doc)
    if not (ROOT/'turbo/mode.txt').exists():atomic(ROOT/'turbo/mode.txt','coder')
    if not (BANK.parent/'prompt.txt').exists():atomic(BANK.parent/'prompt.txt','')
    if not (BANK.parent/'stato-coda.csv').exists():atomic(BANK.parent/'stato-coda.csv','Cartella;Modello_OpenCode;Motore_inferenza;Stato\n')

def gguf(path,size):
    try:
        if path.stat().st_size!=size or not path.is_file():return False
        with path.open('rb') as f:return f.read(4)==b'GGUF'
    except OSError:return False

def verified_projector(model_key,folder,files,specs):
    spec=specs.get(model_key)
    if not spec:return None
    # Similar file names and lengths do not establish which checkpoint owns a projector.
    name=spec['file']
    for p in dict.fromkeys([*files.get(name,[]),folder/name]):
        try:
            if not gguf(p,spec['size']):continue
            if ml.matches(p,spec['size'],spec['sha256']):return p
        except OSError:continue
    return None

def discover(config):
    import local_models as lm,presets
    old=presets.load_document(config) if config.exists() else None
    launcher=dict(host='127.0.0.1',port=18080,executable=str(ROOT/'bin/gufo-x3.exe'),models_dir=str(ROOT/'models'))
    doc=presets.validate_document(old) if old else presets.new_document(launcher)
    doc['launcher'].update(launcher)
    oldrows=doc['presets']
    rows=[r for r in oldrows if r['settings'].get('model') or r['id'].startswith(('suite-','evo-'))]
    specs=json.loads((ROOT/"vision-projectors.json").read_bytes())
    import prepare_models as pm
    files=ml.inventory(ROOT/'models',ROOT/'download',X2/'download',X2/'models')
    catalog=json.loads((ROOT/'catalog.json').read_bytes())
    for item in catalog.values():
        k=item['model']
        family=lm.FAMILIES.get(k,'qwen4_35b_a3b')
        assets=item['files']
        if item['recipe']:
            name,_,_,size,digest,*_=pm.variants[item['recipe']]
            p=ml.locate(files,dict(url=name,size=size,sha=digest))
        elif k==lm.TBRILL:
            pair=ml.shards(files,assets[:2])
            p=pair[0] if pair else None
        else:
            p=ml.locate(files,assets[0])
        draft=next((ml.locate(files,f) for f in assets if '-DFlash2-' in f['url'].split('/')[-1]),None)
        if k==lm.STANDARD and not p:
            p=ml.locate(files,dict(url=k+'-Standard.gguf',size=51929748288,
                sha='0d84cded1b535c2930f961546641fdb596b69db32ab644e798e3b54fc2e0d670'))
            draft=None
        existing=next((r for r in rows if r['settings'].get('served_model_name')==k),None)
        if not p:
            if existing and Path(existing['settings']['model']).is_relative_to(ml.lm_root()):
                # Preserve the remaining settings, but never offer an invalid LM Studio model.
                existing['settings']['model']=''
            continue
        vis=verified_projector(k,p.parent,files,specs)
        if k in (lm.TBRILL,lm.DECKARD):
            path=ROOT/'turbo'/('model.txt' if k==lm.DECKARD else 'tbrill-model.txt')
            if not path.exists() or path.read_text('utf8')!=str(p):atomic(path,str(p))
        if existing:
            previous=existing['settings']['model']
            for row in rows:
                settings=row['settings']
                if row is not existing and (not previous or settings['model']!=previous):continue
                settings.update(model=str(p),mmproj=str(vis or ''),dflash_model=str(draft or ''))
                if not draft and settings.get('speculative')=='dflash2':
                    settings['speculative']='off'
            continue
        ident='suite-'+hashlib.sha256(k.encode()).hexdigest()[:14]
        values=dict(model_family=family,model=str(p),served_model_name=k,
                    dflash_model=str(draft or ''),mmproj=str(vis or ''),
                    context=32768 if k==lm.TURBO else 65536,max_tokens=-1,reasoning_budget=-1 if k==lm.CODER else 8192,
                    adaptive_reasoning=k!=lm.CODER,preserve_thinking='off',cache_ram_off=k==lm.CODER,
                    think='off' if k==lm.CODER else 'on',reasoning_effort='auto',
                    speculative='dflash2' if draft else 'off',cache_disk_dir=str(ROOT/'cache'/ident))
        rows.append(dict(id=ident,name=lm.TITLES[k],settings=values))
    if rows:
        doc['presets']=rows
        ready=[r for r in rows if Path(r['settings']['model']).is_file()]
        if doc['selected_preset'] not in {r['id'] for r in ready}:doc['selected_preset']=(ready or rows)[0]['id']
    doc=presets.validate_document(doc)
    if doc!=old:
        doc['revision']+=1
        presets.save_document(config,doc)
    return sum(Path(r['settings']['model']).is_file() for r in rows)

from gui.models import EFFORT_MAP, EFFORTS, native_effort, native_efforts
TEMPLATE_VARIANT='Default (Template)'


def reasoning_profile(settings):
    family=settings['model_family']
    enabled=settings.get('think')!='off' and family!='qwen3moe_42b'
    auto=EFFORT_MAP[family][0] if family in EFFORT_MAP else 'high'
    return dict(enabled=enabled, family=family,
                default=native_effort(family,settings.get('reasoning_effort','auto')),auto=auto)


def reasoning_variants(model,profile=None,desktop=True):
    # Fallback for RC15 LAN profiles without a family field.
    key=model.casefold()
    fallback=('qwen3moe_42b' if key.startswith('qwen3-coder-42b') else
              'qwen38_27b' if key.startswith(('qwen3.8','qwen38')) else
              'qwen4_35b_a3b' if 'qwen4' in key else
              'inkling_2_mini' if 'inkling' in key else 'generic')
    if profile is None:
        profile=reasoning_profile({'model_family':fallback})
    if not isinstance(profile,dict) or type(profile.get('enabled')) is not bool or profile.get('auto') not in EFFORTS:
        raise ValueError('Invalid template reasoning metadata')
    family=profile.get('family',fallback)
    if not isinstance(family,str):raise ValueError('Invalid template family')
    values=[(TEMPLATE_VARIANT,None)]
    if profile['enabled'] and native_efforts(family):
        values.append(('auto',native_effort(family,profile['auto'])))
        values.extend((effort,effort) for effort in native_efforts(family))
    if desktop:
        return [dict(id=label,body=dict(reasoning_effort=effort)) for label,effort in values]
    return {label:({} if effort is None else dict(reasoningEffort=effort)) for label,effort in values}


def sync_provider(app):
    import presets
    doc=presets.load_document(app.settings_file)
    v=presets.resolved_settings(doc)
    if not Path(v['model']).is_file():return
    args=(v['served_model_name'],v['port'],v['context'],v['max_tokens'],app.hybrid.accepts_images(v))
    app.write_profile(*args)
    app.write_profile(*args,folder=CONFIG)
    path=next((CONFIG/f'opencode.{ext}' for ext in ('jsonc','json') if (CONFIG/f'opencode.{ext}').is_file()),None)
    if not path or path.is_symlink():return
    text=path.read_text('utf-8-sig')
    user=app.parse(text)
    if 'gufo-evox3' not in user.get('providers',{}):return
    prior=user.get('model','')
    if prior and not str(prior).startswith('gufo-evox3/'):return
    if prior and prior.split('/',1)[1].split('#',1)[0] in user['providers']['gufo-evox3']['models']:return
    if path.read_text('utf-8-sig')!=text:raise ValueError('OpenCode configuration changed.')
    edited=app.put(text,['model'],'gufo-evox3/'+v['served_model_name'])
    app.parse(edited)
    shutil.copy2(path,ROOT/'rollback'/('opencode-'+str(time.time_ns())+'.json'))
    atomic(path,edited)

def migrate_plugins():
    # Only replace a byte-for-byte match for a known Gufo release, never custom code.
    for name,src in (('gufo-x3-search','opencode-plugin'),('gufo-focused-read','focused-read')):
        p=CONFIG/'plugins'/name/'index.ts'
        if not p.exists() or p.is_symlink():continue
        old=p.read_text('utf8')
        normalized=re.sub(r'const keyFile = "(?:[^"\\]|\\.)+search-session\.key"', 'const keyFile = "__GUFO_X3_KEY__"',old)
        known=json.loads((ROOT/'suite.json').read_text('utf8'))['plugins'][name]
        cur=(ROOT/src/'index.ts').read_text('utf8').replace('"__GUFO_X3_KEY__"',json.dumps(str(ROOT/'search-session.key')))
        if old!=cur and hashlib.sha256(normalized.encode()).hexdigest() in known:
            shutil.copy2(p,ROOT/'rollback'/(name+'-'+str(time.time_ns())+'.ts'))
            atomic(p,cur)

def embedding():
    """Fetch only pinned assets. Authorization stays on the original Hub host."""
    import urllib.request,urllib.error
    import semantic as sem
    source=sem.WEIGHTS['source']
    owner,rev=source['hf'],source['revision']
    if owner!='google/embeddinggemma-2' or not re.fullmatch('[a-f0-9]{40}',rev):
        raise ValueError('Unexpected embedding source')
    dest=ROOT/'embeddinggemma-2'
    cache=HOME/'.cache/huggingface/hub/models--google--embeddinggemma-2/snapshots'/rev
    for item in sem.WEIGHTS['files']:
        name=item['path']
        if not re.fullmatch(r'[\w./-]+',name) or '..' in name or name.startswith('/'):raise ValueError('Invalid asset')
        file=dest/name
        if not file.resolve().is_relative_to(dest.resolve()):raise ValueError('Invalid asset folder')
        def valid(p):
            if not p.is_file() or p.stat().st_size!=item['size']:return False
            with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()==item['sha256']
        if valid(file):continue
        if file.exists():raise ValueError('Different local file preserved: '+name)
        file.parent.mkdir(exist_ok=True,parents=True)
        if shutil.disk_usage(file.parent).free<item['size']+100000000:raise OSError('Not enough space for NPU search')
        tmp=file.with_name(file.name+'.part')
        if not tmp.exists() and valid(cache/name):shutil.copyfile(cache/name,tmp)
        else:
            url='https://huggingface.co/'+owner+'/resolve/'+rev+'/'+name
            transfers.download(url,tmp,item['size'],os.environ.get('HF_TOKEN'))
        if not valid(tmp):
            tmp.rename(tmp.with_name(tmp.name+'.bad-'+os.urandom(4).hex()))
            raise ValueError('Embedding file verification failed: '+name)
        tmp.rename(file)

def attach(gui,namespace,manager):
    app=SimpleNamespace(**namespace)
    lock=threading.Lock()
    progress={'busy':False,'error':'','last':''}
    catalog=json.loads((ROOT/'catalog.json').read_bytes()) if PORTABLE else {}
    progress.update(current='',paused='',checking=False)
    checks=ROOT/'cache'/'library-updates.json'
    def check_updates():
        try:
            result=lib.updates(catalog,BUNDLE_VERSION)
            atomic(checks,json.dumps(result))
        finally:
            with lock:progress['checking']=False
    def execute(action):
        status=''
        try:
            if action=='embedding':
                embedding()
            elif action.startswith('remove:'):
                key=action.split(':',1)[1]
                lib.remove(ROOT,app.presets.load_document(app.settings_file),key,catalog[key])
                discover(app.settings_file)
            elif action in catalog:
                import select_model
                import prepare_models
                try:select_model.install(action)
                finally:prepare_models.cache=prepare_models.library/'sources'
            elif action=='scan':
                discover(app.settings_file)
            if action!='embedding':
                gui.config['RELOAD_CATALOG']()
                sync_provider(app)
        except transfers.Paused:
            with lock:progress['paused']=action
        except Exception as exc:
            status=str(exc)[:280]
        finally:
            with lock:
                gui.config['INSTALLING']=False
                progress.update(busy=False,error=status,last=action,current='')
    if PORTABLE and os.environ.pop('GUFO_INSTALL_NPU','')=='1':
        progress.update(busy=True,current='embedding')
        threading.Thread(target=execute,args=('embedding',),daemon=True).start()
    @gui.get('/api/suite')
    def info():
        import semantic
        path=bank_file()
        doc=app.presets.load_document(app.settings_file)
        saved={p['settings']['served_model_name']:p for p in doc['presets'] if Path(p['settings']['model']).is_file()}
        items=[]
        snapshot=manager.snapshot()
        history=lib.read(ROOT/'performance-results.json',[])
        for key,item in catalog.items():
            row=saved.get(item['model'])
            v=row['settings'] if row else {}
            draft=any('-DFlash2-' in f['url'] for f in item['files'])
            detail=lib.describe(ROOT,doc,key,item,history)
            items.append(dict(**detail,key=key,name=item['name'],vision=item['vision'],draft=draft,
                conversion=bool(item['recipe']),size=sum(f['size'] for f in item['files']),
                id=row['id'] if row else None,ready=bool(row and (not item['vision'] or app.hybrid.accepts_images(v))
                and (not draft or Path(v.get('dflash_model','')).is_file()))))
        pair=lib.read(ROOT/'Gufo-pair.json',{})
        free=lib.storage(ROOT)
        with lock:
            return jsonify(**progress,download=transfers.status(),items=items,
                idle=snapshot['state']=='stopped',running=snapshot.get('model_name') if snapshot.get('pid') else None,
                measuring=bool(getattr(manager,'x3_bench',lambda:False)()),
                storage=free,updates=lib.read(checks,{}),version=BUNDLE_VERSION,
                lan=dict(host=pair.get('host',''),port=18443,online=bool(gui.config.get('LAN_ONLINE'))),
                bench=bool(path and path.is_file()),desktop=DESKTOP.is_file(),
                release=PORTABLE,embedding=semantic.checkpoint_ready(),models=len({v['settings']['model'] for v in saved.values()}))
    @gui.post('/api/suite')
    def launch():
        data=request.get_json() or {}
        action=data.get('action')
        if not isinstance(action,str):return jsonify(error='Invalid action'),400
        if action=='pause':
            transfers.pause()
            return jsonify(ok=True)
        if action=='updates':
            with lock:
                if progress['checking']:return jsonify(error='Already checking'),409
                progress['checking']=True
                threading.Thread(target=check_updates,daemon=True).start()
            return jsonify(ok=True)
        if action=='remove':
            key=data.get('key')
            if not isinstance(key,str) or key not in catalog or data.get('confirmed')!=key:
                return jsonify(error='Confirm model removal'),400
            action='remove:'+key
        elif action.startswith('remove:'):return jsonify(error='Invalid action'),400
        if action=='bank':
            path=bank_file()
            if not path or not path.is_file():return jsonify(error='Test bench unavailable'),404
            py=ROOT/'python-3.12.10-gui1/pythonw.exe' if PORTABLE else Path(os.environ['LOCALAPPDATA'])/'Programs/Python/Python315/pythonw.exe'
            if not py.is_file():return jsonify(error='Python unavailable'),409
            env=os.environ.copy()
            env.pop('OPENCODE_CONFIG_DIR',None)
            subprocess.Popen([py,'-B','-X','utf8',path,'--same-port'],cwd=path.parent,env=env,creationflags=subprocess.CREATE_NO_WINDOW)
        elif action=='opencode' and DESKTOP.is_file():
            env=os.environ.copy();env.pop('OPENCODE_CONFIG_DIR',None)
            subprocess.Popen([DESKTOP],cwd=DESKTOP.parent,env=env)
        elif PORTABLE and action=='models':
            os.startfile(ROOT/'models')
        elif PORTABLE and (action in catalog or action.startswith('remove:') or action in ('scan','embedding')):
            if manager.snapshot()['state']!='stopped':return jsonify(error='Stop the model before updating the catalog.'),409
            with lock:
                if progress['busy']:return jsonify(error='Already running.'),409
                if not gui.config['RESERVE_CATALOG']():return jsonify(error='Unload the model first.'),409
                progress.update(busy=True,error='',last='',current=action,paused='')
                threading.Thread(target=execute,args=(action,),daemon=True).start()
        else:return jsonify(error='Unavailable'),404
        return jsonify(ok=True)
