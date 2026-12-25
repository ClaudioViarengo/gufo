// Offline regression checks for local scope and injected content, no model or network required.
import {win32} from 'node:path'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { stripTypeScriptTypes } from 'node:module'

const src=await readFile(new URL('../opencode-plugin/index.ts',import.meta.url),'utf8')
const moduleText=stripTypeScriptTypes(src).replace(/^import .*$/gm,'').replace('export default Plugin.define','return (x=>x)')
const events={},calls=[],hooks={};let searchTool
const plugin=Function('readFile','randomUUID','isAbsolute','relative','resolve','fetch',moduleText)(
  async()=>'test-token',()=> '0123456789abcdefghij',win32.isAbsolute,win32.relative,win32.resolve,
  async (url,opt)=>{
    assert.match(url,/^http:\/\/127\.0\.0\.1:18090\/v1\/gufo\//)
    if(opt.method==='HEAD')return new Response(null,{status:401})
    const data=JSON.parse(opt.body)
    calls.push(data)
    if(data.query==='Failure path')throw new Error('test')
    const source=['fts5','cache','unavailable'].includes(data.query)?data.query:'npu'
    return Response.json({enabled:true,source,npu:source==='npu',faiss:source==='npu'?1:0,results:[{path:'app.js',line:9,text:'const markerNumber = 154;'}]})
  })
const dispose=await plugin.setup({
  location:{directory:'D:/Fixture'},
  session:{hook:async(k,cb)=>{events[k]=cb}},
  tool:{hook:async(k,cb)=>{hooks[k]=cb},transform:async edit=>{edit({add:v=>{searchTool=v}});return {dispose:async()=>{}}}}
})
async function run(kind,url,text,expect,id='inkling-2-mini',multi=false){
  const sessionID='only-this-session'
  const prompt={text}
  await events.prompt({sessionID,prompt})
  const original=JSON.stringify({messages:[{role:'system',content:'policy'},{role:'user',content:multi?
   [{type:'text',text:'background'},{type:'text',text}]:text}]})
  const event={kind,sessionID,model:{id,providerID:url.includes(':8090')?'gufo-evox2':'gufo-evox3'},request:new Request(url,{method:'POST',body:original})}
  const before=calls.length
  await events['http.request'](event)
  const after=await event.request.text()
  assert.equal(prompt.text,text)
  if(expect){
    assert.ok(after.includes('markerNumber'))
    assert.equal(JSON.parse(after).messages[0].content,'policy')
    assert.equal(calls.at(-1).query,text)
    assert.equal(calls.at(-1).root,'D:/Fixture')
    assert.equal(calls.at(-1).prefetch,true)
    if(id.startsWith('Qwen3-Coder'))assert.ok(after.indexOf(text)<after.indexOf('markerNumber'))
  }else{
    assert.equal(after,original)
    if(text!=='Failure path')assert.equal(calls.length,before)
  }
}
try {
  const local='http://127.0.0.1:8090/v1/chat/completions'
  for(const kind of ['title','compaction','generate'])await run(kind,local,'private question',false)
  for(const other of ['https://example.org/v1/chat/completions','http://127.0.0.1:1234/v1/chat/completions','http://127.0.0.1:8090/v1/responses'])
    await run('primary',other,'private question',false)
  await run('primary',local,'Ciao!',false)
  await run('primary',local,'Failure path',false)
  await run('primary',local,'Show the server port',true)
  await run('primary',local.replace(':8090',':18090'),'Read this source',true,'Qwen3-Coder-42B',true)
  assert.equal(searchTool.options.codemode,false)
  const sessionID='project-test'
  for(const providerID of ['gufo-evox3','gufo-evox2','other']){
    const model={providerID,id:'future-model'}
    await events.prompt({sessionID,prompt:{text:'Find the camera threshold in the project'}})
    const event={sessionID,model,tools:{read:{},grep:{},glob:{},gufo_search_project:{}},system:[],messages:[]}
    await events.context(event)
    if(providerID==='other'){assert.ok(!event.tools.gufo_search_project);assert.ok(event.tools.read&&event.tools.grep);continue}
    assert.equal(Object.keys(event.tools)[0],'gufo_search_project')
    const fresh=()=>({sessionID,kind:'primary',model,request:new Request(local,{method:'POST',body:JSON.stringify({messages:[{role:'user',content:'Find the camera threshold in the project'}]})})})
    const count=calls.length
    await events['http.request'](fresh())
    assert.equal(calls.length,count)
    await searchTool.execute({query:'camera threshold'},{sessionID,signal:new AbortController().signal})
    assert.equal(calls.length,count+1)
    await events['http.request'](fresh())
    assert.equal(calls.length,count+1)
    const args={path:'app.js'}
    await hooks['execute.before']({sessionID,tool:'read',input:args})
    assert.deepEqual(args,{path:'app.js',offset:1,limit:48})
    const explicit={path:'app.js',offset:8,limit:7}
    await hooks['execute.before']({sessionID,tool:'read',input:explicit})
    assert.deepEqual(explicit,{path:'app.js',offset:8,limit:7})
    await hooks['execute.after']({sessionID,tool:'shell',status:'completed',input:{},result:{content:[{type:'text',text:'src/world.ts(3): error TS2554: bad target'}]}})
    await events['http.request'](fresh())
    assert.match(calls.at(-1).query,/world\.ts.*TS2554/)
    assert.equal(calls.at(-1).prefetch,true)
    assert.ok(!calls.at(-1).query.includes('bad target'))
    await hooks['execute.after']({sessionID,tool:'edit',status:'completed',input:{path:'src/terrain.ts'},result:{content:[]}})
    await events['http.request'](fresh())
    assert.ok(calls.at(-1).query.includes('terrain.ts')&&!calls.at(-1).query.includes('TS2554'))
  }
  // Mandatory retrieval applies to all Gufo models, even with automatic prefetch off.
  const key='gufo_search_project'
  const original=process.env.GUFO_PREFETCH
  process.env.GUFO_PREFETCH='0'
  const begin=async(sessionID,text,id,history=[])=>{
    const model={providerID:'gufo-evox3',id}
    await events.prompt({sessionID,prompt:{text}})
    const ev={sessionID,model,tools:{read:{},grep:{},glob:{},[key]:{}},system:[],messages:history}
    await events.context(ev)
    const request=async(choice,enabled=true,kind='primary')=>{
      const body={messages:[{role:'user',content:text}],tool_choice:choice,tools:enabled?[{type:'function',function:{name:key}}]:[]}
      const out={sessionID,model,kind,request:new Request(local.replace(':8090',':18090'),{method:'POST',body:JSON.stringify(body)})}
      await events['http.request'](out)
      return await out.request.json()
    }
    const before=(tool,input={})=>hooks['execute.before']({sessionID,tool,input})
    const after=(tool,input={},status='completed')=>hooks['execute.after']({sessionID,tool,input,status})
    const search=(query='camera')=>searchTool.execute({query},{sessionID,signal:new AbortController().signal})
    return {request,before,after,search}
  }
  const choice={type:'function',function:{name:key}}
  for(const name of ['TBrill','Standard','Deckard','Uncensored','TurboFCFusion','TotalRecall','Inkling','future-model']){
    const id='policy-'+name
    const a=await begin(id,'Dove viene definita la gravità nel progetto?',name)
    assert.equal((await a.request(undefined,true,'compaction')).tool_choice,undefined)
    const first=await a.request()
    assert.deepEqual(first.tool_choice,choice)
    assert.equal(first.parallel_tool_calls,false)
    assert.equal((await a.request()).tool_choice,undefined)
    assert.throws(()=>a.before('read',{path:'app.js',offset:12,limit:10}),/gufo_search_project/)
    assert.equal((await a.request('none')).tool_choice,'none')
    assert.equal((await a.request(undefined,false)).tool_choice,undefined)
    assert.deepEqual((await a.request()).tool_choice,choice)
    await a.search()
    assert.equal((await a.request()).tool_choice,undefined)
    a.before('read',{path:'D:/Fixture/./app.js'})
    a.before('grep',{pattern:'camera'})
    await a.before('glob',{pattern:'**/*.js'})
    assert.equal(calls.at(-1).query,'**/*.js')
    await a.search()
    assert.throws(()=>a.before('read',{path:'other/app.js'}),/gufo_search_project/)
    await a.search()
    assert.ok(calls.at(-1).query.includes('other/app.js'))
    a.before('read',{path:'other/app.js'})
    a.after('write',{path:'new.ts'})
    a.after('edit',{path:'failed.ts'},'error')
    const b=await begin(id,'Leggi src/my.ts alle righe 5-9.',name)
    assert.equal((await b.request()).tool_choice,undefined)
    for(const path of ['app.js','new.ts','src/my.ts']) b.before('read',{path})
    assert.throws(()=>b.before('read',{path:'failed.ts'}),/gufo_search_project/)
    b.before('shell',{command:'Get-Content src/my.ts'})
    b.before('shell',{command:'npm run build'})
    b.before('shell',{command:'node check2.mjs'})
    assert.throws(()=>b.before('shell',{command:'Get-Content src/other.ts'}),/gufo_search_project/)
    assert.throws(()=>b.before('shell',{command:'rg -n camera src/'}),/gufo_search_project/)
    assert.throws(()=>b.before('execute',{code:'await fs.readFile("unknown.ts")'}),/gufo_search_project/)
    const c=await begin(id+'-new','Ciao',name)
    assert.equal((await c.request()).tool_choice,undefined)
    assert.throws(()=>c.before('read',{path:'app.js'}),/gufo_search_project/)
  }
  for(const mode of ['fts5','cache','unavailable']){
    const a=await begin(mode,'Esplora la funzione camera','future')
    await assert.rejects(a.search(mode),/NPU index unavailable/)
    assert.throws(()=>a.before('read',{path:'app.js'}),/unavailable/)
    a.before('shell',{command:'npm test'})
  }
  function history(id,path,type){
    return [{role:'assistant',content:[{type:'tool-call',name:'read',id,input:{path}}]},
      {role:'tool',content:[{type:'tool-result',name:'read',id,result:{type,value:'done'}}]}]
  }
  const temp=await begin('shell-variables','Continua','future')
  const oldTemp=process.env.TEMP
  try{
    process.env.TEMP="C:\\Temp Folder"
    const cmd='$f="$env:TEMP\\xcspy\\shot\\ProbeCap\\Program.cs"\n$s=[IO.File]::ReadAllText($f)\nif($s -match "a*"){exit 0}'
    for(const command of [cmd,'Get-Content "%TEMP%\\source.cs"','Get-Content "C:\\Temp Folder\\source.cs"']){
      temp.before('shell',{command})
    }
    temp.before('shell',{command:'Get-Content lib.cs',workdir:'C:\\Temp Folder'})
    assert.throws(()=>temp.before('shell',{command:cmd+'; Get-Content src/other.ts'}),/gufo_search_project/)
    assert.throws(()=>temp.before('shell',{command:cmd+'; rg -n target src'}),/gufo_search_project/)
    process.env.TEMP="D:\\Fixture\\temp"
    assert.throws(()=>temp.before('shell',{command:cmd}),/gufo_search_project/)
  }finally{if(oldTemp===undefined)delete process.env.TEMP;else process.env.TEMP=oldTemp}
  const game=await begin('game','Leggi web/game.js','TBrill')
  game.before('read',{path:'web/game.js',offset:1,limit:60})
  game.after('read',{path:'web/game.js'})
  const start=calls.length
  await game.before('grep',{path:'web',pattern:'drawSnake'})
  assert.equal(calls.length,start+1)
  assert.equal(calls.at(-1).query,'web drawSnake')
  await game.before('grep',{path:'web/game.js',pattern:'drawSnake'})
  assert.equal(calls.length,start+1)
  await assert.rejects(game.before('grep',{pattern:'fts5'}),/NPU index not ready/)
  const vision=await begin('vision','Analizza questa foto','future')
  assert.equal((await vision.request()).tool_choice,undefined)
  const quoted=await begin('quoted','Leggi "src/ui/Barra menù.tsx".','future')
  quoted.before('read',{path:'src/ui/Barra menù.tsx'})
  assert.throws(()=>quoted.before('read',{path:'menù.tsx'}),/gufo_search_project/)
  const known=await begin('quoted','Dove viene definito il colore nello stesso file?', 'future')
  assert.equal((await known.request()).tool_choice,undefined)
  known.before('read',{path:'src/ui/Barra menù.tsx'})
  const resume=await begin('resume','Continua','future',[...history('1','src/ok.js','text'),...history('2','src/no.js','error')])
  resume.before('read',{path:'src/ok.js'})
  assert.throws(()=>resume.before('read',{path:'src/no.js'}),/gufo_search_project/)
  if(original===undefined)delete process.env.GUFO_PREFETCH
  else process.env.GUFO_PREFETCH=original
  console.log('OK · required tool choice, mid-turn discovery, scoped paths, non-NPU rejection, session recovery')
  console.log('OK · local Gufo providers, explicit and automatic searches, diagnostic focus, ranges, fallback')
} finally {await dispose()}
