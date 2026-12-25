import csv,datetime as dt,subprocess as sp,sys,time,os,json,ctypes as ct,msvcrt,urllib.request as http
from pathlib import Path
import gufo_produzione as prod
from ctypes import wintypes as w
root=Path(__file__).resolve().parent
os.chdir(root)
home=Path.home()
cli=max((home/'AppData/Roaming/rune-opencode.stable/cli').glob('*/opencode-cli.exe'),key=lambda p:p.stat().st_mtime,default=None)
lms=home/'.lmstudio/bin/lms.exe'
prompt=Path('prompt.txt').read_text(encoding='utf-8-sig').strip()
def now():return dt.datetime.now().astimezone().isoformat(timespec='milliseconds')
def log(*a):print(now(),*a,flush=True)
def write(path,data):
    tmp=Path(path+'.tmp')
    with tmp.open('w',encoding='utf-8-sig',newline='') as f:csv.writer(f,delimiter=';').writerows(data)
    for _ in range(5):
        try:os.replace(tmp,path);return
        except PermissionError:time.sleep(.4)
    log('CSV occupato, aggiornamento in',tmp)
def save():
    write('stato-coda.csv',[header]+rows)
    write('tempi.csv',[header]+rows)
def finish(r,end,code,status):
    r[5]=end
    secs=(dt.datetime.fromisoformat(end)-dt.datetime.fromisoformat(r[4])).total_seconds()
    m,s=divmod(round(secs),60);h,m=divmod(m,60)
    r[6:9]=[f'{secs:.3f}'.replace('.',','),f'{h:02}:{m:02}:{s:02}',code]
    r[3]=status
def gufo(route,body=None):
    cfg=prod.current.settings()
    req=http.Request(cfg['baseURL']+'/gufo/'+route,data=None if body is None else json.dumps(body).encode(),headers={'Authorization':'Bearer '+cfg['apiKey'],'Content-Type':'application/json'})
    with http.build_opener(http.ProxyHandler({})).open(req,timeout=1250) as f:return json.load(f)
def lm(*args):
    a=sp.run([lms,*args],capture_output=True,timeout=300,stdin=sp.DEVNULL)
    if a.returncode:raise RuntimeError((a.stderr+a.stdout)[-500:].decode('utf8','replace'))
    return a.stdout
def unload(name):
    for _ in range(60):
        proc=[x for x in json.loads(lm('ps','--json')) if x['identifier']==name and not x.get('deviceIdentifier')]
        if not proc:return
        if proc[0]['status']=='idle' and not proc[0].get('queued'):
            lm('unload',name)
        time.sleep(1)
    raise RuntimeError('Modello LM occupato')
def prepare(r,check=lambda:None,preset_id=None):
    import urllib.error
    deadline=time.monotonic()+900
    while True:
        check()
        try:
            s=gufo('status')
            if not s['requests'] and s.get('state') not in ('loading','stopping'):
                return prepare_once(r,check=check,preset_id=preset_id)
        except urllib.error.HTTPError as ex:
            if ex.code!=409:raise
        except RuntimeError as ex:
            if str(ex)!='Gufo occupato':raise
        if time.monotonic()>deadline:raise RuntimeError('Gufo occupato da 15 minuti')
        log(r[0],'attesa disponibilità Gufo')
        time.sleep(5)
