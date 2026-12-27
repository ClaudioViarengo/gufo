"""Private LAN transport. Only the client process can access its project index."""
import datetime
import hmac
import http.client
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(ROOT / 'gui'), str(ROOT / 'search-packages')]
import hybrid as h
import retention
import semantic
import project_service as ps

PORT = 18443
PAIR = ROOT / 'Gufo-pair.json'
CLIENT = ROOT / 'client.json'
CHAT = '/v1/chat/completions'
MODELS = '/v1/models'
EMBED = '/v1/embeddings'
PROFILE = '/v1/gufo/catalog'
SEARCH = '/v1/gufo/search'
PROJECT = '/v1/gufo/project'


def address(host):
    ip = ipaddress.IPv4Address(host)
    if not any(ip in ipaddress.ip_network(net) for net in
               ['10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '127.0.0.1/32']):
        raise ValueError('Choose a private IPv4 address.')
    return str(ip)


def pair(host):
    sys.path.insert(0,str(ROOT / 'tls-packages'))
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization as ser
    from cryptography.hazmat.primitives.asymmetric import ec
    host = address(host)
    with socket.socket() as test:
        test.bind((host, PORT))
    private = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'Gufo LAN')])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(private.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=365))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(host))]), False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
            .sign(private, hashes.SHA256()))
    from suite_links import atomic
    atomic(ROOT / 'lan.key', private.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8,
                                                  ser.NoEncryption()).decode())
    data = dict(host=host, cert=cert.public_bytes(ser.Encoding.PEM).decode(),
                token=secrets.token_urlsafe(48))
    h.write(PAIR, data)
    return data


class Remote:
    def __init__(self, data):
        self.host = address(data['host'])
        self.token = data['token']
        if not re.fullmatch('[a-zA-Z0-9_-]{64}', self.token):
            raise ValueError('Invalid pairing file')
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.ctx.load_verify_locations(cadata=data['cert'])
        self.cert = ssl.PEM_cert_to_DER_cert(data['cert'])

    def connect(self, timeout=15):
        conn = http.client.HTTPSConnection(self.host, PORT, context=self.ctx, timeout=min(10, timeout))
        conn.connect()
        if conn.sock.getpeercert(binary_form=True) != self.cert:
            conn.close()
            raise ValueError('Server certificate changed')
        conn.sock.settimeout(timeout)
        return conn

    def request(self, route, data=None, timeout=15):
        conn = self.connect(timeout)
        try:
            conn.request('POST' if data else 'GET', route, json.dumps(data) if data else None,
                         {'Authorization': 'Bearer ' + self.token, 'Content-Type': 'application/json'})
            res = conn.getresponse()
            if res.status != 200:
                raise RuntimeError(f'Gufo server HTTP {res.status} for {route}')
            return json.loads(res.read(4_000_000))
        finally:
            conn.close()


class RemoteEncoder:
    proc = None
    def __init__(self, remote):
        self.remote = remote
        self.ready = threading.Event()
        self.trigger = threading.local()

    def running(self):
        return self.ready.is_set()

    def close(self):
        self.ready.clear()

    def ensure(self, manager, check):
        check()
        self.ready.set()

    def embed(self, texts, timeout=180):
        kind = getattr(self.trigger, 'kind', 'index')
        project=getattr(self.trigger,'project',None)
        data = self.remote.request(EMBED, dict(input=texts, revision=semantic.REVISION, trigger=kind,project=project), timeout)
        vectors = data['vectors']
        if (data.get('revision') != semantic.REVISION or len(vectors) != len(texts)
                or any(len(v) != semantic.DIM or not all(math.isfinite(x) for x in v)
                       or not .99 < math.hypot(*v) < 1.01 for v in vectors)):
            raise ValueError('Invalid remote embedding')
        return vectors


