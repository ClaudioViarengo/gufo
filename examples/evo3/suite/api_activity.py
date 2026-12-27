"""Short-lived, in-memory view of the local OpenAI gateway. No request bodies."""
import json
from write_preview import WritePreview
import re
import threading
import time
from collections import deque
from uuid import uuid4

HISTORY=40
TAIL=32768
MAX_FRAME=1024*1024
MAX_JSON=4*MAX_FRAME
THINK=re.compile(r'<(/?)(think|reasoning|analysis)>',re.I)

_EFFORTS=('minimal','low','medium','high','xhigh','max')
# Mirrors the bundled native chat templates. Do not guess for unknown families.
_LEVELS={
    'qwen4_35b_a3b':('high',('low','low','high','high','xhigh','xhigh')),
    'qwen38_27b':('xhigh',('low','low','medium','xhigh','xhigh','xhigh')),
    'qwen38_flash_next':('xhigh',('low','low','medium','xhigh','xhigh','xhigh')),
    'inkling_2_mini':('high',('minimal','low','medium','high','xhigh','xhigh')),
    'nemochonk_nano':('high',('low','low','high','high','max','max')),
    'deepseek_v4_flash':('high',('low','low','high','high','high','max')),
}

def reasoning_info(body,field,settings):
    """Snapshot the final gateway request, before sending it. Never retain prompts."""
    def options(key):
        value=body.get(key)
        return value if isinstance(value,dict) else {}
    kwargs=options('chat_template_kwargs') if field=='messages' else {}
    if field=='input':
        effort=options('reasoning').get('effort')
        switch=None
    else:
        effort=body.get('reasoning_effort')
        if effort is None:effort=kwargs.get('reasoning_effort')
        switch=options('thinking').get('type')
    mode=kwargs.get('thinking_mode')
    disabled=(effort in ('none','off') or switch=='disabled' or kwargs.get('enable_thinking') is False
              or mode in ('off','none','chat'))
    enabled=(effort in _EFFORTS or switch=='enabled' or kwargs.get('enable_thinking') is True
             or mode in ('on','thinking'))
    requested='off' if disabled else ('template' if effort is None else effort if effort in _EFFORTS else None)
    family=settings.get('model_family')
    level=settings.get('reasoning_effort','auto') if effort is None else effort
    budget=body.get('reasoning_budget_tokens')
    if budget is None:budget=body.get('thinking_budget_tokens')
    if budget is None or budget==-1:budget=settings.get('reasoning_budget')
    if type(budget) is not int or budget< -1:budget=None
    effective=None
    if disabled or family=='qwen3moe_42b' or (not enabled and settings.get('think')=='off'):
        effective='off'
        budget=0
    elif family in _LEVELS:
        default,levels=_LEVELS[family]
        if level=='auto':level=default
        if level in _EFFORTS:effective=levels[_EFFORTS.index(level)]
    return dict(requested=requested,effective=effective,budget=budget,used=None)


# Exclude protected-media key extraction and bypass requests from automatic continuation.
EXCLUDED = re.compile(r'(?i)\b(?:drm|cdm|widevine|playready|fairplay|mediakeysession|keycontainer|keystatuses|decryption[ _-]?key)\b')


