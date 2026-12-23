"""Windows launcher for Gufo EVO 2. Binds only to loopback."""
import json, sys, os, re, threading, time, urllib.request, webbrowser
from pathlib import Path
from contextlib import suppress

root = Path(__file__).resolve().parent
gui = root/'gui/tools/gui'
sys.path.insert(0,str(gui))
import server, presets, command
settings_file = root / 'launcher-coding.json'
import tempfile, datetime
from pathlib import Path
provider_id='gufo-evo2'
label='Gufo EVO 2'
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
import gufo_api
options=json.loads((root/'options.json').read_text('utf-8-sig'))
api_port=options['guiPort']
def local_key():
    path=root/'client-api.key'
    if not path.exists():
        with path.open('x',encoding='ascii') as f:f.write('sk-gufo-'+secrets.token_urlsafe(32))
    key=path.read_text('ascii').strip()
    if not re.fullmatch(r'sk-gufo-[A-Za-z0-9_-]{43}',key):raise ValueError('Chiave API locale non valida')
    return key

def refresh_profile():
    if not options['opencode']:return
    doc=presets.load_document(settings_file)
    if doc['presets']:
        v=presets.resolved_settings(doc)
        write_profile(v['served_model_name'],v['port'],v['context'],v['max_tokens'],bool(v.get('mmproj')))

def write_profile(name,port,ctx,out,vision=False):
    if not name or ctx<0 or out==0 or out < -1:
        raise ValueError('Verifica nome API e limiti di contesto e output.')
    folder=config_dir()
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
    version=options['schema']
    if version=='auto':
        version='1' if any('provider' in d and 'providers' not in d for _,d in docs.values()) else '2'
    key='providers' if version=='2' else 'provider'
    if found and found[0][1]!=key: raise ValueError('Schema OpenCode diverso dal provider gia presente. Verifica la versione Desktop.')
    opts={'baseURL':f'http://127.0.0.1:{api_port}/v1','apiKey':local_key()}
    # -1 is Gufo's sentinel. OpenCode uses positive model capacities.
    provider={'name':label,'models':{}}
    doc=presets.load_document(settings_file)
    rows={}
    for entry in doc['presets']:
        v=presets.resolved_settings(doc,entry['id'])
        rows[v['served_model_name']]=(v['context'],v['max_tokens'],bool(v.get('mmproj')))
    rows[name]=(ctx,out,vision)
    for name,(ctx,out,vision) in rows.items():
        model={'name':name+' (Gufo)'}
        if ctx:
            model['limit']={'context':ctx,'output':ctx if out==-1 else min(ctx,out)}
            if out==-1: model['limit']['input']=ctx
        inputs=['text','image'] if vision else ['text']
        provider['models'][name]=model
        if version=='2':
            # Gufo chat accepts null for omitted limits. Keep capacity metadata positive.
            if out==-1:
                model['body']={'max_tokens':None,'max_completion_tokens':None,'reasoning_budget_tokens':-1}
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
    if found and (not isinstance(current,dict) or current.get('name')!=label or current.get('settings' if version=='2' else 'options',{}).get('apiKey')!=local_key()):
        raise ValueError('Identificatore gufo-evo2 gia usato da un altro provider.')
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



def initialize():
    if not settings_file.exists():
        values=dict(executable=str(root/'runtime/gufo.exe'),models_dir=str(root/'models'),
                    model_family='qwen4_35b_a3b',served_model_name='qwen4-evo',
                    context=32768, max_tokens=-1, reasoning_budget=-1,
                    preserve_thinking='off',host='127.0.0.1',port=options['enginePort'])
        presets.save_document(settings_file,presets.new_document(values))
    local_key()
    try:
        refresh_profile()
    except (ValueError,OSError) as exc:
        print('WARNING: OpenCode profile was not updated:',exc,flush=True)
        print('Check README.txt and restart the launcher to retry.',flush=True)

def launch():
    manager=server.ProcessManager()
    stop=threading.Event()
    app=server.create_app(settings_file,manager,stop,api_port)
    web=gufo_api.serve(app,manager,settings_file,local_key(),refresh_profile,api_port)
    try:
        try:refresh_profile()
        except Exception as exc:print('OpenCode:',exc,flush=True)
        worker=threading.Thread(target=web.run,daemon=True)
        worker.start()
        if '--no-browser' not in sys.argv:
            with suppress(Exception):webbrowser.open(f'http://127.0.0.1:{api_port}')
        while worker.is_alive() and not stop.wait(.5):pass
    finally:
        stop.set()
        manager.stop()
        web.task_dispatcher.shutdown()
        web.close()

if __name__=='__main__':
    if '--install' in sys.argv:
        initialize()
    else:
        import ctypes
        try:
            with open(root/'gui.log','a',encoding='utf-8',buffering=1) as log:
                sys.stdout=sys.stderr=log
                launch()
        except Exception as exc:
            if '--no-browser' in sys.argv:raise
            ctypes.windll.user32.MessageBoxW(0,str(exc)+f'\nIf already running open http://127.0.0.1:{api_port}','Gufo EVO 2',16)
