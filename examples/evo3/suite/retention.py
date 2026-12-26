"""Project ownership, offline deletion queue and retention of Gufo-managed indexes."""
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import threading
import time

import hybrid as h

TTL = 14 * 86400
FORGET = '/v1/gufo/forget'
KEY = re.compile('[0-9a-f]{64}')


def project_list():
    """Only a successful full snapshot including archived projects is authoritative."""
    base = Path(os.environ['APPDATA'])/'rune-opencode.stable/cli'
    cli = max(base.glob('*/opencode-cli.exe'), key=lambda p:p.stat().st_mtime, default=None)
    if not cli:
        return None
    env = os.environ.copy()
    for k in ('OPENCODE_CONFIG_DIR','OPENCODE_CONFIG_CONTENT','OPENCODE_SERVER','OPENCODE_SERVER_URL'):
        env.pop(k,None)
    def call(*args):
        return subprocess.run([cli,*args], cwd=Path.home(), env=env, stdin=subprocess.DEVNULL,
            capture_output=True, timeout=12, check=True, creationflags=subprocess.CREATE_NO_WINDOW).stdout
    if not re.fullmatch(r'http://127[.]0[.]0[.]1:[0-9]+/?',call('service','status').decode().strip()):
        return None
    rows=json.loads(call('api','GET','/api/project?archived=true'))
    if not isinstance(rows,list):return None
    result={}
    for row in rows:
        path=Path(row['canonical'])
        if not path.is_absolute() or not row['id'] or not isinstance(row['id'],str):return None
        result[row['id']]=path.resolve()
    return result


class ClientProjects:
    def __init__(self,path,remote):
        self.path,self.remote=path,remote
        self.lock=threading.RLock()
        self.data=h.read(path) if path.exists() else {'roots':{},'pending':[]}
        self.data.setdefault('removed',{})
        self.missing=set()
        self.snapshot={}

    def owner(self,path):
        candidates=[(base,key) for key,base in self.snapshot.items()
                    if base!=Path(base.anchor) and path.is_relative_to(base)]
        return max(candidates,key=lambda x:len(x[0].parts))[1] if candidates else None

    def retired(self,path):
        with self.lock:
            return os.path.normcase(str(path)) in self.data['removed']

    def key(self,path):
        if not path:return None
        path=Path(path).resolve()
        name=os.path.normcase(str(path))
        with self.lock:
            if name in self.data['removed']:return None
            row=self.data['roots'].get(name)
            if row is None:
                row=dict(key=secrets.token_hex(32),owner=self.owner(path))
                self.data['roots'][name]=row
                h.write(self.path,self.data)
            return row['key']

    def reconcile(self,projects):
        with self.lock:
            if projects is None:
                self.missing.clear()
                return
            self.snapshot=projects
            missing=set()
            dirty=False
            for name in list(self.data['removed']):
                if self.owner(Path(name)):
                    del self.data['removed'][name]
                    dirty=True
            for name,row in list(self.data['roots'].items()):
                owner=self.owner(Path(name))
                if not row['owner'] and owner:
                    row['owner']=owner
                    dirty=True
                if row['owner'] and row['owner'] not in projects:
                    missing.add(name)
                    if name in self.missing:
                        self.data['pending'].append(row['key'])
                        self.data['removed'][name]=True
                        del self.data['roots'][name]
                        dirty=True
            self.missing=missing
            if dirty:h.write(self.path,self.data)

    def remove(self,path):
        with self.lock:
            targets=[name for name in self.data['roots'] if Path(name).is_relative_to(path)]
            for name in targets:
                self.data['pending'].append(self.data['roots'].pop(name)['key'])
            h.write(self.path,self.data)
            return len(targets)

    def flush(self):
        with self.lock:pending=list(self.data['pending'])
        for key in pending:
            if self.remote.request(FORGET,dict(project=key),timeout=10).get('forgotten') is True:
                with self.lock:
                    self.data['pending'].remove(key)
                    h.write(self.path,self.data)

    def watch(self,stop):
        def loop():
            while not stop.is_set():
                try:self.reconcile(project_list())
                except Exception:self.reconcile(None)
                try:self.flush()
                except Exception:print('Project removal deferred until reconnect',flush=True)
                stop.wait(60)
        threading.Thread(target=loop,daemon=True,name='gufo-projects').start()


class History:
    """Remote project data lives in bounded RAM buffers only."""
    def __init__(self,stats):
        self.stats=stats
        self.activity=None
        self.seen={}
        self.lock=threading.RLock()

    def touch(self,key,query=True):
        if not key:return
        with self.lock:
            if query or key not in self.seen:self.seen[key]=time.time()

    def forget(self,key):
        if not isinstance(key,str) or not KEY.fullmatch(key):raise ValueError('Invalid project identifier')
        with self.lock:
            if self.activity:self.activity.forget(key)
            self.stats.forget(key)
            self.seen.pop(key,None)

    def sweep(self,now):
        with self.lock:
            for key,stamp in list(self.seen.items()):
                if now-stamp>TTL:self.forget(key)


class IndexAge:
    """Only server-owned SQLite files in cache/projects. Never use a client-supplied path."""
    def __init__(self,directory):
        self.directory=directory
        self.blocked=set()
        self.lock=threading.RLock()

    def touch(self,path):
        with self.lock:
            if path.parent!=self.directory or not KEY.fullmatch(path.name.split('.')[0]):return
            self.directory.mkdir(parents=True,exist_ok=True)
            stamp=path.with_suffix('.queried')
            if self.directory.resolve()!=self.directory or stamp.is_symlink() or stamp.is_junction():return
            if stamp.exists() and (not stamp.is_file() or stamp.stat().st_nlink!=1):return
            stamp.touch()
            self.blocked.discard(path.name)

    def sweep(self,now,active):
        with self.lock:
            d=self.directory
            if not d.is_dir() or d.is_symlink() or d.is_junction() or d.resolve()!=d:return
            for db in d.glob('*.hybrid.sqlite'):
                if not re.fullmatch(r'[0-9a-f]{64}\.hybrid\.sqlite',db.name):continue
                marker=db.with_suffix('.queried')
                paths=[Path(str(db)+suffix) for suffix in ('-wal','-shm','-journal','')]+[marker]
                if any(p.is_symlink() or p.is_junction() or (p.exists() and
                       (not p.is_file() or p.stat().st_nlink!=1)) for p in paths):continue
                if not marker.exists():
                    marker.touch()  # No reliable last-query date on pre-upgrade indexes.
                    continue
                if now-marker.stat().st_mtime<=TTL:continue
                self.blocked.add(db.name)
                if db.name in active:continue
                for p in paths:p.unlink(missing_ok=True)
