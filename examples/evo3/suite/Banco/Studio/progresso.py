"""Monitoraggio passivo della prova. Nessun prompt o testo generato viene memorizzato."""
from collections import deque
from pathlib import Path
import hashlib
import http.client
import json
import os
import re
import threading
import time
import importlib.util

# Standalone metrics readers may run without Studio's parent on sys.path.
try:
    import gufo_produzione as prod
except ModuleNotFoundError as e:
    if e.name!='gufo_produzione':raise
    prod=None
read_window=None
if prod is not None and (prod.X3/'read_window.py').is_file():
    _spec=importlib.util.spec_from_file_location('gufo_read_window',prod.X3/'read_window.py')
    read_window=importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(read_window)

# Require both repeated work and elapsed time. Long prefill or a single long
# generation alone must never trigger this guard.
WARN_S=300
STOP_S=600
WINDOW=64
MIN_PROBES=40
MIN_REPEATS=12
MIN_TURNS=4
READS={'read','grep','glob','skill','list','search','gufo_search_project'}
WRITES={'write','edit','apply_patch','multiedit','patch','create_file'}
SKIP={'node_modules','.git','.cache','.vite','__pycache__','.playwright-cli','coverage','.next','.turbo','venv','.venv','target'}
def changed_at(path):
    newest=0
    if not path.is_dir():return None
    def fail(e):raise e
    try:
        for folder,dirs,files in os.walk(path,followlinks=False,onerror=fail):
            dirs[:]=[d for d in dirs if d not in SKIP and not (Path(folder)/d).is_junction()]
            for name in files:
                f=Path(folder)/name
                if f.is_symlink() or f.suffix in ('.log','.tmp','.tsbuildinfo'):continue
                try:newest=max(newest,f.stat().st_mtime)
                except FileNotFoundError:continue
    except OSError:return None
    return newest

class LoopDetected(Exception):pass

class Guard:
    def __init__(self,workspace,start,coverage=True):
        self.coverage=coverage and read_window is not None
        self.workspace=Path(workspace)
        self.lock=threading.RLock()
        self.start=start
        self.progress=start
        self.last_edit=None
        self.turn=0
        self.probes=deque(maxlen=WINDOW)
        self.last_tool=None
        self.last_event=start
        self.warning=False
        self.checked=0
        self.validations=deque(maxlen=32)
        self.last_shell=None
        self.uncertain=False

    def reset(self,at,edit=False):
        self.progress=max(self.progress,at)
        if edit:self.last_edit=max(self.last_edit or 0,at)
        if edit:self.validations.clear()
        self.probes.clear()
        self.warning=False
        self.last_shell=None

    def scan(self,now,force=False):
        if not force and now-self.checked<5:return
        self.checked=now
        modified=changed_at(self.workspace)
        self.uncertain=modified is None
        if modified is not None and modified>self.progress:
            self.reset(min(now,modified),True)

    def event(self,e,replay=False):
        kind=e.get('type')
        part=e.get('part') or {}
        at=float(e.get('timestamp') or time.time()*1000)/1000
        with self.lock:
            self.last_event=max(self.last_event,at)
            if kind=='step_finish':
                self.turn+=1
                if not replay and part.get('reason')=='tool-calls':
                    self.check(at)
                return
            if kind!='tool_use':return
            tool=str(part.get('tool') or '').lower()
            state=part.get('state') or {}
            args=state.get('input') or {}
            if not isinstance(args,dict):args={}
            ok=state.get('status')=='completed'
            self.last_tool=tool
            if ok and tool in WRITES:
                self.reset(at,True)
                return
            if ok and tool not in READS and tool not in ('shell','bash','powershell'):
                self.reset(at)
                return
            # A different test/build command can represent genuine progress.
            # Repeated identical commands without file changes are still probes.
            if tool in ('shell','bash','powershell') and ok:
                cmd=str(args.get('command','')).strip()
                inspect=re.match(r'(?i)^(rg|grep|ls|dir|cat|pwd|type|find|git (status|diff|log)|get-(childitem|content|item)|select-string)\b',cmd)
                if self.coverage and not inspect:
                    # A PowerShell assignment followed by a read also leaves the tree unchanged.
                    # File changes are always detected independently by scan().
                    inspect=re.search(r'(?i)\b(?:get-content|get-childitem|get-item|select-string|measure-object|readalltext|readalllines|readfileSync)\b',cmd)
                if not inspect:
                    # A different display limit is not a new verification. Keep real command options.
                    if self.coverage:
                        cmd=re.sub(r'(?i)\s*(?:2>&1\s*)?\|\s*(?:Select-Object|select)\s+-(?:First|Last)\s+\d+\s*$','',cmd).strip()
                        cmd=re.sub(r'\s+2>&1$','',cmd).strip()
                        args={'command':cmd}
                    sign=hashlib.sha256(cmd.encode()).digest()
                    first=sign not in self.validations if self.coverage else sign!=self.last_shell
                    if first:
                        self.reset(at)
                        if self.coverage:self.validations.append(sign)
                        self.last_shell=sign
                        return
            if at<self.progress:return
            if self.coverage:
                token=read_window.observation(tool,args,state.get('output') if ok else None)
            else:
                key={k:v for k,v in args.items() if k not in ('description','timeout')}
                token=hashlib.sha256(json.dumps([tool,key],sort_keys=True,default=str).encode()).digest()
            self.probes.append((token,self.turn))

    def summary(self,now):
        n=len(self.probes)
        repeats=read_window.repeats(self.probes) if self.coverage else n-len({k for k,_ in self.probes})
        turns=len({t for _,t in self.probes})
        idle=max(0,int(now-self.progress))
        self.warning=bool(not self.uncertain and idle>=WARN_S and n>=12 and repeats>=6 and turns>=2)
        return dict(idle_s=idle,last_edit=self.last_edit,last_tool=self.last_tool,last_event=self.last_event,
                    probes=n,repeats=repeats,turns=turns,warning=self.warning,limit_s=STOP_S,
                    min_probes=MIN_PROBES,min_repeats=MIN_REPEATS,uncertain=self.uncertain)

    def check(self,now):
        with self.lock:
            if now-self.progress<WARN_S or len(self.probes)<12:return
            self.scan(now,True)
            s=self.summary(now)
            if (not self.uncertain and s['idle_s']>=STOP_S and s['probes']>=MIN_PROBES
                    and s['repeats']>=MIN_REPEATS and s['turns']>=MIN_TURNS):
                raise LoopDetected(f"Ciclo improduttivo · {s['idle_s']//60} min senza progressi, "
                                   f"{s['repeats']} ripetizioni su {s['probes']} operazioni in {s['turns']} passaggi. "
                                   "Prova fermata. Puoi usare Continua.")

    def snapshot(self):
        with self.lock:
            now=time.time()
            self.scan(now)
            return self.summary(now)

