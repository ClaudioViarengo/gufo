import {drawLoop} from "./api-activity.js";
import { $,api } from "./api.js";
import { t,text,locale,rawText } from "./i18n.js";

const el=id=>$("x3-"+id);
const canonical=v=>String(v||"").replaceAll("/","\\").toLowerCase().replace(/\\+$/,"");
const supported={prefill:"Prefill",prefill_vision:"Prefill + Vision",vision:"Vision",dflash:"DFlash2 FC",gpu:"GPU only",auto:"Auto tune"};
const num=v=>Number.isFinite(v)?v.toLocaleString(locale()):"—";
const put=(node,value)=>{if(node.textContent!==value)rawText(node,value);node.hidden=!value};
const selected=(items,key)=>items.find(i=>i.id===key);
function buildOptions(node,rows,value){
 const key=JSON.stringify(rows);
 if(node.dataset.items!==key){
  node.replaceChildren(...rows.map(([id,name])=>new Option(name,id)));
  node.dataset.items=key;
 }
 if(node.value!==value)node.value=value;
}
export async function createHybrid(onEdit){
 let [state,turbo,timeout]=await Promise.all([api("hybrid"),api("turbo"),api("performance/vision")]);
 let current,mode,initialMode,pending=false,serial=0;
 const indicator=document.createElement("small");
 indicator.setAttribute("role","status");
 indicator.id="gufo-loop-status";
 $("active-device").after(indicator);
 const workload=el("mode"),idle=$("evo-idle"),profile=$("tb-mode");
 const chosen=()=>selected(state.presets,current);
 const matches=()=>state.chat.model && state.chat.model===chosen()?.model;
 const fields=()=>[...new Set(["auto","manual","disabled",...turbo.names.filter(n=>!["high","medium","low","off","xhigh"].includes(n))])];
 function turboChoices(){
   const captions={auto:"Auto (Coder)",disabled:"Off",manual:"Explicit tags"};
   buildOptions(profile,fields().map(n=>[n,captions[n]?t(captions[n]):n.charAt(0).toUpperCase()+n.slice(1)]),profile.value||turbo.mode);
 }
 function reset(id){
   current=id;
   mode=initialMode=chosen()?.mode??"prefill";

   render();
 }
 function render(){
   drawLoop(indicator,state.loop_info);
   const p=chosen();if(!p)return;
   const spec=$("speculative").value;
   const caps=Object.keys(p.modes);
   const options=Object.keys(supported).filter(k=>(k==="auto"||caps.includes(k))&&
     (!k.includes("vision")||!!$("mmproj").value.trim())&&(k!=="dflash"||spec==="dflash2"));
   if(!options.includes(mode))mode=options.includes("prefill")?"prefill":"gpu";
   const labels=options.map(k=>[k,t(supported[k])+(p.default_mode===k?" · "+t("Default"):"")]);
   buildOptions(workload,labels,mode);
   workload.disabled=false;
   const running=matches()&&state.chat.state==="ready",actual=state.chat.stage;
   const phases=state.chat.stages||{};
   let status="";
   if(running){
    const stages=actual==="prefill_vision"?["prefill","vision"]:[actual];
    const fallback=stages.filter(k=>phases[k]==="fallback");
    if(fallback.length)status=t("GPU fallback for {phase}",{phase:fallback.map(k=>t(supported[k])).join(", ")});
    else if(mode==="auto")status=t("Active on {device}",{device:t(supported[actual]||"GPU")});
    else if(actual!==mode)status=t("Running with {device}",{device:t(supported[actual]||"GPU")});
    else if(mode!=="gpu"){
     if(stages.includes("vision")&&phases.vision!=="npu")status=t("Awaiting image");
     else status=stages.every(k=>phases[k]==="npu")?"":t("Awaiting workload");
    }
   }
   put(el("mode-state"),status);
   put($("active-device"),t("GPU decoding"));
   const activeSpec=state.chat.speculative;
   let draft="";
   if(running && activeSpec && activeSpec!==spec)draft=t("Running with {device}",{device:activeSpec==="off"?t("Off"):activeSpec});
   else if(running && activeSpec && spec!=="off")draft=t("Active");
   if(spec==="dflash2"&&(!$("dflash_model").value.trim()||!p.draft_ok))draft=t("Draft file missing");
   put($("draft-state"),draft);
   workload.title=mode==="prefill_vision"?t("Prompt and image projections on the NPU"):mode==="prefill"?t("Prompt projection on the NPU"):t(supported[mode]);

 }
 function search(){
  const idx=state.index,e=state.embedding;
  const list=idx.projects.map(p=>p.root);
  const sel=el("projects"),folder=el("folder");
  const current=idx.current||list[0]||"";
  if(folder.dataset.selected&&!list.includes(folder.dataset.selected))delete folder.dataset.selected;
  if(!folder.dataset.selected&&!folder.dataset.editing&&folder.value!==current){
    folder.value=current;put(el("results"),"");
  }
  const row=idx.projects.find(p=>canonical(p.root)===canonical(folder.value.trim()));
  const label=root=>{const parts=root.split(/[\\/]/);return parts.at(-1)==="progetto"?parts.slice(-2).join(" / "):parts.at(-1)};
    const choices=list.map(path=>[path,list.filter(p=>label(p)===label(path)).length>1?path:label(path)]);
  buildOptions(sel,[["",t("Follow OpenCode")],...choices],row?.root||"");
  sel.title=folder.value;
  el("follow").hidden=!folder.dataset.selected&&!folder.dataset.editing;
  for(const key of ["auto","prefetch"]){
   el(key).checked=!!idx[key];el(key).disabled=false;
  }
  el("include").checked=!!folder.value.trim()&&!idx.disabled.some(x=>canonical(x)===canonical(folder.value));
  el("include").disabled=!folder.value.trim();
  el("unload").hidden=!!idx.paused;el("resume").hidden=!idx.paused;
  el("search").disabled=!row?.active||!row.chunks;
  el("index").disabled=!folder.value.trim();
  const status=idx.paused?"Paused":!idx.auto&&!idx.projects.some(p=>p.active)?"Off":
    e.ready?"NPU ready":e.running?"NPU starting":row?.chunks?"Text search":"Standby";
  put(el("search-state"),t(status));
  const stats=!row?(list.length?t("Open projects")+" · "+list.length:""):!row.active?t(idx.paused?"Paused":"Disabled"):row.chunks==null||row.pending?t("Indexing…"):!row.chunks?t("Watching for the first source file"):
     t(row.vectors===row.chunks?"{files} files · {chunks} indexed chunks":"{files} files · {vectors} of {chunks} indexed",{files:num(row.files),vectors:num(row.vectors),chunks:num(row.chunks)});
  put(el("index-status"),stats);
  put(el("files"),"EmbeddingGemma 2 · BF16 · "+t("{count} dimensions",{count:e.dimensions})+(e.files?"":" · "+t("Missing files")));
  put(el("events"),(state.events||[]).join("\n"));
 }
 async function refresh(){
   if(pending||document.hidden)return;
   const generation=serial;
   pending=true;
   try{
     const next=await api("hybrid");
     if(generation!==serial)return;
     state=next;
     const p=chosen();
     if(p && mode===initialMode && p.mode!==initialMode)mode=initialMode=p.mode;
     search();render();
   }catch(e){put(el("msg"),e.message)}finally{pending=false}
 }
 function dirty(){return mode!==initialMode}
 async function save(id){
   serial++;
   if(id!==current||mode!==initialMode){
     state=await api("hybrid",{id,mode});current=id;initialMode=mode;
   }
   render();
 }
 idle.disabled=false;idle.value=timeout.seconds;
 turboChoices();profile.value=turbo.mode;
 const shared=$("service-settings"),button=$("save-service"),message=$("service-note");
 const modified=()=>idle.valueAsNumber!==timeout.seconds||profile.value!==turbo.mode;
 const updateShared=()=>{button.disabled=!modified();message.textContent=""};
 shared.oninput=shared.onchange=updateShared;
 updateShared();
 shared.onsubmit=async e=>{
   e.preventDefault();button.disabled=true;
   try{
     if(!idle.value||!idle.reportValidity())throw Error(t("Set a timeout between 5 and 3600 seconds."));
     if(idle.valueAsNumber!==timeout.seconds)timeout=await api("performance/vision",{seconds:idle.valueAsNumber});
     if(profile.value!==turbo.mode)turbo={...turbo,...await api("turbo",{mode:profile.value})};
     message.textContent=t("Changes saved.");
   }catch(error){message.textContent=error.message}
   finally{button.disabled=!modified()}
 };
 window.addEventListener("beforeunload",e=>{if(modified()){e.preventDefault();e.returnValue=""}});
 function bind(key,fn){
   el(key).addEventListener("click",async()=>{
     const button=el(key);put(el("msg"),"");button.disabled=true;
     try{await fn()}catch(e){put(el("msg"),e.message)}finally{button.disabled=false;await refresh()}
   })
 }
 for(const id of ["auto","include","prefetch"]){
   el(id).onchange=async()=>{
    serial++;const body={enabled:el(id).checked};
    if(id==="prefetch")body.setting="prefetch";
    if(id==="include")body.root=el("folder").value.trim();
    el(id).disabled=true;
    try{await api("hybrid/automatic",body);put(el("msg"),"")}
    catch(e){put(el("msg"),e.message)}
    finally{el(id).disabled=false;await refresh()}
   };
 }
 const folder=el("folder");
 folder.oninput=folder.onchange=()=>{
   delete folder.dataset.selected;
   folder.dataset.editing="1";put(el("results"),"");search();
 };
 function pick(path){
   delete folder.dataset.editing;
   if(path)folder.dataset.selected=path;else delete folder.dataset.selected;
   folder.value=path;put(el("results"),"");search();
 }
 el("projects").onchange=()=>pick(el("projects").value);
 el("follow").onclick=()=>pick("");
 bind("unload",()=>api("hybrid/stop-index",{}));
 bind("resume",()=>api("hybrid/resume",{}));
 bind("index",async()=>{
   const root=el("folder").value.trim();
   if(root&&confirm(t("Index {root}?",{root})))await api("hybrid/index",{root})
 });
 bind("search",async()=>{
   const query=el("query").value.trim();if(!query)return;
   const root=el("folder").value.trim();
   const {results}=await api("hybrid/search",{root,query});
   if(root===el("folder").value.trim())put(el("results"),results.map(r=>r.path+" · "+r.line+"\n"+r.text).join("\n\n")||t("No matches."))
 });
 bind("plan",async()=>{
   const data=await api("hybrid/plan",{});
   const a=document.createElement("a");
   a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}));
   a.download="gufo-benchmark.json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
 });
 workload.addEventListener("input",()=>{mode=workload.value;render();onEdit()});
 workload.addEventListener("change",()=>{mode=workload.value;render();onEdit()});
 window.addEventListener("gufo-language-change",()=>{turboChoices();render();search()});
 window.addEventListener("gufo-launch-settings",render);
 window.addEventListener("gufo-performance-open",refresh);
 document.addEventListener("visibilitychange",refresh);
 search();reset(state.selected);setInterval(refresh,3500);
 function valid(){
   return true;
 }
 return {reset,save,dirty,refresh,render,valid,get state(){return state},get current(){return current}};
}