def prepare_once(r,check=lambda:None,preset_id=None):
    check()
    if r[1].startswith('gufo-'):
        r[1]=prod.current.model(r[1])
        if not r[1].startswith(prod.current.provider+'/'):raise ValueError('Provider Gufo non riconosciuto')
        r[2]='GUFO '+prod.current.version
        model_name=r[1].split('/',1)[1]
        if preset_id:
            from diagnostica_gpu import GufoGui
            gui=GufoGui()
            doc=gui.request('settings')['document']
            matches=[p for p in doc['presets'] if p['settings']['served_model_name']==model_name]
            if len(matches)!=1 or matches[0]['id']!=preset_id:
                raise ValueError('Preset cambiato o rimosso. Aggiorna elenco e selezionalo di nuovo.')
        active=gufo('status')
        if active['requests']:raise RuntimeError('Gufo occupato')
        if active.get('model'):gufo('unload',{'model':active['model']})
        check()
        entry=gufo('load',{'model':model_name})
        if entry['state']!='ready':raise RuntimeError('Gufo non pronto.')
        if preset_id:
            running=gui.request('status').get('running') or {}
            if running.get('preset_id')!=preset_id or entry.get('model')!=model_name:
                raise RuntimeError('Gufo non ha confermato il preset richiesto.')
        r[12]=entry.get('context','')
        return
    pref=json.loads((home/'.lmstudio/.internal/backend-preferences-v2.json').read_bytes())
    runtime=pref['formatDefaults']['gguf']
    if 'vulkan' not in runtime:raise RuntimeError('Vulkan non selezionato')
    info=gufo('status')
    if info['requests']:raise RuntimeError('Gufo occupato')
    if info.get('model'):gufo('unload',{'model':info['model']})
    name=r[1].split('/',1)[1]
    log('Runtime',runtime,pref['versions'].get(runtime),name)
    check()
    # LM Studio owns all load settings. -y only confirms the noninteractive request.
    lm('load',name,'-y')
    loaded=json.loads(lm('ps','--json'))
    entry=next(x for x in loaded if x['identifier']==name and not x.get('deviceIdentifier'))
    r[12]=entry['contextLength'];log('Caricato',name,entry['contextLength'])
    cmd="Get-CimInstance Win32_Process -Filter \"Name='llama-server.exe'\" | Select-Object -ExpandProperty ExecutablePath"
    paths=sp.check_output(['powershell.exe','-NoProfile','-Command',cmd],timeout=20).decode(errors='replace')
    log('Eseguibile LM',paths.strip())
    if 'vulkan' not in paths.lower():
        modules=sp.check_output(['powershell.exe','-NoProfile','-Command',"(Get-Process llama-server).Modules.FileName | Where-Object {$_ -match 'vulkan'}"],timeout=20)
        if b'ggml-vulkan' not in modules.lower():raise RuntimeError('Backend Vulkan non verificato')
        log('Modulo',modules.decode(errors='replace').strip())
k=ct.WinDLL('kernel32',use_last_error=True)
k.CreateJobObjectW.restype=w.HANDLE
k.AssignProcessToJobObject.argtypes=[w.HANDLE,w.HANDLE]
k.TerminateJobObject.argtypes=[w.HANDLE,w.UINT]
k.CloseHandle.argtypes=[w.HANDLE]
class Attached:
    def __init__(self,pid):
        self.pid=pid
        k.OpenProcess.restype=w.HANDLE
        self._handle=k.OpenProcess(0x100000|0x1000|0x0100|1,False,pid)
        if not self._handle:raise ct.WinError(ct.get_last_error())
        self.returncode=None
    def poll(self):
        value=w.DWORD()
        if not k.GetExitCodeProcess(w.HANDLE(self._handle),ct.byref(value)):raise ct.WinError(ct.get_last_error())
        if value.value!=259:self.returncode=value.value
        return self.returncode
    def kill(self):
        if self.poll() is None:sp.run(['taskkill.exe','/PID',str(self.pid),'/T','/F'])