def sample_gufo(model):
    target={'gufo-evox3':18080,'gufo-evox2':8080}.get(model.partition('/')[0])
    if not target:return None
    def get(path):
        c=http.client.HTTPConnection('127.0.0.1',target,timeout=.55)
        try:
            c.request('GET',path)
            r=c.getresponse()
            if r.status!=200:raise ValueError('Motore non disponibile')
            return r.read(131072)
        finally:c.close()
    slots=json.loads(get('/slots'))
    if not slots or any(s.get('model')!=model.partition('/')[2] for s in slots):return None
    live=[s for s in slots if s.get('is_processing')]
    values={}
    for line in get('/metrics').decode().splitlines():
        if line.startswith('llamacpp:'):
            key,raw,*_=line.split()
            values[key.split(':',1)[1]]=float(raw)
    decoded=sum(int(t.get('n_decoded',0)) for s in live for t in (s.get('next_token') or []))
    return dict(generated=int(values['tokens_predicted_total']),prompt=int(values['prompt_tokens_total']),
                cached=int(values.get('prompt_tokens_cached_total',0)),current=decoded,
                processing=int(values.get('requests_processing',len(live))),
                pending=int(values.get('requests_deferred',0)),at=time.time())

class Live:
    def __init__(self,model):
        self.model=model
        self.last=None
        self.history=deque(maxlen=4)
    def sample(self):
        try:raw=sample_gufo(self.model)
        except (OSError,ValueError,TypeError,KeyError,http.client.HTTPException):
            raw=None
        if raw is None:
            self.history.clear()
            self.last=None
            return
        t=time.monotonic()
        if self.history and (raw['generated']<self.history[-1][1] or t-self.history[-1][0]>5):
            self.history.clear()
        self.history.append((t,raw['generated']))
        start,n=self.history[0]
        raw['tps']=round((raw['generated']-n)/(t-start),2) if t-start>=.5 else None
        self.last=raw
