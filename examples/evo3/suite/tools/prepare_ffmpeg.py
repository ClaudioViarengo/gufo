"""Use the Gufo 0.44 Windows video DLLs and pinned FFmpeg public headers."""
import hashlib,ctypes,os,tarfile,urllib.request,shutil
from pathlib import Path
base=Path(__file__).resolve().parents[1]
folder=base/'cache/ffmpeg-dev'
folder.mkdir(exist_ok=True,parents=True)
dlls=Path(os.environ['LOCALAPPDATA'])/'Gufo-EVO-X2/gufo-0.44.0'
archive=folder/'v9.tar.gz'
if not archive.is_file():
    tmp=archive.with_suffix('.part')
    urllib.request.urlretrieve('https://codeload.github.com/FFmpeg/FFmpeg/tar.gz/refs/tags/n9.0.2',tmp)
    tmp.replace(archive)
expected="21bf3fbcdfd2f41ea6edeab40433fecfe362b09ecaa177a652471b54f9357011b4f74dab18245ab1c26f1a473b94205490baecb42289afd2effd603cd0b22b59"
if hashlib.sha512(archive.read_bytes()).hexdigest()!=expected:raise RuntimeError('FFmpeg source hash mismatch')
headers=folder/'FFmpeg-n9.0.2'
components={'avformat':63,'avcodec':63,'avutil':61,'swscale':10}
if not all((headers/('lib'+n)/(n+'.h')).exists() for n in components):
    with tarfile.open(archive) as a:
        for member in a:
            path=Path(member.name)
            if member.isfile() and path.suffix=='.h' and len(path.parts)==3 and path.parts[0]==headers.name and path.parts[1] in {'lib'+n for n in components}:
                a.extract(member,folder,filter='data')
# FFmpeg configure exports these two architecture flags on x86-64.
(headers/'libavutil/avconfig.h').write_text('#pragma once\n#define AV_HAVE_BIGENDIAN 0\n#define AV_HAVE_FAST_UNALIGNED 1\n','ascii')
(folder/'bin').mkdir(exist_ok=True)
(folder/'lib/pkgconfig').mkdir(parents=True,exist_ok=True)
with os.add_dll_directory(str(dlls)):
    for name,major in components.items():
        path=dlls/f'{name}-{major}.dll'
        dll=ctypes.CDLL(str(path))
        v=getattr(dll,name+'_version')()
        if v!=(major<<16 | 1<<8 | 102):raise RuntimeError('FFmpeg ABI mismatch: '+name)
        shutil.copy2(path,folder/'bin'/path.name)
        (folder/f'lib/pkgconfig/lib{name}.pc').write_text(f"""Name: lib{name}
Description: FFmpeg 9.0.2 dynamic {name}
Version: {major}.1.102
Libs: -L{folder.as_posix()}/lib
Cflags: -I{headers.as_posix()}
""",'utf8')
