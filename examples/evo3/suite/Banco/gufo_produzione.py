"""Single source of truth for Gufo in Studio, CLI runner and diagnostics."""
from pathlib import Path
from dataclasses import dataclass
import json
import os

HOME=Path.home()
CONFIG=Path(__file__).resolve().parents[1]/'opencode/opencode.json'
RUNTIME=Path(os.environ['LOCALAPPDATA'])/'Gufo-EVO-X2'
X3=Path(__file__).resolve().parents[1]

@dataclass(frozen=True)
class Backend:
    provider:str
    root:Path
    port:int

    @property
    def base(self):return f'http://127.0.0.1:{self.port}'
    @property
    def version(self):return self.provider.removeprefix('gufo-').upper().replace('EVOX','EVO-X')
    def settings(self):
        cfg=read()['providers'][self.provider]['settings']
        if cfg.get('baseURL')!=self.base+'/v1' or not cfg.get('apiKey'):
            raise ValueError(f'Configurazione locale {self.version} non valida')
        return cfg
    def model(self,ref):
        provider,sep,key=ref.partition('/')
        if provider in BACKENDS and sep and key:return self.provider+'/'+key
        return ref
    def launch(self):
        py=self.root/'python-3.12.10-gui1/pythonw.exe'
        args=[py,'-B','-X','utf8',self.root/'gufo-coding.py']
        if self.provider=='gufo-evox2':args.extend(['gui-only','8090'])
        return args

BACKENDS={'gufo-evox3':Backend('gufo-evox3',X3,18090),
          'gufo-evox2':Backend('gufo-evox2',RUNTIME,8090)}
def read():return json.loads(CONFIG.read_text(encoding='utf-8-sig'))
def selected():
    # An explicit switch to X2 in the production profile is a rollback.
    try:ref=read().get('model','')
    except (OSError,ValueError):ref=''
    return BACKENDS['gufo-evox2' if str(ref).startswith('gufo-evox2/') else 'gufo-evox3']

current=selected()
