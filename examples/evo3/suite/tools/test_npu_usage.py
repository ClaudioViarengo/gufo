"""No inference. Exercise the DXCore/PDH aggregation with deterministic inputs."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'gui'))
from npu_usage import engine_load

def row(pid,low,value,engine=0,high=0):
    return (f'pid_{pid}_luid_0x{high:08x}_0x{low:08X}_phys_0_eng_{engine}_engtype_Compute',value)

rows=[row(10,12,17),row(10,12,20,1),row(10,28,30),row(20,28,4),row(25,28,1.4),row(30,28,31,2),
      row(4,28,float("nan")),row(10,28,-1),row(20,28,88,0,1),('?',44)]
assert engine_load(rows,{28},10,20)==dict(gpu=20,npu=35.4,npu_model=30,npu_search=4)
assert engine_load([row(10,28,0)],{28},10,20)==dict(npu=0,npu_model=0,npu_search=0)
assert engine_load([row(10,12,18)],{28},10,None)==dict(gpu=18)
assert engine_load([row(1,28,0.008)],{28},None,None)['npu']==0.008
assert engine_load([row(2,28,80),row(3,28,30)],{28},None,None)['npu']==100
assert engine_load([],{28},10,None)=={}
print('OK · dedicated NPU, model, search, separate GPU, idle, unavailable, caps, multiple engines')
