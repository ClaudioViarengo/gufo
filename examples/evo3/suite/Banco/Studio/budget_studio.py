"""Budget delle sole prove Gufo X3. Il gateway legge lo stato al prossimo turno."""
import json,time,threading,os,http.client,secrets
from pathlib import Path
import gufo_produzione as prod

def options(data):
    if data is None:data={}
    if not isinstance(data,dict):raise ValueError("Budget non valido")
    mode=data.get('mode','preset')
    base=data.get('base',8192)
    if mode not in ('adaptive','fixed','preset') or type(base) is not int or not 1<=base<=2147483647:
        raise ValueError("Usa un budget positivo o scegli Da preset.")
    return dict(mode=mode,base=base)

class Budget:
    def __init__(self,j):
        self.spec=options(j.get('budget'))
        self.name=j['model']
        self.enabled=self.name.startswith('gufo-evox3/') and prod.current.provider=='gufo-evox3'
        self.file=prod.X3/'cache/studio-reasoning.json'
        self.ident=j['id']
        self.lock=threading.Lock()
        self.closed=False
        self.last=None
        self.when=0
        self.seen=None

    def send(self,g=None):
        if not self.enabled:return
        with self.lock:
            if self.closed:return
            if g:
                with g.lock:counts=g.summary(time.time())
            else:counts={}
            activity={k:counts.get(k,0) for k in ('probes','repeats','turns')}
            if activity==self.last and time.monotonic()-self.when<8:return
            body=dict(**self.spec,**activity,id=self.ident,model=self.name,at=time.time())
            self.file.parent.mkdir(parents=True,exist_ok=True)
            tmp=self.file.with_suffix('.'+secrets.token_hex(5)+'.tmp')
            try:
                tmp.write_text(json.dumps(body),encoding='utf8')
                for i in range(4):
                    try:os.replace(tmp,self.file);break
                    except PermissionError:
                        if i==3:raise
                        time.sleep(.015)
            finally:tmp.unlink(missing_ok=True)
            self.last=activity
            self.when=time.monotonic()

    def status(self):
        if not self.enabled:return None
        c=http.client.HTTPConnection('127.0.0.1',18090,timeout=.45)
        try:
            key=(prod.X3/'client-api.key').read_text('ascii').strip()
            c.request('GET','/v1/gufo/status',headers={'Authorization':'Bearer '+key})
            r=c.getresponse()
            if r.status==200:
                data=json.loads(r.read(16384))
                info=data.get('budget') or {}
                if info.get('job')==self.ident:self.seen=info
        except (ValueError,OSError,http.client.HTTPException):pass
        finally:c.close()
        return self.seen

    def close(self):
        with self.lock:
            self.closed=True
            if self.enabled and self.file.is_file():
                try:
                    if json.loads(self.file.read_text('utf8')).get('id')==self.ident:self.file.unlink(missing_ok=True)
                except (ValueError,OSError):pass
