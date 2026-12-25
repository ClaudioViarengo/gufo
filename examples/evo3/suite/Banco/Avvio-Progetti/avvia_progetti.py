"""Selettore delle anteprime locali del benchmark Gufo e Vulkan."""
from __future__ import annotations

import csv
import json
import ctypes
from dataclasses import dataclass
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import mimetypes
import os
from pathlib import Path
import re
import threading


from urllib.parse import unquote, urljoin, urlsplit

ROOT = Path(__file__).resolve().parent.parent
TITLE = 'Progetti del benchmark · Gufo e Vulkan'
MODELS = ['Deckard', 'Multilingual Fix', 'Uncensored', 'Total Recall', 'TurboFCFusion']
PATTERN = re.compile(r'(0[1-9]|1\d|20)-(GUFO|Vulkan)-(high|xhigh|medium)(?:-[\w-]+)?')
MIME = {'.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css',
        '.html': 'text/html; charset=utf-8', '.wasm': 'application/wasm', '.svg':'image/svg+xml'}


@dataclass(frozen=True)
class Project:
    name: str
    folder: Path
    model: str
    engine: str
    level: str
    state: str
    archived: bool


def projects(archive=False):
    with (ROOT / 'stato-coda.csv').open(encoding='utf-8-sig', newline='') as f:
        rows = {r['Cartella']: r for r in csv.DictReader(f, delimiter=';')}
    result = []
    for project in ROOT.iterdir():
        match = PATTERN.fullmatch(project.name)
        if not match or project.is_symlink() or project.is_junction() or not project.is_dir():
            continue
        row = rows.get(project.name)
        if row is None and not archive:
            continue
        folder = next((p for p in (project/'dist', project/'build')
                       if not p.is_symlink() and not p.is_junction() and (p/'index.html').is_file()), None)
        if folder is None:
            continue
        number, engine, level = match.groups()
        state = 'Archivio'
        if row:
            level = row['Livello_inviato'] or level
            if row['Turbo']:
                level += ' · ' + row['Turbo']
            if row['Stato'].startswith(('Terminato', 'OpenCode terminato')):
                state = 'Concluso'
            elif row['Stato'] == 'In esecuzione':
                state = 'In corso'
            else:
                state = 'Parziale'
        result.append(Project(project.name, folder, MODELS[(int(number)-1) % len(MODELS)],
                              'Gufo' if engine == 'GUFO' else engine, level, state, row is None))
    state = ROOT / 'Studio' / 'stato.json'
    if state.exists():
        entries = json.loads(state.read_text(encoding='utf8'))['jobs']
        seen = set()
        for item in reversed(entries):
            if not re.fullmatch(r'T-[a-f0-9]{12}',item['id']):
                continue
            folder = (ROOT / item['folder']).resolve()
            if folder in seen or folder.parent.parent != ROOT/'Studio'/'prove':
                continue
            build = next((folder/d for d in ('dist','build') if (folder/d/'index.html').is_file()),None)
            if build:
                seen.add(folder)
                status = {'attivo':'In corso','finito':'Concluso'}.get(item['state'],'Parziale')
                result.append(Project(item['id'],build,item['name'],item['engine'],item['sent'],status,False))
    return sorted(result, key=lambda p: (p.archived, p.name))


class References(HTMLParser):
    def __init__(self):
        super().__init__()
        self.files = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == 'script':
            ref = values.get('src')
        elif tag == 'link' and values.get('rel') in ('stylesheet', 'modulepreload'):
            ref = values.get('href')
        else:
            return
        if ref and not ref.startswith('//') and not urlsplit(ref).scheme:
            self.files.append(unquote(urlsplit(urljoin('/index.html', ref)).path))


def snapshot(folder):
    # Read a standalone build, never expose the benchmark tree or follow links.
    base = folder.resolve(strict=True)
    manual = (base.parent.name == 'progetto' and base.parent.parent.parent == ROOT/'Studio'/'prove'
              and re.fullmatch(r'T-[a-f0-9]{12}', base.parent.parent.name))
    if (base.parent.parent != ROOT and not manual) or base.name not in ('dist', 'build'):
        raise ValueError('Cartella di anteprima non valida.')
    data = {}
    size = 0
    for parent, subdirs, files in base.walk(follow_symlinks=False):
        subdirs[:] = [d for d in subdirs if not d.startswith('.') and d != 'node_modules'
                      and not (parent/d).is_junction() and not (parent/d).is_symlink()]
        for name in files:
            path = parent/name
            if name.startswith('.') or path.is_symlink() or path.suffix.lower() == '.map':
                continue
            if not path.is_file() or not path.resolve().is_relative_to(base):
                continue
            size += path.stat().st_size
            if size > 128 * 1024 * 1024:
                raise ValueError('Anteprima troppo grande per la copia in memoria (128 MiB).')
            data['/' + path.relative_to(base).as_posix()] = path.read_bytes()
    if not data.get('/index.html'):
        raise ValueError('Anteprima in aggiornamento. Riprova tra qualche secondo.')
    refs = References()
    refs.feed(data['/index.html'].decode('utf-8-sig'))
    if any(not data.get(key) for key in refs.files):
        raise ValueError('La compilazione è incompleta. Aggiorna la lista e riprova.')
    return data


class Request(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.headers.get('Host') != self.server.address:
            self.send_error(403)
            return
        path = unquote(urlsplit(self.path).path)
        if path == '/':
            path = '/index.html'
        data = self.server.files.get(path)
        if data is None:
            self.send_error(404)
            return
        kind = MIME.get(Path(path).suffix.lower()) or mimetypes.guess_type(path)[0]
        self.send_response(200)
        self.send_header('Content-Type', kind or 'application/octet-stream')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        if self.command == 'GET':
            try:
                self.wfile.write(data)
            except ConnectionError:
                pass

    do_HEAD = do_GET


class Preview:
    def __init__(self):
        self.server = None
        self.name = None

    def start(self, project, port=0):
        files = snapshot(project.folder)
        server = ThreadingHTTPServer(('127.0.0.1', port), Request)
        server.address = '127.0.0.1:' + str(server.server_port)
        server.files = files
        thread = threading.Thread(target=server.serve_forever, args=(.1,), daemon=True)
        try:
            thread.start()
        except Exception:
            server.server_close()
            raise
        self.stop()
        self.server = server
        self.name = project.name
        return 'http://' + server.address + '/'

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
            self.name = None

BG = '#f2f5f4'
INK = '#173b3b'
SUB = '#4d6569'
GREEN = '#076954'


