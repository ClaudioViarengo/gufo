"""Isolated EVO-X3 runtime. Importing this module never opens a device."""
import hashlib, json, os, re, socket, subprocess, threading, time, sys
from pathlib import Path
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parent
X2 = Path(os.environ['LOCALAPPDATA'])/'Gufo-EVO-X2'
RUNTIME = ROOT/'runtime' if (ROOT/'suite.json').is_file() else X2/'gufo-0.44.0'
EXE = ROOT/'bin/gufo-x3.exe'
BASE = ROOT/'rollback/gufo-local.exe'
PROFILES = ROOT/'hybrid.json'
REPORTS = ROOT/'reports'
CHECKPOINT = ROOT/'embeddinggemma-2'
LOCK = threading.RLock()
STAGES = {'gpu':'GPU only', 'dflash':'DFlash2 FC', 'vision':'Vision',
          'prefill':'Prefill', 'prefill_vision':'Prefill + Vision'}
def default_stage(valid):
    # The model accepts images via --mmproj. Only its last projection uses the NPU.
    for stage in ('prefill_vision','prefill','vision','gpu'):
        if stage in valid:return stage
    return 'gpu'

def accepts_images(v):
    path=v.get('mmproj')
    return bool(path and Path(path).is_file() and v.get('model_family')!='qwen3moe_42b')


def mode_for(preset,modes):
    valid=stages(preset['settings'])
    default=default_stage(valid)
    saved=modes.get(preset['id'],default)
    return saved if saved in ['auto',*valid] else default

def environment(stage):
    return {'GUFO_X3_STAGE':stage, 'GUFO_NPU_DESIGNS':str(RUNTIME/'npu'),
            'PATH':str(RUNTIME)+os.pathsep+os.environ.get('PATH',''),
            'ROCBLAS_TENSILE_LIBPATH':str(RUNTIME/'rocblas/library/gfx1151'),
            'HIPBLASLT_TENSILE_LIBPATH':str(RUNTIME/'hipblaslt/library/gfx1151'),
            'GUFO_TURBO_DIR':str(ROOT/'turbo')}

def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))

