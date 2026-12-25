"""Native encoder and source policy. No device is opened at import time."""
import json, math, os, re, subprocess, threading, urllib.request
from pathlib import Path
import hybrid as h
import struct

PORT=18187
DIM=768
VECTOR=struct.Struct(f'<{DIM}f')
MANIFEST=h.ROOT/'source/src/models/embedding_gemma2/models.lock.json'
WEIGHTS=h.read(MANIFEST)['models']['embeddinggemma-2']['weights']
REVISION=WEIGHTS['source']['revision']
def checkpoint_ready():
    try:
        return all((h.CHECKPOINT/f['path']).stat().st_size==f['size'] for f in WEIGHTS['files'])
    except OSError:
        return False

def slices(text):
    # Keep continuation lines from long statements, with source offsets for revalidation.
    start=0
    while start<len(text):
        end=min(start+2400,len(text))
        if end<len(text):
            split=text.rfind('\n',start+1200,end)
            if split>=0:end=split+1
        if text[start:end].strip():yield start,end,text[start:end]
        if end==len(text):break
        start=end-160

MODEL='embeddinggemma-2'
IGNORE={'vendor','node_modules','target','out','build','dist','__pycache__','venv',
        'rollback','coverage','secrets','credentials','bin','obj','third_party'}
EXT={'.py','.rs','.ts','.tsx','.js','.jsx','.go','.cpp','.hpp','.c','.h','.hip',
     '.cs','.java','.kt','.swift','.rb','.vue','.svelte','.css','.sql','.md'}
SENSITIVE=re.compile(r'(?i)private.key|api[_-]?key\s*[:=]|password\s*[:=]|bearer\s+\S+|(?:ghp_|sk-)[a-zA-Z0-9]{15}')
def encoder_exe():
    # The full release includes the XDNA embedding provider even before a custom chat build.
    return h.EXE if h.EXE.is_file() else h.RUNTIME/'gufo.exe'

def protected_workspace(root):
    for base in (root,*root.parents):
        if base.name.lower().startswith('gufo-produzione-') or (base.name.lower()=='studio' and (base/'stato.json').exists()):
            studio=base if base.name.lower()=='studio' else base/'Studio'
            if root.is_relative_to(studio/'prove'):
                parts=root.relative_to(studio/'prove').parts
                if parts and re.fullmatch('T-[a-f0-9]{12}',parts[0],re.I) and (
                        len(parts)==1 or parts[1].lower()=='progetto'):return False
            return True
    return False

def config(folder=None, *, allow_missing=False):
    cfg=h.read(h.ROOT/'progetto.json')
    if folder is not None:
        if not isinstance(folder,str):raise ValueError('Percorso non valido.')
        cfg['root']=folder.strip()
    if not cfg['root']:raise ValueError('Imposta la cartella del progetto in progetto.json.')
    root=Path(cfg['root'])
    if not root.is_absolute() or str(root).startswith('\\\\'):raise ValueError('Scegli una cartella locale assoluta.')
    if allow_missing and ('..' in root.parts or any(
            ':' in p or p.endswith((' ','.')) or (os.path.isreserved(p) if hasattr(os.path,'isreserved')
            else Path(p).is_reserved()) for p in root.parts[1:])):
        raise ValueError('Percorso di progetto non valido.')
    root=root.resolve(strict=not allow_missing)
    if (not root.is_dir() and (not allow_missing or root.exists())) or root in (Path(root.anchor),Path.home(),h.ROOT) or h.ROOT.is_relative_to(root):
        raise ValueError('Scegli la cartella di un singolo progetto.')
    if root.is_relative_to(h.ROOT/'rollback') or root.is_relative_to(h.ROOT/'opencode'):
        raise ValueError('Scegli una cartella di sorgenti.')
    if (str(root).startswith('\\\\') or root.is_relative_to(h.X2)
            or root.is_relative_to(Path(os.environ['LOCALAPPDATA']))
            or root in (Path.home()/'Documents',Path.home()/'Desktop',Path.home()/'Downloads')
            or any(part.startswith('.') for part in root.parts)
            or any(root.is_relative_to(h.ROOT/x) for x in ('cache','embeddinggemma-2','search-packages'))
            or protected_workspace(root)):
        raise ValueError('Percorso riservato. Scegli una cartella di sorgenti.')
    cfg['root']=str(root)
    return root,cfg

class Encoder:
    def __init__(self):
        self.proc=None
        self.job=None
        self.lock=threading.RLock()
        self.ready=threading.Event()
        self.stopping=threading.Event()
        self.net=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def running(self):
        proc=self.proc
        return proc is not None and proc.poll() is None

    def close(self):
        self.ready.clear()
        self.stopping.set()
        with self.lock:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
                self.proc.wait(timeout=10)
            if self.job:self.job.close()
            self.job=None
            self.proc=None
    def ensure(self,manager,check):
        with self.lock:
            if self.proc and self.proc.poll() is not None:self.close()
            check()
            if self.proc:return
            self.stopping.clear()
            if not self.proc:
                if not encoder_exe().is_file():raise ValueError('Manca il motore NPU Gufo.')
                if h.occupied(PORT):raise ValueError('Porta embedding occupata.')
                if not checkpoint_ready():raise ValueError('Checkpoint EmbeddingGemma 2 incompleto. Usa Prepara-Embedding.ps1.')
                from windows_job import WindowsJob
                self.job=WindowsJob()
                env=dict(os.environ,**h.environment('embedding'),HIP_VISIBLE_DEVICES='-1')
                with (h.ROOT/'embedding.log').open('ab') as log:
                    self.proc=subprocess.Popen([encoder_exe(),'serve','embedding','--host','127.0.0.1','--port',str(PORT),
                       '--model',h.CHECKPOINT,'--npu'],cwd=encoder_exe().parent,env=env,
                       stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
                try:self.job.assign(self.proc)
                except OSError:
                    self.proc.terminate()
                    self.job.close()
                    self.job=None
                    self.proc=None
                    raise
        try:
            for _ in range(360):
                check()
                if not self.proc or self.proc.poll() is not None:raise RuntimeError('Controlla embedding.log.')
                try:
                    with self.net.open(f'http://127.0.0.1:{PORT}/ready',timeout=2) as res:
                        health=json.load(res)
                        if health.get('status')=='ready':
                            if health.get('model')!=MODEL:raise RuntimeError('Encoder inatteso.')
                            self.ready.set()
                            break
                except OSError:pass
                if self.stopping.wait(1):raise RuntimeError('Avvio annullato.')
            else:raise RuntimeError('Timeout del servizio embedding.')
        except Exception:
            self.close()
            raise

    def embed(self,texts,timeout=180):
        if self.stopping.is_set() or not self.proc or self.proc.poll() is not None:raise RuntimeError('Servizio embedding inattivo.')
        body=json.dumps(dict(model=MODEL,input=texts,dimensions=DIM)).encode()
        req=urllib.request.Request(f'http://127.0.0.1:{PORT}/v1/embeddings',body,{'Content-Type':'application/json'})
        with self.net.open(req,timeout=timeout) as res:rows=json.load(res)['data']
        vectors=[]
        if len(rows)!=len(texts):raise ValueError('Numero di vettori errato.')
        for i,row in enumerate(sorted(rows,key=lambda x:x['index'])):
            v=row['embedding']
            if i!=row['index'] or len(v)!=DIM or not all(math.isfinite(x) for x in v):
                raise ValueError('Embedding non valido.')
            norm=math.sqrt(sum(x*x for x in v))
            if norm<=0:raise ValueError('Embedding nullo.')
            vectors.append([x/norm for x in v])
        return vectors

