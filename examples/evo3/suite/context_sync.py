"""Refresh the paired provider catalog, reasoning variants and limits."""
from pathlib import Path
import json
import os
import re
import runpy
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace


def replace(path, old, new):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(new)
    try:
        if path.read_bytes() != old:
            raise RuntimeError("Il file e' stato modificato contemporaneamente. Riprova.")
        backup = path.with_name(path.name + '.' + str(time.time_ns()) + '.bak')
        with backup.open('xb') as f:
            f.write(old)
        if path.read_bytes() != old:
            raise RuntimeError('Modifica concorrente rilevata.')
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def profile(app):
    candidates = []
    for ext in ('jsonc','json'):
        path = app.suite_links.CONFIG / ('opencode.'+ext)
        if not path.exists():
            continue
        if path.is_symlink():
            raise ValueError('Configurazione collegata. File conservato.')
        old = path.read_bytes()
        doc = app.parse(old.decode('utf-8-sig'))
        for section in ('providers','provider'):
            provider = doc.get(section,{}).get(app.provider_id)
            if provider is not None:
                candidates.append((path,old,doc,section,provider))
    if len(candidates) != 1:
        raise ValueError('Provider Gufo assente o duplicato. Verifica Client.cmd.')
    path,old,doc,section,provider = candidates[0]
    options = provider.get('settings' if section=='providers' else 'options',{})
    if provider.get('name') != app.label or options.get('baseURL') != 'http://127.0.0.1:18090/v1':
        raise ValueError('Provider personalizzato: file conservato.')
    return path,old,doc,section,provider['models']


def adjust(app, remote, stop=None):
    import lan
    info = remote.request(lan.PROFILE)
    if info.get('revision') != lan.semantic.REVISION:
        raise ValueError('Versioni server e client incompatibili.')
    path,old,doc,section,models = profile(app)
    text = old.decode('utf-8-sig')
    results = {}
    changed = False
    names=info.get('names',{})
    profiles=info.get('reasoning',{})
    if not isinstance(profiles,dict):raise ValueError('Invalid reasoning catalog')
    if names:
        if set(names)!=set(info['models']) or not all(isinstance(v,str) and 0<len(v)<=80 for v in names.values()):
            raise ValueError('Catalogo template non valido.')
        for name,(ctx,out,vision) in info['models'].items():
            if not re.fullmatch(r'[A-Za-z0-9._-]{1,180}',name) or type(vision)!=bool:
                raise ValueError('Identificatore template non valido.')
            if name not in models:
                inputs=['text','image'] if vision else ['text']
                models[name]=dict(name=names[name],limit={})
                if section=='providers':
                    models[name]['capabilities']=dict(tools=True,input=inputs,output=['text'])
                    if out==-1:models[name]['body']=dict(max_tokens=None,max_completion_tokens=None,reasoning_budget_tokens=-1)
                else:
                    models[name]['tool_call']=True
                    if vision:models[name].update(attachment=True,modalities=dict(input=inputs,output=['text']))
                changed=True
            variants=app.suite_links.reasoning_variants(name,profiles.get(name),section=='providers')
            if models[name].get('variants')!=variants:
                models[name]['variants']=variants
                changed=True
            if models[name].get('name')!=names[name]:
                models[name]['name']=names[name]
                changed=True
        for stale_id in list(models):
            if re.fullmatch('template-[a-f0-9]{16}',stale_id) and stale_id not in names:
                del models[stale_id]
                changed=True
        if changed:text=app.put(text,[section,app.provider_id,'models'],models)
    for name,row in info['models'].items():
        if name not in models:
            continue
        ctx,out,vision = row
        if (type(ctx) is not int or not 1 <= ctx <= 2**31-1 or
                type(out) is not int or not (out==-1 or out>0)):
            raise ValueError('Limiti del server non validi.')
        limit = models[name].setdefault('limit',{})
        results[name] = (limit.get('context'),ctx)
        values = {'context':ctx,'input':ctx,'output':ctx if out==-1 else min(ctx,out)}
        for key,value in values.items():
            if limit.get(key) == value:
                continue
            text = app.put(text,[section,app.provider_id,'models',name,'limit',key],value)
            limit[key] = value
            changed = True
    if not results:
        raise ValueError('Nessun modello in comune. Aggiorna il catalogo con Client.cmd.')
    if changed and stop is not None and stop.is_set():
        return results,False
    if changed:
        if app.parse(text) != doc:
            raise ValueError('Controllo JSON fallito. File conservato.')
        replace(path,old,text.encode('utf-8-sig' if old.startswith(bytes.fromhex('efbbbf')) else 'utf8'))
    return results,changed


