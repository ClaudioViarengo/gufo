"""Workspaces owned by OpenCode leases or by the GUI. A single background writer."""
import secrets
import socket
import http.client
import json
import re
import threading
from pathlib import Path
from time import monotonic as now

import hybrid as h
import retention
import project_index as catalog
from semantic import Encoder,config,checkpoint_ready,encoder_exe
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

OPTIONS=h.ROOT/'progetto.json'
PLUGIN=Path.home()/'.config/opencode/plugins/gufo-x3-search/index.ts'
LEASE=100
DEBOUNCE=4
RECONCILE=300

def bank_active(directory=None):
    try:
        for state in (directory or Path.home()/'Documents/OpenCode').glob('GUFO-Produzione-*/Studio/stato.json'):
            if any(j['state'] in ('attivo','avvio','coda') for j in h.read(state)['jobs']):return True
    except (OSError,ValueError,TypeError,KeyError):return True
    return False

_probe_lock=threading.Lock()

def listening(port):
    # Avoid a Windows connect timeout for every unused local port.
    # Do not let two simultaneous port probes mistake each other for an engine.
    with _probe_lock, socket.socket() as sock:
        try:sock.bind(('127.0.0.1',port))
        except OSError:return True
    return False

def engine_benchmark():
    # Raw engine measurements and Studio are different workloads.
    return any(listening(port) for port in (18185,18186))

def x2_busy():
    # 8080 can be the user's regular Gufo chat. Never unload or restart it.
    if not (h.X2/'client-api.key').is_file() or not listening(8080):return False
    conn=http.client.HTTPConnection('127.0.0.1',8090,timeout=.45)
    try:
        key=(h.X2/'client-api.key').read_text('ascii').strip()
        conn.request('GET','/v1/gufo/status',headers={'Authorization':'Bearer '+key})
        res=conn.getresponse()
        if res.status!=200:return True
        data=json.loads(res.read(4096))
        return data.get('state')!='ready' or data.get('requests')!=0
    except (OSError,ValueError,http.client.HTTPException):return True
    finally:conn.close()

def register_context():
    # Keep one provider-scoped plugin available to both the desktop client and CLI.
    dest=PLUGIN.parent.parent/'gufo-focused-read/index.ts'
    source=h.ROOT/'focused-read/index.ts'
    if not source.is_file():return
    text=source.read_text('utf8').replace('"__GUFO_X3_KEY__"',json.dumps(str(h.ROOT/'search-session.key')))
    if dest.exists():
        if dest.read_text('utf8')!=text:
            raise OSError('Plugin gufo-focused-read personalizzato, file conservato')
        return
    dest.parent.mkdir(parents=True,exist_ok=True)
    tmp=dest.with_suffix('.tmp')
    with tmp.open('x',encoding='utf8',newline='\n') as f:f.write(text)
    tmp.rename(dest)

def register():
    # Only called from the X3 GUI, never at installation, build or benchmark time.
    try:
        register_context()
        src=(h.ROOT/'opencode-plugin/index.ts').read_text('utf8')
        src=src.replace('"__GUFO_X3_KEY__"',json.dumps(str(h.ROOT/'search-session.key')))
        if PLUGIN.exists():
            if PLUGIN.read_text('utf8')==src:return 'Plugin OpenCode installato'
            return 'Plugin esistente diverso. File lasciato invariato.'
        if bank_active() or x2_busy() or engine_benchmark():
            return 'Plugin rinviato al prossimo avvio senza benchmark'
        PLUGIN.parent.mkdir(parents=True,exist_ok=True)
        tmp=PLUGIN.with_suffix('.tmp')
        with tmp.open('x',encoding='utf8',newline='\n') as f:f.write(src)
        tmp.rename(PLUGIN)
        return 'Plugin OpenCode installato'
    except OSError as exc:return 'Plugin OpenCode non installato · '+str(exc)

class Paused(Exception):pass

