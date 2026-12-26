import {win32} from 'node:path'
import {readFile} from 'node:fs/promises'
import {stripTypeScriptTypes} from 'node:module'
import assert from 'node:assert/strict'
const src=(await readFile(new URL('../opencode-plugin/index.ts',import.meta.url),'utf8')).replace('__GUFO_X3_KEY__','C:/Users/Test/Gufo Client/search-session.key')
const mod=stripTypeScriptTypes(src).replace(/^import .*$/gm,'').replace('export default Plugin.define','return (x=>x)')
const events={},hooks={},calls=[]
let enabled=true,npu=true,opens=0
const plugin=Function('readFile','randomUUID','isAbsolute','relative','resolve','fetch',mod)(
 async()=>'test',()=> '0123456789abcdefghij',win32.isAbsolute,win32.relative,win32.resolve,
 async (url,opt)=>{
  if(opt.method==='HEAD')return new Response(null,{status:401});const data=JSON.parse(opt.body)
  if(data.action==='open'){opens++;assert(data.gufo)}
  if(data.query)calls.push(data)
  return Response.json({enabled,npu,source:npu?'npu':'fts5',faiss:npu?1:0,results:[]})
 })
const dispose=await plugin.setup({location:{directory:'D:/Fixture/sub'},
 session:{hook:async(k,cb)=>events[k]=cb},
 tool:{hook:async(k,cb)=>hooks[k]=cb,transform:async edit=>{edit({add:()=>{}});return {dispose:async()=>{}}}}})
try{
 assert.equal(opens,0)
 const sessionID='remote'
 await events.context({sessionID,model:{providerID:'other',id:'test'},tools:{},system:[],messages:[]})
 assert.equal(opens,0)
 const before=tool=>hooks['execute.before']({sessionID,tool,input:{code:'private script',command:'private command',path:'new.js'}})
 await events.prompt({sessionID,prompt:{text:'Find drawSnake in the project'}})
 await events.context({sessionID,model:{providerID:'gufo-evox3',id:'test'},tools:{execute:{}},system:[],messages:[]})
 assert.ok(opens>0)
 const req={sessionID,kind:'title',model:{providerID:'gufo-evox3',id:'test'},request:new Request('http://127.0.0.1:18090/v1/chat/completions',{method:'POST',body:'{}'})}
 await events['http.request'](req)
 assert.equal(req.request.headers.get('X-Gufo-Lease'),'0123456789abcdefghij')
 assert.equal(await req.request.text(),'{}')
 for(const tool of ['execute','shell','grep','glob','read'])await before(tool)
 assert.equal(calls.length,5)
 assert(calls.every(c=>c.guard&&c.query.includes('drawSnake')&&!JSON.stringify(c).includes('private')))
 npu=false
 await assert.rejects(before('execute'),/mandatory NPU/)
 console.log('PASS mandatory client checks, including execute without a registered model tool')
}finally{await dispose()}
