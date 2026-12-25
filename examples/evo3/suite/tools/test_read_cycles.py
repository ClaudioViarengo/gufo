"""Offline tests. Optional Studio folder and a previous JSONL path for a real replay."""
import json,sys,tempfile
from pathlib import Path
base=Path(__file__).resolve().parents[1]
studio=Path(sys.argv[1])
sys.path[:0]=[str(base),str(studio),str(studio.parent)]
from progresso import Guard
import adaptive
def read(lo,hi,name='src/main.ts',marker='row'):
    return {'path':name,'offset':lo,'limit':hi-lo+1},f'Read file {name}, lines {lo}-{hi}\n'+''.join(f'{i}: {marker}{i}\n' for i in range(lo,hi+1))
def feed(g,rows):
    msgs=[]
    for n,(args,output) in enumerate(rows):
        g.event({'type':'tool_use','timestamp':10000+n,'part':{'tool':'read','state':{'status':'completed','input':args,'output':output}}},True)
        g.event({'type':'step_finish','timestamp':10000+n},True)
        msgs.extend([{'role':'assistant','tool_calls':[{'id':str(n),'function':{'name':'read','arguments':json.dumps(args)}}]},
                     {'role':'tool','tool_call_id':str(n),'content':output}])
    return g.summary(200)['repeats'],adaptive.history(msgs)[1]
with tempfile.TemporaryDirectory() as w:
    page=[read(1,120),read(121,240),read(241,360),read(361,461)]
    import read_window
    pairs=[(read_window.observation('read',args,out),n) for n,(args,out) in enumerate(page)]
    shell=read_window.observation('shell',{'command':"Get-Content 'src/main.ts' | Select-Object -Skip 60 -First 100"},''.join(f'row{i}\r\n' for i in range(61,161)))
    assert read_window.repeats(pairs+[(shell,5)])==1
    script={'command':"$lines = Get-Content src/main.ts; ($lines[9..43]) -join ' ' "}
    mixed=read_window.observation('shell',script,'\n'.join(f'row{i}' for i in range(10,45)))
    assert read_window.repeats(pairs+[(mixed,5)])==1
    new=read_window.observation('shell',script,'\n'.join(f'revised{i}' for i in range(10,45)))
    assert read_window.repeats(pairs+[(new,5)])==0
    g=Guard(w,0)
    hits=feed(g,page+[read(1,99),read(100,320),read(321,461)])
    print('Same file, different page boundaries:',hits)
    assert hits==(3,3),hits
    assert feed(Guard(w,0),page+[read(461,539),read(540,600),read(121,240,'src/new.ts')])==(0,0)
    assert feed(Guard(w,0),page+[read(1,120,marker='new')])==(0,0)
    g.event({'type':'tool_use','timestamp':10500,'part':{'tool':'edit','state':{'status':'completed'}}},True)
    assert g.summary(200)['probes']==0
    assert feed(g,[read(1,120)])==(0,0)
    def validation(at,cmd):
        g.event({'type':'tool_use','timestamp':at,'part':{'tool':'shell','state':{'status':'completed','input':{'command':cmd}}}},True)
    validation(11000,'npm run typecheck 2>&1 | Select-Object -First 40')
    assert g.summary(200)['probes']==0
    validation(12000,'npm run typecheck')
    validation(13000,'npm run typecheck 2>&1 | Select-Object -First 80')
    assert g.summary(200)['probes']==2 and g.summary(200)['repeats']==1
    validation(14000,'npm run test')
    assert g.summary(200)['probes']==0
    validation(15000,'npm run typecheck')
    assert g.summary(200)['probes']==1
    g.event({'type':'tool_use','timestamp':16000,'part':{'tool':'write','state':{'status':'completed'}}},True)
    validation(17000,'npm run typecheck')
    assert g.summary(200)['probes']==0
    validation(18000,"$f = 'src/a.ts'; (Get-Content $f).Count")
    validation(19000,"Get-Content src/a.ts | Select-Object -First 40")
    validation(20000,"npm run typecheck")
    assert g.summary(200)['probes']==3
    validation(21000,'npx vitest run 2>&1 | Select-Object -Last 20')
    validation(22000,'npx tsc --noEmit')
    validation(23000,'npx vitest run 2>&1 | Select-Object -Last 8')
    assert g.summary(200)['probes']==1
    if len(sys.argv)>2:
        trace=Guard(w,0)
        for line in Path(sys.argv[2]).read_text('utf8').splitlines():
            item=json.loads(line)
            trace.event(item,True)
            if trace.turn==16:break
        info=trace.summary(450)
        print('Replay',info['probes'],info['repeats'],info['turns'])
        assert info['repeats']>=5 and adaptive.level(info['probes'],info['repeats'],info['turns'])>=1
print('OK')