class Project(FileSystemEventHandler):
    def __init__(self,owner,root):
        self.owner=owner
        self.root=root
        self.watch=None
        self.full=True
        self.dirty=set()
        self.due=0
        self.recheck=0
        self.retry=0
        self.message='In attesa'
        self.stats={}
        self.last=0
        self.memo={}
        self.revision=0

    def invalidate(self):
        self.revision+=1
        self.memo.clear()

    def change(self,name=None):
        with self.owner.lock:
            self.invalidate()
            if name is None or len(self.dirty)>=512:
                self.full=True
                self.dirty.clear()
            elif not self.full:self.dirty.add(name)
            if not self.due:self.first=now()
            self.due=min(self.first+20,now()+(DEBOUNCE if self.stats.get("chunks") else .35))
            self.owner.wake.set()

    def on_any_event(self,event):
        if event.event_type not in ('created','moved','modified','deleted'):return
        if event.is_directory and event.event_type=='modified':return
        for path in (event.src_path,getattr(event,'dest_path',None)):
            if not path:continue
            try:name=Path(path).relative_to(self.root).as_posix()
            except ValueError:continue
            if Path(name).name=='.gitignore':self.change()
            elif event.event_type=='deleted' and not catalog.eligible(name) and catalog.eligible(name,True):
                # ReadDirectoryChangesW reports deleted directories as files.
                self.change()
            elif catalog.eligible(name,event.is_directory):
                self.change(None if event.is_directory else name)

from collections import deque
from math import ceil
import time as walltime
from statistics import median

class RemoteStats:
    """Only accepted HTTPS embedding jobs. No paths, prompts, vectors or tokens."""
    def __init__(self):
        self.lock=threading.Lock()
        self.counts=dict(tool=0,guard=0,prefetch=0,legacy=0,index=0,error=0)
        self.recent=deque(maxlen=32)
        self.windows=deque(maxlen=15)

    def record(self,client,kind,inputs,elapsed,success,project=None):
        with self.lock:
            self.counts[kind if success else "error"]+=1
            stamp=int(walltime.time())
            if success and kind in ("tool","guard","prefetch","legacy"):
                minute=stamp//60
                if not self.windows or self.windows[-1][0]!=minute:
                    self.windows.append((minute,dict(tool=0,guard=0,prefetch=0,legacy=0)))
                self.windows[-1][1][kind]+=1
            self.recent.appendleft(dict(project=project,at=stamp,client=client,kind=kind,
                inputs=inputs,ms=round(elapsed*1000),ok=success))

    def forget(self,key):
        with self.lock:self.recent=deque((r for r in self.recent if r['project']!=key),maxlen=32)

    def snapshot(self):
        with self.lock:
            minute=int(walltime.time())//60
            periods=dict(self.windows)
            series=[dict(at=i*60,**periods.get(i,dict(tool=0,guard=0,prefetch=0,legacy=0)))
                    for i in range(minute-14,minute+1)]
            return dict(counts=self.counts.copy(),series=series,recent=[{k:v for k,v in row.items() if k!='project'} for row in self.recent])


class RetrievalStats:
    """Aggregate only counters, durations and minute buckets. No query or result text."""
    def __init__(self):
        self.started=int(walltime.time())
        self.totals=dict(tool=0,prefetch=0,manual=0,npu=0,fts5=0,cache=0)
        self.windows=deque(maxlen=15)
        self.times=deque(maxlen=2048)
        self.recent=deque(maxlen=12)
        self.found=0
        self.hits=0

    def add(self,event):
        stamp=int(walltime.time())
        minute=stamp//60
        if not self.windows or self.windows[-1][0]!=minute:
            self.windows.append((minute,dict(npu=0,fts5=0,cache=0)))
        kind=event['kind']
        source=event['source']
        self.totals[kind]+=1
        self.totals[source]+=1
        self.windows[-1][1][source]+=1
        if source=='npu':self.times.append(event['ms'])
        if source!='cache':
            self.found+=int(event['hits']>0)
            self.hits+=event['hits']
        self.recent.append(dict(at=stamp,**{k:event[k] for k in ('kind','source','hits','ms')}))

    def snapshot(self):
        minute=int(walltime.time())//60
        periods=dict(self.windows)
        series=[dict(at=i*60,**periods.get(i,dict(npu=0,fts5=0,cache=0))) for i in range(minute-14,minute+1)]
        times=sorted(self.times)
        n=self.totals['npu']+self.totals['fts5']
        return dict(started=self.started,found=self.found,hits=self.hits,
                    result_pct=round(100*self.found/n,1) if n else None,
                    median_ms=median(times) if times else None,
                    p95_ms=times[ceil(.95*len(times))-1] if times else None,
                    latency_samples=len(times),series=series,recent=list(reversed(self.recent)))

