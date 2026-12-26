"""Install the verified payload per user. Standard library only, no elevation."""
import argparse,hashlib,json,os,shutil,socket,subprocess,sys,time,uuid,zipfile
from pathlib import Path
from contextlib import closing

HERE=Path(__file__).resolve().parent
APP=HERE/'app'
HOME=Path.home()
DEST=Path(os.environ['LOCALAPPDATA'])/'Gufo Suite'
PY='python-3.12.10-gui1'
RUNTIME='36ee1a76cc6a70cbde8e1ea41032901c100d9664d5b5d91f253a23b87e8a4d3f'
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def check():
    manifest=json.loads((HERE/'payload.json').read_text('utf8'))
    for filename,digest in manifest.items():
        p=(HERE/filename).resolve(strict=True)
        if not p.is_relative_to(HERE) or not p.is_file() or sha(p)!=digest:raise ValueError('File check failed: '+filename)
    if 'client-only' not in manifest and manifest.get('runtime.zip')!=RUNTIME:raise ValueError('Unknown Gufo runtime')
    return manifest
def extract(archive,dest):
    with zipfile.ZipFile(archive) as z:
        for m in z.infolist():
            if m.is_dir() or m.filename.lower().endswith('.exe'):continue
            if not (dest/m.filename).resolve().is_relative_to(dest.resolve()):raise ValueError('Invalid runtime archive')
            z.extract(m,dest)
def shortcut(root, client):
    # Arguments are passed as data. No user-controlled script interpolation.
    env=dict(os.environ,GUFO_DIR=str(root))
    code="""$ErrorActionPreference='Stop'
$root=$env:GUFO_DIR
$path=Join-Path ([Environment]::GetFolderPath('Desktop')) 'Gufo Suite.lnk'
$ws=New-Object -ComObject WScript.Shell
$lnk=$ws.CreateShortcut($path)
if((Test-Path -LiteralPath $path) -and $lnk.WorkingDirectory -ne $root){throw 'Desktop shortcut name in use'}
$lnk.TargetPath=Join-Path $root 'python-3.12.10-gui1\\pythonw.exe'
$lnk.Arguments='-B -X utf8 "'+(Join-Path $root 'gufo-coding.py')+'"'
$lnk.WorkingDirectory=$root
$lnk.Description='Gufo EVO-X3 Hybrid'
$lnk.Save()"""
    if client:code=code.replace('Gufo Suite.lnk','Gufo Client.lnk')
    subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',code],check=True,env=env)
def listening(port):
    with closing(socket.socket()) as sock:
        sock.settimeout(.3)
        return sock.connect_ex(('127.0.0.1',port))==0

def stop_client(root,port=18090):
    """Stop only a verified local client after active TLS requests have drained."""
    if not listening(port):return False
    import http.client
    key=root/'client-api.key'
    if (not (root/'client.json').is_file() or not key.is_file() or key.is_symlink()
            or (root/'Gufo-pair.json').exists()):
        raise RuntimeError('Local port already occupied by another application.')
    env=dict(os.environ,GUFO_DIR=str(root/PY),GUFO_PORT=str(port))
    script="""
$ErrorActionPreference='Stop'
$listener=Get-NetTCPConnection -State Listen -LocalPort ([int]$env:GUFO_PORT) -LocalAddress 127.0.0.1
if (@($listener).Count -ne 1) {exit 2}
$proc=Get-Process -Id $listener.OwningProcess
if ((Split-Path -Parent $proc.Path) -ne $env:GUFO_DIR -or $proc.Name -notin @('python','pythonw')) {exit 3}
$quiet=0
while ($quiet -lt 3) {
 if ($proc.HasExited) {exit 4}
 $streams=Get-NetTCPConnection -OwningProcess $proc.Id -State Established -ErrorAction SilentlyContinue |
    Where-Object { $_.RemotePort -eq 18443 -or $_.LocalPort -eq [int]$env:GUFO_PORT }
 if ($streams) {$quiet=0} else {$quiet++}
 Start-Sleep -Milliseconds 700
}
Write-Output $proc.Id
"""
    print('Waiting for Gufo Client to finish its requests...',flush=True)
    check=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],
        capture_output=True,text=True,env=env,creationflags=subprocess.CREATE_NO_WINDOW)
    if check.returncode:
        if not listening(port):return False
        raise RuntimeError('Could not verify the local Gufo Client. No process was terminated.')
    pid=int(check.stdout.strip())
    conn=http.client.HTTPConnection('127.0.0.1',port,timeout=10)
    try:
        conn.request('POST','/stop',headers={'Authorization':'Bearer '+key.read_text('ascii').strip()})
        res=conn.getresponse()
        if res.status!=200 or json.loads(res.read()).get('stopped') is not True:
            raise RuntimeError('Gufo Client did not confirm shutdown.')
    finally:conn.close()
    subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',
        f'Wait-Process -Id {pid} -Timeout 30 -ErrorAction SilentlyContinue; if(Get-Process -Id {pid} -ErrorAction SilentlyContinue){{exit 1}};exit 0'],
        creationflags=subprocess.CREATE_NO_WINDOW,check=True)
    if listening(port):raise RuntimeError('Client port still in use.')
    print('Gufo Client stopped.',flush=True)
    return True

