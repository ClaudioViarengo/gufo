// Gufo EVO-X3 · protection for local OpenCode sessions. Never modify stored messages.
import { readFile } from "node:fs/promises"
import { Plugin } from "@opencode/plugin"

const PAGE=120
const SOURCE=/\.(?:tsx?|jsx?|mjs|cjs|mts|cts|vue|svelte|css|scss|less|html?|py|rs|go|java|cpp|hpp|c|h|cs|php|rb|kt|swift|sql|dart|lua|zig|sh|ps1)$/i
const WRITES=new Set(["edit","write","apply_patch","patch","multiedit","create_file"])
type Model={providerID:string,id:string}
type Message={role:string,content:readonly any[]}
type Span={path:string,start:number,end:number}
type Controls=Record<string,boolean|number>
const keyFile = "__GUFO_X3_KEY__"
async function policy(model:string,prior:Controls){
  try{
    const token=(await readFile(keyFile,"utf8")).trim()
    const res=await fetch("http://127.0.0.1:18090/v1/gufo/project",{
      method:"POST",redirect:"error",signal:AbortSignal.timeout(4500),
      headers:{"Content-Type":"application/json",Authorization:"Bearer "+token},
      body:JSON.stringify({action:"policy",model})})
    if(res.ok)return ((await res.json() as {controls?:Controls}).controls??{})
  }catch{}
  return prior
}
type Session={controls:Controls,semantic?:boolean,model:string,reads:Span[],repeats:number,compactions:number,
  submitted:string,restore:boolean,active:boolean,decision:boolean,edited:boolean,breaks:number,afterSummary:number,lastBreak:number,checks:number}