class ClientIndex(ps.Service):
    remote_index = True
    lookup_wait = 12
    io_wait = 4

    def allowed(self, root):
        if not super().allowed(root):return False
        ids=getattr(self.manager,'ids',None)
        if ids and ids.retired(root):return False
        try:
            if root.resolve()!=root:return False
            if any(root.is_relative_to(Path(p).resolve()) for p in self.prefs.get('disabled',[])):return False
            if root in getattr(self.manager,'automatic_roots',set()):return True
            for base in self.manager.roots:
                if root.is_relative_to(base) and base.is_dir() and base.resolve()==base:
                    if root==base:return True
                    return ps.catalog.Files(base).accepted(root,True)
        except (ValueError,OSError,RuntimeError):
            return False
        return False

    def automatic_root(self,root):
        # Grant only the exact workspace supplied by the local authenticated plugin.
        if not root.is_dir() or root in (Path.home().parent,Path(os.environ['USERPROFILE'])/'AppData'):
            return False
        for var in ('SystemRoot','ProgramFiles','ProgramFiles(x86)','ProgramData','APPDATA','TEMP'):
            if os.environ.get(var) and root.is_relative_to(Path(os.environ[var]).resolve()):return False
        home=Path.home().resolve()
        if root in home.parents or root.is_relative_to(home/'AppData'):return False
        if any(p.is_symlink() or p.is_junction() for p in (root,*root.parents)):return False
        if not ps.catalog.eligible(root.name,True):return False
        for parent in root.parents:
            if parent==home or parent==Path(parent.anchor):break
            if (parent/'.gitignore').exists() or (parent/'.git').exists():
                if not ps.catalog.Files(parent).accepted(root,True):return False
        return True

    def lease(self,data):
        if isinstance(data,dict) and data.get('action')=='open':
            root,_=ps.config(data.get('root'),allow_missing=True)
            if (data.get('gufo') is True and getattr(self.manager,'automatic',False)
                    and isinstance(data.get('lease'),str) and re.fullmatch('[a-zA-Z0-9-]{16,64}',data['lease'])
                    and Path(data['root'])==root and self.automatic_root(root)):
                with self.lock:
                    old=self.sessions.get(data['lease'])
                    if old and old[0]!=root:raise ValueError('Workspace changed')
                    self.manager.automatic_roots.add(root)
                    inherited=[p for p in root.parents if (p/'.gitignore').is_file() and p!=Path.home() and p!=Path(p.anchor)]
                    for base in inherited:
                        if base not in ps.catalog.client_roots:
                            ps.catalog.client_roots=tuple(sorted((*ps.catalog.client_roots,base),key=lambda p:len(p.parts)))
            if not self.allowed(root):return dict(enabled=False,prefetch=False)
        return super().lease(data)

    def reconcile(self):
        super().reconcile()
        if getattr(self.manager,'automatic',False):
            with self.lock:
                self.manager.automatic_roots.intersection_update(p for p,_ in self.sessions.values())

    def project_key(self,root):
        ids=getattr(self.manager,'ids',None)
        return ids.key(root) if ids and root and self.allowed(root) else None

    def work(self,p):
        self.encoder.trigger.project=self.project_key(p.root)
        try:
            super().work(p)
            # The remote encoder can embed an explicit query even if there are no documents.
            if p.stats.get('chunks')==0:self.encoder.ensure(self.manager,lambda:self.check(p))
        finally:del self.encoder.trigger.project

    def lookup(self,data):
        automatic=data.get('prefetch') is True
        trigger=self.encoder.trigger
        trigger.project=self.project_key(self.sessions.get(data.get('lease'),(None,0))[0])
        trigger.kind='prefetch' if automatic else ('guard' if data.get('guard') is True else 'tool')
        try:
            return self.retrieve(data['query'],data['root'],data['lease'],automatic=automatic)
        finally:
            del trigger.kind,trigger.project

    def busy(self, foreground=False):
        return ''

    def measuring(self):
        return False


