"""Server locale del banco prove. Avvia dal collegamento oppure con python studio.py."""
import sys, os, threading, secrets, time, json, traceback, subprocess
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlsplit
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parent),str(HERE.parent/'Avvio-Progetti')]
import motore as core
import catalogo
from avvia_progetti import Preview, Project

TOKEN=secrets.token_urlsafe(32)
URL_FILE=HERE/'indirizzo.txt'
STATIC={'/':('index.html','text/html; charset=utf-8'),'/app.js':('app.js','text/javascript; charset=utf-8'),
        '/style.css':('style.css','text/css; charset=utf-8')}
preview=Preview()
preview_lock=threading.Lock()

def dispatch(engine,a,preview_port=0):
    act=a['action']
    if act=='live':
        with engine.lock:return {'active':engine.active,'live':engine.realtime}
    if act=='state':
        return dict(engine.view(),preview=preview.name)
    if act=='discover':
        engine.refresh_models()
    elif act=='newPreset':
        pid=catalogo.create_preset(a)
        engine.refresh_models()
        return dict(presetId=pid)
    elif act=='previewStop':
        with preview_lock:preview.stop()
    elif act in ('details','preview','folder','logs','backup'):
        with engine.lock:j=engine.lookup(a['id']).copy()
        if act=='details':return dict(prompt=j['prompt'],follow=j.get('follow',''),note=j.get('note',''))
        if act=='logs':p=core.inside(j['log']+'.jsonl')
        elif act=='backup':p=core.inside(str(Path(j['log']).parent/'prima-della-ripresa'))
        else:p=core.inside(j['folder'])
        if act=='preview':
            folder=next((p/d for d in ('dist','build') if (p/d/'index.html').is_file()),None)
            if not folder:raise ValueError('Non c’è ancora una build React disponibile.')
            with preview_lock:
                url=preview.start(Project(j['id'],folder,j['name'],j['engine'],j['level'],j['state'],False),preview_port)
            return {'url':url}
        if act=='logs':
            subprocess.Popen(['explorer.exe','/select,',str(p)])
        elif p.is_dir():os.startfile(str(p))
        else:raise ValueError('Cartella non disponibile.')
    elif act=='report':os.startfile(str(core.ROOT/'confronto.html'))
    elif act=='suite':os.startfile(URL_FILE.read_text().strip())
    else:engine.change(a)
    return {'ok':True}

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def allowed(self):
        return (self.headers.get('Host')==self.server.host and
                self.headers.get('Origin',self.server.origin)==self.server.origin)
    def reply(self,status,data,mime='application/json; charset=utf-8'):
        if not isinstance(data,bytes):data=json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        try:self.wfile.write(data)
        except ConnectionError:pass
    def do_GET(self):
        if not self.allowed():return self.reply(403,{})
        key=urlsplit(self.path).path
        if key not in STATIC:return self.reply(404,{})
        file,mime=STATIC[key]
        body=(HERE/file).read_bytes()
        if key=='/':body=body.replace(b'{{KEY}}',TOKEN.encode())
        self.reply(200,body,mime)
    def do_POST(self):
        if self.path!='/api' or not self.allowed() or not secrets.compare_digest(
                self.headers.get('X-Studio','').encode(),TOKEN.encode()):
            return self.reply(403,{'error':'Ricarica la pagina per rinnovare la sessione.'})
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<1_000_000:raise ValueError('Richiesta non valida')
            data=json.loads(self.rfile.read(n))
            if data['action']=='csv':
                return self.reply(200,self.server.engine.csv().encode('utf-8-sig'),'text/csv; charset=utf-8')
            self.reply(200,dispatch(self.server.engine,data))
        except (ValueError,KeyError,TypeError,OSError) as exc:self.reply(400,{'error':str(exc)})
        except Exception:
            traceback.print_exc()
            self.reply(500,{'error':'Operazione non riuscita. Controlla Studio/studio.log.'})


def main():
    try:lock=core.locked('Studio/studio.lock')
    except OSError:
        for i in range(20):
            if URL_FILE.exists():
                url=URL_FILE.read_text().strip()
                if core.re.fullmatch(r'http://127\.0\.0\.1:\d+/',url):
                    os.startfile(url)
                    return
            time.sleep(.2)
        raise ValueError('Il servizio locale è ancora in avvio.')
    with lock:
        port=0
        if '--same-port' in sys.argv and URL_FILE.is_file():
            last=URL_FILE.read_text().strip()
            if core.re.fullmatch(r'http://127[.]0[.]0[.]1:[0-9]{4,5}/',last):
                port=urlsplit(last).port
        try:
            server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
        except OSError:
            if not port:raise
            server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        server.host=f'127.0.0.1:{server.server_port}'
        server.origin='http://'+server.host
        engine=server.engine=core.Studio()
        if '--restore-preview' in sys.argv:
            i=sys.argv.index('--restore-preview')
            try:
                dispatch(engine,dict(action='preview',id=sys.argv[i+1]),int(sys.argv[i+2]))
            except (OSError,ValueError,IndexError) as err:
                engine.status=f'Anteprima non ripristinata. {err}'
        engine.stats()
        URL_FILE.write_text(server.origin+'/')
        threading.Thread(target=engine.loop,daemon=True).start()
        threading.Thread(target=engine.live_loop,daemon=True).start()
        threading.Thread(target=engine.refresh_models,daemon=True).start()
        if '--background' not in sys.argv:os.startfile(server.origin+'/')
        try:server.serve_forever()
        finally:
            preview.stop()
            server.server_close()

if __name__=='__main__':
    with (HERE/'studio.log').open('a',encoding='utf8',buffering=1) as log:
        sys.stdout=sys.stderr=log
        try:main()
        except Exception as exc:
            traceback.print_exc()
            core.b.ct.windll.user32.MessageBoxW(None,str(exc),'Gufo · Banco prove',16)
