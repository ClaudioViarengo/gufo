"""Apply only the prompt saved in the selected model template."""
def instructions(pref):
    parts=[pref['text']] if pref.get('enabled') else []
    negative=pref.get('negative',{})
    if negative.get('enabled'):
        parts.append('Avoid the following behaviors and content:\n'+negative['text'])
    return '\n\n'.join(parts)


def inject(body, field, prompt):
    if not prompt or field not in ('messages','input'):
        return False
    if field=='input':
        prior=body.get('instructions') or ''
        if not isinstance(prior,str):raise ValueError('Invalid instructions')
        body['instructions']=combine(prior,prompt)
        return True
    messages=body.get('messages')
    if not isinstance(messages,list):raise ValueError('Invalid messages')
    if messages and isinstance(messages[0],dict) and messages[0].get('role')=='system':
        first=messages[0]
        if isinstance(first.get('content'),list):
            first['content'].append({'type':'text','text':'\n\n'+prompt})
        else:
            first['content']=combine(first.get('content') or '',prompt)
    else:
        messages.insert(0,dict(role='system',content=prompt))
    return True


def combine(prior,prompt):
    if not isinstance(prior,str):raise ValueError('Invalid system message')
    if prior==prompt or prior.endswith('\n\n'+prompt):return prior
    return prior+'\n\n'+prompt if prior else prompt
