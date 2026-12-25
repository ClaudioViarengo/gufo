"""Local, single-flight paired prefill tests. No chat content is stored."""
import http.client, json, os, re, secrets, threading, time
from pathlib import Path
from urllib.parse import urlsplit
from collections import deque
from datetime import datetime

SIZES=(4096,102400,131072,196608,262144)
def ram():
    import ctypes as c
    class Mem(c.Structure):
        _fields_=[('size',c.c_uint32),('load',c.c_uint32)]+[(s,c.c_ulonglong) for s in 'total avail commit free virtual unused other'.split()]
    m=Mem();m.size=c.sizeof(m)
    if not c.windll.kernel32.GlobalMemoryStatusEx(c.byref(m)):return {}
    return {f:round(getattr(m,f)/2**30,2) for f in ('total','avail','commit','free')}

class Bench:
    def __init__(self,root,snapshot):
        self.path=Path(root)/'performance-results.json'
        self.fail_path=Path(root)/'performance-failures.json'
        try:self.failures=json.loads(self.fail_path.read_text('utf8'))[-40:]
        except (OSError,ValueError):self.failures=[]
        self.snapshot=snapshot
        self.lock=threading.Lock()
        self.cancel=threading.Event()
        self.conn=None
        self.state={'active':False,'stage':'Pronto'}
        try:self.history=json.loads(self.path.read_text('utf8'))[-60:]
        except (OSError,ValueError):self.history=[]
    def status(self):
        return dict(self.state,history=self.history,failures=self.failures)
    def stop(self):
        import socket
        self.cancel.set()
        try:self.conn.sock.shutdown(socket.SHUT_RDWR)
        except (OSError,AttributeError):pass
    def guard(self):
        s=self.snapshot()
        if self.cancel.is_set():raise ValueError('Test annullato')
        if s['pid']!=self.pid or s['state']!='ready':raise ValueError('Il server è cambiato o si è fermato.')
        if ram().get('avail',10)<1.5:raise ValueError('Test sospeso: meno di 1,5 GiB di RAM disponibili.')
    def request(self,path,payload=None,stream=False):
        self.guard()
        c=self.conn=http.client.HTTPConnection('127.0.0.1',self.port,timeout=900 if stream else 30)
        try:
            start=time.monotonic()
            c.request('POST' if payload is not None else 'GET',path,json.dumps(payload).encode() if payload is not None else None,{'Content-Type':'application/json'})
            res=c.getresponse()
            if res.status!=200:raise ValueError('Gufo HTTP %s: %s'%(res.status,res.read(360).decode(errors='replace')))
            if not stream:return res.read()
            first=None;usage={};done=False;reason=None
            for line in res:
                if self.cancel.is_set():raise ValueError('Test annullato')
                if not line.startswith(b'data:'):continue
                piece=line[5:].strip()
                if piece==b'[DONE]':done=True;break
                data=json.loads(piece)
                if data.get('error'):raise ValueError(str(data['error'])[:200])
                usage=data.get('usage') or usage
                for item in data.get('choices',[]):
                    if item.get('finish_reason'):reason=item['finish_reason']
                    if item.get('delta',{}).get('content') and first is None:first=time.monotonic()
            if first is None or not(done or reason):raise ValueError('Risposta incompleta.')
            return usage,round((first-start)*1000),round(time.monotonic()-start,3)
        finally:
            c.close()
            self.conn=None
    def metrics(self):
        vals={}
        for line in self.request('/metrics').decode().splitlines():
            if line.startswith('llamacpp:'):
                k,n,*_=line.split()
                vals[k[9:]]=float(n)
        if vals.get('requests_processing',1) or vals.get('requests_deferred',1):
            raise ValueError('Server occupato. Riprova a coda vuota.')
        return vals
    def start(self,target):
        with self.lock:
            if self.state['active']:raise ValueError('Benchmark già in corso.')
            s=self.snapshot()
            if s['state']!='ready':raise ValueError('Avvia prima il modello.')
            url=urlsplit(s['base_url'])
            if url.hostname!='127.0.0.1' or not url.port:raise ValueError('Solo server locali.')
            self.pid=s['pid'];self.port=url.port;self.model=s['model_name']
            args=s['command']
            def arg(f,d):return args[args.index(f)+1] if f in args else d
            self.ctx=int((s.get('props') or {}).get('default_generation_settings',{}).get('n_ctx') or arg('--context',0))
            if target not in SIZES or target>self.ctx:raise ValueError('Seleziona una finestra entro il contesto attivo.')
            self.config=dict(model=self.model,context=self.ctx,target=target,mode=arg('--speculative','off'),cache=arg('--cache-ram-bytes','auto'),vision='--mmproj' in args)
            self.cancel.clear()
            self.state=dict(active=True,stage='Preparazione',since=time.time(),target=target)
            threading.Thread(target=self.run,daemon=True).start()
    def run(self):
        try:
            self.metrics()
            target=self.config['target']
            size=min(target,self.ctx-1024)
            seed=secrets.token_hex(6)
            # Changing the first line isolates tests. Reuse identical code on the second turn.
            sample=''.join('def item_%05d(x): return x + %d\n'%(i,(i*71)%997) for i in range(256))
            def count(s):return len(json.loads(self.request('/tokenize',{'content':s}))['tokens'])
            n=count(sample)
            if not 100<n<100000:raise ValueError('Tokenizer incompatibile.')
            lines=''.join('def item_%05d(x): return x + %d\n'%(i,(i*71)%997) for i in range(int(size*256/n)+600))
            prefix='Test '+seed+'\n'+lines[:int(len(sample)*(size-95)/n)]
            # Correct the estimate using the loaded tokenizer, keeping one Ki token of headroom.
            for _ in range(3):
                actual=count(prefix)
                if actual<=size-55 and actual>=size-350:break
                prefix=('Test '+seed+'\n'+lines)[:int(len(prefix)*(size-130)/actual)]
            if abs(count(prefix)-size)>512:raise ValueError('Lunghezza non calibrabile per questo tokenizer.')
            rows=[]
            for i,phase in enumerate(('iniziale','riuso')):
                self.state.update(stage='Passaggio %d/2 · %s'%(i+1,phase))
                before=self.metrics()
                payload=dict(model=self.model,temperature=0,stream=True,stream_options={'include_usage':True},
                    max_tokens=96,reasoning_effort='off',messages=[dict(role='user',content=prefix+'\n# Prova '+str(i)+'\nScrivi i numeri da 1 a 100 separati da virgola, senza altro testo.')])
                usage,ttft,seconds=self.request('/v1/chat/completions',payload,True)
                time.sleep(.5)
                after=self.metrics()
                def diff(k):return after.get(k,0)-before.get(k,0)
                hit=diff('prompt_tokens_cached_total');processed=diff('prompt_tokens_total')
                prompt=usage.get('prompt_tokens') or (hit+processed)
                generated=usage.get('completion_tokens') or diff('tokens_predicted_total')
                if abs(prompt-size)>1024 or abs(prompt-hit-processed)>8 or generated>96 or abs(generated-diff('tokens_predicted_total'))>2:
                    raise ValueError('Traffico concorrente o conteggi incoerenti. Ripeti il test a server libero.')
                def rate(a,b):return round(a/b,2) if b>0 else None
                rows.append(dict(phase=phase,prompt=int(prompt),cached=int(hit),generated=int(generated),ttft=ttft,seconds=seconds,
                    reuse=rate(100*hit,prompt),prefill=rate(processed,diff('prompt_seconds_total')),decode=rate(generated,diff('tokens_predicted_seconds_total')),
                    acceptance=rate(100*diff('spec_decode_num_accepted_tokens_total'),diff('spec_decode_num_draft_tokens_total')),available=ram().get('avail')))
                self.state.update(rows=list(rows))
            entry=dict(self.config,at=datetime.now().isoformat(timespec='seconds'),rows=rows)
            tmp=self.path.with_suffix('.tmp')
            updated=(self.history+[entry])[-60:]
            tmp.write_text(json.dumps(updated,ensure_ascii=False),encoding='utf8')
            os.replace(tmp,self.path)
            self.history=updated
            self.state.update(stage='Completato')
        except Exception as e:
            if not self.cancel.is_set() and ('device_lost' in str(e) or any('event=device_lost' in l for l in self.snapshot().get('logs',[]))):
                self.failures=(self.failures+[dict(self.config,at=datetime.now().isoformat(timespec='seconds'),error='device_lost')])[-40:]
                try:
                    tmp=self.fail_path.with_suffix('.tmp')
                    tmp.write_text(json.dumps(self.failures),'utf8')
                    os.replace(tmp,self.fail_path)
                except OSError:pass
            self.state.update(stage='Annullato' if self.cancel.is_set() else 'Interrotto',error='Test annullato' if self.cancel.is_set() else str(e)[:350])
        finally:self.state.update(active=False)