def opencode(reload=False):
    base = Path(os.environ['APPDATA'])/'rune-opencode.stable/cli'
    cli = max(base.glob('*/opencode-cli.exe'),key=lambda p:p.stat().st_mtime,default=None)
    if not cli:
        return {}
    env = os.environ.copy()
    for key in ('OPENCODE_CONFIG_DIR','OPENCODE_CONFIG_CONTENT','OPENCODE_SERVER','OPENCODE_SERVER_URL'):
        env.pop(key,None)
    def call(*args):
        return subprocess.run([cli,*args],env=env,cwd=Path.home(),stdin=subprocess.DEVNULL,
            capture_output=True,timeout=12,creationflags=subprocess.CREATE_NO_WINDOW,check=True).stdout
    try:
        url=call('service','status').decode().strip()
        if not re.fullmatch(r'http://127[.]0[.]0[.]1:[0-9]+/?',url):
            return {}
        if reload:
            call('reload')
        rows=json.loads(call('api','model.list'))['data']
        return {r['id']:r.get('limit',{}).get('context') for r in rows if r.get('providerID')=='gufo-evox3'}
    except (OSError,ValueError,KeyError,subprocess.SubprocessError):
        return {}


def stale(rows, current):
    return any(name in current and current[name] != expected
               for name, (_, expected) in rows.items())


def refresh(rows, changed):
    current = opencode()
    if current and (changed or stale(rows, current)):
        current = opencode(True)
    return current


def watch(app, remote, interval=60):
    stop = threading.Event()
    def worker():
        last_error = None
        pending = True
        while not stop.is_set():
            try:
                rows,changed = adjust(app, remote, stop)
                if stop.is_set():return
                pending = pending or changed
                if pending:
                    current = refresh(rows, changed)
                    pending = not current or stale(rows, current)
                if changed:
                    print('Catalogo e livelli di ragionamento Gufo aggiornati',flush=True)
                last_error = None
            except Exception as exc:
                if type(exc) != last_error:
                    print('Sincronizzazione Gufo rinviata:',type(exc).__name__,flush=True)
                last_error = type(exc)
            stop.wait(interval)
    threading.Thread(target=worker,daemon=True,name='gufo-context').start()
    return stop


def report(app,rows,live):
    saved=profile(app)[-1]
    report=['Modello | File prima | Server | File dopo | OpenCode in memoria']
    for name,(prior,context) in rows.items():
        report.append(f"{name} | {prior} | {context} | {saved[name]['limit']['context']} | {live.get(name,'non disponibile')}")
    report.append('Se OpenCode non è disponibile o mostra un limite diverso, riaprilo.')
    dest=app.root/'Verifica-contesto.txt'
    dest.write_text('\n'.join(report)+'\n','utf8')
    print('\n'.join(report))
    print('Rapporto:',dest)


def verify(app, remote):
    rows,changed = adjust(app,remote)
    report(app, rows, refresh(rows, changed))


if __name__ == '__main__':
    root = Path(__file__).resolve().parent
    sys.path[:0] = [str(root),str(root/'gui'),str(root/'search-packages')]
    import lan
    try:
        if not lan.CLIENT.is_file():
            raise ValueError('Configurare prima Gufo Client con Client.cmd.')
        app = SimpleNamespace(**runpy.run_path(str(root/'gufo-coding.py'),run_name='verify_context'))
        verify(app,lan.Remote(lan.h.read(lan.CLIENT)))
    except Exception as err:
        print('Verifica non completata:',str(err)[:200])
        raise SystemExit(1)
