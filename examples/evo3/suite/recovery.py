"""Bounded recovery for GUFO Chat Completions. Never invoke a tool on a retry."""
import http.client
import json
import re
import time
from copy import deepcopy

from api_activity import Call, Tap, EXCLUDED, MAX_FRAME, MAX_JSON
from system_prompts import inject

MAX_RETRIES = 3
TUNING = dict(temperature=0.85, min_p=0.03, repeat_penalty=1.15, repeat_last_n=2048)
STEPS = (
    "Separate observations from assumptions. Discard the repeated hypothesis. Give a short answer based on verified facts.",
    "Reassess the goal from first principles. Consider an alternative explanation and distinguish what can and cannot be concluded.",
    "Finish now. Summarize only established results and any concrete blocker. Do not propose another iteration.",
)


def eligible(body, call):
    if (call.tools or call.hidden or body.get('n',1)!=1 or body.get('response_format') not in (None,{'type':'text'})
            or body.get('tool_choice') not in (None,'none','auto') or body.get('function_call') not in (None,'none','auto')):
        return False
    if any(check.excluded for check in call.stream_checks.values()):return False
    return not EXCLUDED.search(json.dumps(body.get('messages',[]),ensure_ascii=False))


def prepare(body, attempt, prefix):
    # Rebuild from the original client turn each time. Failed generations never enter history.
    obj=deepcopy(body)
    obj.update(TUNING)
    obj['stream']=True
    obj['stream_options']={'include_usage':True}
    for key in ('tools','functions','parallel_tool_calls','function_call','tool_choice','seed','thinking_budget_tokens'):
        obj.pop(key,None)
    key='max_completion_tokens' if obj.get('max_completion_tokens') is not None else 'max_tokens'
    for k,ceiling in ((key,1536),('reasoning_budget_tokens',512)):
        old=body.get(k)
        if k=='reasoning_budget_tokens' and old is None:old=body.get('thinking_budget_tokens')
        obj[k]=min(old,ceiling) if type(old) is int and old>=0 else ceiling
    inject(obj,'messages',STEPS[attempt-1]+" Do not repeat previous text or mention these instructions. "
           "Use the user's language. Do not call tools, repeat external actions, or claim unverified results.")
    if prefix:
        obj['messages'].extend([dict(role='assistant',content=prefix[-2048:]),
                                dict(role='user',content='Continue the previous answer briefly without restating it.')])
    return obj


def clean_prefix(call):
    if call.repeated['state']=='reasoning':return call.output.rstrip()
    words=list(re.finditer(r'\S+',call.output))
    # Detection may occur in the middle of a large network frame. Anchor the
    # cut at the first matching block, not at the end of that frame.
    scan=call.stream_checks['text']
    if call.truncated:return ''
    width=call.repeated['period']
    keep=max(0,min(len(words),scan.count-4*width))
    while keep and keep+width<=len(words) and words[keep-1].group().casefold()==words[keep-1+width].group().casefold():
        keep-=1
    return call.output[:words[keep].start()].rstrip() if 0<keep<len(words) else ''


