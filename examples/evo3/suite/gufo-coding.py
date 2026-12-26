"""Gufo EVO-X3 Hybrid. Dedicated ports, local profile and optional global provider."""
import json, sys, os, re, threading, time, urllib.request, webbrowser
from pathlib import Path
from contextlib import suppress

root = Path(__file__).resolve().parent
gui = root/'gui'
os.environ['OPENCODE_CONFIG_DIR']=str(root/'opencode')
sys.path.insert(0,str(root))
import hybrid
os.environ.update(hybrid.environment('gpu'))
sys.path.insert(0,str(gui))
sys.path.insert(0,str(root))
import local_models, server, presets, command
settings_file = root / 'launcher-coding.json'
import tempfile, datetime
from pathlib import Path
pid='evo-coding'
provider_id='gufo-evox3'
label='Gufo EVO-X3 Hybrid'
def config_dir():
    override=os.environ.get('OPENCODE_CONFIG_DIR')
    return Path(override) if override else Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/'opencode'

def clean_jsonc(text):
    def mask(m):
        return m[0] if m[0].startswith('"') else ' '*len(m[0])
    clean=re.sub(r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*.*?\*/',mask,text,flags=re.S)
    return re.sub(r'"(?:\\.|[^"\\])*"|,(?=\s*[}\]])',mask,clean)
def unique(pairs):
    if len(dict(pairs))!=len(pairs): raise ValueError('Chiavi duplicate nella configurazione di OpenCode.')
    return dict(pairs)
def parse(text):
    result=json.loads(clean_jsonc(text),object_pairs_hook=unique)
    if not isinstance(result,dict): raise ValueError('Configurazione OpenCode non valida.')
    return result

def put(text,keys,value):
    # Keep user comments and original formatting outside the managed provider.
    clean=clean_jsonc(text)
    dec=json.JSONDecoder()
    def skip(i):
        while i<len(clean) and clean[i].isspace(): i+=1
        return i
    def patch(start,keys):
        start=skip(start)
        if clean[start]!='{': raise ValueError('Sezione provider non valida.')
        pos=skip(start+1)
        while clean[pos]!='}':
            key,k=dec.raw_decode(clean,pos)
            a=skip(skip(k)+1)
            _,b=dec.raw_decode(clean,a)
            if key==keys[0]:
                if len(keys)>1: return patch(a,keys[1:])
                return text[:a]+json.dumps(value,indent=2)+text[b:]
            pos=skip(b)
            if clean[pos]==',': pos=skip(pos+1)
        new=value
        for key in reversed(keys): new={key:new}
        comma=',' if clean[skip(start+1)]!='}' else ''
        return text[:start+1]+json.dumps(new,indent=2)[1:-1]+comma+text[start+1:]
    return patch(0,keys)

import secrets
sys.path.insert(0,str(root))
import gufo_api, suite_links
api_port=18090
def local_key():
    path=root/'client-api.key'
    if not path.exists():
        with path.open('x',encoding='ascii') as f:f.write('sk-gufo-'+secrets.token_urlsafe(32))
    key=path.read_text('ascii').strip()
    if not re.fullmatch(r'sk-gufo-[A-Za-z0-9_-]{43}',key):raise ValueError('Chiave API locale non valida')
    return key

def refresh_profile():
    if suite_links.PORTABLE:
        from types import SimpleNamespace
        return suite_links.sync_provider(SimpleNamespace(**globals()))
    doc=presets.load_document(settings_file)
    if doc['presets']:
        v=presets.resolved_settings(doc)
        args=(v['served_model_name'],v['port'],v['context'],v['max_tokens'],hybrid.accepts_images(v))
        write_profile(*args)
        # Publish only a provider already managed here. An explicit rollback or
        # a change of default in OpenCode must survive subsequent X3 launches.
        global_path=Path.home()/'.config/opencode/opencode.json'
        if global_path.is_file() and not global_path.is_symlink():
            user=parse(global_path.read_text('utf-8-sig'))
            if (str(user.get('model','')).startswith(provider_id+'/') and
                user.get('providers',{}).get(provider_id,{}).get('name')==label):
                write_profile(*args,folder=global_path.parent)

def write_profile(name,port,ctx,out,vision=False,folder=None,remote_rows=None,remote_names=None,remote_reasoning=None):
    if not re.fullmatch(r'[A-Za-z0-9._-]+',name) or ctx<0 or out==0 or out < -1:
        raise ValueError('Verifica nome API e limiti di contesto e output.')
    folder=folder or config_dir()
    folder.mkdir(exist_ok=True,parents=True)
    candidates=[folder/f'opencode.{ext}' for ext in ('jsonc','json')]
    existing=[p for p in candidates if p.exists()]
    docs={}
    for p in existing:
        if p.is_symlink(): raise ValueError('Configurazione collegata: verifica il percorso '+str(p))
        data=p.read_bytes()
        docs[p]=(data,parse(data.decode('utf-8-sig')))
    found=[(p,k) for p,(_,obj) in docs.items() for k in ('providers','provider') if isinstance(obj.get(k),dict) and provider_id in obj[k]]
    if len(found)>1: raise ValueError('Provider Gufo duplicato nei file OpenCode.')
    path=found[0][0] if found else (existing or [candidates[1]])[0]
    old,obj=docs.get(path,(None,{}))
    text=old.decode('utf-8-sig') if old is not None else '{}'
    version=os.environ.get('EVO_DESKTOP_VERSION','auto')
    if version=='auto':
        version='1' if any('provider' in d and 'providers' not in d for _,d in docs.values()) else '2'
    key='providers' if version=='2' else 'provider'
    if found and found[0][1]!=key: raise ValueError('Schema OpenCode diverso dal provider gia presente. Verifica la versione Desktop.')
    opts={'baseURL':f'http://127.0.0.1:{api_port}/v1','apiKey':local_key()}
    # -1 is Gufo's sentinel. OpenCode uses positive model capacities.
    provider={'name':label,'models':{}}
    rows=dict(remote_rows or {})
    names=dict(remote_names or {})
    reasoning=dict(remote_reasoning or {})
    if remote_rows is None:
        doc=presets.load_document(settings_file)
        for entry in doc['presets']:
            v=presets.resolved_settings(doc,entry['id'])
            if not Path(v['model']).is_file():continue
            names[v['served_model_name']]=entry['name']
            reasoning[v['served_model_name']]=suite_links.reasoning_profile(v)
            rows[v['served_model_name']]=(v['context'],v['max_tokens'],hybrid.accepts_images(v))
    rows[name]=(ctx,out,rows[name][2] if name in rows else vision)
    for name,(ctx,out,vision) in rows.items():
        model={'name':names.get(name) or name+' (Gufo)'}
        if ctx:
            model['limit']={'context':ctx,'output':ctx if out==-1 else min(ctx,out)}
            if out==-1: model['limit']['input']=ctx
        inputs=['text','image'] if vision else ['text']
        model['variants']=suite_links.reasoning_variants(name,reasoning.get(name),version=='2')
        provider['models'][name]=model
        if version=='2':
            # Gufo chat accepts null for omitted limits. Keep capacity metadata positive.
            if out==-1:
                model['body']={'max_tokens':None,'max_completion_tokens':None,'reasoning_budget_tokens':-1}
            if 'deckard' in name.lower():
                model.setdefault('body',{})['gufo_client']='opencode'
            provider.update(package='@opencode/ai/providers/openai-compatible',settings=opts)
            model['capabilities']={'tools':True,'input':inputs,'output':['text']}
        else:
            provider.update(npm='@ai-sdk/openai-compatible',options=opts)
            model['tool_call']=True
            if vision:
                model['attachment']=True
                model['modalities']={'input':inputs,'output':['text']}
    if key in obj and not isinstance(obj[key],dict): raise ValueError('Formato provider non riconosciuto.')
    current=obj.get(key,{}).get(provider_id)
    if found and (not isinstance(current,dict) or current.get('name')!=label):
        raise ValueError('Identificatore gufo-evox3 gia usato da un altro provider.')
    print('OpenCode Desktop v'+version+' | '+str(path)+' | '+provider_id,flush=True)
    if current==provider: return
    edited=put(text,[key,provider_id],provider)
    obj.setdefault(key,{})[provider_id]=provider
    if parse(edited)!=obj: raise ValueError('Controllo configurazione fallito.')
    new=edited.encode('utf-8-sig' if old and old.startswith(bytes.fromhex('efbbbf')) else 'utf-8')
    with tempfile.NamedTemporaryFile(dir=folder,delete=False) as f:
        temp=Path(f.name)
        f.write(new)
    try:
        if old is not None:
            if path.read_bytes()!=old: raise ValueError('Configurazione modificata contemporaneamente. Riprova.')
            stamp=datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
            with (folder/(path.name+'.'+stamp+'.bak')).open('xb') as bak: bak.write(old)
            if path.read_bytes()!=old: raise ValueError('File modificato durante il backup.')
            temp.replace(path)
        else:
            with path.open('xb') as dest: dest.write(new)
    finally:
        if temp.exists(): temp.unlink()
def select_head(path,mode):
    # Converted Q8 output weights work with or without speculative decoding.
    p=Path(path)
    if p.is_relative_to(root/'models') and p.is_file():return p
    if mode!='dflash2' and p.name==local_models.ATOMIC+'.gguf':
        import model_library as ml
        import prepare_models as pm
        name,size,digest,*_=pm.variants['Uncensored']
        plain=ml.locate(ml.inventory(),dict(url=name,size=size,sha=digest))
        if plain:return plain
    return p

class Managed(server.ProcessManager):
    def start(self,command,port,model_name,host='127.0.0.1'):
        if host!='127.0.0.1':
            raise ValueError('Questo profilo permette solo 127.0.0.1.')
        i=command.index('--model')+1
        mode=command[command.index('--speculative')+1]
        chosen=select_head(command[i],mode)
        if chosen.name=='Qwen4-35B-A3B-Uncensored-Multilingual-Fix-AD-Q6_K.gguf' and mode=='dflash2':
            if not chosen.is_file() or chosen.stat().st_size!=54142177600:
                raise ValueError('Copia DFlash2 AtomicChat mancante o incompleta.')
        if chosen!=Path(command[i]):
            if not chosen.is_file():
                raise ValueError('Copia assente per '+mode+'. Riapri il launcher e scegli la modalita richiesta.')
            command=list(command)
            command[i]=str(chosen)
            print('Gufo | '+mode+' | '+chosen.name,flush=True)
        if Path(command[0]).resolve()!=hybrid.EXE or port!=18080:
            raise ValueError('Questo launcher richiede il binario X3 e la porta 18080.')
        hybrid.guard(own=self.index.proc)
        self.x3stage=hybrid.selected(model_name, command)
        return super().start(command,port,model_name,host=host)

def launch(port):
    if suite_links.PORTABLE:
        suite_links.initial_config()
        suite_links.discover(settings_file)
        suite_links.migrate_plugins()
    manager=Managed()
    stop=threading.Event()
    app=server.create_app(settings_file,manager,stop,port)
    import turbo_gui
    turbo_gui.attach(app,root)
    suite_links.attach(app,globals(),manager)
    hybrid.mount(app,manager,stop)
    global api_port
    api_port=port
    web=gufo_api.serve(app,manager,settings_file,local_key(),refresh_profile,port)
    from project_service import register
    bridge_key=root/'search-session.key'
    try:
        bridge_key.write_text(manager.index.token,encoding='ascii')
        manager.index.bridge=register()
    except OSError as exc:manager.index.bridge=str(exc)
    try:refresh_profile()
    except Exception as exc:print('OpenCode:',exc,flush=True)
    url=f'http://127.0.0.1:{port}'
    network=None
    try:
        task=threading.Thread(target=web.run,daemon=True)
        task.start()
        if (root/'Gufo-pair.json').is_file():
            import lan
            try:network=lan.serve(manager.index,lan.catalog,local_key())
            except Exception as exc:print('LAN unavailable:',exc,flush=True)
        app.config['LAN_ONLINE']=network is not None
        if not suite_links.PORTABLE:
            from dashboard_lan import ensure_dashboard
            ensure_dashboard()
        print('Gufo GUI:',url,'| Per uscire: Exit launcher oppure Ctrl+C.',flush=True)
        if os.environ.get('GUFO_X3_HEADLESS')!='1':
            with suppress(Exception):webbrowser.open(url)
        while task.is_alive() and not stop.wait(.5): pass
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        if network:
            network.shutdown()
            network.server_close()
        manager.stop()
        with suppress(OSError):bridge_key.unlink(missing_ok=True)
        manager.index.shutdown()
        web.task_dispatcher.shutdown()
        web.close()
    if app.config.get('CONFIGURE_LAN'):
        os.startfile(root/'Server.cmd')

def manual_stop():
    return (root/'manual-stop.flag').exists() and (
        '--gateway' in sys.argv or '--search-only' in sys.argv or os.environ.get('GUFO_X3_HEADLESS')=='1')

def gui_only(port):
    # Reopen the current session on a second click. Never POST /api/start.
    import ctypes
    url=f'http://127.0.0.1:{port}'
    try:
        net=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with net.open(url,timeout=2) as page:
                if b'gufo-token' not in page.read():
                    raise ValueError('Porta della GUI gia occupata.')
            if os.environ.get('GUFO_X3_HEADLESS')!='1':webbrowser.open(url)
            return
        except urllib.error.URLError:
            pass
        with open(root/'session.lock','a+b') as lock:
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            # X3 uses an independent snapshot of the local presets.
            with hybrid.exclusive():
                if manual_stop():return
                (root/'manual-stop.flag').unlink(missing_ok=True)
                launch(port)
    except Exception as exc:
        if set(sys.argv) & {"--search-only","--gateway"}:
            print('Avvio ricerca differito:',str(exc),flush=True)
            return
        ctypes.windll.user32.MessageBoxW(0,str(exc),'Gufo GUI',16)
        raise

if __name__=='__main__':
    with open(root/'gui.log','a',encoding='utf-8',buffering=1) as log:
        sys.stdout=sys.stderr=log
        if (root/'client.json').is_file():
            import lan
            lan.client(sys.modules[__name__])
            sys.exit(0)
        if manual_stop():sys.exit(0)
        if '--gateway' in sys.argv:
            from project_service import engine_benchmark, listening
            if engine_benchmark() or listening(18090):sys.exit(0)
        if '--search-only' in sys.argv:
            from project_service import engine_benchmark, listening
            from semantic import config
            if engine_benchmark() or listening(18090):sys.exit(0)
            try:folder,opts=config(sys.argv[-1],allow_missing=True)
            except (OSError,ValueError):sys.exit(0)
            if (not opts.get('auto',True)
                or str(folder).casefold() in {v.casefold() for v in opts.get('disabled',[])}):sys.exit(0)
        gui_only(18090)
