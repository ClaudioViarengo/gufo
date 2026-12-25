"""Compare successful OpenCode reads by visited lines, independent of pagination."""
import json
import ntpath
import re

_HEADER=re.compile(r'^Read file (.+), lines (\d+)-(\d+)\s*$')
_LINE=re.compile(r'^(\d+):[ \t]?(.*)$')

_SHELL=re.compile(
    r"(?i)^\s*(?:Get-Content|cat|gc)\s+(?:-(?:Literal)?Path\s+)?"
    r"(?:'([^']+)'|\"([^\"]+)\"|([^\s;|]+))"
    r"(?:\s*\|\s*(?:Select-Object|select)(?:\s+-Skip\s+(\d{1,8}))?(?:\s+-First\s+\d{1,8})?)?\s*$")

# For assignment + slicing commands the original line numbers need not be known.
# Identify only one source, never evaluate a shell expression.
_INDIRECT=re.compile(r"(?i)^\s*(?:\$\w+\s*=\s*)?(?:Get-Content|cat|gc)\s+(?:-(?:Literal)?Path\s+)?"
                     r"(?:'([^']+)'|\"([^\"]+)\"|([^\s;|]+))(?=\s*[;|])")
def shell_read(args):
    if not isinstance(args,dict):return None
    command=str(args.get('command',''))
    return _SHELL.fullmatch(command) or _INDIRECT.match(command)

def observation(tool,args,output=None):
    """Keep process-local fingerprints only. Fall back to the exact request for unknown formats."""
    if tool in ('shell','powershell','bash') and isinstance(output,str):
        cmd=shell_read(args)
        if cmd and 0<len(output)<=512000:
            path=ntpath.normcase(ntpath.normpath(cmd[1] or cmd[2] or cmd[3]))
            lines=output.replace('\r\r\n','\n').splitlines()
            if 1<=len(lines)<=4096:
                if cmd.re is _SHELL:
                    return hash(path),int(cmd[4] or 0)+1,tuple(map(hash,lines))
                if len(lines)>=8:
                    return hash(path),0,tuple(map(hash,lines))
    if tool=='read' and isinstance(output,str):
        header,_,body=output.partition('\n')
        m=_HEADER.match(header)
        if m and len(m[2])<10 and len(m[3])<10:
            path=ntpath.normcase(ntpath.normpath(m[1]))
            start,stop=int(m[2]),int(m[3])
            if 1<=start<=stop and stop-start<4096:
                lines=[]
                for text in body.split('\n',stop-start+1):
                    line=_LINE.match(text)
                    if not line or len(line[1])>9 or int(line[1])!=start+len(lines):break
                    lines.append(hash(line[2].rstrip('\r')))
                if len(lines)==stop-start+1:
                    return (hash(path),start,tuple(lines))
    if isinstance(args,dict):
        args={k:v for k,v in args.items() if k not in ('description','timeout')}
    return hash(json.dumps([tool,args],sort_keys=True,default=str))

def repeats(probes):
    seen=set()
    latest={}
    # Compare four-line blocks only for files viewed without line positions.
    indirect={sample[0] for sample,_ in probes if isinstance(sample,tuple) and sample[1]==0}
    blocks={key:set() for key in indirect}
    previous=set()
    count=0
    for sample,_ in probes:
        if isinstance(sample,int):
            count+=sample in seen
            seen.add(sample)
            continue
        path,start,lines=sample
        by_blocks=False
        if path in blocks and len(lines)>=8:
            known=blocks[path]
            window={hash(lines[i:i+4]) for i in range(len(lines)-3)}
            by_blocks=len(window)>=4 and len(known.intersection(window))*4>=len(window)*3
            known.update(window)
        if not start:
            count+=bool(by_blocks or sample in previous)
            previous.add(sample)
            continue
        by_line=latest.setdefault(path,{})
        matched=0
        for n,value in enumerate(lines,start):
            matched+=by_line.get(n)==value
            by_line[n]=value
        if by_blocks or matched==len(lines) or (len(lines)>=12 and matched*4>=len(lines)*3):
            count+=1
    return count
