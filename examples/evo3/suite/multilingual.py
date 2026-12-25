"""Reproduce the two local Multilingual Fix v3.2 GGUFs from pinned inputs."""
import shutil
import struct
import gguf
import numpy as np


def write_head(kind, files, adapter, out):
    parts = [gguf.GGUFReader(p) for p in files]
    base = parts[0]
    t = base.tensors[0]
    fix = gguf.GGUFReader(adapter)
    a, b = [v.data.astype(np.float32) for v in fix.tensors]
    if (t.name != 'output.weight' or t.data_offset != base.data_offset or
            list(t.shape) != [a.shape[1], b.shape[0]] or
            not a.shape[0] == b.shape[1] == fix.fields['adapter.lora.alpha'].contents() == 37):
        raise ValueError('Unexpected output head or adapter')
    delta = a.shape[1]*b.shape[0]*2 - t.n_bytes
    if kind == 'Standard':
        name = b'Qwen4-35B-A3B Multilingual Fix v3.2 GGUF Q6_K'
        header = bytearray(base.data[:base.data_offset])
        for x in base.tensors:
            pos = x.field.offset + sum(y.nbytes for y in x.field.parts[:-2])
            if x is t:
                struct.pack_into('<I', header, pos, 1)
            else:
                struct.pack_into('<Q', header, pos+4, x.data_offset-base.data_offset+delta)
    else:
        name = b'Qwen4-35B-A3B-Uncensored Multilingual Fix v3.2'
        if len(parts) != 2 or [len(p.tensors) for p in parts] != [911, 1]:
            raise ValueError('Unexpected AtomicChat split layout')
        header = bytearray(base.data[:base.fields['split.no'].offset])
        struct.pack_into('<QQ', header, 8, 912, base.fields['GGUF.kv_count'].contents()-3)
        for i, part in enumerate(parts):
            for x in part.tensors:
                header.extend(b''.join(y.tobytes() for y in x.field.parts[:-2]))
                off = x.data_offset - part.data_offset + delta
                if i:
                    off += files[0].stat().st_size - base.data_offset
                header.extend(struct.pack('<IQ', 1 if x is t else x.tensor_type, 0 if x is t else off))
    field = base.fields['general.name']
    pos = field.offset + 12 + len('general.name')
    header[pos:pos+8+len(field.contents().encode())] = struct.pack('<Q',len(name)) + name
    header.extend(bytes((-len(header)) % 32))
    out.write(header)
    for i in range(0,len(b),4096):
        w = gguf.dequantize(t.data[i:i+4096],t.tensor_type)
        z = (w + b[i:i+4096] @ a).astype('<f2')
        if not np.isfinite(z).all():
            raise ValueError('Invalid adapter result')
        out.write(z)
    return [t.data_offset+t.n_bytes] + [p.data_offset for p in parts[1:]]


def build(kind, files, adapter, target):
    print('Multilingual Fix v3.2 |',kind,flush=True)
    with target.open('xb') as out:
        starts = write_head(kind, files, adapter, out)
        for path, start in zip(files, starts):
            with path.open('rb') as src:
                src.seek(start)
                shutil.copyfileobj(src, out, 8*1024**2)