class Network(ThreadingHTTPServer):
    allow_reuse_address = False
    def __init__(self, host, port, token, *, remote=None, index=None, context=None, catalog=None,
                 api_key=None, gateway=18090):
        self.remote, self.index, self.ctx = remote, index, context
        self.token, self.catalog, self.api_key, self.gateway = token, catalog, api_key, gateway
        self.slots = threading.BoundedSemaphore(16)
        super().__init__((host, port), Handler)

    def process_request(self, sock, addr):
        if not self.slots.acquire(False):
            sock.close()
            return
        try:
            super().process_request(sock, addr)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, sock, addr):
        try:
            sock.settimeout(12)
            if self.ctx:
                sock = self.ctx.wrap_socket(sock, server_side=True)
            super().process_request_thread(sock, addr)
        except OSError:
            sock.close()
        finally:
            self.slots.release()


def search_policy(info,model):
    if not isinstance(model,str) or not model:raise ValueError("Missing template")
    names=info.get('names',{})
    key=model if model in info['models'] else next((k for k,v in names.items() if v==model),None)
    return info.get('npu_search',{}).get(key,True) is not False


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, value):
        raw = json.dumps(value).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(raw)

    def forward(self, body):
        s = self.server
        conn = (s.remote.connect(43200) if s.remote else
                http.client.HTTPConnection('127.0.0.1', s.gateway, timeout=43200))
        try:
            headers = {'Authorization': 'Bearer ' + (s.remote.token if s.remote else s.api_key),
                       'Content-Type': 'application/json', 'User-Agent': 'OpenCode Gufo'}
            if self.path==CHAT:
                if s.remote:
                    lease=self.headers.get('X-Gufo-Lease','')
                    session=getattr(s.index,'sessions',{}).get(lease)
                    project=s.index.project_key(session[0]) if session and session[1]>time.monotonic() else None
                else:
                    project=self.headers.get('X-Gufo-Project','')
                    headers['X-Gufo-Remote']='1'
                if project and retention.KEY.fullmatch(project):
                    headers['X-Gufo-Project']=project
                    chat=self.headers.get('X-Gufo-Chat','')
                    if re.fullmatch('[a-f0-9-]{36}',chat):headers['X-Gufo-Chat']=chat
            progress = self.headers.get('X-Gufo-Progress', '')
            if re.fullmatch('(primary|compaction|decision)/[012]', progress):
                headers['X-Gufo-Progress'] = progress
            conn.request(self.command, self.path, body, headers)
            res = conn.getresponse()
            self.connection.settimeout(300)
            self.send_response(res.status)
            self.send_header('Content-Type', res.getheader('Content-Type', 'application/json'))
            self.send_header('Connection', 'close')
            self.end_headers()
            self.sent = True
            while block := res.read1(65536):
                self.wfile.write(block)
        finally:
            conn.close()

    def do_GET(self):
        s = self.server
        local_search = s.remote and self.path in (PROJECT, SEARCH)
        expected = s.index.token if local_search else s.token
        if self.headers.get('Origin') or not hmac.compare_digest(
                self.headers.get('Authorization', '').encode(), ('Bearer ' + expected).encode()):
            return self.reply(401, {'error': 'Unauthorized'})
        try:
            if s.remote and self.path == '/stop' and self.command == 'POST':
                threading.Thread(target=s.shutdown, daemon=True).start()
                return self.reply(200, {'stopped': True})
            if self.path == MODELS and self.command == 'GET':
                return self.forward(None)
            if not s.remote and self.path == PROFILE and self.command == 'GET':
                return self.reply(200, s.catalog())
            if self.command != 'POST' or self.path not in ((CHAT, SEARCH, PROJECT) if s.remote else (CHAT, EMBED, retention.FORGET)):
                return self.reply(404, {'error': 'Route not available'})
            size = int(self.headers.get('Content-Length', '0'))
            if self.headers.get('Transfer-Encoding') or not 0 < size <= (64 << 20 if self.path == CHAT else 512 << 10):
                return self.reply(413, {'error': 'Invalid length'})
            body = self.rfile.read(size)
            if len(body) != size:
                return
            if self.path == CHAT:
                return self.forward(body)
            data = json.loads(body)
            if not isinstance(data, dict):
                raise ValueError()
            if not s.remote and self.path==retention.FORGET:
                if set(data)!={'project'}:raise ValueError()
                s.index.history.forget(data['project'])
                return self.reply(200,dict(forgotten=True))
            if local_search:
                if self.path == PROJECT:
                    if data.get('action')=='policy':
                        info=s.remote.request(PROFILE,timeout=3)
                        model=data.get("model")
                        enabled=search_policy(info,model)
                        key=model if model in info['models'] else next((k for k,v in info.get('names',{}).items() if v==model),None)
                        return self.reply(200,dict(npu_search=enabled,controls=info.get('controls',{}).get(key,{})))
                    return self.reply(200, s.index.lease(data))
                return self.reply(200, s.index.lookup(data))
            texts = data['input']
            if (data['revision'] != semantic.REVISION or not isinstance(texts, list)
                    or not 1 <= len(texts) <= 4 or any(not isinstance(t, str) or not 0 < len(t) <= 32768 for t in texts)):
                raise ValueError()
            query = len(texts)==1 and texts[0].startswith('task: code retrieval | query: ')
            kind = data.get('trigger','legacy') if query else 'index'
            if query and kind not in ('tool','guard','prefetch','legacy'):kind='legacy'
            project=data.get('project')
            if project is not None:
                if not isinstance(project,str) or not retention.KEY.fullmatch(project):raise ValueError()
                s.index.history.touch(project,query)
            started = time.monotonic()
            ok = False
            try:
                with s.index.io:
                    s.index.remote_until = time.monotonic() + 180
                    s.index.encoder.ensure(s.index.manager, lambda: None)
                    vectors = s.index.encoder.embed(texts)
                    ok = True
            finally:
                if project is None:
                    s.index.remote_stats.record(self.client_address[0],kind,len(texts),time.monotonic()-started,ok)
                else:
                    with s.index.history.lock:
                        if project in s.index.history.seen:
                            s.index.remote_stats.record(self.client_address[0],kind,len(texts),time.monotonic()-started,ok,project)
            return self.reply(200, dict(vectors=vectors, revision=semantic.REVISION))
        except (KeyError, TypeError, ValueError):
            if not getattr(self, 'sent', False):
                self.reply(400, {'error': 'Invalid input or unavailable index'})
        except (RuntimeError, OSError, http.client.HTTPException):
            if not getattr(self, 'sent', False):
                self.reply(503, {'error': 'Gufo service unavailable'})

    do_HEAD = do_POST = do_GET