def start_client(root,port=18090):
    proc=subprocess.Popen([root/PY/'pythonw.exe','-B','-X','utf8',root/'gufo-coding.py'],
                          cwd=root,creationflags=subprocess.CREATE_NO_WINDOW)
    for _ in range(120):
        if listening(port):
            print('Gufo Client is running.',flush=True)
            return
        if proc.poll() is not None:break
        time.sleep(.25)
    raise RuntimeError('Client startup failed. See gui.log in the installation folder.')

def run():
    ap=argparse.ArgumentParser()
    ap.add_argument('--check',action='store_true')
    ap.add_argument('--staging',type=Path,help='Isolated verification only. Does not launch, integrate or create shortcuts.')
    ap.add_argument('--model',choices=['skip','move',*json.loads((APP/'catalog.json').read_bytes())])
    ap.add_argument('--mode',choices=['server','client'])
    ap.add_argument('--pair',type=Path)
    args=ap.parse_args()
    print('Gufo Suite • checking files',flush=True)
    manifest=check()
    if args.check:return
    if args.staging and args.model:ap.error('Use --model only for a normal installation')
    mode=args.mode
    if not mode:
        if 'client-only' in manifest or args.pair:mode='client'
        elif args.staging or args.model:mode='server'
        else:
            print('1  Server | local models, GPU, NPU and optional HTTPS access')
            print('2  Client | OpenCode and local project index, remote inference and NPU')
            while not mode:mode={'1':'server','2':'client'}.get(input('Choose 1 or 2 > ').strip())
    client=mode=='client'
    if (client and args.model) or (not client and ('client-only' in manifest or args.pair)):
        ap.error('Incompatible installer options')
    dest=DEST.with_name('Gufo Client') if client else DEST
    root=(args.staging or dest).resolve()
    if args.staging and (root.exists() or root==DEST.resolve()):raise ValueError('Select a new staging folder')
    if not args.staging and not client:
        for port in (18090,18080,18187):
            if listening(port):raise RuntimeError('Close Gufo Server before installing. No server was stopped.')
    if root.is_relative_to(HERE) or HERE.is_relative_to(root):raise ValueError('Extract the package outside the installation first')
    root.parent.mkdir(parents=True,exist_ok=True)
    prior=root/'suite.json'
    if root.exists() and (not prior.is_file() or prior.is_symlink() or
                          json.loads(prior.read_bytes()).get('product')!='gufo-evox3-suite'):
        raise ValueError('Existing folder is not managed by Gufo Suite')
    if root.is_symlink() or (hasattr(root,'is_junction') and root.is_junction()):raise ValueError('Linked installation folder')
    if shutil.disk_usage(root.parent).free<(600000000 if client else 3000000000):raise OSError('Not enough disk space')
    choice=args.model
    reuse = client and not args.staging and not args.pair and (root/'client.json').is_file()
    if reuse:
        if (root/'client.json').is_symlink():raise ValueError('Linked client configuration')
        existing=json.loads((root/'client.json').read_bytes())
        if not isinstance(existing,dict) or not all(k in existing for k in ('host','cert','token','projects')):
            raise ValueError('Invalid client profile. Supply --pair to configure another server.')
        print('Keeping the existing server pairing and project folders.')
    if client and not args.staging and not reuse:
        pairing=args.pair or Path(input('Path to Gufo-pair.json from the server > ').strip().strip('"'))
        pairing=pairing.resolve(strict=True)
        if not pairing.is_file():raise ValueError('Select the server pairing file')
    if not client and not args.staging and not choice:
        sys.path.insert(0,str(APP))
        from select_model import choose
        choice=choose()
    pending=root.with_name(root.name+'.install-'+uuid.uuid4().hex)
    pending.mkdir()
    print('Installing Gufo '+mode,flush=True)
    backup=None
    moved=[]
    stopped=False
    try:
        for name,digest in manifest.items():
            if not name.startswith('app/'):continue
            part=Path(name).relative_to('app')
            if client and part.parts[0] in ('bin','Banco','tls-packages','Models.cmd','Server.cmd','Firewall.ps1','Gufo Suite.cmd'):continue
            if not client and part.name in ('Client.cmd','Stop-Client.cmd','Elimina-dati-remoti.cmd','Verifica.cmd','context_sync.py'):continue
            dst=pending/part
            dst.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(APP/part,dst)
            if sha(dst)!=digest:raise OSError('Copy check failed: '+name)
        if not client:extract(HERE/'runtime.zip',pending/'runtime')
        if not client and not (pending/'runtime/npu/bfpgemm/bfpgemm_dispatch.dll').exists():raise RuntimeError('Incomplete runtime')
        if client and not args.staging:
            stopped=stop_client(root)
        if root.exists():
            backup=root.with_name(root.name+'.rollback-'+time.strftime('%Y%m%d-%H%M%S'))
            if backup.exists():raise FileExistsError(backup)
            root.rename(backup)
            for name in ['models','download','cache','embeddinggemma-2','reports','rollback','Banco/Studio/prove','Banco/Studio/archivio']:
                src=backup/name;to=pending/name
                if src.exists() and not to.exists():
                    to.parent.mkdir(exist_ok=True,parents=True)
                    src.rename(to);moved.append(name)
            # All non-shipped files within the workbench are user test state.
            for src in (backup/'Banco').rglob('*'):
                if not src.is_file() or src.is_symlink():continue
                to=pending/src.relative_to(backup)
                if not to.exists() and src.suffix not in ('.py','.pyc','.cmd','.lock','.exe','.dll'):
                    to.parent.mkdir(exist_ok=True,parents=True)
                    shutil.copy2(src,to)
            for name in ['evo2-vision.txt','performance-results.json','performance-failures.json','Gufo-pair.json','lan.key','client.json','client-projects.json','launcher-coding.json','hybrid.json','progetto.json','client-api.key','turbo/mode.txt','turbo/model.txt','turbo/tbrill-model.txt']:
                if (backup/name).is_file():shutil.copy2(backup/name,pending/name)
        pending.rename(root)
    except Exception:
        if backup and backup.exists() and not root.exists():
            for name in reversed(moved):(pending/name).rename(backup/name)
            backup.rename(root)
        if stopped and root.exists():start_client(root)
        if pending.exists() and not moved and pending.parent==root.parent and pending.name.startswith(root.name+'.install-'):
            shutil.rmtree(pending)
        raise
    print('Installed:',root,flush=True)
    if args.staging:return
    if backup:print('Previous binaries:',backup)
    if client:
        if not reuse:
            subprocess.run([root/PY/'python.exe','-B','-X','utf8',root/'lan.py','client',pairing],cwd=root,check=True)
        else:
            subprocess.run([root/PY/'python.exe','-B','-X','utf8',root/'lan.py','plugins'],cwd=root,check=True)
            result=subprocess.run([root/PY/'python.exe','-B','-X','utf8',root/'context_sync.py'],cwd=root)
            if result.returncode:
                print('Keeping current limits. Gufo Client will retry every 60 seconds.')
    elif not args.model:
        subprocess.run([root/PY/'python.exe','-B','-X','utf8',root/'lan.py','server'],cwd=root,check=True)
    shortcut(root,client)
    if not client:
        try:
            subprocess.run([root/PY/'python.exe','-B','-X','utf8',root/'select_model.py','--model',choice],cwd=root,check=True)
        except subprocess.CalledProcessError:
            print('Suite installed. Resume the model download with',root/'Models.cmd',flush=True)
            raise SystemExit(2)
    if client:
        start_client(root)
        subprocess.run([root/PY/'python.exe','-B','-X','utf8','-c',
            "import sys;sys.path.insert(0,'.');import context_sync;context_sync.opencode(True)"],
            cwd=root,creationflags=subprocess.CREATE_NO_WINDOW)
        return
    os.environ['GUFO_INSTALL_NPU']='1'
    subprocess.Popen([root/PY/'pythonw.exe','-B','-X','utf8',root/'gufo-coding.py'],cwd=root,creationflags=subprocess.CREATE_NO_WINDOW)

if __name__=='__main__':run()
