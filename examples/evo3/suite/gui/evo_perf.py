import ctypes as c
from ctypes import wintypes as w
import time,threading,shutil,re,os,json,subprocess
from pathlib import Path
from evo_bench import Bench,ram
from npu_usage import npu_luids,engine_load
from flask import request,jsonify

# English counter paths are independent of Windows display language.
class Value(c.Structure):
    _fields_=[('status',w.DWORD),('value',c.c_double)]
class Item(c.Structure):
    _fields_=[('name',w.LPWSTR),('v',Value)]
class Counters:
    def __init__(self):
        self.p=c.WinDLL('pdh')
        self.q=w.HANDLE()
        self.counters={}
        self.npu_ids=npu_luids()
        if self.p.PdhOpenQueryW(None,0,c.byref(self.q)):return
        for key,path in {'gpu':r'GPU Engine(*)\Utilization Percentage','dedicated':r'GPU Adapter Memory(*)\Dedicated Usage','shared':r'GPU Adapter Memory(*)\Shared Usage','cpu':r'Processor(_Total)\% Processor Time','read':r'PhysicalDisk(_Total)\Disk Read Bytes/sec','write':r'PhysicalDisk(_Total)\Disk Write Bytes/sec','pages':r'Memory\Pages Input/sec'}.items():
            h=w.HANDLE()
            if not self.p.PdhAddEnglishCounterW(self.q,chr(92)+path,0,c.byref(h)):self.counters[key]=h
        self.p.PdhCollectQueryData(self.q)
    def sample(self,pid,search_pid=None):
        if not self.q or self.p.PdhCollectQueryData(self.q):return {}
        result={}
        for key,h in self.counters.items():
            if key in ('gpu','shared','dedicated'):
                sz=w.DWORD();count=w.DWORD()
                self.p.PdhGetFormattedCounterArrayW(h,512,c.byref(sz),c.byref(count),None)
                if not 0<sz.value<16000000:continue
                data=c.create_string_buffer(sz.value)
                if self.p.PdhGetFormattedCounterArrayW(h,512,c.byref(sz),c.byref(count),data):continue
                entries=(Item*count.value).from_buffer(data)
                if key=='gpu':
                    result.update(engine_load(((x.name,x.v.value) for x in entries if x.v.status<=1),
                                              self.npu_ids,pid,search_pid))
                else:
                    vals=[x.v.value for x in entries if x.v.status<=1]
                    if vals:result[key]=round(max(vals)/2**30,2)
            else:
                val=Value()
                if not self.p.PdhGetFormattedCounterValue(h,512,None,c.byref(val)) and val.status<=1:
                    result[key]=round(val.value/(2**20 if key in ('read','write') else 1),1)
        return result

def sensors():
    # Optional read-only sensors. No kernel driver or polling service installed.
    script="""$ErrorActionPreference='SilentlyContinue'
    foreach ($ns in 'root/LibreHardwareMonitor','root/OpenHardwareMonitor'){
      $s=Get-CimInstance -Namespace $ns -ClassName Sensor -OperationTimeoutSec 3
      if($s){$s | Where-Object {($_.SensorType -eq 'Temperature' -or $_.SensorType -eq 'Power') -and $_.Name -match 'CPU Package|CPU Core|Tctl|GPU Core|GPU Package|GPU Total'} | Select-Object Name,SensorType,Value | ConvertTo-Json -Compress;break}
    }"""
    try:
        out=subprocess.run([os.environ['SystemRoot']+r'\System32\WindowsPowerShell\v1.0\powershell.exe','-NoProfile','-NonInteractive','-Command',script],capture_output=True,timeout=10,creationflags=0x08000000).stdout
        value=json.loads(out)
        return value if isinstance(value,list) else [value]
    except Exception:return []