def write(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.'+os.urandom(5).hex()+'.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
    tmp.replace(path)

def document():
    return read(ROOT/'launcher-coding.json')

def stages(v):
    modes=['gpu']
    family=v['model_family']
    if family in ('inkling_2_mini','qwen4_35b_a3b','qwen38_27b','qwen3moe_42b'):
        modes.append('prefill')
    if family in ('inkling_2_mini','qwen4_35b_a3b'):
        if v['speculative']=='dflash2' and Path(v.get('dflash_model','')).is_file():
            modes.append('dflash')
    if family in ('inkling_2_mini','qwen4_35b_a3b','qwen38_27b') and accepts_images(v):
        modes.append('vision')
        if 'prefill' in modes:modes.append('prefill_vision')
    return modes

def fingerprint(row):
    # No GGUF content is read by this check.
    v=row['settings']
    meta=[]
    paths=[EXE,BASE,ROOT/'benchmark_x3.py',ROOT/'hybrid.py',ROOT/'turbo/mode.txt',
           *(Path(v.get(k,'')) for k in ('model','dflash_model','mmproj','mtp_model'))]
    model=Path(v['model'])
    if '-00001-of-' in model.name:
        paths.extend(model.parent.glob(model.name.replace('-00001-of-','-*-of-')))
    paths.extend((RUNTIME/'npu/bfpgemm').glob('*'))
    for p in paths:
        if p.is_file():
            st=p.stat()
            meta.append([str(p),st.st_size,st.st_mtime_ns])
    return hashlib.sha256(json.dumps([row,meta],sort_keys=True).encode()).hexdigest()

def recommendation(row):
    path=REPORTS/'recommendations.json'
    if path.exists():
        rec=read(path).get(row['id'],{})
        if rec.get('fingerprint')==fingerprint(row) and rec.get('stage') in stages(row['settings']):
            return rec['stage']
    return 'gpu'

def selected(name,cmd):
    matches=[p for p in document()['presets'] if p['settings']['served_model_name']==name]
    if len(matches)!=1:return 'gpu'
    row=matches[0]
    v=row['settings']
    key=mode_for(row,read(PROFILES))
    if key=='auto':key=recommendation(row)
    if key not in stages(v):return 'gpu'
    args={'--context':str(v['context']),'--speculative':v['speculative']}
    if key=='dflash':args['--dflash-model']=v['dflash_model']
    if key in ('vision','prefill_vision'):args['--mmproj']=v['mmproj']
    if any(k not in cmd or cmd[cmd.index(k)+1]!=val for k,val in args.items()):return 'gpu'
    head=sys.modules['__main__'].select_head(v['model'],v['speculative'])
    if Path(cmd[cmd.index('--model')+1]).resolve()!=head.resolve():return 'gpu'
    return key

def occupied(port):
    with socket.socket() as sock:
        sock.settimeout(.3)
        return sock.connect_ex(('127.0.0.1',port))==0

def idle_lm_studio():
    cli=Path.home()/'.lmstudio/bin/lms.exe'
    if not cli.is_file():return False
    try:
        proc=subprocess.run([str(cli),'ps','--json'],capture_output=True,timeout=10,
                            creationflags=subprocess.CREATE_NO_WINDOW)
        return proc.returncode==0 and json.loads(proc.stdout.decode('utf-8-sig'))==[]
    except (OSError,ValueError,subprocess.TimeoutExpired):return False

def guard(benchmark=False,own=None,chat=None):
    # Retired X2 used 8080. Generic HTTP previews there do not use GPU memory.
    # The process check below still catches Gufo and llama-server on any port.
    ports=[1234,18185,18080,18186]
    if (X2/'client-api.key').is_file():ports.append(8080)
    if chat:ports.remove(18080)
    if benchmark:ports.append(18090)
    used=[str(p) for p in ports if occupied(p) and not (p==1234 and idle_lm_studio())]
    if used:raise ValueError('Porta occupata. Nessun servizio interrotto. Porte '+', '.join(used))
    if not EXE.is_file():raise ValueError('Compila EVO-X3 prima di avviare i modelli.')
    # Refuse concurrent Gufo workers even on nonstandard ports.
    tasks=subprocess.check_output(['tasklist.exe','/FO','CSV','/NH'],
        creationflags=subprocess.CREATE_NO_WINDOW,timeout=10).lower()
    if chat:
        tasks=b'\n'.join(line for line in tasks.splitlines() if not line.startswith(
            tuple(('"'+exe+'","'+str(int(chat))+'",').encode()
                  for exe in ('gufo-x3.exe','gufo-x3-kv.exe'))))
    if own and own.poll() is None:
        tasks=b'\n'.join(line for line in tasks.splitlines() if not line.startswith(
            ('"'+Path(own.args[0]).name.lower()+'","'+str(own.pid)+'",').encode()))
    if re.search(rb'^"(gufo(?:-local|-evo2?|-x3(?:-kv)?)?|llama-server)\.exe"',tasks,re.M):
        raise ValueError('Motore già attivo. Attendi che la macchina sia libera.')

@contextmanager
def exclusive():
    import msvcrt
    with open(ROOT/'exclusive.lock','a+b') as f:
        f.seek(0)
        try:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:raise ValueError('È già attivo un processo EVO-X3.')
        try:yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)

def ordered():
    return sorted(document()['presets'],key=lambda r:r['settings']['model_family']!='inkling_2_mini')

def plan():
    return [dict(id=r['id'],name=r['name'],context=r['settings']['context'],
                 stages=['x2']+stages(r['settings']),fingerprint=fingerprint(r)) for r in ordered()]