class StreamCycle:
    """Bounded word fingerprints, with no text retained between requests."""
    def __init__(self):
        self.words=deque(maxlen=1024)
        self.count=0
        self.excluded=False
        self.partial=''
    def feed(self,text,cycles=4,near_match=True):
        if not isinstance(text,str) or not text:return
        text=self.partial+text
        if EXCLUDED.search(text):self.excluded=True
        parts=text.split()
        self.partial=parts.pop()[-128:] if parts and not text[-1].isspace() else ''
        for part in parts:
            self.words.append(hash(part.casefold().strip(".,;:!?")))
            size=len(self.words)
            self.count+=1
            if size<12*cycles or self.count%4:continue
            w=list(self.words)
            for n in range(12,min(256,size//cycles)+1):
                # Four equal-length blocks. Tolerate occasional substitutions,
                # never compare or normalize outputs of different tool calls here.
                if all(w[-k]!=w[-k-n] for k in (1,2,3)):continue
                allowed=n//12 if near_match else 0
                def near(offset):
                    changes=0
                    for j in range(1,n+1):
                        if w[-j]!=w[-j-offset]:
                            changes+=1
                            if changes>allowed:return False
                    return True
                if all(near(i*n) for i in range(1,cycles)):return n


class Call:
    def __init__(self,route,method):
        self.id=uuid4().hex[:16]
        self.route=route
        self.method=method
        self.started=time.time()
        self.start=time.monotonic()
        self.end=None
        self.status=None
        self.model=''
        self.phase='running'
        self.project=None
        self.tools=[]
        self.writes={}
        self.guard=False
        self.loop_info=None
        self.stream_checks={}
        self.repeated=None
        self.controls={}
        self.template_id=None
        self.instructions=[]
        self.chunk_id=None
        self.blocked=False
        self.output=''
        self.truncated=False
        self.reasoning=None
        self.tokens=None
        self.prompt=None
        self.ttft=None
        self.finish=''
        self.hidden=False
        self.pending=''
        self.lock=threading.RLock()

    def close(self,status,phase=None):
        with self.lock:
            if self.end is not None:return
            self.status=status
            self.end=time.monotonic()
            self.phase=phase or ('error' if status>=400 else 'done')
            self.pending=''

    def capture_instructions(self,body,attempt=0):
        # Local GUI only. Never copy user messages, tool data or request headers.
        if not self.controls.get('inspect_prompt',False):return
        parts=[]
        if isinstance(body.get('instructions'),str):
            parts.append(dict(role='instructions',content=body['instructions']))
        for key in ('messages','input'):
            if not isinstance(body.get(key),list):continue
            for m in body[key]:
                if not isinstance(m,dict) or m.get('role') not in ('system','developer'):continue
                content=m.get('content')
                if isinstance(content,list):
                    content=[x.get('text') for x in content if isinstance(x,dict) and isinstance(x.get('text'),str)]
                if isinstance(content,(str,list)):parts.append(dict(role=m['role'],content=content))
        size=len(json.dumps(parts,ensure_ascii=False).encode())
        with self.lock:
            self.instructions.append(dict(attempt=attempt,parts=parts if size<=262144 else [],oversize=size>262144))

    def scan(self,channel,text):
        if self.repeated or self.tools or not text or self.loop_info is None:return
        if channel not in self.stream_checks:self.stream_checks[channel]=StreamCycle()
        cycles=self.controls.get("stream_cycles",4)
        period=self.stream_checks[channel].feed(text,cycles,self.controls.get("near_match",True))
        if period and self.controls.get(channel+"_loop",True):
            self.repeated=dict(state=channel,period=period,cycles=cycles)

    def text(self,part):
        # Reasoning is a separate channel. Suppress inline thought tags even across deltas.
        if not isinstance(part,str) or not part:return
        text=self.pending+part
        pos=text.rfind('<')
        self.pending=''
        if pos>=0 and '>' not in text[pos:] and any(t.startswith(text[pos:].lower()) for t in
                ('<think>','</think>','<analysis>','</analysis>','<reasoning>','</reasoning>')):
            self.pending=text[pos:]
            text=text[:pos]
        at=0
        parts=[]
        for m in THINK.finditer(text):
            if not self.hidden:parts.append(text[at:m.start()])
            else:self.scan("reasoning",text[at:m.start()])
            self.hidden=not bool(m[1])
            at=m.end()
        if not self.hidden:parts.append(text[at:])
        else:self.scan("reasoning",text[at:])
        public=''.join(parts)
        if not public:return
        self.scan('text',public)
        if self.ttft is None:self.ttft=round((time.monotonic()-self.start)*1000)
        self.output+=public
        if len(self.output)>TAIL:
            self.truncated=True
            self.output=self.output[-TAIL:]

    def tool(self,name):
        if isinstance(name,str) and re.fullmatch(r'[\w.-]{1,100}',name) and name not in self.tools and len(self.tools)<12:
            self.tools.append(name)

    def arguments(self,index,name,part):
        if type(index) is not int or not 0<=index<8:return
        if name:
            self.tool(name)
            if name!='write':return
            self.writes.setdefault(index,WritePreview())
        preview=self.writes.get(index)
        if preview is None:return
        if isinstance(part,dict):part=json.dumps(part)
        preview.feed(part)

    def prevent_loop(self):
        with self.lock:
            if self.guard and not self.finish and any(w.loop and not w.complete for w in self.writes.values()):
                self.blocked=True
                self.finish='write_loop'
                return True
            return False

    def set_reasoning(self,body,field,settings):
        with self.lock:
            self.reasoning=reasoning_info(body,field,settings)

    def usage(self,u):
        if not isinstance(u,dict):return
        for key in ('completion_tokens_details','output_tokens_details'):
            details=u.get(key)
            count=details.get('reasoning_tokens') if isinstance(details,dict) else None
            if type(count) is int and count>=0 and self.reasoning is not None:
                self.reasoning['used']=count
                break
        for key,alt,field in [('completion_tokens','output_tokens','tokens'),('prompt_tokens','input_tokens','prompt')]:
            n=u.get(key,u.get(alt))
            if isinstance(n,int) and n>=0:setattr(self,field,n)

    def message(self,msg):
        if not isinstance(msg,dict):return
        self.scan('reasoning',msg.get('reasoning_content') or msg.get('reasoning'))
        content=msg.get('content')
        if isinstance(content,str):self.text(content)
        elif isinstance(content,list):
            for item in content:
                if isinstance(item,dict) and item.get('type') in ('text','output_text'):self.text(item.get('text'))
        for i,tool in enumerate(msg.get('tool_calls') or []):
            if isinstance(tool,dict):
                fn=tool.get('function') or {}
                self.arguments(tool.get('index',i),fn.get('name'),fn.get('arguments'))

    def parse(self,data):
        if not isinstance(data,dict):return
        with self.lock:
            if data.get('error') or data.get('type') in ('error','response.failed'):
                self.finish='error'
                return
            if isinstance(data.get('id'),str):self.chunk_id=data['id']
            self.usage(data.get('usage'))
            for c in (data.get('choices') or [])[:1]:
                if not isinstance(c,dict) or c.get('index',0)!=0:continue
                self.message(c.get('delta') or c.get('message'))
                self.text(c.get('text'))
                reason=c.get('finish_reason')
                if reason in ('length','stop','tool_calls','content_filter','error'):self.finish=reason
            kind=data.get('type')
            if kind=='response.output_text.delta':self.text(data.get('delta'))
            if kind in ('response.output_item.added','response.output_item.done'):
                item=data.get('item') or {}
                if item.get('type')=='function_call':
                    idx=data.get('output_index',0)
                    self.arguments(idx,item.get('name'),None if idx in self.writes else item.get('arguments'))
            if kind=='response.function_call_arguments.delta':
                self.arguments(data.get('output_index',0),None,data.get('delta'))
            obj=data.get('response') or data
            self.usage(obj.get('usage'))
            if obj.get('status')=='incomplete':self.finish='length'
            if not self.output and (not kind or kind=='response.completed'):
                for item in obj.get('output') or []:
                    if item.get('type')=='message':self.message(item)
                    elif item.get('type')=='function_call':self.tool(item.get('name'))
                if not self.output:self.text(obj.get('output_text'))

    def snapshot(self):
        with self.lock:
            return dict(id=self.id,route=self.route,method=self.method,model=self.model,
                        at=round(self.started*1000),ms=round(((self.end or time.monotonic())-self.start)*1000),
                        phase=self.phase,status=self.status,tools=self.tools.copy(),has_text=bool(self.output),
                        reasoning=self.reasoning.copy() if self.reasoning is not None else None,
                        loop_info=self.loop_info,tokens=self.tokens,prompt=self.prompt,first_ms=self.ttft,finish=self.finish)

class Tap:
    """Observe bytes without delaying delivery until the end of the stream."""
    def __init__(self,call,mime):
        self.call=call
        self.stream='text/event-stream' in mime.lower()
        self.buf=bytearray()
        self.skip=False
        self.done=False
    def decode(self,line):
        try:self.call.parse(json.loads(line))
        except (ValueError,TypeError,AttributeError,RecursionError):pass
    def frame(self,line):
        if not line.startswith(b'data:'):return
        raw=line[5:].strip()
        if raw==b'[DONE]':self.done=True
        elif raw:self.decode(raw)
    def feed(self,block):
        if self.done:return
        if not self.stream:
            if len(self.buf)+len(block)<=MAX_JSON:self.buf.extend(block)
            else:
                self.done=True
                self.buf.clear()
                self.call.truncated=True
            return
        self.buf.extend(block)
        while True:
            pos=self.buf.find(b'\n')
            if pos<0:break
            if not self.skip and pos<=MAX_FRAME:self.frame(self.buf[:pos])
            self.skip=False
            del self.buf[:pos+1]
        if len(self.buf)>MAX_FRAME:
            self.skip=True
            self.buf.clear()
            self.call.truncated=True
    def eof(self):
        if self.buf and not self.skip and not self.done:
            if self.stream:self.frame(self.buf)
            else:self.decode(self.buf)
        self.buf.clear()

class Activity:
    def __init__(self):
        self.rows=deque(maxlen=HISTORY)
        self.lock=threading.Lock()
    def start(self,path,method):
        call=Call('/v1'+path,method)
        with self.lock:self.rows.appendleft(call)
        return call
    def forget(self,key):
        with self.lock:
            self.rows=deque((row for row in self.rows if row.project!=key),maxlen=HISTORY)

    def preview(self,selected):
        with self.lock:
            item=next((x for x in self.rows if x.id==selected),None)
        if not item:return dict(writes=[])
        with item.lock:
            return dict(writes=[dict(index=i,**v.view()) for i,v in item.writes.items()] if item.controls.get("preview_write",True) else [],
                        blocked=item.blocked,armed=item.guard)

    def system_history(self,template_id,selected=None):
        with self.lock:rows=list(self.rows)
        result=[]
        for c in rows:
            with c.lock:
                if c.template_id!=template_id or not c.instructions:continue
                if selected:
                    if c.id==selected:return dict(id=c.id,requests=list(c.instructions))
                else:result.append(dict(id=c.id,at=round(c.started*1000),route=c.route,phase=c.phase))
        return dict(rows=result)

    def get(self,selected=None):
        with self.lock:rows=list(self.rows)
        item=next((x for x in rows if x.id==selected),None)
        if not item:item=next((x for x in rows if x.route in ('/v1/chat/completions','/v1/completions','/v1/responses')),None)
        if not item and rows:item=rows[0]
        result=dict(rows=[c.snapshot() for c in rows],selected=None,output='',truncated=False,limit=TAIL)
        if item:
            with item.lock:result.update(selected=item.id,output=item.output,truncated=item.truncated)
        return result
