"""Single GUI download owner. Partial files survive pause and launcher restarts."""
from pathlib import Path
import threading
import urllib.request
import urllib.error
import time
import os

class Paused(Exception):
    pass

_lock=threading.Lock()
_pause=threading.Event()
_current={}

def status():
    with _lock:return _current.copy() or None

def pause():
    with _lock:
        if not _current:raise ValueError('No active download')
        _pause.set()

def download(url,partial,total,token=None):
    partial=Path(partial)
    if not url.startswith('https://huggingface.co/') or partial.is_symlink() or partial.is_junction():
        raise ValueError('Invalid download')
    if partial.exists() and (not partial.is_file() or partial.stat().st_nlink!=1):
        raise ValueError('Unsafe partial file')
    with _lock:
        if _current:raise RuntimeError('Download already running')
        _pause.clear()
        _current.update(bytes=0,total=total,file=partial.name.removesuffix('.part'))
    try:
        for attempt in range(4):
            offset=partial.stat().st_size if partial.exists() else 0
            if offset==total:return
            if offset>total:raise ValueError('Invalid partial size')
            req=urllib.request.Request(url,headers={'Accept-Encoding':'identity'})
            if token:req.add_unredirected_header('Authorization','Bearer '+token)
            if offset:req.add_header('Range',f'bytes={offset}-')
            with _lock:_current['bytes']=offset
            try:
                if _pause.is_set():raise Paused()
                with urllib.request.urlopen(req,timeout=45) as response:
                    if not response.url.startswith('https://'):raise ValueError('HTTPS required')
                    if offset:
                        if response.status!=206 or response.headers.get('Content-Range')!=f'bytes {offset}-{total-1}/{total}':
                            raise ValueError('Server did not confirm the resume position')
                    elif response.status!=200:raise ValueError('Unexpected response')
                    with partial.open('ab' if offset else 'xb') as f:
                        while offset<total:
                            if _pause.is_set():raise Paused()
                            block=response.read(min(1024*1024,total-offset))
                            if not block:raise ConnectionError('Incomplete download')
                            f.write(block)
                            offset+=len(block)
                            with _lock:_current['bytes']=offset
                return
            except urllib.error.HTTPError as err:
                raise ValueError(f'Hugging Face HTTP {err.code}') from None
            except (TimeoutError,ConnectionError,urllib.error.URLError):
                if attempt==3:raise
                if _pause.wait(2**attempt):raise Paused()
    finally:
        with _lock:_current.clear()
