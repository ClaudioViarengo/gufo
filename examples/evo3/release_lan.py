"""Build both distributions from the checksummed Windows RC2 dependencies."""
import argparse
import json
from pathlib import Path
import shutil
import zipfile
from build_release import ROOT, sha, package, scan, tree, copy, write

VERSION = '3.0.0-rc.10'
BASE = 'Gufo-Suite-' + VERSION
RC2 = '53fcdd2ba5a804c072cc5a666425c94501293a3b2ba64c27049837dbe12ef475'
WHEELS = {
    'cffi-2.1.1-cp312-cp312-win_amd64.whl': 'f53e442b08449d42821fa4a4fba000095af9f62742a500f978a9f557ec44339a',
    'cryptography-51.0.1-cp311-abi3-win_amd64.whl': '4cff43c6fde29acf0466adca952a9be5832e08fc4486d2e2bc500578b15c4854',
    'pycparser-3.12-py3-none-any.whl': 'a076f3f489b39b43ed13563a1dafe42447445bec2e294154ec5c57fcdda4c85e',
}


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
    if sha(args.rc2)!=RC2:raise ValueError('Wrong RC2 archive')
    with zipfile.ZipFile(args.rc2) as z:z.extractall(build)
    full=build/(BASE+'-Windows-x64')
    (build/'Gufo-Suite-3.0.0-rc.2-Windows-x64').rename(full)
    for name,digest in WHEELS.items():
        wheel=args.wheels/name
        if sha(wheel)!=digest:raise ValueError(name)
        with zipfile.ZipFile(wheel) as z:z.extractall(full/'app/tls-packages')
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
        package(folder,target)
        sums.append(sha(target)+'  '+target.name)
    write(args.out/'SHA256SUMS.txt','\n'.join(sums)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for flag in ('build','out','rc2','wheels'):parser.add_argument('--'+flag,type=Path,required=True)
    release(parser.parse_args())
