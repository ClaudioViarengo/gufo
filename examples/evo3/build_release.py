"""Assemble from an allowlist, verify the upstream runtime and produce separate source/binary artifacts."""
import argparse,hashlib,json,sys,os,re,shutil,zipfile,subprocess
from pathlib import Path
from install import RUNTIME,sha
ROOT=Path(__file__).resolve().parent
VERSION='3.0.0-rc.2'
BASE='Gufo-Suite-'+VERSION
def write(p,t):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(t,encoding='utf8',newline='\n')
def copy(p,to):
    if p.is_symlink() or not p.is_file():raise ValueError(p)
    to.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(p,to)
def tree(p,to,skip=()):
    for f in p.rglob('*'):
        if not f.is_file():continue
        rel=f.relative_to(p)
        if any(part in ('__pycache__','.git','.github','.claude','.agents','.devops',*skip) for part in rel.parts):continue
        if f.suffix.lower() in ('.pyc','.pyo','.log','.pdb','.key','.bak','.gguf','.sqlite','.lockfile','.safetensors','.part','.env','.jsonl'):continue
        copy(f,to/rel)
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def one(s,a,b):
    if s.count(a)!=1:raise ValueError(a)
    return s.replace(a,b)
def bank(b,out):
    for name in ['benchmark.py','diagnostica_gpu.py','confronto.py','gufo_produzione.py','monitora.py','recupero.py',
                 'Studio/studio.py','Studio/budget_studio.py','Studio/motore.py','Studio/progresso.py','Studio/catalogo.py',
                 'Studio/index.html','Studio/app.js','Studio/style.css','Avvio-Progetti/avvia_progetti.py']:
        s=(b/name).read_text('utf-8-sig')
        if name=='gufo_produzione.py':
            s=one(s,"X3=HOME/'Documents/ChatGPT/Local/engine/EVO-X3'","X3=Path(__file__).resolve().parents[1]")
            s=one(s,"CONFIG=HOME/'.config/opencode/opencode.json'","CONFIG=Path(__file__).resolve().parents[1]/'opencode/opencode.json'")
        if name in ('recupero.py','benchmark.py'):
            s=re.sub(r"^cli=home/.*$",'''cli=max((home/'AppData/Roaming/rune-opencode.stable/cli').glob('*/opencode-cli.exe'),key=lambda p:p.stat().st_mtime,default=None)''',s,flags=re.M)
        if name=='Studio/catalogo.py':
            s=one(s,'def lm_models():','def lm_models():\n    if not b.lms.is_file():return')
            s=one(s,'    cfg=target.settings()',"""    if not prod.CONFIG.exists():return
    cfg=target.settings()""")
        if name=='Avvio-Progetti/avvia_progetti.py':
            s=s.split('class Launcher:')[0].replace('import tkinter as tk','').replace('from tkinter import messagebox, ttk','')
        if name=='Studio/studio.py':
            s=s.replace('    from rete import ensure_lan\n    ensure_lan()\n','')
            s=s[:s.index("    elif act=='suite':")]+"    elif act=='suite':os.startfile(self_url())\n"+s[s.index('    else:engine.change(a)'):]
            s=s.replace('os.startfile(self_url())',"os.startfile(URL_FILE.read_text().strip())")
        if name=='Studio/index.html':
            s=one(s,'<nav id="nav"></nav>','<nav id="nav"></nav><a href="http://127.0.0.1:18090/" class="suite-return">Gufo Suite</a>')
        if name=='Studio/style.css':s+='\n.suite-return{color:inherit;padding:12px 16px;display:inline-block}\n'
        write(out/name,s)
def app_files(x,bin_dir,b,tools,out):
    out.mkdir(exist_ok=True,parents=True)
    for name in ('adaptive.py','read_window.py','api_activity.py','gufo_api.py','gufo-coding.py','hybrid.py','local_models.py','project_index.py',
                 'project_service.py','semantic.py','vision-projectors.json','suite_links.py','turbo_gui.py','Prepara-Embedding.ps1','LICENSE-GUI',
                 'source/src/models/embedding_gemma2/models.lock.json','assets/gufo-logo-192.jpg','focused-read/index.ts','opencode-plugin/index.ts'):
        copy(x/name,out/name)
    for name in ['LICENSE','NOTICE','THIRD_PARTY_NOTICES.md']:copy(x/'source'/name,out/name)
    tree(x/'source/licenses',out/'licenses')
    tree(x/'gui',out/'gui')
    tree(x/'tools/installer',out/'tools/installer')
    tree(bin_dir,out/'bin')
    tree(x/'python-3.12.10-gui1',out/'python-3.12.10-gui1',('bin','Scripts'))
    tree(x/'search-packages',out/'search-packages',('bin','tests','testing-unused'))
    for f in (x/'turbo').glob('*.txt'):
        if f.name not in ('mode.txt','model.txt','tbrill-model.txt'):copy(f,out/'turbo'/f.name)
    bank(b,out/'Banco')
    for f in ['Convert-Qwen.ps1','QwenConverter.cs','huggingface.json','multilingual.py']:copy(tools/f,out/f)
    prep=(tools/'prepare_models.py').read_text('utf-8-sig').split('def save(')[0]
    prep=prep.replace('import launcher as app',"sys.path.insert(0,str(root/'search-packages'))")
    prep=prep.replace("        sys.path.insert(0,str(root/'model-tools-evo2.2'))\n",'')
    prep=one(prep,'    save(kind,model,draft_path,vision)','    return model,draft_path,vision')
    write(out/'prepare_models.py',prep)
    for name in ('select_model.py','catalog.json','Models.cmd'):copy(ROOT/name,out/name)
    known={}
    for name,src in (('gufo-x3-search','opencode-plugin'),('gufo-focused-read','focused-read')):
        files=[x/src/'index.ts',*list((x/'rollback').glob('*/'+src+'/index.ts'))]
        known[name]=sorted({digest(f.read_text('utf8')) for f in files if f.is_file()})
    write(out/'suite.json',json.dumps(dict(product='gufo-evox3-suite',version=VERSION,plugins=known),indent=2))
    write(out/'Gufo Suite.cmd','@echo off\ncd /d "%~dp0"\nstart "" "python-3.12.10-gui1\\pythonw.exe" -B -X utf8 "gufo-coding.py"\n')