def summary(s):
    logs=s['logs']
    stats=[];errors=[];extra=dict(refused=sum('capture_refused' in line for line in logs))
    for line in logs:
        if 'event=acquire ' in line and 'lookup_reason=' in line:
            extra['lookup']=dict(re.findall(r'\b(lookup_reason|common_tokens|unretained_tokens|selected_tokens|reuse)=(\w+)',line))
        if 'event=vision_loaded ' in line:extra['vision_state']='Caricato'
        if 'event=vision_released ' in line:extra['vision_state']='Rilasciato per memoria' if 'pressure' in line else 'Rilasciato per inattività'

        if '[ERROR]' in line or 'Error loading model' in line:
            errors.append(line[:400])
        if 'event=ngram_table ' in line:extra['ngram']='resident=true' in line
        if 'event=configured ' in line or 'event=state_capacity ' in line:
            m=re.search(r'\b(capacity_bytes|per_request_bytes)=(\d+)',line)
            if 'event=configured ' in line and m:extra['grant']=round(int(m[2])/2**30,2)
            x=re.search(r'per_request_bytes=(\d+)',line)
            if x:extra['session']=round(int(x[1])/2**30,2)
        if 'event=completed' not in line or 'outcome=completed' not in line:continue
        row={k:float(v) for k,v in re.findall(r'\b(prompt_tokens|cached_tokens|prefill_tokens|generated_tokens|ttft_ms|queue_ms|decode_tps|prefill_tps|acceptance_pct|draft_proposed|draft_accepted|ngram_disk_reads|ngram_cache_hits|cache_global_ledger_bytes)=(\d+(?:\.\d+)?)',line)}
        if 'prompt_tokens' not in row:continue
        if row.get('draft_proposed',0)>0 and 'draft_accepted' in row:
            row.setdefault('acceptance_pct',100*row['draft_accepted']/row['draft_proposed'])
        row.update(at=line[11:19],reuse=round(100*row.get('cached_tokens',0)/max(1,row['prompt_tokens']),1))
        stats.append(row)
    return dict(rows=stats[-24:],errors=errors[-4:],**extra)

def mount(app,manager,config_path,exit_event):
    root=Path(config_path).parent
    idle_path=root/'evo2-vision.txt'
    idle_lock=threading.Lock()
    try:idle=int(idle_path.read_text('ascii'))
    except (ValueError,OSError):idle=60
    if not 5<=idle<=3600:idle=60
    os.environ['GUFO_EVO_VISION_IDLE_SECONDS']=str(idle)
    @app.route('/api/performance/vision',methods=['GET','POST'])
    def idle_seconds():
        nonlocal idle
        with idle_lock:
            if request.method=='POST':
                payload=request.get_json()
                seconds=payload.get('seconds') if isinstance(payload,dict) else None
                if type(seconds) is not int or not 5<=seconds<=3600:
                    raise ValueError('Inserisci un numero intero da 5 a 3600.')
                tmp=idle_path.with_suffix('.tmp')
                tmp.write_text(str(seconds),'ascii')
                tmp.replace(idle_path)
                os.environ['GUFO_EVO_VISION_IDLE_SECONDS']=str(seconds)
                idle=seconds
            return jsonify(seconds=idle)
    job=Bench(root,manager.snapshot)
    manager.x3_bench=lambda:job.state["active"]
    last=[0];samples=[];hw=[];lock=threading.Lock()
    def worker():
        pdh=Counters();next_sensor=0
        while not exit_event.wait(2):
            now=time.monotonic()
            # Keep three minutes of readings while a Gufo worker is running, even if
            # the user opens Monitor later. Skip the optional sensor probe when hidden.
            visible=now-last[0]<=12 or job.state['active']
            encoder=getattr(getattr(manager,'index',None),'proc',None)
            if not visible and not encoder and not getattr(manager,'process',None):continue
            pid=manager.snapshot()['pid']
            if not visible and not pid and not encoder:continue
            sample=dict(at=time.time(),pid=pid,**ram())
            try:sample.update(pdh.sample(pid,getattr(encoder,'pid',None)))
            except Exception:pass
            with lock:
                if samples and sample['at']-samples[-1]['at']>6:
                    samples.clear()
                    # Discard the first PDH reading spanning the entire idle period.
                    continue
                samples.append(sample);del samples[:-90]
            if visible and now>next_sensor:
                hw[:]=sensors();next_sensor=now+(15 if hw else 300)
    threading.Thread(target=worker,daemon=True).start()
    @app.get('/api/performance')
    def performance():
        last[0]=time.monotonic()
        s=manager.snapshot()
        now=time.time()
        with lock:series=[sample for sample in samples if 0<=now-sample['at']<=180]
        if series and now-series[-1]['at']>7:series=[]
        return jsonify(dict(npu_monitor=True,job=job.status(),series=series,sensors=hw,ram=ram(),disk=round(shutil.disk_usage(root).free/2**30,1),pid=s['pid'],state=s['state'],**summary(s)))
    @app.post('/api/performance/test')
    def run():
        payload=request.get_json()
        if not isinstance(payload,dict) or type(payload.get('target'))!=int:raise ValueError('Finestra non valida.')
        if getattr(manager,'x3_requests',lambda:0)() or (manager.snapshot().get('metrics') or {}).get('requests_processing'):
            raise ValueError('Attendi la fine della generazione.')
        job.start(payload['target'])
        return jsonify(ok=True)
    @app.post('/api/performance/cancel')
    def cancel():
        job.stop()
        return jsonify(ok=True)

