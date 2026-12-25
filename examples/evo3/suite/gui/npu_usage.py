"""Windows NPU identification via DXCore, with engine times from the existing PDH query."""
import ctypes as c
import math
import re
import uuid
from collections import defaultdict

# DXCore interface IDs and the NPU hardware attribute from dxcore_interface.h.
_FACTORY='78ee5945-c36e-4b13-a669-005dd11c0f06'
_LIST='526c7776-40e9-459b-b711-f32ad76dfc28'
_ADAPTER='f0db4c7f-fe5a-42a2-bd62-f2a6cf6fc83e'
_NPU='d46140c4-add7-451b-9e56-06fe8c3b58ed'
_ENGINE=re.compile(r'^pid_(\d+)_luid_0x([0-9a-f]+)_0x([0-9a-f]+)_phys_(\d+)_eng_(\d+)_engtype_',re.I)
P=c.c_void_p
U=c.c_uint

def _guid(text):
    return (c.c_ubyte*16).from_buffer_copy(uuid.UUID(text).bytes_le)

def _method(obj,slot,ret,*args):
    address=c.cast(obj,c.POINTER(c.POINTER(P)))[0][slot]
    return c.WINFUNCTYPE(ret,P,*args)(address)

def _release(obj):
    if obj.value:_method(obj,2,U)(obj)

def npu_luids():
    """Adapter identifiers change at boot. Never infer the NPU from the word Compute."""
    factory,adapters=P(),P()
    result=set()
    try:
        dx=c.WinDLL('dxcore.dll',winmode=0x800)
        create=dx.DXCoreCreateAdapterFactory
        create.argtypes=(P,P)
        create.restype=c.c_long
        if create(_guid(_FACTORY),c.byref(factory))!=0:return result
        # IDXCoreAdapterFactory::CreateAdapterList, IDXCoreAdapterList::GetAdapterCount.
        if _method(factory,3,c.c_long,U,P,P,P)(factory,1,_guid(_NPU),_guid(_LIST),c.byref(adapters))!=0:return result
        for i in range(_method(adapters,4,U)(adapters)):
            adapter=P()
            try:
                if _method(adapters,3,c.c_long,U,P,P)(adapters,i,_guid(_ADAPTER),c.byref(adapter))!=0:continue
                luid=c.c_uint64()
                # IDXCoreAdapter::GetProperty(InstanceLuid).
                if _method(adapter,6,c.c_long,U,c.c_size_t,P)(adapter,0,c.sizeof(luid),c.byref(luid))==0:
                    result.add(luid.value)
            finally:
                _release(adapter)
    except (OSError,AttributeError,ValueError):
        return set()
    finally:
        _release(adapters)
        _release(factory)
    return result

def engine_load(rows,npu_ids,model_pid,search_pid):
    """Sum process shares on each engine, and report the busiest engine per device class."""
    npu=defaultdict(float)
    gpu=[]
    model=defaultdict(float)
    search=defaultdict(float)
    for name,value in rows:
        if not name or not math.isfinite(value) or value<0:continue
        parsed=_ENGINE.match(name)
        if not parsed:continue
        pid,hi,lo,physical,engine=parsed.groups()
        luid=(int(hi,16)<<32)|int(lo,16)
        process=int(pid)
        if luid in npu_ids:
            node=(luid,physical,engine)
            npu[node]+=value
            if process==model_pid:model[node]+=value
            if process==search_pid:search[node]+=value
        elif process==model_pid:
            gpu.append(value)
    result={}
    if gpu:result['gpu']=round(min(100.0,max(gpu)),2)
    if npu:
        for key,values in (('npu',npu),('npu_model',model),('npu_search',search)):
            result[key]=round(min(100.0,max(values.values(),default=0.0)),4)
    return result