def scan(folder):
    profile=str(Path.home())
    rules=[profile,profile.replace('\\','/'),profile.replace('\\','\\\\')]
    private=[x for s in rules for x in (s.lower().encode(),s.lower().encode('utf-16le'))]
    hits=[]
    for f in folder.rglob('*'):
        if not f.is_file():continue
        if f.name.lower() in ('opencode.json','progetto.json','launcher-coding.json','stato.json','ibrido.json','hybrid.json','accesso.txt','session.json','session-idle.json','.env') or f.suffix.lower() in ('.gguf','.key','.log','.sqlite','.safetensors','.bak','.jsonl','.pyc'):
            hits.append((str(f.relative_to(folder)),'private file'))
        if f.name=='runtime.zip' and sha(f)==RUNTIME:continue
        raw=f.read_bytes()
        data=raw.lower()
        if f.suffix=='.py':compile(f.read_text('utf8'),str(f), 'exec')
        if re.search(rb'sk-gufo-[a-zA-Z0-9_-]{43}|hf_[a-zA-Z0-9]{28,}|ghp_[a-zA-Z0-9]{30,}',raw):hits.append((str(f.relative_to(folder)),'secret pattern'))
        if any(s in data for s in private) or re.search(rb'gufo-produzione-\d{8}-\d{4}|192\.168\.5\.(?:17[0-9])\b',data):hits.append((str(f.relative_to(folder)),'machine path'))
    if hits:raise ValueError(hits[:20])
def package(folder,output):
    output.parent.mkdir(exist_ok=True,parents=True)
    tmp=output.with_suffix('.tmp')
    with zipfile.ZipFile(tmp,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=5) as z:
        for f in sorted(folder.rglob('*')):
            if f.is_file():z.write(f,folder.name+'/'+f.relative_to(folder).as_posix(),compress_type=zipfile.ZIP_STORED if f.suffix=='.zip' else zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(tmp) as z:
        if z.testzip():raise ValueError('ZIP failed integrity check')
    tmp.replace(output)
    print(output.name,output.stat().st_size,flush=True)
def main():
    parser=argparse.ArgumentParser()
    for flag in ['x3','bank','tools','runtime','build','out']:
        parser.add_argument('--'+flag,type=Path,required=True)
    parser.add_argument('--dev',action='store_true')
    a=parser.parse_args()
    x=a.x3;bundle=a.build/('Preview' if a.dev else BASE+'-Windows-x64')
    if bundle.exists():raise FileExistsError(bundle)
    if sha(a.runtime)!=RUNTIME:raise ValueError('Runtime hash mismatch')
    app=bundle/'app'
    app_files(x,(x if a.dev else a.build)/'bin',a.bank,a.tools,app)
    for f in ['Install.cmd','install.py','README.md']:copy(ROOT/f,bundle/f)
    copy(a.runtime,bundle/'runtime.zip')
    for wheel,prefix in [('gguf-*.whl','gguf/'),('pyyaml-*.whl','yaml/')]:
        target=next(a.runtime.parent.glob(wheel))
        expected=next(obj['hash'] for obj in json.loads((a.tools/'dependencies.json').read_bytes()) if obj['name']==target.name)
        if sha(target)!=expected:raise ValueError(target)
        with zipfile.ZipFile(target) as z:
            for n in z.namelist():
                if n.startswith(prefix) or '.dist-info/' in n:
                    if '..' in Path(n).parts or Path(n).anchor:raise ValueError(n)
                    z.extract(n,app/'search-packages')
    manifest={f.relative_to(bundle).as_posix():sha(f) for f in sorted(bundle.rglob('*')) if f.is_file()}
    write(bundle/'payload.json',json.dumps(manifest,sort_keys=True,indent=2))
    print(bundle,len(manifest),'files',flush=True)
    if a.dev:return
    scan(bundle)
    source=a.build/(BASE+'-Source')
    tree(x/'source',source/'engine',('build',))
    tree(app,source/'suite',('bin','python-3.12.10-gui1','search-packages'))
    for name in ['README.md','install.py','Install.cmd','build_release.py']:copy(ROOT/name,source/name)
    for test in ('test_vision_profiles.py','test_api_activity.py','test_new_workspace.py','test_banco_npu.py','test_prefetch.mjs',
                 'test_context_cycle.mjs','test_read_cycles.py','test_npu_usage.py','test_adaptive.py','prepare_ffmpeg.py'):
        copy(x/'tools'/test,source/'suite/tools'/test)
    for f in ('Build-X3.ps1','requirements-search.txt'):copy(x/f,source/f)
    for name in ('select_model.py','catalog.json','Models.cmd'):copy(ROOT/name,source/name)
    scan(source)
    artifacts=[]
    for directory in (bundle,source):
        output=a.out/(directory.name+'.zip')
        package(directory,output)
        artifacts.append(sha(output)+'  '+output.name)
    write(a.out/'SHA256SUMS.txt','\n'.join(artifacts)+'\n')
if __name__=='__main__':main()
