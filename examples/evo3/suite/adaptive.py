"""Per-request reasoning budget for the local Gufo gateway."""
import collections
import read_window
import json
from pathlib import Path
import re
import time

STUDIO=Path(__file__).resolve().parent/'cache/studio-reasoning.json'
READS={'read','grep','glob','skill','list','search','gufo_search_project'}
WRITES={'write','edit','apply_patch','multiedit','patch','create_file'}

def history(messages):
    """Assess only completed tools in this turn. Never persist text or reasoning."""
    if not isinstance(messages,list):return 0,0,0
    calls={}
    signatures=collections.deque(maxlen=64)
    for i,m in enumerate(messages[-256:]):
        if not isinstance(m,dict):continue
        if m.get('role')=='user' or m.get('type')=='message' and m.get('role')=='user':
            signatures.clear()
            calls.clear()
        if m.get('role')=='assistant':
            for c in m.get('tool_calls') or []:
                if isinstance(c,dict) and isinstance(c.get('id'),str):calls[c['id']]=(i,c.get('function'))
        elif m.get('type')=='function_call' and isinstance(m.get('call_id'),str):
            calls[m['call_id']]=(i,m)
        elif m.get('role')=='tool' or m.get('type')=='function_call_output':
            ident=m.get('tool_call_id') or m.get('call_id')
            if not isinstance(ident,str) or ident not in calls:continue
            turn,fn=calls.pop(ident)
            if not isinstance(fn,dict):continue
            tool=str(fn.get('name','')).lower()
            content=m.get('content',m.get('output',''))
            failed=m.get('is_error') or (isinstance(content,str) and re.match(r'(?i)^\s*(error|failed|exception)\b',content))
            if tool in WRITES and not failed:
                signatures.clear()
                continue
            args=fn.get('arguments',{})
            if isinstance(args,str):
                try:args=json.loads(args)
                except (TypeError,ValueError):pass
            if tool not in READS and not failed:
                if tool not in ('shell','bash','powershell') or not read_window.shell_read(args):continue
            signatures.append((read_window.observation(tool,args,None if failed else content),turn))
    return len(signatures),read_window.repeats(signatures),len({t for _,t in signatures})

def level(probes,repeats,turns):
    if probes>=16 and repeats>=8 and turns>=4:return 2
    if probes>=6 and repeats>=3 and turns>=2:return 1
    return 0

def read_job(identifier,model):
    if not isinstance(identifier,str) or not identifier:return None
    try:
        job=json.loads(STUDIO.read_text('utf8'))
        if (job['id']==identifier and job['model']=='gufo-evox3/'+model and
            0<=time.time()-job['at']<60 and job['mode'] in ('preset','adaptive','fixed')
            and type(job['base']) is int and 1<=job['base']<=2147483647):
            return job
    except (OSError,ValueError,TypeError,KeyError):pass
    return None

def agent_history(body,settings,signal):
    """Only alter the forwarded OpenCode copy. Keep all tool calls, results and visible responses."""
    if not signal or settings.get('model_family')!='qwen4_35b_a3b':return 0
    options=body.get('chat_template_kwargs',{})
    if not isinstance(options,dict) or options.get('preserve_thinking',settings.get('preserve_thinking')!='off') is not False:return 0
    messages=body.get('messages')
    if not isinstance(messages,list):return 0
    trimmed=0
    for m in messages:
        if not isinstance(m,dict) or m.get('role')!='assistant' or not m.get('tool_calls'):continue
        for key in ('reasoning_content','reasoning'):
            if isinstance(m.get(key),str):
                trimmed+=len(m.pop(key))
    return trimmed

def apply(body,settings,signal=None):
    marker=body.pop('gufo_budget_job',None)
    job=read_job(marker,body.get('model',''))
    base=settings.get('reasoning_budget',-1)
    enabled=settings.get('adaptive_reasoning',False)
    if settings.get('think')=='off' or settings.get('model_family')=='qwen3moe_42b':
        return None
    if job and job['mode']!='preset':
        base=job['base']
        enabled=job['mode']=='adaptive'
    if base<=0:return None
    if job:counts=tuple(job[k] for k in ('probes','repeats','turns'))
    else:counts=history(body.get('messages',body.get('input'))) if enabled else (0,0,0)
    tier=level(*counts) if enabled else 0
    if enabled and signal:
        tier=max(tier,int(signal[2]))
    limit=max(1,base//(1<<tier))
    # Reserve compute for the actual task. Summary text and final answers remain uncapped.
    if enabled and signal and signal[1]=='compaction':limit=min(limit,1024)
    requested=body.get('reasoning_budget_tokens')
    if requested is None:requested=body.get('thinking_budget_tokens')
    if requested is not None and (type(requested) is not int or requested < -1 or requested>2147483647):
        return None  # preserve native validation
    if isinstance(requested,int) and requested>=0:limit=min(limit,requested)
    body['reasoning_budget_tokens']=limit
    return dict(base=base,limit=limit,tier=tier,adaptive=bool(enabled),job=marker if job else None,
        kind=signal[1] if signal else 'client',
        probes=counts[0],repeats=counts[1],turns=counts[2],ts=int(time.time()))