def serve(index, catalog, api_key):
    data = h.read(PAIR)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    from suite_links import atomic
    atomic(ROOT / 'lan.crt', data['cert'])
    ctx.load_cert_chain(ROOT / 'lan.crt', ROOT / 'lan.key')
    web = Network(address(data['host']), PORT, data['token'], index=index, catalog=catalog,
                  context=ctx, api_key=api_key)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    return web
def catalog():
    import presets,suite_links
    doc = presets.load_document(ROOT / 'launcher-coding.json')
    result = {}
    names = {}
    searches = {}
    controls = {}
    reasoning = {}
    for p in doc['presets']:
        v = presets.resolved_settings(doc, p['id'])
        if Path(v['model']).is_file():
            names[v['served_model_name']]=p['name']
            controls[v['served_model_name']]=presets.client_controls(p.get('controls',{}))
            searches[v['served_model_name']]=p.get('npu_search',True)
            reasoning[v['served_model_name']]=suite_links.reasoning_profile(v)
            result[v['served_model_name']] = [v['context'], v['max_tokens'], h.accepts_images(v)]
    return dict(models=result,names=names,npu_search=searches,controls=controls,reasoning=reasoning,revision=semantic.REVISION)


def sync(app, remote):
    info = remote.request(PROFILE)
    if info.get('revision') != semantic.REVISION:
        raise ValueError('Install matching server and client versions.')
    rows = info['models']
    if not rows:
        raise ValueError('Start Gufo with at least one installed model on the server.')
    for name, (ctx, out, vision) in rows.items():
        if (not re.fullmatch('[a-zA-Z0-9._-]{1,180}', name) or type(ctx) is not int or
                type(out) is not int or type(vision) is not bool):
            raise ValueError('Invalid model metadata')
    first = next(iter(rows))
    app.write_profile(first, 18090, *rows[first], folder=app.suite_links.CONFIG, remote_rows=rows,remote_names=info.get("names",{}),remote_reasoning=info.get("reasoning",{}))
    print(f'OpenCode: {len(rows)} models, {sum(m[2] for m in rows.values())} Vision', flush=True)


