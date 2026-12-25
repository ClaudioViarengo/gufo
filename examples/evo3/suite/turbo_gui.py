from pathlib import Path
import os, threading
from flask import request, jsonify, abort
def attach(app,root):
    base=root/'turbo'
    if not (base/'names.txt').is_file(): return
    os.environ['GUFO_TURBO_DIR']=str(base)
    names=(base/'names.txt').read_text('utf8').split()
    models=[p.read_text('utf8') for p in (base/'model.txt',base/'tbrill-model.txt') if p.is_file()]
    path=base/'mode.txt'
    lock=threading.Lock()
    @app.route('/api/turbo',methods=['GET','POST'])
    def turbo():
        with lock:
            if request.method=='POST':
                mode=request.get_json().get('mode')
                if mode not in ['disabled','auto','manual']+names:abort(400)
                tmp=path.with_suffix('.tmp')
                tmp.write_bytes(mode.encode())
                tmp.replace(path)
            return jsonify(mode=path.read_text('ascii'),names=names,model=models[0] if models else "",models=models)
