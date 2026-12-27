"""Coda persistente per OpenCode. Una sola generazione per GPU."""
import csv, io, json, os, re, threading, time, sqlite3, shutil, uuid, traceback, datetime as dt
import msvcrt
from pathlib import Path
import benchmark as b
import gufo_produzione as prod
import budget_studio as budgets
from progresso import Guard, Live, LoopDetected
import confronto as report
from diagnostica_gpu import LogCapture
from monitora import processes, read_queue, gpu_retry_loop
from catalogo import cli, discover, effort, ensure_gui

ROOT=b.root
HERE=ROOT/'Studio'
STORE=HERE/'stato.json'
ORIGINAL=[2,1,*range(3,20),0]
PENDING=('coda','avvio','attivo','arresto')
RUN=('avvio','attivo','arresto')
def put(file,data):
    temp=file.with_suffix('.tmp')
    temp.write_text(json.dumps(data,ensure_ascii=False,indent=1),encoding='utf8')
    temp.replace(file)

def db_read():
    return sqlite3.connect(report.DATABASE.as_uri()+'?mode=ro',uri=True,timeout=.5)

def session_for(db,job):
    path=ROOT/(job['log']+'.jsonl')
    if not path.is_file() or not (ROOT/job['folder']).is_dir() or not (ROOT/job['folder']).resolve().is_relative_to(ROOT):
        return None
    with path.open('rb') as f:
        for i,line in enumerate(f):
            if i>=30:break
            try:e=json.loads(line)
            except ValueError:continue
            sid=e.get('sessionID') or (e.get('part') or {}).get('sessionID')
            if not sid or not re.fullmatch(r'ses_[\w-]+',sid):continue
            row=db.execute('SELECT directory FROM session_v2 WHERE id=?',(sid,)).fetchone()
            if row and Path(row[0]).resolve()==(ROOT/job['folder']).resolve():
                return sid
    return None

def metric(job,db):
    events,calls,errors=report.steps(ROOT/(job['log']+'.jsonl'))
    m=dict(count=len(events),calls=calls,errors=errors,
           output=sum(x for x,y in events.values()),reasoning=sum(y for x,y in events.values()))
    if db:
        m.update(report.measure(db,events))
        m['resume']=bool(session_for(db,job))
    m['rate']=report.speed(m)
    m['total']=m['output']+m['reasoning']
    if 'compact_out' in m:
        m['compact']=max(0,m['compact_out']+m['compact_reason']-job.get('baseline',0))
    return m

def oldjob(r,arch=False):
    key=r[0]
    assert report.HISTORY.fullmatch(key)
    state='archivio' if arch else ('finito' if r[3].startswith(report.DONE) else
        {'In coda':'coda','In esecuzione':'attivo','Interrotto su richiesta':'fermato'}.get(r[3],'errore'))
    return dict(id=key,batch='Archivio' if arch else 'Benchmark originale',model=r[1],
        name=report.NAMES[(int(key[:2])-1)%5],engine='Gufo' if '-GUFO-' in key else 'Vulkan',
        folder=key,log=key,started=r[4],end=r[5],level=r[9],sent=r[10],turbo=r[11],
        context=r[12],prompt=b.prompt,legacy=not arch,state=state,note=r[15],row=r)

def original():
    h,rows=read_queue()
    original={r[0] for r in rows}
    previous={}
    for path in [ROOT/'prima-del-recupero.csv',*ROOT.glob('tentativo-*.csv'),*ROOT.glob('interrotto-*.csv')]:
        if path.exists():
            with path.open(encoding='utf-8-sig',newline='') as f:
                for r in list(csv.reader(f,delimiter=';'))[1:]:
                    if len(r)==len(h):previous[r[0]]=r
    jobs=[oldjob(rows[i]) for i in ORIGINAL]
    for path in sorted(ROOT.glob('*.jsonl')):
        key=path.stem
        if key in original or not report.HISTORY.fullmatch(key):continue
        row=previous.get(key,rows[int(key[:2])-1]).copy()
        if row[0]!=key:
            row[0]=key
            row[4:9]=['']*5
        jobs.append(oldjob(row,True))
    return jobs