def run(r,existing=None,*,text=None,check=lambda:None,started=None,on_event=None,session=None,workspace=None,budget_job=None):
    folder,model=r[:2]
    model=prod.current.model(model)
    provider,mid=model.split('/',1)
    body={}
    if r[10]!='n/a':body['reasoning_effort']=r[10]
    if budget_job and provider=='gufo-evox3':body['gufo_budget_job']=budget_job
    env=os.environ.copy()
    config={'providers':{provider:{'models':{mid:{'body':body}}}}} if body else {}
    if provider=='gufo-evox3':
        focused=prod.X3/'focused-read'
        if 'uncensored' in mid.lower():
            config['compaction']={'auto':True,'background':False}
        installed=Path.home()/'.config/opencode/plugins/gufo-focused-read/index.ts'
        if (focused/'index.ts').is_file() and not installed.is_file():
            config['plugins']=[focused.as_uri()]
    if config:env['OPENCODE_CONFIG_CONTENT']=json.dumps(config)
    cmd=[cli,'run','--standalone','--format','json','--model',model,'--title','GUFO produzione '+folder+' | Platform React',(('{REASON:'+r[11]+'} ') if r[11] else '')+(prompt if text is None else text)]
    if text is None and '-retry' in folder:
        cmd[-1]+='\nEsegui direttamente il progetto. Non ripetere chiamate identiche agli strumenti. Evita di rileggere gli stessi file e mantieni conciso il riepilogo finale.'
    if session:
        cmd=cmd[:cmd.index('--title')]+['--session',session,'--',cmd[-1]]
    elif text is not None:
        cmd.insert(-1,'--')
    job=k.CreateJobObjectW(None,None)
    if not job:raise ct.WinError(ct.get_last_error())
    last=final=wait=empty_stop=None
    prev=None; repeated=0; last_event=time.monotonic()
    error=False
    try:
        from contextlib import ExitStack
        with ExitStack() as stack:
            if existing is not None:
                p=existing
                stack.callback(p.kill)
            else:
                out=stack.enter_context(open(folder+'.jsonl','xb',buffering=0))
                err=stack.enter_context(open(folder+'.err','xb'))
                check()
                r[13]=now()
                if started is None:save()
                p=sp.Popen(cmd,env=env,cwd=workspace or root/folder,stdout=out,stderr=err,stdin=sp.DEVNULL,creationflags=sp.CREATE_NO_WINDOW)
                if not k.AssignProcessToJobObject(job,int(p._handle)):
                    p.kill();raise ct.WinError(ct.get_last_error())
            if started:started(p.pid)
            log(folder,'PID',p.pid)
            start=time.monotonic()
            with open(folder+'.jsonl','rb') as f:
                while True:
                    check()
                    exited=p.poll() is not None
                    while True:
                        pos=f.tell();line=f.readline()
                        if not line.endswith(b'\n'):
                            f.seek(pos);break
                        try:e=json.loads(line)
                        except ValueError:continue
                        if on_event:on_event(e)
                        last=e.get('type')
                        last_event=time.monotonic()
                        if last=='error':
                            error=True
                            log(folder,'OpenCode',e.get('error',{}).get('type'))
                        if last=='tool_use':
                            part=e['part']
                            key=(part['tool'],json.dumps(part['state'].get('input'),sort_keys=True))
                            repeated=repeated+1 if prev==key else 1
                            prev=key
                            if key[0] in ('skill','read','grep','glob') and repeated>=8:
                                log(folder,'Ciclo rilevato',key[0])
                                return now(),'loop','Ciclo interrotto · 8 chiamate identiche a '+key[0]
                        if last=='step_start':final=None;wait=None;empty_stop=None
                        if last=='step_finish' and e.get('part',{}).get('reason')=='stop':
                            tokens=(e.get('part') or {}).get('tokens') or {}
                            if tokens.get('output')==0:
                                final=None
                                empty_stop=time.monotonic()
                                log(folder,'Fine senza output, attendo il prossimo passaggio')
                            else:
                                empty_stop=None
                                final=dt.datetime.fromtimestamp(e['timestamp']/1000).astimezone().isoformat(timespec='milliseconds')
                        if last=='background_wait':wait=time.monotonic()
                    if empty_stop is not None and (exited or time.monotonic()-empty_stop>180):
                        return now(),'empty','Risposta vuota dopo il ragionamento. Prova incompleta, usa Continua.'
                    if exited:
                        ok=p.returncode==0 and final and not error
                        return final or now(),p.returncode,'OpenCode terminato' if ok else 'Da verificare'
                    if final and ((wait and time.monotonic()-wait>=3) or time.time()-dt.datetime.fromisoformat(final).timestamp()>30):
                        log(folder,'Risposta finale ricevuta, chiudo processi di anteprima del solo test')
                        return final,'background_wait','Terminato, anteprima chiusa' if not error else 'Da verificare'
                    if time.monotonic()-last_event>1800:
                        return now(),'no_events','Nessun evento da 30 minuti'
                    if time.monotonic()-start>4*3600:
                        return now(),'timeout','Timeout dopo 4 ore'
                    time.sleep(.5)
    finally:
        k.TerminateJobObject(job,0)
        k.CloseHandle(job)