class Service:
    def __init__(self,manager,encoder=None):
        self.manager=manager
        self.token=secrets.token_urlsafe(40)
        self.encoder=encoder or Encoder()
        self.remote_until=0
        self.remote_stats=RemoteStats()
        self.history=retention.History(self.remote_stats)
        self.age=retention.IndexAge(h.ROOT/'cache'/'projects') if type(self) is Service else None
        self.next_cleanup=0
        self.io=threading.Lock()
        self.hot=catalog.Vectors()
        self.lock=threading.RLock()
        self.wake=threading.Event()
        self.stop=threading.Event()
        self.prefs=h.read(OPTIONS)
        self.sessions={}
        self.projects={}
        self.manual=None
        self.paused=False
        self.suspended_manual=None
        self.bridge='OpenCode in attesa'
        self.last_search={}
        self.queries=0
        self.retrieval=RetrievalStats()
        self.blocked=''
        self.next_check=0
        self.bank=False
        self.worker=threading.Thread(target=self.run,name='project-index',daemon=True)
        self.worker.start()

    @property
    def proc(self):return self.encoder.proc

    def allowed(self,root):
        return self.prefs.get('auto',True) and str(root).casefold() not in {
            x.casefold() for x in self.prefs.get('disabled',[])}

    def active(self,root):
        return (not self.age or catalog.db_path(root).name not in self.age.blocked) and not self.paused and not self.stop.is_set() and (root==self.manual or
            (self.allowed(root) and any(p==root and expiry>now() for p,expiry in self.sessions.values())))

    def lease(self,data):
        if not isinstance(data,dict):raise ValueError('Richiesta non valida.')
        key=data.get('lease')
        if not isinstance(key,str) or not re.fullmatch('[a-zA-Z0-9-]{16,64}',key):raise ValueError('Sessione non valida.')
        if data.get('action')=='close':
            with self.lock:
                self.sessions.pop(key,None)
                self.wake.set()
            return dict(enabled=False)
        if data.get('action')!='open' or not data.get('root'):raise ValueError('Progetto non valido.')
        folder=data['root']
        root,_=config(folder,allow_missing=True)
        with self.lock:
            first=key not in self.sessions
            if not first and self.sessions[key][0]!=root:raise ValueError('Progetto diverso.')
            if not root.exists():
                # Only a new OpenCode open can provision a folder. A heartbeat never
                # recreates a project the user has just deleted.
                if (not first or data.get('create',True) is not True or self.paused
                    or not self.allowed(root) or not root.is_relative_to(Path.home().resolve())):
                    return dict(enabled=False,prefetch=False)
                root.mkdir(parents=True,exist_ok=True)
            if config(folder)[0]!=root:raise ValueError('Percorso del progetto cambiato.')
            if data.get('focus') is True:self.sessions.pop(key,None)
            self.sessions[key]=(root,now()+LEASE)
            self.wake.set()
            waiting=bool(self.age and catalog.db_path(root).name in self.age.blocked and not self.paused)
            return dict(enabled=(self.active(root) or waiting) and self.allowed(root),
                        prefetch=self.prefs.get('prefetch',True))

    def settings(self,data):
        if not isinstance(data,dict) or not isinstance(data.get('enabled'),bool):raise ValueError('Impostazione non valida.')
        if data.get('setting')=='prefetch':
            with self.lock:
                prefs=dict(self.prefs,prefetch=data['enabled'])
                h.write(OPTIONS,prefs)
                self.prefs=prefs
            return
        root=config(data['root'])[0] if data.get('root') else None
        enabled=data['enabled']
        with self.lock:
            prefs=self.prefs.copy()
            if root:
                disabled=[x for x in prefs.get('disabled',[]) if x.casefold()!=str(root).casefold()]
                if not enabled:disabled.append(str(root))
                prefs['disabled']=disabled
            else:prefs['auto']=enabled
            h.write(OPTIONS,prefs)
            self.prefs=prefs
            if root is not None and root==self.manual and not enabled:self.manual=None
            if root and not enabled and self.suspended_manual==root:self.suspended_manual=None
            if enabled:self.paused=False
            self.wake.set()

    def start(self,folder):
        root,_=config(folder)
        with self.lock:
            self.manual=root
            self.paused=False
            self.prefs=dict(self.prefs,root=str(root))
            h.write(OPTIONS,self.prefs)
            if root in self.projects:
                p=self.projects[root]
                p.full=True
                p.retry=p.due=0
            self.wake.set()

    def close(self):
        with self.lock:
            if not self.paused:self.suspended_manual=self.manual
            self.manual=None
            self.paused=True
            self.wake.set()
        self.encoder.close()

    def resume(self):
        with self.lock:
            if self.paused:self.manual=self.suspended_manual
            self.suspended_manual=None
            self.paused=False
            self.wake.set()

    def shutdown(self):
        self.stop.set()
        self.close()
        self.worker.join(timeout=3)

    def status(self):
        with self.lock:
            current=now()
            leased=[root for root,expiry in self.sessions.values() if expiry>current]
            roots=list(dict.fromkeys(list(reversed(leased))+list(self.projects)))
            return dict(current=str(leased[-1]) if leased else None,auto=self.prefs.get('auto',True),disabled=self.prefs.get('disabled',[]),
                prefetch=self.prefs.get('prefetch',True),last_search=self.last_search,queries=self.queries,remote=self.remote_stats.snapshot(),search_stats=self.retrieval.totals.copy(),retrieval=self.retrieval.snapshot(),
                paused=self.paused,bridge=self.bridge,blocked=self.blocked,bank=self.bank,
                projects=[dict(root=str(root),active=self.active(root),
                    pending=bool(root in self.projects and (self.projects[root].dirty or self.projects[root].full)),
                    message=self.projects[root].message if root in self.projects else 'In attesa',
                    **(self.projects[root].stats if root in self.projects else {})) for root in roots])

    def measuring(self):
        return getattr(self.manager,'x3_bench',lambda:False)() or engine_benchmark()

    def busy(self,foreground=False):
        from evo_bench import ram
        if self.measuring():return 'Pausa per benchmark del motore'
        if ram().get('avail',0)<(2.5 if self.encoder.running() else 4.5):
            return 'Pausa per memoria disponibile insufficiente'
        if foreground:return ''
        if now()>=self.next_check:
            self.bank=bank_active()
            self.next_check=now()+2
        # A live OpenCode workspace must see its first write during generation.
        # A manual, unrelated reindex still yields to the GPU.
        if self.bank:return ''
        if x2_busy():return 'Pausa durante la generazione'
        snap=self.manager.snapshot()
        m=snap.get('metrics') or {}
        with self.lock:
            if snap['state']=='ready' and any(expiry>now() and self.allowed(root)
                  for root,expiry in self.sessions.values()):return ''
        if (snap['state'] in ('loading','stopping') or getattr(self.manager,'x3_requests',lambda:0)()
            or m.get('requests_processing') or m.get('requests_deferred')):return 'Pausa durante la generazione'
        return ''

    def check(self,p):
        with self.lock:
            if not self.active(p.root) or self.projects.get(p.root)!=p:raise Paused()
        self.blocked=self.busy()
        if self.blocked:raise Paused()

    def prefetch(self,query,folder,lease):
        return self.retrieve(query,folder,lease,automatic=True)['results']

    def retrieve(self,query,folder,lease,automatic=False):
        """One verified search path for OpenCode. A cache hit is not an NPU execution."""
        if not isinstance(query,str) or not query.strip() or len(query)>500:
            raise ValueError('Query non valida.')
        if not folder or not isinstance(lease,str):raise ValueError('Sessione non valida.')
        root,_=config(folder)
        started=now()
        kind='prefetch' if automatic else 'tool'
        empty=dict(results=[],source='unavailable',cached=False,npu=False,faiss=0)
        def permitted():
            owner,expiry=self.sessions.get(lease,(None,0))
            return (owner==root and expiry>now() and self.active(root) and self.allowed(root)
                    and (not automatic or self.prefs.get('prefetch',True)))
        with self.lock:
            if self.age and not self.paused and self.sessions.get(lease,(None,0))[0]==root and self.sessions[lease][1]>now() and self.allowed(root) and (not automatic or self.prefs.get('prefetch',True)):
                self.age.touch(catalog.db_path(root))
            if not permitted():return empty
            p=self.projects.get(root)
            if p is None:self.wake.set()
        if self.measuring():return empty
        # A first explicit lookup can arrive just before the initial scan.
        if not automatic:
            deadline=now()+getattr(self,"lookup_wait",2)
            while now()<deadline:
                with self.lock:
                    if not permitted():return empty
                    p=self.projects.get(root)
                    if p and p.stats and (not p.stats.get('chunks') or
                       (self.encoder.ready.is_set() and p.stats.get('vectors'))):break
                if self.stop.wait(.05):return empty
        if not catalog.db_path(root).is_file():return empty
        key=catalog.digest(query.strip())
        trace={'faiss':0,'npu':False}
        if getattr(self,'remote_index',False) and not automatic:trace['remote_index']=True
        with self.lock:
            p=self.projects.get(root)
            version=p.revision if p else -1
            memo=p.memo.get(key) if automatic and p and p.watch and not p.dirty and not p.full else None
        rows=[]
        cached=False
        if memo:
            # Recheck source eligibility and contents even if the change notification is delayed.
            fs=catalog.Files(root)
            if all((item:=fs.read(path)) and catalog.digest(item[1])==digest for path,digest in memo[1].items()):
                rows=memo[0]
                cached=True
        if not cached:
            try:
                hits=self.search(query,folder,lease,trace,interactive=not automatic)
                rows=catalog.context(root,hits) if automatic else catalog.tool_context(root,hits,query)
            except catalog.apsw.Error:
                return dict(empty,reason="index_busy")
        # Never cache degraded answers. A subsequent call can use the NPU as soon as it is ready.
        hashes={}
        if automatic and not cached and rows and trace['npu'] and trace['faiss'] and p:
            fs=catalog.Files(root)
            for hit in rows:
                item=fs.read(hit['path'])
                if not item or hit['text'] not in item[1]:return empty
                hashes[hit['path']]=catalog.digest(item[1])
        with self.lock:
            if not permitted():return empty
            current=p is not None and self.projects.get(root) is p and p.revision==version
            if cached and not current:return empty
            if current and hashes and p.watch and not p.dirty and not p.full:
                if len(p.memo)>=12:p.memo.pop(next(iter(p.memo)))
                p.memo[key]=(rows,hashes)
            if trace.get('remote_index'):
                if trace.get('empty_index'):
                    if (not current or p.full or p.dirty or p.stats.get('chunks')!=0 or
                            p.stats.get('limited') or p.message=='Aggiornamento FTS5'):
                        return dict(empty,reason='scan_pending')
                if not trace['npu']:trace.setdefault('reason','encoder_unavailable')
            verified=trace['faiss'] or trace.get('exact') or trace.get('empty_index')
            mode='cache' if cached else 'npu' if verified and trace['npu'] else 'fts5'
            if not cached:self.queries+=1
            self.last_search=dict(**trace,kind=kind,cached=cached,source=mode,ms=round(1000*(now()-started)),
                                  hits=len(rows),project=root.name)
            self.retrieval.add(self.last_search)
            # Do not log prompts, code, queries, file names or session credentials.
            print('Gufo retrieval',json.dumps({k:v for k,v in self.last_search.items() if k!='project'}),flush=True)
            return dict(results=rows,source=mode,cached=cached,**trace)

    def search(self,query,folder,lease=None,trace=None,interactive=False):
        if not isinstance(query,str) or not query.strip() or len(query)>500:raise ValueError('Query non valida.')
        if not folder:raise ValueError('Specifica il progetto.')
        root,cfg=config(folder)
        def validate():
            with self.lock:
                if lease is not None:
                    if not isinstance(lease,str) or self.sessions.get(lease,(None,0))[0]!=root or self.sessions[lease][1]<=now():
                        raise ValueError('Riapri il progetto in OpenCode.')
                if (trace is None and root not in self.projects) or not self.active(root):raise ValueError('Indicizzazione non attiva.')
        if self.age and trace is None and root in self.projects:self.age.touch(catalog.db_path(root))
        validate()
        started=now()
        metrics=trace if trace is not None else {'faiss':0,'npu':False}
        if trace is None:metrics['manual']=True
        vector=None
        if self.encoder.running() and self.encoder.ready.is_set() and not self.busy(foreground=True) and self.io.acquire(timeout=getattr(self,"io_wait",.45) if interactive else 0):
            try:
                vector=self.encoder.embed(['task: code retrieval | query: '+query.strip()],timeout=.8 if trace is not None and not interactive else 8)[0]
                metrics['npu']=True
            except Exception as exc:
                if metrics.get('remote_index'):metrics['reason']='embedding_failed'
                print('Query NPU:',exc,flush=True)
            finally:self.io.release()
        rows=catalog.search(root,query.strip(),min(10,cfg['top_k']),self.hot,vector,metrics)
        validate()
        if trace is None:
            method='npu' if metrics['npu'] and metrics['faiss'] else 'fts5'
            with self.lock:
                self.queries+=1
                self.last_search=dict(**metrics,kind='manual',source=method,cached=False,
                                      ms=round(1000*(now()-started)),hits=len(rows),project=root.name)
                self.retrieval.add(self.last_search)
        return rows

    def reconcile(self):
        with self.lock:
            # A CLI can exit before sending its final close, or a temporary project may disappear.
            self.sessions={key:v for key,v in self.sessions.items() if v[1]>now() and v[0].is_dir()}
            wanted={p for p,_ in self.sessions.values()}
            if self.manual and self.manual.is_dir():wanted.add(self.manual)
            wanted={root for root in wanted if self.active(root)}
            stale=[self.projects.pop(root) for root in set(self.projects)-wanted]
            for root in wanted:
                if root not in self.projects:self.projects[root]=Project(self,root)
        for p in stale:
            if p.watch:
                p.watch.stop()
                p.watch.join(timeout=1)
            self.hot.discard(p.root)
        if not wanted and self.proc and self.remote_until<=now() and self.io.acquire(False):
            try:
                if self.remote_until<=now():self.encoder.close()
            finally:self.io.release()

    def work(self,p):
        check=lambda:self.check(p)
        check()
        if config(str(p.root))[0]!=p.root:raise ValueError('Percorso del progetto cambiato.')
        if p.watch is None:
            watcher=Observer()
            watcher.schedule(p,str(p.root),recursive=True)
            try:
                watcher.start()
                p.watch=watcher
            except OSError:
                watcher.stop()
                p.watch=False
        with self.lock:
            full=p.full or p.recheck<=now()
            names=None if full else p.dirty
            p.dirty=set()
            p.due=0
            p.full=False
        if full or names:
            p.message='Aggiornamento FTS5'
            p.stats=catalog.update(p.root,names,self.prefs,self.hot,check)
            if p.stats.get('changed'):
                with self.lock:p.invalidate()
            if full:p.recheck=now()+(RECONCILE if p.watch else 30)
            p.message='FTS5 + FAISS pronti' if (self.encoder.running() and
                p.stats['vectors']==p.stats['chunks'] and p.stats['chunks']) else 'FTS5 pronto'
            return
        if not p.stats.get('chunks'):return
        if isinstance(self.encoder,Encoder) and (not encoder_exe().is_file() or not checkpoint_ready()):
            p.message='FTS5 pronto · encoder da preparare'
            p.retry=now()+60
            return
        with self.io:
            p.message='FTS5 pronto · avvio NPU'
            self.encoder.ensure(self.manager,check)
            if p.stats['vectors']<p.stats['chunks']:
                p.message='FTS5 pronto · calcolo vettori'
                p.stats={**p.stats,**catalog.fill(p.root,self.hot,self.encoder.embed,check,p.change)}
                with self.lock:p.invalidate()
            if p.stats['vectors']==p.stats['chunks']:p.message='FTS5 + FAISS pronti'

    def run(self):
        while not self.stop.is_set():
            delay=1
            try:
                if self.age and now()>=self.next_cleanup:
                    self.next_cleanup=now()+60
                    self.history.sweep(walltime.time())
                    with self.lock:
                        active={catalog.db_path(p).name for p in self.projects}
                        self.age.sweep(walltime.time(),active)
                        if self.age.blocked.intersection(active):
                            self.next_cleanup=0
                            self.last_search={}
                            if self.manual and catalog.db_path(self.manual).name in self.age.blocked:
                                self.manual=None
                self.reconcile()
                if not self.projects:
                    self.bank=False
                    self.next_check=0
                    self.blocked=''
                    continue
                self.blocked=self.busy()
                if self.blocked:
                    if self.proc and self.blocked!='Pausa durante la generazione':
                        self.encoder.close()
                    continue
                with self.lock:
                    ready=[p for p in self.projects.values() if
                        (p.due<=now() and (p.full or p.dirty or p.recheck<=now())) or
                        (not p.due and p.retry<=now() and p.stats.get('chunks') and
                        (p.stats['vectors']<p.stats['chunks'] or not self.encoder.running()))]
                    if not ready:continue
                    p=min(ready,key=lambda entry:entry.last)
                    p.last=now()
                try:self.work(p)
                except Paused:
                    if p.message=='Aggiornamento FTS5':p.full=True
                    p.message='In attesa'
                except Exception as exc:
                    if p.message=='Aggiornamento FTS5' or not p.stats:
                        p.full=True
                        p.first=now()
                        p.due=now()+30
                    p.retry=now()+60
                    p.message='Nuovo tentativo automatico · '+str(exc)[:180]
                    print('Indice:',exc,flush=True)
                delay=.12
            except Exception as exc:
                self.blocked='Monitor · '+str(exc)[:180]
            finally:
                self.wake.wait(delay)
                self.wake.clear()
        self.reconcile()