def register_client(app):
    app.suite_links.migrate_plugins()
    status = ps.register()
    print(status)
    expected=(ROOT/'opencode-plugin/index.ts').read_text('utf8').replace(
        '"__GUFO_X3_KEY__"',json.dumps(str(ROOT/'search-session.key')))
    if not ps.PLUGIN.is_file() or expected != ps.PLUGIN.read_text('utf8'):
        raise RuntimeError('OpenCode plugin conflict. Custom plugins preserved. Check Gufo Client before using remote search.')


def client(app, configure=False):
    from types import SimpleNamespace
    data = h.read(CLIENT)
    remote = Remote(data)
    if configure:
        sync(app, remote)
        register_client(app)
        return
    if ps.listening(18090):
        return
    register_client(app)
    roots = tuple(sorted({Path(p) for p in data['projects'] if Path(p).is_absolute()},key=lambda p:len(p.parts)))
    ps.catalog.client_roots = roots
    ids=retention.ClientProjects(ROOT/'client-projects.json',remote)
    manager = SimpleNamespace(roots=roots,ids=ids,automatic=data.get('auto_projects',True),automatic_roots=set())
    index = ClientIndex(manager, encoder=RemoteEncoder(remote))
    web = Network('127.0.0.1', 18090, app.local_key(), remote=remote, index=index)
    import context_sync
    observer = context_sync.watch(app,remote)
    ids.watch(observer)
    try:
        app.suite_links.atomic(ROOT / 'search-session.key', index.token)
        print('Gufo Client running. Close this window to stop.', flush=True)
        web.serve_forever()
    finally:
        observer.set()
        index.shutdown()
        web.server_close()


def server_address():
    try:
        hosts = sorted({v[4][0] for v in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)})
    except OSError:
        hosts = []
    choices = []
    for ip in hosts:
        try:
            if ipaddress.IPv4Address(ip).is_loopback:continue
            with socket.socket() as test:test.bind((address(ip),0))
            choices.append(ip)
        except (ValueError,OSError):
            continue
    print('SERVER - this PC / questo PC')
    for i,ip in enumerate(choices,1):
        print(f'  {i}  {ip}')
    while True:
        host = input('Server IPv4 or number (not the client IP, Enter = local only): ').strip()
        if not host:return ''
        if host in map(str,range(1,len(choices)+1)):host=choices[int(host)-1]
        try:
            if ipaddress.IPv4Address(host).is_loopback:raise ValueError()
            with socket.socket() as test:test.bind((address(host),0))
            return host
        except (ValueError,OSError):
            print('Indirizzo non assegnato a questo server. Usa l’IPv4 di questo PC. Il client va indicato dopo.')