def setup():
    global header,rows
    if Path('stato-coda.csv').exists():
        with Path('stato-coda.csv').open(encoding='utf-8-sig',newline='') as f:header,*rows=csv.reader(f,delimiter=';')
        return
    header='Cartella;Modello_OpenCode;Motore_inferenza;Stato;Inizio;Fine;Secondi;Durata_hh_mm_ss;Codice_uscita;Livello_richiesto;Livello_inviato;Turbo;Contesto;Avvio_OpenCode;Secondi_OpenCode;Nota'.split(';')
    models=Path('modelli.txt').read_text(encoding='utf-8-sig').splitlines()
    assert len(models)==10 and len(set(models))==10
    rows=[]
    for level in ('high','xhigh'):
        for index in (0,1,2,8,9,5,6,7,3,4):
            model=prod.current.model(models[index])
            native=model.startswith('gufo-')
            folder=f'{len(rows)+1:02d}-'+('GUFO' if native else 'Vulkan')+'-'+level
            if index in (4,9) and level=='high':folder=folder.replace('-high','-medium')
            Path(folder).mkdir()
            eff=level;note=''
            if index in (3,8):eff='n/a';note='Controllo senza ragionamento configurabile'
            if index in (4,9):
                if level=='high':eff='medium';note='High non nativo, uso Medium'
            mode=(('x' if level=='xhigh' else '')+'coder') if index in (0,5) else ''
            rows.append([folder,model,'GUFO '+prod.current.version if native else 'LM Studio Vulkan','In coda','','','','','',level,eff,mode,'','','',note])
    save()
if __name__=='__main__':
    lock=open('coda.lock','a+b');lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    setup()
    def retry(r):
        old=r[0];base=old.split('-retry')[0]
        n=1
        while Path(base+'-retry'+str(n)).exists(): n+=1
        r[0]=base+'-retry'+str(n)
        Path(r[0]).mkdir()
        r[3:9]=['In coda','','','','','']
        r[12:15]=['','','']
        r[15]+=' | Nuovo tentativo con indicazioni anti-ciclo'
        log('Nuovo tentativo',old,r[0])
    if not Path('prima-del-recupero.csv').exists():
        assert rows[8][3]=='In esecuzione' and rows[8][0]=='09-Vulkan-high'
        finish(rows[8],dt.datetime.fromtimestamp(Path('09-Vulkan-high.jsonl').stat().st_mtime).astimezone().isoformat(), 'loop','Ciclo brainstorming')
        write('prima-del-recupero.csv',[header]+rows)
        for i in [2,3,4,5]:
            assert rows[i][8]=='errore' and not rows[i][13] and not any(Path(rows[i][0]).iterdir())
            rows[i][3:9]=['In coda','','','','','']
        for i in [1,7,8]:retry(rows[i])
        save()
    for i in [2,1,*range(3,20)]:
        r=rows[i]
        if r[3]!='In coda':continue
        while True:
            r[3]='In esecuzione';r[4]=now();save();log('Inizio',r[0],r[1])
            try:
                prepare(r)
                finish(r,*run(r))
            except Exception as exc:
                log(r[0],repr(exc));finish(r,now(),'errore','Errore')
            finally:
                if r[13]:
                    r[14]=str(round((dt.datetime.fromisoformat(r[5])-dt.datetime.fromisoformat(r[13])).total_seconds(),3)).replace('.',',')
                save();log('Fine',r[0],r[3],r[7])
                if r[1].startswith('lmstudio/'):
                    try:unload(r[1].split('/',1)[1])
                    except Exception as exc:log('Scaricamento',repr(exc))
            if r[3].startswith(('OpenCode terminato','Terminato,')) or '-retry' in r[0]:break
            write('tentativo-'+r[0]+'.csv',[header,r])
            time.sleep(8)
            retry(r);save()
    log('Coda terminata')