def inside(name):
    folder=(ROOT/name).resolve(strict=True)
    if folder==ROOT or not folder.is_relative_to(ROOT):raise ValueError('Cartella non valida')
    return folder

def backup_sources(folder,dest):
    # Only source files. Dependencies and rebuildable output are not overwritten.
    def ignore(path,names):
        return [n for n in names if n in ('.git','node_modules','dist','build','.vite','.next')
                or (Path(path)/n).is_symlink() or (Path(path)/n).is_junction()]
    shutil.copytree(folder,dest,ignore=ignore)

def make_job(model,level,turbo,batch,prompt,base=None,follow='',preset_id=None):
    if preset_id and model.get('presetId')!=preset_id:
        raise ValueError('Preset non disponibile per il modello selezionato. Aggiorna elenco.')
    code='T-'+uuid.uuid4().hex[:12]
    path='Studio/prove/'+code+'/progetto'
    sent=effort(model,level)
    # Vulkan context is an observed value from lms ps after loading.
    context=model.get('context',0) if model['engine']=='Gufo' else ''
    return dict(id=code,model=model['id'],name=model['name'],engine=model['engine'],
        presetId=model.get('presetId'),presetName=model['name'] if model.get('presetId') else '',
        spec=model.get('spec',''),
        log=path,folder=base['folder'] if base else path,level=level,sent=sent,
        turbo=turbo if model['turbo'] else '',context=context,batch=batch,prompt=prompt,
        source=base['id'] if base else '',follow=follow,state='coda',legacy=False,
        started='',end='',note='',created=b.now())

class Stopped(Exception):pass

def locked(filename):
    f=open(ROOT/filename,'a+b')
    try:
        f.seek(0)
        msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        return f
    except Exception:
        f.close()
        raise

def owners():
    procs=processes()
    def cmd(p):return p.get('CommandLine') or ''
    runners=[p for p in procs if str(ROOT/'benchmark.py').lower() in cmd(p).lower()
             and re.search(r'python\.exe"?\s+-u\s+',cmd(p),re.I)]
    parents={p['ParentProcessId'] for p in runners}
    monitors=[p for p in procs if p['ProcessId'] in parents and
              re.search(r'monitora\.py"?\s+\d+\s*$',cmd(p),re.I)]
    return procs,runners,monitors

def opencode_for(job,procs):
    title='--title "GUFO produzione '+job['log']+' | Platform React"'
    candidates=[]
    for p in procs:
        line=p.get('CommandLine') or ''
        if 'opencode-cli.exe' in line and ' run --standalone ' in line and (
                title in line or (job.get('sid') and ' --session '+job['sid']+' ' in line)):
            candidates.append(p['ProcessId'])
    if len(candidates)>1:raise ValueError('Più esecuzioni per la stessa prova')
    return candidates[0] if candidates else None

