"""Local OpenAI gateway. Only the GUI owns the engine subprocess."""
import functools, hmac, http.client, json, re, threading, time
from flask import Flask, Response, jsonify, request
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.dispatcher import DispatcherMiddleware
from waitress import create_server
import presets

class Problem(Exception):
    def __init__(self,status,code,message):
        self.status,self.code,self.message=status,code,message

def gateway(gui,manager,config,key,refresh):
    api=Flask('gufo_api')
    api.config.update(MAX_CONTENT_LENGTH=134217728,TRUSTED_HOSTS=['localhost','127.0.0.1'])
    lock=threading.RLock()
    active=0
    with gui.test_client() as client:
        page=client.get('/').get_data(as_text=True)
        token=re.search(r'name="gufo-token" content="([^"]+)"',page)[1]

    def control(action,body=None):
        response=gui.test_client().post('/api/'+action,json=body or {},headers={'X-Gufo-Token':token})
        if response.status_code!=200:
            raise Problem(503,'engine_error','Operazione fallita. Controlla il log nella GUI.')
        return response.get_json()

    def serialized(view,action):
        @functools.wraps(view)
        def run(*a,**kw):
            with lock:
                result=view(*a,**kw)
                if action=='save':
                    try:refresh()
                    except Exception as exc:print('Profilo OpenCode:',exc,flush=True)
                return result
        return run
    for action in ('start','stop','save','exit_launcher'):
        gui.view_functions[action]=serialized(gui.view_functions[action],action)

    @api.before_request
    def authenticate():
        if request.headers.get('Origin') not in (None,request.host_url.rstrip('/')):
            raise Problem(403,'origin_denied','Origine non consentita.')
        if not hmac.compare_digest(request.headers.get('Authorization','').encode(),('Bearer '+key).encode()):
            raise Problem(401,'invalid_api_key','Chiave API locale mancante o errata.')

    @api.errorhandler(Exception)
    def error(exc):
        if isinstance(exc,HTTPException):exc=Problem(exc.code,'invalid_request',exc.description)
        if not isinstance(exc,Problem):
            print('Gateway:',type(exc).__name__,str(exc)[:180],flush=True)
            exc=Problem(500,'internal_error','Verifica il log del launcher.')
        kind='server_error' if exc.status>=500 else 'invalid_request_error'
        return jsonify(error=dict(message=exc.message,type=kind,param='model' if exc.code=='model_not_found' else None,code=exc.code)),exc.status

    def catalog():
        doc=presets.load_document(config)
        rows={}
        for p in doc['presets']:
            v=presets.resolved_settings(doc,p['id'])
            name=v['served_model_name']
            if name in rows:raise Problem(409,'duplicate_model','Assegna nomi API distinti ai preset.')
            rows[name]=dict(settings=v,preset_id=p['id'])
        return rows

    def select(name):
        if not isinstance(name,str) or not name:raise Problem(400,'invalid_model','Indica model.')
        row=catalog().get(name)
        if not row:raise Problem(404,'model_not_found','Modello non presente nei preset.')
        return row

    def descriptor(name):
        return dict(id=name,object='model',created=0,owned_by='gufo-local')

    @api.get('/models')
    def models():
        return jsonify(object='list',data=[descriptor(name) for name in catalog()])

    @api.get('/models/<name>')
    def model(name):
        select(name)
        return jsonify(descriptor(name))

    def status():
        s=manager.snapshot()
        return dict(state=s['state'],model=s['model_name'] if s['pid'] else None,requests=active)

    @api.get('/gufo/status')
    def info():return jsonify(status())

    def busy():
        raise Problem(409,'model_busy','Motore occupato. Riprova a richiesta terminata.')

    def engine(s):
        match=re.fullmatch(r'http://127\.0\.0\.1:(\d+)(?:/v1)?/?',s['base_url'] or '')
        if not match:raise Problem(503,'engine_unavailable','Motore locale non disponibile.')
        return int(match[1])

    def stop(s):
        if active or s['state'] in ('loading','stopping'):busy()
        if s['state']=='ready':
            # Account for requests sent directly to the native API as well.
            c=http.client.HTTPConnection('127.0.0.1',engine(s),timeout=2)
            try:
                c.request('GET','/metrics')
                data=c.getresponse().read(65536).decode()
                gauges=dict(re.findall(r'^llamacpp:(requests_processing|requests_deferred)\s+(\S+)',data,re.M))
                if len(gauges)!=2 or any(float(x)!=0 for x in gauges.values()):busy()
            except (OSError,http.client.HTTPException,ValueError):busy()
            finally:c.close()
        if s['state']!='stopped':
            if control('stop')['state']!='stopped':busy()

    def payload():
        obj=request.get_json()
        if not isinstance(obj,dict):raise Problem(400,'invalid_request','Invia un oggetto JSON.')
        return obj

    @api.post('/gufo/unload')
    def unload():
        obj=payload()
        if set(obj)-{'model'}:raise Problem(400,'invalid_request','Parametro sconosciuto.')
        with lock:
            s=manager.snapshot()
            if 'model' in obj:
                select(obj['model'])
                if s['pid'] and s['model_name']!=obj['model']:busy()
            stop(s)
            return jsonify(status())

    def ensure(name):
        with lock:
            row=select(name)
            s=manager.snapshot()
            if s['state']=='stopping':busy()
            if s['state'] in ('loading','ready') and s['model_name']!=name:
                stop(s)
                s=manager.snapshot()
            if s['state'] not in ('loading','ready'):
                control('start',row)
                s=manager.snapshot()
            pid=s['pid']
        deadline=time.monotonic()+300
        while True:
            s=manager.snapshot()
            if not pid or s['pid']!=pid or s['model_name']!=name or s['state'] not in ('loading','ready'):
                raise Problem(503,'model_start_failed','Avvio interrotto o fallito. Controlla la GUI.')
            if s['state']=='ready':return s
            if time.monotonic()>deadline:raise Problem(504,'load_timeout','Caricamento ancora in corso.')
            time.sleep(.2)

    @api.post('/gufo/load')
    def load():
        obj=payload()
        if set(obj)!={'model'}:raise Problem(400,'invalid_request','Invia solo model.')
        ensure(obj['model'])
        return jsonify(status())

    @api.post('/chat/completions')
    @api.post('/responses')
    @api.post('/completions')
    def forward():
        nonlocal active
        obj=payload()
        field={'/chat/completions':'messages','/responses':'input','/completions':'prompt'}[request.path]
        if field not in obj:raise Problem(400,'invalid_request','Campo mancante: '+field)
        s=ensure(obj.get('model'))
        port=engine(s)
        with lock:
            now=manager.snapshot()
            if now['pid']!=s['pid'] or now['state']!='ready':busy()
            active+=1
        conn=http.client.HTTPConnection('127.0.0.1',port,timeout=3600)
        closed=False
        def close():
            nonlocal active,closed
            with lock:
                if not closed:
                    closed=True
                    active-=1
                    conn.close()
        try:
            conn.request('POST','/v1'+request.path,body=request.get_data(),headers={'Content-Type':'application/json'})
            upstream=conn.getresponse()
            mime=upstream.getheader('Content-Type','application/json')
            if upstream.status>=400:
                raw=upstream.read()
                close()
                try:problem=json.loads(raw)['error']
                except (KeyError,ValueError,TypeError):problem={}
                if not isinstance(problem,dict):problem={}
                raise Problem(upstream.status,problem.get('code') or 'invalid_request',problem.get('message') or 'Richiesta rifiutata da Gufo.')
            def chunks():
                try:
                    while True:
                        block=upstream.read1(65536)
                        if not block:break
                        yield block
                finally:close()
            reply=Response(chunks(),status=upstream.status,content_type=mime)
            reply.call_on_close(close)
            return reply
        except (OSError,http.client.HTTPException) as exc:
            close()
            raise Problem(502,'upstream_error','Connessione a Gufo interrotta.') from exc
        except Exception:
            close()
            raise
    return api

def serve(gui,manager,config,key,refresh,port):
    api=gateway(gui,manager,config,key,refresh)
    return create_server(DispatcherMiddleware(gui,{'/v1':api}),host='127.0.0.1',port=port,
                         threads=10,max_request_body_size=134217729,channel_timeout=3900,
                         channel_request_lookahead=1,clear_untrusted_proxy_headers=True)
