import assert from "node:assert/strict"
import {readFile} from "node:fs/promises"
import {stripTypeScriptTypes} from "node:module"
const source=await readFile(new URL("../focused-read/index.ts",import.meta.url),"utf8")
const mod=stripTypeScriptTypes(source).replace(/^import .*$/gm,"").replace("export default Plugin.define","return (x=>x)")
const hooks={}
const plugin=Function(mod)()
const register=group=>async(name,cb)=>{hooks[group+"/"+name]=cb}
const dispose=await plugin.setup({session:{hook:register("s")},tool:{hook:register("t")}})
const call=(name,event)=>hooks[name](event)
const model={providerID:"gufo-evox3",id:"Qwen4-Uncensored"}
const catalog=["read","glob","grep","shell","write","edit","question","gufo_search_project"]
const base={sessionID:"test",agent:"build",model}
async function request(agent="build"){
 const tools=Object.fromEntries(catalog.map(k=>[k,{name:k}]))
 const event={...base,agent,tools,system:[],messages:[{role:"user",content:[{type:"text",text:"Summary"}]}]}
 await call("s/context",event)
 return event.tools
}
async function tool(name,low=1){
 const text="Read file src/a.ts, lines "+low+"-"+(low+99)+"\n"
 await call("t/execute.after",{...base,tool:name,status:"completed",input:{},result:{content:[{type:"text",text}]}})
}
async function begin(edit,requestText="Explain this file"){
 await call("s/prompt",{...base,prompt:{text:edit?"Implement changes":requestText}})
 await request()
 if(edit)await tool("edit")
 for(let i=0;i<2;i++){
  for(let n=0;n<12;n++)await tool("read",1+n%4*100)
  await call("s/compaction",{...base,messages:[],system:[]})
 }
 for(let n=0;n<4;n++)await tool("read",1+n*100)
}
for(const edit of [false,true]){
 await begin(edit)
 assert.ok((await request("plan")).read)
 const first=await request()
 assert.ok(!first.read && first.grep)
 await tool("grep")
 assert.ok((await request()).read)
 for(let n=0;n<4;n++)await tool("read",1+n*100)
 const second=await request()
 assert.ok(!second.read && second.question && second.edit)
 if(edit)assert.ok(!second.grep && !second.shell && !second.gufo_search_project)
 else assert.ok(second.grep && second.shell)
 const after=await request()
 assert.ok(after.read && after.shell && after.grep)
 await tool("write")
 assert.ok((await request()).read)
}
for(const [text,shouldFocus] of [
  ["Continua il progetto. Implementa un componente alla volta.",true],
  ["Implement the remaining components in this project.",true],
  ["Explain the changes. Do not edit any file.",false],
  ["Analizza come implementare il progetto senza modificare nulla.",false]
]){
  await begin(false,text)
  assert.ok((await request()).grep)
  await tool("grep")
  assert.ok((await request()).read)
  for(let n=0;n<4;n++)await tool("read",1+n*100)
  assert.equal(!(await request()).grep,shouldFocus,text)
}
await begin(true)
assert.ok((await request()).grep)
for(let i=0;i<4;i++){
  await call("t/execute.after",{...base,tool:"shell",status:"completed",
    input:{command:"$lines=Get-Content src/a.ts; $lines[0..100]"},result:{content:[]}})
}
assert.ok(!(await request()).shell)
assert.ok((await request()).shell)
await dispose()
console.log("OK · read → search → read cycle. Recovery bounded to one build turn, planning and analysis protected.")