def mount(app,manager,stop):
    from flask import request,jsonify
    from evo_bench import ram
    from semantic import checkpoint_ready,DIM
    from project_service import Service
    from models import MODEL_FAMILIES
    index=Service(manager)
    app.extensions['x3_index']=index
    manager.index=index
    @app.route('/api/hybrid',methods=['GET','POST'])
    def hybrid_view():
        with LOCK:
            doc=document()
            modes=read(PROFILES)
            if request.method=='POST':
                a=request.get_json()
                row=next((p for p in doc['presets'] if p['id']==a.get('id')),None)
                if not row or a.get('mode') not in ['auto']+stages(row['settings']):
                    return jsonify(error='Modalità o preset non disponibile.'),400
                modes[row['id']]=a['mode']
                write(PROFILES,modes)
            snap=manager.snapshot()
            rows=[]
            for p in ordered():
                v=p['settings']
                family=MODEL_FAMILIES.get(v['model_family'],{})
                supported=stages(v)
                saved=mode_for(p,modes)
                rows.append(dict(id=p['id'],name=p['name'],model=v['served_model_name'],
                                 speculative=v.get('speculative','off'),
                                 supports_dflash='dflash2' in family.get('speculative',[]),
                                 draft_ok=Path(v.get('dflash_model') or '').is_file(),
                                 modes={k:STAGES[k] for k in supported},
                                 mode=saved,default_mode=default_stage(supported),images=accepts_images(v),
                                 auto=STAGES[recommendation(p)]))
            index_status=index.status()
            return jsonify(presets=rows,selected=doc['selected_preset'],compiled=EXE.is_file(),
                embedding=dict(files=checkpoint_ready(),dimensions=DIM,root=read(ROOT/'progetto.json')['root'],
                               running=index.encoder.running(),
                               ready=index.encoder.running() and index.encoder.ready.is_set()),
                loop_info=(manager.last_loop if isinstance(getattr(manager,'last_loop',None),dict)
                    and manager.last_loop.get('pid')==snap.get('pid') else dict(state='clear',cycles=0,period=0)),
                budget=getattr(manager,'last_budget',None) if snap['state']=='ready' else None,
                chat=dict(state=snap['state'],model=snap.get('model_name') if snap.get('pid') else None,
                          speculative=snap.get('loaded_speculation'),dispatch=snap.get('x3_dispatch'),
                          stages=snap.get('x3_stages',{}),
                          stage=getattr(manager,'x3stage','gpu') if snap.get('pid') else None),
                design=all((RUNTIME/'npu/bfpgemm'/n).is_file() for n in ('bfpgemm.xclbin','bfpgemm_dispatch.dll')),
                memory=ram(),stage=STAGES.get(getattr(manager,'x3stage','gpu')) if snap.get('pid') else None,
                events=[line for line in snap.get('logs',[]) if '[x3]' in line][-4:],
                metrics=snap.get('metrics') or {},index=index_status)
    @app.post('/api/hybrid/plan')
    def export_plan():
        return jsonify(plan=plan(),execution='manual')
    @app.post('/api/hybrid/search')
    def search():
        try:
            a=request.get_json()
            return jsonify(results=index.search(a.get('query'),a.get('root')))
        except (ValueError,OSError,RuntimeError) as err:return jsonify(error=str(err)),400
    @app.post('/api/hybrid/automatic')
    def automatic():
        index.settings(request.get_json())
        return jsonify(saved=True)
    @app.post('/api/hybrid/resume')
    def resume_index():
        index.resume()
        return jsonify(resumed=True)
    @app.post('/api/hybrid/stop-index')
    def stop_index():
        index.close()
        return jsonify(stopped=True)
    @app.post('/api/hybrid/index')
    def build_index():
        try:
            payload=request.get_json()
            if not isinstance(payload,dict):raise ValueError('Richiesta non valida.')
            index.start(payload.get('root'))
            return jsonify(started=True)
        except (ValueError,OSError,RuntimeError) as err:return jsonify(error=str(err)),400