def recover(body,call,manager,pid,port,headers,stream=True):
    """Yield keepalives only; return a verified replacement or None."""
    seen=[]
    def mark(state,attempt):
        if state not in seen:seen.append(state)
        info=dict(state=state,attempt=attempt,maximum=MAX_RETRIES,channel=call.repeated['state'],stages=list(seen),
                  cycles=call.repeated['cycles'],period=call.repeated['period'])
        with call.lock:call.loop_info=info
        manager.last_loop=dict(info,pid=pid,model=call.model)
    mark('detected',0)
    if not eligible(body,call):
        mark('skipped',0)
        return None
    context=clean_prefix(call) if stream else ''
    mark('cleaned',0)
    if stream:yield b': gufo\n\n'
    for attempt in range(1,MAX_RETRIES+1):
        mark('reviewing',attempt)
        request=prepare(body,attempt,context)
        mark('recovering',attempt)
        retry=Call(call.route,call.method)
        retry.loop_info={}
        settings=getattr(manager,'budget_settings',{})
        retry.set_reasoning(request,'messages',settings if isinstance(settings,dict) else {})
        connection=http.client.HTTPConnection('127.0.0.1',port,timeout=180)
        try:
            if manager.snapshot().get('pid')!=pid:
                mark('failed',attempt)
                return None
            connection.request('POST','/v1/chat/completions',body=json.dumps(request,ensure_ascii=False).encode(),headers=headers)
            response=connection.getresponse()
            tap=Tap(retry,response.getheader('Content-Type',''))
            if response.status!=200 or not tap.stream:
                mark('failed',attempt)
                return None
            beat=time.monotonic()
            while not retry.repeated and not retry.tools and not tap.done:
                block=response.read1(65536)
                if not block:
                    tap.eof()
                    break
                tap.feed(block)
                if stream and time.monotonic()-beat>=2:
                    yield b': gufo\n\n'
                    beat=time.monotonic()
            response.close()
        except (OSError,http.client.HTTPException,ValueError):
            mark('failed',attempt)
            return None
        finally:
            connection.close()
        if retry.tools or any(check.excluded for check in retry.stream_checks.values()):
            mark('skipped',attempt)
            return None
        if retry.finish=='error' or (not retry.finish and not retry.repeated):
            mark('failed',attempt)
            return None
        if not retry.repeated and retry.finish=='stop' and not retry.hidden and retry.output.strip() and not retry.truncated:
            with call.lock:
                call.reasoning=retry.reasoning
                call.tokens,call.prompt=retry.tokens,retry.prompt
            mark('resumed',attempt)
            return retry
        if stream and attempt<MAX_RETRIES:yield b': gufo\n\n'
    mark('exhausted',MAX_RETRIES)
    return None


def finish_stream(body,call,manager,pid,port,headers):
    retry=yield from recover(body,call,manager,pid,port,headers)
    def event(delta,reason=None):
        value=dict(id=call.chunk_id or 'chatcmpl-'+call.id,object='chat.completion.chunk',
                   created=int(time.time()),model=call.model,
                   choices=[dict(index=0,delta=delta,finish_reason=reason)])
        return b'data: '+json.dumps(value).encode()+b'\n\n'
    if retry:
        text=('\n\n' if call.output else '')+retry.output
        with call.lock:
            call.text(text)
            call.finish='stop'
        yield event(dict(content=text))
    else:
        call.finish='stream_loop'
    yield event({},'stop')+b'data: [DONE]\n\n'


def blocks(response, stream):
    """Keep complete SSE lines together. Pass oversized events through unmodified."""
    buf=bytearray()
    limit=MAX_FRAME if stream else MAX_JSON
    while True:
        chunk=response.read1(65536)
        if not chunk:break
        buf.extend(chunk)
        if stream:
            start=0
            while True:
                pos=buf.find(b'\n',start)
                if pos<0:break
                yield bytes(buf[start:pos+1])
                start=pos+1
            if start:del buf[:start]
        if len(buf)>limit:
            yield bytes(buf)
            buf.clear()
    if buf:yield bytes(buf)


def finish_json(raw,body,call,manager,pid,port,headers):
    original=json.loads(raw)
    retry=yield from recover(body,call,manager,pid,port,headers,stream=False)
    if not retry:
        call.finish='stream_loop'
        if call.loop_info['state']=='skipped':
            yield raw
            return
        with call.lock:
            call.output=clean_prefix(call)
            original['choices']=[dict(index=0,finish_reason='stop',message=dict(role='assistant',content=call.output))]
        yield json.dumps(original,ensure_ascii=False).encode()
        return
    original['choices']=[dict(index=0,finish_reason='stop',message=dict(role='assistant',content=retry.output))]
    original.pop('usage',None)
    if retry.prompt is not None and retry.tokens is not None:
        usage=dict(prompt_tokens=retry.prompt,completion_tokens=retry.tokens,total_tokens=retry.prompt+retry.tokens)
        if retry.reasoning and retry.reasoning['used'] is not None:
            usage['completion_tokens_details']=dict(reasoning_tokens=retry.reasoning['used'])
        original['usage']=usage
    with call.lock:
        call.output=retry.output
        call.truncated=False
        call.finish='stop'
        call.prompt,call.tokens=retry.prompt,retry.tokens
    yield json.dumps(original,ensure_ascii=False).encode()