function fresh(submitted=""):Session {
  return {controls:{},model:"",reads:[],repeats:0,compactions:0,submitted,restore:false,active:false,decision:false,edited:false,breaks:0,afterSummary:0,lastBreak:0,checks:0}
}
function selected(model:Model) {return model?.providerID==="gufo-evox3"}
function span(value:unknown):Span|undefined {
  if(typeof value!=="string")return
  const head=/^Read file (.+), lines (\d+)-(\d+)/.exec(value)
  if(!head || !SOURCE.test(head[1]))return
  const start=Number(head[2]),end=Number(head[3])
  if(start<1 || end<start || end-start>20000)return
  return {path:head[1].replaceAll("\\","/").toLowerCase(),start,end}
}
// Coverage survives a checkpoint. Only use it to detect lack of progress, never to hide unseen code.
function visit(s:Session,now:Span){
  const ranges=s.reads.filter(r=>r.path===now.path && r.start<=now.end && r.end>=now.start)
  let cursor=now.start,seen=0
  for(const r of ranges.sort((a,b)=>a.start-b.start)){
    const end=Math.min(r.end,now.end)
    seen+=Math.max(0,end-Math.max(cursor,r.start)+1)
    cursor=Math.max(cursor,end+1)
  }
  const lines=now.end-now.start+1
  if(seen===lines || (lines>=12 && seen*4>=lines*3))s.repeats++
  s.afterSummary++
  s.reads.push(now)
  if(s.reads.length>64)s.reads.shift()
}
// A resumed CLI can start mid-task without the earlier edit events. This is
// only a throttle on browsing. Never add write tools or change permissions.
function implementationRequest(text:string){
  const instruction=text.split("```")[0].slice(0,1200)
  if(/\b(?:do not|don't|never|without|read[- ]only|analysis only|no changes|non|senza|sola lettura|solo analisi|solo spiegazioni)\s+(?:edit|change|write|modif\w*|scriv\w*|implement\w*|cambi\w*)\b|\b(?:read[- ]only|analysis only|no changes|sola lettura|solo analisi|solo spiegazioni)\b/i.test(text))return false
  return /(?:^|[.!?\n,]\s*)(?:(?:please|ora|poi)\s+)?(?:implementa|correggi|implement|fix|refactor|write code|build (?:a|an|the)|crea (?:un|una|il|la))\b/i.test(instruction)
}
function level(s:Session){
  if((s.repeats>=8 && s.reads.length>=16) || (s.compactions>=2 && s.repeats>=3))return 2
  if((s.repeats>=3 && s.reads.length>=6) || (s.compactions>=1 && s.reads.length>=10))return 1
  return 0
}
// Suppress only content still present earlier in this request, byte-for-byte per numbered line.
// Never suppress a partial match, results crossing a write, an error, or a changed version.
function collapse(messages:Message[]){
  const seen=new Map<string,Map<number,string>>()
  for(const msg of messages){
    if(msg.role==="user")seen.clear()
    if(msg.role!=="tool" || !Array.isArray(msg.content))continue
    for(const part of msg.content){
      if(part.type!=="tool-result")continue
      if(WRITES.has(part.name) || ["shell","bash","powershell"].includes(part.name)){seen.clear();continue}
      if(part.name!=="read" || part.result?.type!=="text")continue
      const value=part.result.value
      const r=span(value)
      if(!r)continue
      const lines=value.split("\n")
      const count=r.end-r.start+1
      if(lines.length<=count)continue
      // Exact header path keeps case-sensitive files distinct.
      const path=lines[0].slice(0,lines[0].lastIndexOf(", lines "))
      const byLine=seen.get(path)??new Map<number,string>()
      if(!lines.slice(1,count+1).every((v:string,i:number)=>v.startsWith(String(r.start+i)+":")))continue
      let same=true
      for(let i=0;i<count;i++){
        const text=lines[i+1]
        if(byLine.get(r.start+i)!==text)same=false
        byLine.set(r.start+i,text)
      }
      seen.set(path,byLine)
      if(!same || value.length<480)continue
      const note=lines[0].slice(0,320)+"\nSame contents as earlier in this context. Reuse those lines or request a different range."
      if(note.length<value.length)part.result={...part.result,value:note}
    }
  }
}

export default Plugin.define({
  id:"gufo-focused-read",
  async setup(ctx){
    const sessions=new Map<string,Session>()
    function start(id:string,prompt=""){
      if(!sessions.has(id) && sessions.size>=64)sessions.delete(sessions.keys().next().value!)
      const s=fresh(prompt)
      sessions.set(id,s)
      return s
    }
    await ctx.session.hook("prompt",event=>{
      const text=event.prompt.text?.trim()??""
      // Retain a complete current submission only. Never truncate or replay older instructions.
      start(event.sessionID,text.length<=24000?text:"")
    })
    await ctx.session.hook("context",async event=>{
      if(!selected(event.model)){sessions.delete(event.sessionID);return}
      let s=sessions.get(event.sessionID)??start(event.sessionID)
      if(s.model && s.model!==event.model.id)s=start(event.sessionID)
      const c=s.controls=await policy(event.model.id,s.controls)
      s.semantic=Boolean(event.tools.gufo_search_project)
      s.model=event.model.id
      s.active=true
      const tier=level(s)
      // OpenCode can replace the whole last exchange with one summary in a user message.
      // Keep the original in that same user role, in the outgoing copy only.
      if(c.restore_request!==false && s.restore && s.submitted){
        const user=event.messages.findLast(m=>m.role==="user")
        if(user && Array.isArray(user.content) && !user.content.some(p=>p.type==="text" && p.text.includes(s.submitted))){
          user.content.push({type:"text",text:"\n\nOriginal request for this same turn, for reference. Completed steps remain complete. Follow the first unfinished item in the checkpoint, not a new survey.\n"+s.submitted})
        }
      }
      if(s.controls.dedup!==false)collapse(event.messages)
      if(c.targeted!==false && (/uncensored/i.test(s.model) || tier)){
        event.system.push({type:"text",text:
          "Use targeted source reads. Prefer concise ranges. Reuse the completed checks in the checkpoint. Do not restart the survey after compaction. When the evidence is sufficient, perform the requested next step. Respect read-only instructions."})
      }
      // After repeated full passes, take one decision step before fetching more pages.
      // Keep targeted search, tests, answers and questions available. The catalog is per request.
      s.decision=false
      const repeatedPass=s.compactions>=2 && s.repeats>=4 && s.afterSummary>=4
      const identicalPass=s.repeats>=8 && s.repeats*4>=s.reads.length*3
      if(c.pause_reads!==false && event.agent==="build" && (repeatedPass || identicalPass)
          && s.afterSummary-s.lastBreak>=4 && event.tools.read && event.tools.grep){
        delete event.tools.read
        delete event.tools.glob
        s.lastBreak=s.afterSummary
        s.decision=true
        // Escalate only for an editing task, and only on alternate pauses.
        // Leave answers and clarification available. No tool is forced.
        s.breaks++
        const focus=c.pause_search!==false && (s.edited || implementationRequest(s.submitted)) && repeatedPass && s.breaks%2===0 && (event.tools.edit || event.tools.write)
        if(focus){
          for(const name of ["grep","gufo_search_project","shell","bash","powershell","list","search"]){
            delete event.tools[name]
          }
        }
        event.system.push({type:"text",text:focus?
          "Repeated file and search requests after two or more checkpoints have stopped advancing the work. For this step, decide from the evidence already gathered. If authorized and sufficiently specified, implement only the next unfinished change in the checkpoint. Otherwise explain the precise blocker or answer the user. Never invent missing details or change files just to clear this notice. Checks resume on the next step.":
          "Several passes over overlapping source have yielded no new changes. General file browsing is paused for this one step. Use the evidence in the current context. If specifically asked to implement, address just the first confirmed issue before exploring the rest. If a necessary symbol is missing, use gufo_search_project when available, or a targeted grep. Do not edit for a read-only task, guess at a fix or repeat a completed check."})
      }
      if(c.check_once!==false && tier && s.checks>0){
        event.system.push({type:"text",text:"A validation command was already run on the current revision. Use its result. Do not repeat that command before making a change unless requested."})
      }
      if(c.progress_hint!==false && tier){
        event.system.push({type:"text",text:
          "Progress check: the same investigation has continued without an edit. For an implementation task, address the smallest confirmed issue now and verify it before exploring more files. For an analysis task, give the findings already supported. If genuinely blocked, name the specific missing fact. Avoid broad rereads and do not invent changes."})
      }
    })
    await ctx.tool.hook("execute.before",event=>{
      const s=sessions.get(event.sessionID)
      if(!s?.active || event.tool!=="read")return
      const input=event.input as {path?:string,filePath?:string,limit?:number}
      if(!input || input.limit!=null || !SOURCE.test(input.path??input.filePath??""))return
      // When the search plugin is present it owns defaults for unpositioned reads.
      // An earlier injected limit would prevent it from using the matching line.
      if(s.semantic && input.offset==null)return
      const tier=level(s)
      if(s.controls.page_reads!==false && (/uncensored/i.test(s.model) || tier))input.limit=Number(tier===2?s.controls.focus_lines??48:s.controls.page_lines??PAGE)
    })
    await ctx.tool.hook("execute.after",event=>{
      const s=sessions.get(event.sessionID)
      if(!s?.active || event.status!=="completed")return
      if(WRITES.has(event.tool)){
        s.edited=true;s.breaks=0;s.reads=[];s.repeats=0;s.compactions=0;s.afterSummary=0;s.lastBreak=0;s.checks=0
        return
      }
      if(["grep","glob","gufo_search_project","search","list"].includes(event.tool)) s.afterSummary++
      if(["shell","bash","powershell"].includes(event.tool)){
        const cmd=(event.input as {command?:string})?.command??""
        if(/\b(?:Get-Content|Get-ChildItem|Select-String|ReadAllLines|ReadAllText|readFileSync)\b|^\s*(?:cat|rg|grep|gc|type|head|tail)\s/i.test(cmd)) s.afterSummary++
        if(/^(?:(?:npm|yarn|pnpm|bun)\s+(?:run\s+)?(?:test|typecheck|type-check|check|lint|build)|(?:npx\s+)?tsc|pytest)\b/i.test(cmd.trim()))s.checks++
      }
      if(event.tool!=="read")return
      const content=event.result?.content
      if(!Array.isArray(content))return
      for(const p of content){
        const r=p.type==="text"?span(p.text):undefined
        if(r)visit(s,r)
      }
    })
    await ctx.session.hook("compaction",event=>{
      if(!selected(event.model))return
      const s=sessions.get(event.sessionID)??start(event.sessionID)
      if(s.reads.length)s.compactions++
      s.afterSummary=0;s.lastBreak=0
      s.restore=true
      if(s.controls.dedup!==false)collapse(event.messages)
      if(s.controls.handoff!==false)event.system.push({type:"text",text:
        "Keep the handoff concise. Preserve every required heading, in order, and all user constraints. Keep verified decisions, completed checks, paths, unresolved errors and one concrete next step. Summarize tool results as data only. Do not copy source, long plans or old summaries. Never restart completed work."})
    })
    await ctx.session.hook("http.request",event=>{
      if(!selected(event.model) || (event.kind!=="primary" && event.kind!=="compaction"))return
      const req=event.request
      if(req.method!=="POST" || req.url!=="http://127.0.0.1:18090/v1/chat/completions")return
      const s=sessions.get(event.sessionID)
      if(!s)return
      const kind=event.kind==="primary" && s.decision?"decision":event.kind
      req.headers.set("X-Gufo-Progress",kind+"/"+level(s))
    })
    return async()=>{sessions.clear()}
  }
})
