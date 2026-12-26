"""Build both distributions from the checksummed Windows RC12 dependencies."""
import argparse
import json
from pathlib import Path
import zipfile
from build_release import ROOT, VERSION, sha, package, scan, tree, copy, write

BASE = 'Gufo-Suite-' + VERSION
RC12 = '501327c77988fee4b8a1b3487be35e807c4664b563f02c9d710df4f33e83066b'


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
    if sha(args.rc12)!=RC12:raise ValueError('Wrong RC12 Windows archive')
    full=build/(BASE+'-Windows-x64')
    with zipfile.ZipFile(args.rc12) as z:z.extractall(full)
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
    for flag in ('build','out','rc12'):parser.add_argument('--'+flag,type=Path,required=True)
    release(parser.parse_args())
