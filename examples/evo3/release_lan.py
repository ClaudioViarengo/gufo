"""Build both distributions from the checksummed Windows RC13 dependencies."""
import argparse
import json
from pathlib import Path
import zipfile
from build_release import ROOT, VERSION, sha, package, scan, tree, copy, write

BASE = 'Gufo-Suite-' + VERSION
RC13 = 'c431b3c0a5cfcd5b9fa3de8c549011de3acc79fb665d69ead74ea649949928ce'


def stage(bundle):
    for name in ('README.md','Install.cmd','install.py'):
        copy(ROOT/name,bundle/name)
    tree(ROOT/'suite',bundle/'app',('cache','rollback','reports','download','opencode','runtime','embeddinggemma-2'))
    files = {f.relative_to(bundle).as_posix():sha(f) for f in sorted(bundle.rglob('*'))
             if f.is_file() and f != bundle/'payload.json'}
    write(bundle/'payload.json',json.dumps(files,sort_keys=True,indent=2))


def release(args):
    build = args.build.resolve()
    if build.exists():raise FileExistsError(build)
    if sha(args.rc13)!=RC13:raise ValueError('Wrong RC13 Windows archive')
    full=build/(BASE+'-Windows-x64')
    with zipfile.ZipFile(args.rc13) as z:z.extractall(full)
    # The stock RC13 executable cannot service disk-backed active KV.
    candidate=args.kv_engine or ROOT.parents[1]/'build/x3/gufo.exe'
    binary=candidate.read_bytes() if candidate.is_file() else b''
    if not all(name in binary for name in (b'GUFO_KV_OFFLOAD_DIR',b'GUFO_KV_Q8')):
        raise ValueError('Build the Windows KV engine first or pass --kv-engine PATH')
    copy(candidate,full/'app/bin/gufo-x3-kv.exe')
    stage(full)
    client=build/(BASE+'-Client-x64')
    for f in (full/'app').rglob('*'):
        rel=f.relative_to(full)
        if f.is_file() and rel.parts[1] not in ('bin','Banco','tls-packages'):
            copy(f,client/rel)
    write(client/'client-only','1')
    for n in ('Install.cmd','install.py','README.md'):copy(full/n,client/n)
    write(client/'payload.json',json.dumps({f.relative_to(client).as_posix():sha(f)
        for f in sorted(client.rglob('*')) if f.is_file()},sort_keys=True,indent=2))
    source=build/(BASE+'-Source')
    engine=ROOT.parents[1] if ROOT.parent.name=='examples' else ROOT.parent/'engine'
    tree(engine,source,('build','evo3'))
    tree(ROOT,source/'examples/evo3',('cache',))
    sums=[]
    for folder in (client,full,source):
        scan(folder)
        target=args.out/(folder.name+'.zip')
        package(folder,target,flat=folder!=source)
        sums.append(sha(target)+'  '+target.name)
    write(args.out/'SHA256SUMS.txt','\n'.join(sums)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for flag in ('build','out','rc13'):parser.add_argument('--'+flag,type=Path,required=True)
    parser.add_argument('--kv-engine',type=Path)
    release(parser.parse_args())
