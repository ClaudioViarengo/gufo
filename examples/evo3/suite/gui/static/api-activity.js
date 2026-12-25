import {$,api} from "./api.js";
import {t,locale} from "./i18n.js";

export function createActivity(state,hybrid){
 const view=$("pf-api"),box=$("api-output"),list=$("api-calls"),hold=$("api-hold"),copy=$("api-copy");
 const last=$("api-latest"),alert=$("api-alert");
 let active=false,paused=false,pinned="",reading="",data=null,pending=false,timer,copyTimer;
 const clock=at=>new Date(at).toLocaleTimeString(locale(),{hour12:false});
 const num=n=>n.toLocaleString(locale());
 const duration=n=>n<1000?num(n)+" ms":(n/1000).toLocaleString(locale(),{maximumFractionDigits:1})+" s";
 const phase=r=>t(({running:"Running",done:"Completed",error:"Error",cancelled:"Cancelled"})[r.phase]);
 function text(el,value){
   if(el.textContent!==value)el.textContent=value;
 }
 function status(msg){text(alert,msg);alert.hidden=!msg}
 function rowItem(r){
   let button=$("call-"+r.id);
   if(!button){
     button=document.createElement("button");
     button.id="call-"+r.id;button.type="button";
     button.append(...["time","code","span","small"].map(tag=>document.createElement(tag)));
     button.onclick=()=>{
       pinned=r.id; last.hidden=false; last.disabled=false;
       if(paused){paused=false;controls()}
       refresh();
     };
   }
   button.setAttribute("aria-pressed",String(data.selected===r.id));
   button.dataset.phase=r.phase;
   const [time,path,state,elapsed]=button.children;
   text(time,clock(r.at));text(path,r.method+" "+r.route);
   text(state,[r.status,phase(r)].filter(Boolean).join(" · "));
   text(elapsed,duration(r.ms));
   return button;
 }
 function draw(){
   if(!data)return;
   const selected=data.rows.find(r=>r.id===data.selected);
   $("api-empty").hidden=!!data.rows.length;
   text($("api-count"),t("{count} running",{count:num(data.rows.filter(r=>r.phase==="running").length)}));
   const ids=new Set(data.rows.map(r=>"call-"+r.id));
   for(const node of [...list.children])if(!ids.has(node.id))node.remove();
   data.rows.forEach((r,i)=>{
     const btn=rowItem(r);
     if(btn!==list.children[i])list.insertBefore(btn,list.children[i]||null);
   });
   if(pinned&&!ids.has("call-"+pinned))pinned="";
   last.hidden=!pinned;
   if(!pinned&&list.scrollTop<4)list.scrollTop=0;
   const changed=reading!==data.selected;
   reading=data.selected;
   const tail=changed||box.scrollHeight-box.scrollTop-box.clientHeight<35;
   const call=selected,stats=$("api-stats"),tools=$("api-tools"),cut=$("api-cut");
   const friendly=call?.model&&hybrid().presets.find(p=>p.model===call.model)?.name;
   text($("api-summary"),friendly||call?.model||"");
   $("api-summary").title=call?.model||"";
   const m=state().metrics||{};
   const live=call?.phase==="running"&&call.model===state().model_name&&m.requests_processing===1&&
     data.rows.filter(r=>r.phase==="running"&&r.model===call.model).length===1;
   const rate=live&&(m.live_generation_tps||m.live_prefill_tps);
   const speed=rate>0?t(m.live_generation_tps?"Live generation":"Live prefill")+" "+num(Math.round(rate))+" tk/s":"";
   const facts=call?[clock(call.at),phase(call),duration(call.ms),speed,
    call.first_ms!=null?t("First text")+" "+duration(call.first_ms):"",
    call.prompt!=null?t("Input")+" "+num(call.prompt):"",
    call.tokens!=null?t("Output")+" "+num(call.tokens):"",
    call.finish==="length"?t("Length limit"):""].filter(Boolean):[];
   if(stats.dataset.value!==facts.join("|")){
    stats.dataset.value=facts.join("|");
    stats.replaceChildren(...facts.map(s=>{const el=document.createElement("span");el.textContent=s;return el}));
   }
   const names=call?.tools.join(", ");
   tools.hidden=!names;text(tools,names?t("Tools")+" · "+names:"");
   cut.hidden=!data.truncated;
   if(!cut.hidden)text(cut,t("Showing up to the last {count} characters.",{count:num(data.limit)}));
   copy.disabled=!data.output;
   let empty="Select an API call.";
   if(call){
     if(call.phase==="error")empty="Request failed. Check Diagnostics.";
     else if(call.phase==="cancelled")empty="Request cancelled.";
     else if(call.phase==="running")empty="Waiting for output…";
     else if(names)empty="Tool call without a text response.";
     else empty="No model text for this call.";
   }
   box.classList.toggle("api-placeholder",!data.output);
   text(box,data.output||t(empty));
   if(changed&&pinned)box.scrollTop=0;
   else if(tail)box.scrollTop=box.scrollHeight;
 }
 function controls(){
    text(hold,t(paused?"Resume updates":"Pause updates"));
    hold.setAttribute("aria-pressed",String(paused));
 }
 function visible(){return active&&!view.hidden&&!document.hidden&&!paused}
 async function refresh(){
   clearTimeout(timer);
   if(!visible()||pending)return;
   const id=pinned;
   pending=true;
   try{
     const next=await api("performance/activity"+(id?"?id="+id:""));
     if(visible()&&id===pinned){data=next;status("");draw()}
   }catch(e){if(visible())status(e.message)}
   finally{
     pending=false;
     if(visible())timer=setTimeout(refresh,id!==pinned?0:data?.rows.some(r=>r.phase==="running")?650:1800);
   }
 }
 hold.onclick=()=>{paused=!paused;controls();refresh()};
 last.onclick=()=>{pinned="";list.scrollTop=0;paused=false;controls();refresh()};
 copy.onclick=async()=>{
   if(!data?.output)return;
   try{
     if(navigator.clipboard&&window.isSecureContext)await navigator.clipboard.writeText(data.output);
     else{
       const range=document.createRange(),selection=window.getSelection();
       range.selectNodeContents(box);selection.removeAllRanges();selection.addRange(range);
       if(!document.execCommand("copy"))throw Error();
       selection.removeAllRanges();
     }
     text(copy,t("Copied"));clearTimeout(copyTimer);
     copyTimer=setTimeout(()=>text(copy,t("Copy text")),1400);
   }catch{status(t("Select the text and copy it manually."))}
 };
 document.addEventListener("visibilitychange",refresh);
 window.addEventListener("gufo-language-change",()=>{controls();draw()});
 return show=>{active=show;controls();refresh()};
}