def configure_server():
    host = server_address()
    if not host:
        if PAIR.exists() and input('Disable existing LAN pairing? [y/N] ').strip().lower() in ('y','s'):
            PAIR.unlink()
        if not PAIR.exists():
            print('Local only. No Gufo-pair.json created. Close Gufo and run Server.cmd to enable pairing.')
        else:
            print('Pairing unchanged:', PAIR)
        return
    if PAIR.exists() and (ROOT/'lan.key').is_file() and h.read(PAIR).get('host')==host:
        replace = input('Existing pair. Rotate credentials and disconnect previous clients? [y/N] ')
        rotate = replace.strip().lower() in ('y','s','yes','si')
    else:
        rotate = True
    if rotate:
        try:pair(host)
        except OSError as err:
            raise SystemExit(f'Cannot use {host}:{PORT}. Check the server address and port availability. {err}') from None
    print('Transfer privately to your client:', PAIR)
    print('Keep lan.key on the server. Pairing is valid for one year.')
    while True:
        client_ip = input('CLIENT - second PC IPv4 for TCP 18443 (UAC, Enter = manual firewall): ').strip()
        if not client_ip:break
        try:
            if address(client_ip)==host or ipaddress.IPv4Address(client_ip).is_loopback:raise ValueError()
            break
        except ValueError:
            print('Inserisci l’IPv4 privato del secondo PC, diverso da quello del server.')
    if client_ip:
        import subprocess
        env = dict(os.environ, GUFO_SERVER=host, GUFO_CLIENT=address(client_ip))
        command = '''
$ErrorActionPreference='Stop'
$script=Join-Path (Get-Location) 'Firewall.ps1'
$argsList='-NoProfile -File "'+$script+'" -Server '+$env:GUFO_SERVER+' -Client '+$env:GUFO_CLIENT
$p=Start-Process powershell.exe -ArgumentList $argsList -Verb RunAs -WindowStyle Hidden -Wait -PassThru
exit $p.ExitCode
'''
        result = subprocess.run(['powershell.exe','-NoProfile','-Command',command], cwd=ROOT, env=env)
        if result.returncode:
            print('Firewall setup failed. Allow TCP 18443 manually for this client on Private networks.')
    else:
        print('Allow inbound TCP 18443 for the client on a Private network if needed.')
    input('Press Enter to continue setup.')


def configure_client(app, filename):
    data = h.read(Path(filename.strip().strip('"')))
    remote = Remote(data)
    remote.request(PROFILE)
    roots = h.read(CLIENT)['projects'] if CLIENT.exists() and h.read(CLIENT)['cert'] == data['cert'] else []
    print('OpenCode: Gufo automatically indexes the active project when you use a Gufo model.')
    print('Eligible excerpts and relative filenames go to the paired server:',remote.host)
    h.write(CLIENT,dict(host=remote.host,cert=data['cert'],token=remote.token,projects=roots,auto_projects=True))
    client(app, True)


if __name__ == '__main__':
    import runpy
    from types import SimpleNamespace
    app = SimpleNamespace(**runpy.run_path(str(ROOT / 'gufo-coding.py'), run_name='gufo_setup'))
    if sys.argv[1] == 'stop':
        if ps.listening(18090):
            conn = http.client.HTTPConnection('127.0.0.1', 18090, timeout=5)
            conn.request('POST','/stop',headers={'Authorization':'Bearer '+app.local_key()})
            if conn.getresponse().status != 200:raise SystemExit('Unable to stop Gufo Client')
            conn.close()
            time.sleep(1)
        sys.exit(0)
    if ps.listening(18090):
        raise SystemExit('Gufo is still running on port 18090. Choose Server > Stop server, wait a few seconds and retry.')
    for folder in ('cache', 'rollback', 'opencode'):
        (ROOT / folder).mkdir(exist_ok=True)
    if not ps.OPTIONS.exists():
        h.write(ps.OPTIONS, dict(auto=True, prefetch=True, disabled=[], root='', max_files=1500,
                                 max_chunks=5000, top_k=5))
    if sys.argv[1]=='forget':
        ids=retention.ClientProjects(ROOT/'client-projects.json',Remote(h.read(CLIENT)))
        paths=sorted(ids.data['roots'])
        for i,path in enumerate(paths,1):print(i,path)
        answer=input('Numero del progetto da dimenticare sul server, Invio per annullare > ').strip()
        if answer not in map(str,range(1,len(paths)+1)):sys.exit(0)
        target=Path(paths[int(answer)-1])
        print(target)
        if input('Eliminare i dati remoti anche delle sottocartelle? Scrivi ELIMINA > ').strip()=='ELIMINA':
            count=ids.remove(target)
            try:ids.flush()
            except Exception:print('Operazione in coda. Riprovo al prossimo avvio del client.')
            else:print('Progetti rimossi dal server:',count)
    elif sys.argv[1] == 'plugins':
        register_client(app)
    elif sys.argv[1] == 'server':
        configure_server()
    else:
        filename = sys.argv[2] if len(sys.argv)>2 else input('Path to Gufo-pair.json (Enter to reuse): ')
        configure_client(app, filename or str(CLIENT))