class Studio:
    def __init__(self):
        self.lock=threading.RLock()
        self.locks=[]
        self.models=[]
        self.warnings=[]
        self.metrics={}
        self.status=''
        self.active=None
        self.guard=None
        self.monitor=None
        self.budget=None
        self.realtime=None
        self.gpu=LogCapture()
        self.last_csv=0
        self.last_report=0
        self.last_stats=0
        self.thread=None
        if STORE.is_file():
            self.data=json.loads(STORE.read_text(encoding='utf8'))
        else:
            self.data=dict(external=True,paused=False,jobs=[],prompts={'Platform nel bosco':b.prompt})
        for j in self.jobs:
            if j['engine']=='Vulkan' and j['state'] in ('pronto','coda'):
                j['context']=''
        if self.data['external']:
            self.sync()
        else:
            self.own()
            for j in self.jobs:
                if j['state'] in RUN:
                    pid=opencode_for(j,processes())
                    if pid:self.attach(j,pid)
                    else:
                        j.update(state='fermato',note='Sessione interrotta. Usa Continua o Ripeti.',end=b.now())
                        self.finish_legacy(j,'Interrotto','stop')
        self.save()

    @property
    def jobs(self):return self.data['jobs']
    def save(self):
        with self.lock:
            put(STORE,self.data)

    def sync(self):
        stamp=(ROOT/'stato-coda.csv').stat().st_mtime_ns
        if stamp==self.last_csv:return
        old=original()
        self.data['jobs']=old+[j for j in self.jobs if j['id'].startswith('T-')]
        self.last_csv=stamp
        self.save()

    def own(self):
        locks=[]
        try:
            files=('monitor.lock','coda.lock') if any(j['legacy'] and j['state'] in PENDING for j in self.jobs) else ('coda.lock',)
            for file in files:locks.append(locked(file))
        except OSError:
            for f in locks:f.close()
            raise ValueError('Coda occupata. Attendi che il supervisore abbia terminato.')
        self.locks=locks
        self.data['external']=False

    def attach(self,j,pid):
        handle=b.Attached(pid)
        if handle.poll() is not None:
            b.k.CloseHandle(handle._handle)
            raise ValueError('Il processo è appena terminato, aggiorna la coda.')
        self.spawn(j,handle)

    def takeover(self):
        # Only on explicit switch to manual mode. Never kill OpenCode here.
        if not self.data['external']:return
        self.sync()
        procs,runners,monitors=owners()
        active=next((j for j in self.jobs if j['state']=='attivo'),None)
        pid=opencode_for(active,procs) if active else None
        if runners:
            if len(runners)!=1 or len(monitors)!=1 or not active or not pid:
                raise ValueError('Cambio modello in corso. Riprova quando OpenCode sta generando.')
            if not any(p['ProcessId']==pid and p['ParentProcessId']==runners[0]['ProcessId'] for p in procs):
                raise ValueError('Il processo OpenCode è cambiato. Aggiorna la coda.')
            for proc in (monitors[0],runners[0]):
                os.kill(proc['ProcessId'],9)
                for _ in range(50):
                    try:
                        handle=b.Attached(proc['ProcessId'])
                        try:exited=handle.poll() is not None
                        finally:b.k.CloseHandle(handle._handle)
                        if exited:break
                    except OSError:break
                    time.sleep(.05)
        self.own()
        self.data['paused']=True
        if active:
            if pid:self.attach(active,pid)
            else:
                active.update(state='fermato',note='Sessione interrotta',end=b.now())
                self.finish_legacy(active,'Interrotto','stop')
        self.save()

    def refresh_models(self):
        with self.lock:
            if not self.active:
                self.use_production()
            target=prod.current
        models,warnings=discover(self.models)
        with self.lock:
            if target!=prod.current:return
            self.models=models
            self.warnings=warnings

    def use_production(self):
        target=prod.selected()
        if self.active or target==prod.current:return False
        prod.current=target
        self.gpu=LogCapture()
        self.models=[m for m in self.models if m['engine']!='Gufo']
        return True

    def lookup(self,id):
        for j in self.jobs:
            if j['id']==id:return j
        raise ValueError('Prova non trovata. Aggiorna la pagina.')

    def model(self,id):
        id=prod.current.model(id)
        for m in self.models:
            if m['id']==id and not m.get('offline'):return m
        raise ValueError('Modello non disponibile. Aggiorna il catalogo.')

    def prompt(self,p):
        p=str(p or '').strip()
        if not p or '\0' in p or len(p.encode('utf-16-le'))>48000:
            raise ValueError('Usa un prompt tra 1 e 24.000 caratteri.')
        return p

    def change(self,a):
        with self.lock:
            action=a['action']
            ids=list(dict.fromkeys(a.get('ids',[])))
            selected=[self.lookup(i) for i in ids]
            if action in ('deleteReports','restoreReports'):
                if not selected or any(j['state'] not in ('finito','archivio','fermato','errore') for j in selected):
                    raise ValueError('Seleziona solo report di prove terminate o interrotte.')
                removed=set(self.data.get('removedReports',[]))
                if action=='deleteReports':removed.update(ids)
                else:removed.difference_update(ids)
                self.data['removedReports']=sorted(removed)
                self.final_report=False
            elif action=='takeover':
                self.takeover()
            elif action=='savePrompt':
                label=a['title'].strip()[:90]
                if not label:raise ValueError('Inserisci il nome del prompt.')
                self.data['prompts'][label]=self.prompt(a['prompt'])
            elif action=='create':
                text=self.prompt(a['prompt'])
                batch=a['title'].strip()[:90] or 'Suite '+dt.datetime.now().strftime('%d/%m %H:%M')
                plans=a['plans']
                if not 1<=len(plans)<=200:raise ValueError('Scegli da 1 a 200 combinazioni.')
                fresh=[]
                for p in plans:
                    turbo=p.get('turbo','')
                    if turbo not in ('','coder','xcoder'):raise ValueError('Profilo non valido.')
                    j=make_job(self.model(p['model']),p['level'],turbo,batch,text,preset_id=p.get('presetId'))
                    if j['model'].startswith('gufo-evox3/'):j['budget']=budgets.options(p.get('budget'))
                    if not a.get('start'):j['state']='pronto'
                    fresh.append(j)
                self.jobs.extend(fresh)
            elif action in ('again','resume'):
                fresh=[]
                for src in selected:
                    if src['state'] in PENDING:raise ValueError('La prova è ancora attiva.')
                    follow=''
                    base=None
                    if action=='resume':
                        if any(j['folder']==src['folder'] and j['state'] in PENDING for j in self.jobs):
                            raise ValueError('Questo progetto ha già una prova attiva o in coda.')
                        db=db_read()
                        try:sid=session_for(db,src)
                        finally:db.close()
                        if not sid:raise ValueError('Sessione non disponibile. Usa Ripeti per creare un progetto nuovo.')
                        follow=self.prompt(a.get('follow'))
                        base=src
                    m=self.model(src['model'])
                    j=make_job(m,src['level'],src['turbo'],
                               src['batch']+' · '+('ripresa' if base else 'replica'),src['prompt'],base,follow,src.get('presetId'))
                    if j['model'].startswith('gufo-evox3/'):j['budget']=budgets.options(a.get('budget',src.get('budget')))
                    if base:j['sid']=sid
                    fresh.append(j)
                self.jobs.extend(fresh)
            elif action=='configure':
                if self.data['external'] and any(j['legacy'] for j in selected):
                    raise ValueError('Passa prima alla gestione manuale.')
                text=self.prompt(a['prompt'])
                pending=[]
                policy=budgets.options(a['budget']) if 'budget' in a else None
                for j in selected:
                    if j['state'] not in ('coda','pronto') or j.get('source'):
                        raise ValueError('Seleziona solo prove da iniziare, senza continuazioni.')
                    level=a.get('level') or j['level']
                    m=self.model(j['model'])
                    level=m.get('aliases',{}).get(level,level)
                    if level not in m['levels']:
                        level='medium' if level=='high' and 'medium' in m['levels'] else 'auto'
                    pending.append((j,level,effort(m,level)))
                for j,level,sent in pending:
                    j.update(prompt=text,level=level,sent=sent,custom=True)
                    if policy and j['model'].startswith('gufo-evox3/'):j['budget']=policy
                    if j.get('legacy'):
                        j['row'][9:11]=[level,sent]
                        j['row'][15]='Configurazione manuale dal banco prove'
                        self.save_row(j,j['row'])
            elif action in ('pause','play','stop','front','start','stopAll','only'):
                if self.data['external'] and (action in ('pause','play','stopAll','front','only') or
                     any(j.get('legacy') for j in selected)):
                    raise ValueError('Passa prima alla gestione manuale della coda originale.')
                if action=='pause':self.data['paused']=True
                if action=='play':self.data['paused']=False
                if action=='stopAll':
                    selected=list(self.jobs)
                    self.data['paused']=True
                if action=='only':
                    if not any(j['state'] in ('coda','pronto') for j in selected):
                        raise ValueError('Nessuna prova da avviare.')
                    for j in self.jobs:
                        if j['state'] in ('coda','pronto'):
                            j['state']='coda' if j['id'] in ids else 'pronto'
                    self.data['paused']=False
                if action=='front':
                    moved=[j for j in selected if j['state']=='coda']
                    self.data['jobs']=moved+[j for j in self.jobs if j not in moved]
                for j in selected:
                    if action=='start' and j['state']=='pronto':j['state']='coda'
                    if action in ('stop','stopAll'):
                        if j['state'] in ('coda','pronto'):
                            j.update(state='fermato',end=b.now(),note='Fermato prima dell’avvio')
                            self.finish_legacy(j,'Fermato','stop')
                        elif j['state'] in RUN:j['state']='arresto'
            else:raise ValueError('Azione sconosciuta')
            self.last_report=0
            self.save()

    def save_row(self,j,r):
        if not j.get('legacy'):return
        header,rows=read_queue()
        index=int(j['id'][:2])-1
        if rows[index][0]!=j['id']:raise ValueError('La coda originale è cambiata')
        rows[index]=r.copy()
        for file in ('stato-coda.csv','tempi.csv'):b.write(file,[header,*rows])
        j['row']=r.copy()

    def finish_legacy(self,j,status,code):
        if not j.get('legacy'):return
        r=j['row'].copy()
        if r[4]:
            b.finish(r,j['end'],code,status)
            if r[13]:r[14]=str(round(report.seconds(r[13],r[5]),3)).replace('.',',')
        else:r[3]=status
        self.save_row(j,r)

    def spawn(self,j,handle=None):
        self.active=j['id']
        self.realtime=None
        self.guard=None
        self.monitor=None
        if handle is None:
            if j['engine']=='Gufo':
                j['model']=prod.current.model(j['model'])
                if j.get('legacy'):
                    j['row'][1:3]=[j['model'],'GUFO '+prod.current.version]
            j.update(state='avvio',started=b.now(),note='')
        self.save()
        self.thread=threading.Thread(target=self.execute,args=(j,handle),daemon=True)
        self.thread.start()

    def execute(self,j,handle):
        state='errore'
        info=''
        code='errore'
        done=''
        loaded=False
        r=j['row'].copy() if j.get('legacy') else [j['log'],j['model'],j['engine'],'','','','','','',
            j['level'],j['sent'],j['turbo'],j['context'],j.get('oc_start',''),'','']
        if r[10]=='auto':r[10]='n/a'
        def check():
            if j['state']=='arresto':raise Stopped()
        guard=None
        budget=budgets.Budget(j)
        replay_until=int(time.time()*1000) if handle is not None else -1
        def started(pid):
            nonlocal guard
            with self.lock:
                check()
                stamp=r[13] or j.get('started') or b.now()
                guard=Guard(ROOT/j['folder'],dt.datetime.fromisoformat(stamp).timestamp(),coverage=budget.enabled)
                self.guard=guard
                self.monitor=Live(j['model'])
                self.budget=budget
                budget.send(guard)
                j.update(state='attivo',pid=pid,context=r[12],oc_start=r[13])
                self.save_row(j,r)
                self.save()
        def event(e):
            if guard:
                guard.event(e,replay=(e.get('timestamp') or 0)<=replay_until)
                if e.get('type') in ('tool_use','step_finish'):budget.send(guard)
            if e.get('type')=='retry' and gpu_retry_loop(ROOT/(j['log']+'.jsonl')):
                raise RuntimeError('Dispositivo GPU perso. Prova interrotta dopo i tentativi di ripristino.')
        try:
            workspace=ROOT/j['folder']
            if handle is None:
                check()
                b.cli=cli()
                r[3]='In esecuzione'
                r[4]=j['started']
                self.save_row(j,r)
                if not j.get('legacy'):
                    dest=ROOT/j['log']
                    dest.parent.mkdir(parents=True,exist_ok=False)
                    if j.get('source'):
                        src=self.lookup(j['source'])
                        db=db_read()
                        try:
                            if session_for(db,src)!=j['sid']:raise ValueError('La sessione non corrisponde più al progetto.')
                            j['baseline']=db.execute("""SELECT coalesce(sum(coalesce(json_extract(data,'$.tokens.output'),0)+
                              coalesce(json_extract(data,'$.tokens.reasoning'),0)),0)
                              FROM session_message WHERE session_id=? AND type='compaction'""",(j['sid'],)).fetchone()[0]
                        finally:db.close()
                        backup_sources(inside(j['folder']),dest.parent/'prima-della-ripresa')
                    else:workspace.mkdir()
                    put(dest.parent/'configurazione.json',j.copy())
                    (dest.parent/'prompt.txt').write_text(j['prompt'],encoding='utf8')
                check()
                ensure_gui(check)
                b.prepare(r,check=check,preset_id=j.get('presetId'))
                loaded=True
                check()
            else:
                loaded=True
            text=None if j.get('legacy') and not j.get('custom') else j.get('follow') or j['prompt']
            done,code,info=b.run(r,existing=handle,text=text,check=check,started=started,
                    on_event=event,session=j.get('sid'),workspace=workspace,
                    budget_job=budget.ident if budget.enabled else None)
            state='fermato' if code in ('loop','empty') else ('finito' if info.startswith(report.DONE) else 'errore')
        except LoopDetected as exc:
            state,code,info='fermato','loop',str(exc)
            print(b.now(),j['id'],info,flush=True)
        except Stopped:
            state,code,info='fermato','stop','Interrotto su richiesta'
        except Exception as exc:
            info=f'{type(exc).__name__} · {str(exc)[:280]}'
            traceback.print_exc()
        finally:
            if handle:b.k.CloseHandle(handle._handle)
            budget.close()
            done=done or b.now()
            if loaded:
                try:
                    if j['engine']=='Vulkan':
                        b.unload(j['model'].split('/',1)[1])
                    else:
                        # A stopped client may still be draining a streamed reply.
                        # The gateway refuses to evict a busy or different model.
                        self.release_gufo(j['model'].split('/',1)[1])
                except Exception:
                    traceback.print_exc()
                    info+=' · Rilascio del modello da verificare'
            with self.lock:
                if j['state']=='arresto':
                    state,code,info='fermato','stop','Interrotto su richiesta'
                j.update(state=state,note=info,end=done,exit=str(code))
                self.active=None
                if budget.seen:j['lastBudget']=budget.seen
                self.guard=self.monitor=self.realtime=self.budget=None
                self.save()
                self.finish_legacy(j,info if state!='errore' else 'Errore',code)
                self.last_report=0
                self.last_stats=0

    @staticmethod
    def release_gufo(name):
        import urllib.error
        deadline=time.monotonic()+120
        while True:
            status=b.gufo('status')
            if status.get('model')!=name:return
            if not status.get('requests') and status.get('state','ready')=='ready':
                try:
                    b.gufo('unload',{'model':name})
                    return
                except urllib.error.HTTPError as ex:
                    if ex.code!=409:raise
            if time.monotonic()>=deadline:
                raise RuntimeError('Gufo ancora occupato, modello lasciato in memoria.')
            time.sleep(1)

    def stats(self):
        try:db=db_read()
        except sqlite3.Error:db=None
        try:
            for j in self.jobs:
                p=ROOT/(j['log']+'.jsonl')
                if not p.is_file():continue
                stamp=p.stat().st_mtime_ns
                old=self.metrics.get(j['id'],{})
                if old.get('stamp')==stamp and old.get('resume') and old.get('n_timed')==old.get('count'):continue
                try:
                    stats=metric(j,db)
                    if db:stats['stamp']=stamp
                    self.metrics[j['id']]=stats
                except (sqlite3.Error,OSError,ValueError):
                    continue
        finally:
            if db:db.close()

    def view(self):
        with self.lock:
            rows=[]
            removed=set(self.data.get('removedReports',[]))
            for j in self.jobs:
                p=ROOT/j['folder']
                item={k:v for k,v in j.items() if k not in ('row','sid','prompt','follow','pid')}
                item.update(removed=j['id'] in removed and j['state'] not in PENDING,metrics=self.metrics.get(j['id'],{}),exists=p.is_dir(),
                            built=any((p/d/'index.html').is_file() for d in ['dist','build']))
                if self.active==j['id'] and self.realtime:item['live']=self.realtime
                rows.append(item)
            return dict(jobs=rows,models=self.models,warnings=self.warnings,status=self.status,
                        gufoProvider=prod.current.provider,gufoVersion=prod.current.version,
                        prompts=self.data['prompts'],external=self.data['external'],paused=self.data['paused'])

    def sample(self):
        # Poll off the scheduler lock. A timeout must not block Stop or queue changes.
        with self.lock:
            guard,monitor,ident,budget=self.guard,self.monitor,self.active,self.budget
        if not (ident and guard and monitor):return
        monitor.sample()
        snapshot=dict(id=ident,device=monitor.last,guard=guard.snapshot(),time=time.time())
        if budget and budget.enabled:
            budget.send(guard)
            snapshot['budget']=budget.status()
        with self.lock:
            if self.active==ident and self.guard is guard:self.realtime=snapshot

    def live_loop(self):
        while True:
            begin=time.monotonic()
            try:self.sample()
            except Exception:
                traceback.print_exc()
            time.sleep(max(.1,1-(time.monotonic()-begin)))

    def tick(self):
        now=time.monotonic()
        with self.lock:
            if self.data['external']:
                self.sync()
                if not any(j.get('legacy') and j['state'] in PENDING for j in self.jobs):
                    try:self.own()
                    except ValueError:pass
                    else:self.save()
            if not self.data['external'] and not self.active and self.use_production():
                threading.Thread(target=self.refresh_models,daemon=True).start()
            if not self.data['external'] and not self.active and not self.data['paused']:
                waiting=next((j for j in self.jobs if j['state']=='coda'),None)
                if waiting:self.spawn(waiting)
            if now-self.last_stats>5:
                self.stats()
                self.last_stats=now
            use_report=not self.data['external'] and now-self.last_report>20
            if use_report:
                self.last_report=now
                legacy_pending=any(j.get('legacy') and j['state'] in PENDING for j in self.jobs)
                if legacy_pending or not getattr(self,'final_report',False):
                    report.report(legacy_pending)
                    self.final_report=not legacy_pending
        if use_report:self.gpu.capture()

    def loop(self):
        while True:
            try:
                self.tick()
                self.status=''
            except Exception as exc:
                self.status='Controllo coda · '+str(exc)[:200]
                traceback.print_exc()
            time.sleep(2)

    def csv(self):
        buf=io.StringIO()
        out=csv.writer(buf,delimiter=';')
        out.writerow(['ID','Suite','Motore','Modello','Richiesto','Inviato','Turbo','Stato','Inizio','Fine','Contesto',
            'Output','Ragionamento','Totale','Media_tk_s','Compattazione','Totale_generale','Risposte','Cronometrate',
            'Tempo_stream_ms','Strumenti','Errori','Progetto','Ripresa_da','Preset_Gufo','ID_preset','Speculazione'])
        for j in self.view()['jobs']:
            if j['removed']:continue
            m=j['metrics']
            total=m['total']+m['compact'] if 'compact' in m else ''
            vals=[j[k] for k in ('id','batch','engine','model','level','sent','turbo','state','started','end','context')]
            vals.extend([m.get('output'),m.get('reasoning'),m.get('total'),report.decimal(m.get('rate')),m.get('compact'),
                         total,m.get('count'),m.get('n_timed'),m.get('ms'),m.get('calls'),m.get('errors'),j['folder'],j.get('source'),
                         j.get('presetName'),j.get('presetId'),j.get('spec')])
            out.writerow(["'"+s if isinstance(s,str) and s.lstrip().startswith(('=','+','-','@')) else s for s in vals])
        return buf.getvalue()
