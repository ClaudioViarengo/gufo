"""Per-request reasoning budget for the local Gufo gateway."""
import collections
import hashlib
import read_window
import json
from pathlib import Path
import re
import time

STUDIO=Path(__file__).resolve().parent/'cache/studio-reasoning.json'
READS={'read','grep','glob','skill','list','search','gufo_search_project'}
WRITES={'write','edit','apply_patch','multiedit','patch','create_file'}

def tool_cycle(messages):
    """Compare actions and full outcomes separately within the current user turn."""
    clear=dict(state='clear',period=0,cycles=0)
    if not isinstance(messages,list):return clear
    pending={}
    tail=collections.deque(maxlen=128)
    def digest(value):
        data=json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True)
        return hashlib.blake2b(data.encode(),digest_size=16).digest()
    for pos,m in enumerate(messages[-512:]):
        if not isinstance(m,dict):continue
        role=m.get('role')
        typ=m.get('type')
        if role=='user':
            pending.clear()
            tail.clear()
        elif role=='assistant' or typ=='function_call':
            calls=m.get('tool_calls') if role=='assistant' else [m]
            if not isinstance(calls,list):continue
            for c in calls:
                if not isinstance(c,dict):continue
                key=c.get('call_id') or c.get('id')
                fn=c.get('function',c)
                if isinstance(key,str) and isinstance(fn,dict):pending[key]=(pos,fn)
        elif role=='tool' or typ=='function_call_output':
            key=m.get('tool_call_id') or m.get('call_id')
            pair=pending.pop(key,None) if isinstance(key,str) else None
            if not pair:
                tail.clear()
                continue
            turn,fn=pair
            name=fn.get('name')
            output=m.get('content',m.get('output'))
            if not isinstance(name,str) or not name or output is None:
                tail.clear()
                continue
            args=fn.get('arguments')
            if isinstance(args,str):
                try:args=json.loads(args)
                except (ValueError,RecursionError):pass
            tail.append((turn,digest([name,args]),digest([output,m.get('is_error'),m.get('status')])))
    if pending or len(tail)<2:return clear
    actions=[x[1] for x in tail]
    results=[x[2] for x in tail]
    # Use the shortest action period. Alternating outputs of one repeated command
    # must not be interpreted as an identical two-command cycle.
    for width in range(1,min(32,len(actions)//2)+1):
        block=actions[-width:]
        n=1
        while (n+1)*width<=len(actions) and actions[-(n+1)*width:-n*width]==block:
            n+=1
        if n<2:continue
        if len({tail[-i*width][0] for i in range(1,n+1)})<n:continue
        identical=1
        while identical<n and results[-(identical+1)*width:-identical*width]==results[-width:]:
            identical+=1
        # Changing results are advisory only, even after many iterations.
        if identical>=4:state='stop'
        elif identical==n:state='review' if n==3 else 'watch'
        else:state='progress' if n>=3 else 'script'
        return dict(state=state,period=width,cycles=n,identical=identical)
    return clear


SCRIPT_CHECK=(
    "For repeated checks, use an existing test or consolidate authorized, repeatable observations "
    "into a single bounded verification script if appropriate. Reuse existing data first. "
    "Specify a timeout, maximum attempts and exit criteria. Compare complete results, preserve "
    "differences and return a compact report with outcomes, deltas, errors and attempt count. "
    "Do not automate side effects, bypass permissions or perform operations outside the user request."
)
PROGRESS_CHECK=(
    "Compare the latest outcomes to the goal. State what changed and how it affects the next decision. "
    "Continue useful work when new evidence warrants it. If there is no measurable progress, "
    "choose an alternative hypothesis and a test that can distinguish it. Do not rewrite unchanged files."
)


def supervision(loop,tools,controls=None):
    controls=controls or {}
    state=loop['state']
    if state=='stop':return ''
    if state=='clear':
        # Only agent requests with execution tools need the baseline instruction.
        if not isinstance(tools,list):return ''
        for tool in tools:
            if not isinstance(tool,dict):continue
            fn=tool.get('function',tool)
            if isinstance(fn,dict) and fn.get('name') in ('shell','execute','bash','powershell'):
                return SCRIPT_CHECK if controls.get("script_hint",True) else ""
        return ''
    changed=state in ('script','progress')
    notice=('Repeated actions produced different outcomes. Keep useful operations available. '
            if changed else 'GUFO detected repeated actions with identical results. ')
    review=state in ('review','progress') and controls.get("review_hint",True)
    check=controls.get("repeat_hint",True)
    return (notice+(SCRIPT_CHECK if check else '')+(' '+PROGRESS_CHECK if review else '')) if check or review else ''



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

def apply(body,settings,signal=None,controls=None):
    controls=controls or {}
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
    if tier>=2 and not controls.get('quarter',True):tier=1
    if tier==1 and not controls.get('halve',True):tier=0
    limit=max(1,base//(1<<tier))
    # Reserve compute for the actual task. Summary text and final answers remain uncapped.
    if enabled and signal and signal[1]=='compaction' and controls.get('summary_cap',True):limit=min(limit,controls.get('summary_tokens',1024))
    requested=body.get('reasoning_budget_tokens')
    if requested is None:requested=body.get('thinking_budget_tokens')
    if requested is not None and (type(requested) is not int or requested < -1 or requested>2147483647):
        return None  # preserve native validation
    if isinstance(requested,int) and requested>=0:limit=min(limit,requested)
    body['reasoning_budget_tokens']=limit
    return dict(base=base,limit=limit,tier=tier,adaptive=bool(enabled),job=marker if job else None,
        kind=signal[1] if signal else 'client',
        probes=counts[0],repeats=counts[1],turns=counts[2],ts=int(time.time()))


# Only explicitly enabled OpenCode chats. Keep no copy of the input text.
class Continuations:
    def __init__(self):
        import threading
        self.lock=threading.Lock()
        self.entries=collections.OrderedDict()
        self.generation=0

    def clear(self):
        with self.lock:
            self.generation+=1
            self.entries.clear()

    @staticmethod
    def digest(value):
        return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
                                        separators=(',',':')).encode()).digest()

    def begin(self,key,body):
        options=body.get('chat_template_kwargs',{})
        msgs=body.get('messages')
        if (not isinstance(options,dict) or options.get('preserve_thinking',True) is not True
                or not isinstance(msgs,list) or not msgs or body.get('n',1)!=1
                or body.get('reasoning_effort') in ('off','none')
                or options.get('enable_thinking') is False):
            return None
        with self.lock:
            now=time.monotonic()
            for k,(deadline,_) in list(self.entries.items()):
                if deadline<=now:del self.entries[k]
            generation=self.generation
            saved=self.entries.get(key,(0,()))[1]
        # Check each complete prior turn, including user and tool messages.
        # An edit, a different tool schema or an explicit field wins.
        history=[]
        prefix=self.digest([body.get('model'),body.get('tools'),options])
        by_index={entry[0]:entry for entry in saved}
        for i,msg in enumerate(msgs):
            if not isinstance(msg,dict):return None
            if i in by_index and msg.get('role')=='assistant':
                entry=by_index[i]
                if (prefix==entry[1] and self.digest(msg)==entry[2]
                        and 'reasoning_content' not in msg and 'reasoning' not in msg):
                    msg['reasoning_content']=entry[3]
                    history.append(entry)
            prefix=hashlib.sha256(prefix+self.digest(msg)).digest()
        return _Answer(key,history,len(msgs),prefix,generation)

    def commit(self,answer):
        if not answer.valid or not answer.completed or not answer.reasoning:return
        msg=dict(role='assistant',content=answer.text)
        if answer.tools:
            msg['tool_calls']=[answer.tools[i] for i in sorted(answer.tools)]
            if not answer.text:msg['content']=None
        history=answer.history+[(answer.index,answer.prefix,self.digest(msg),answer.reasoning)]
        # Never retain a partial chain that cannot reproduce its own prefix.
        if len(history)>32 or sum(len(entry[3]) for entry in history)>65536:history=[]
        with self.lock:
            if self.generation!=answer.generation:return
            self.entries[answer.key]=(time.monotonic()+900,history)
            self.entries.move_to_end(answer.key)
            while len(self.entries)>8:self.entries.popitem(last=False)


class _Answer:
    def __init__(self,key,history,index,prefix,generation):
        self.generation=generation
        self.key,self.history,self.index,self.prefix=key,history,index,prefix
        self.text=self.reasoning=''
        self.tools={}
        self.valid=True
        self.completed=False
        self.size=0

    def observe(self,data):
        if not self.valid:return
        try:
            if data.get('error'):self.valid=False
            for choice in data.get('choices') or ():
                if choice.get('index',0)!=0:
                    self.valid=False
                    return
                part=choice.get('delta') or choice.get('message') or {}
                self.size+=len(part.get('content') or '')+len(part.get('reasoning_content') or part.get('reasoning') or '')
                if part.get('tool_calls'):self.size+=len(json.dumps(part['tool_calls']))
                if self.size>262144:
                    self.valid=False
                    return
                self.text+=part.get('content') or ''
                self.reasoning+=part.get('reasoning_content') or part.get('reasoning') or ''
                for i,t in enumerate(part.get('tool_calls') or ()):
                    dest=self.tools.setdefault(t.get('index',i),dict(type='function',id='',
                                                function=dict(name='',arguments='')))
                    dest['id']+=t.get('id') or ''
                    for k in ('name','arguments'):
                        dest['function'][k]+=(t.get('function') or {}).get(k) or ''
                if choice.get('finish_reason'):
                    self.completed=choice['finish_reason'] in ('stop','tool_calls')
        except (ValueError,TypeError,AttributeError,RecursionError):
            self.valid=False
