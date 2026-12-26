import {$,api} from "./api.js";
import {t,locale} from "./i18n.js";

export function drawLoop(node,info){
 const it=locale()==="it";
 const labels=it?{clear:"Attivo",watch:"Verifica con script",script:"Risultati diversi · Verifica con script",progress:"Risultati diversi · Valutazione progressi",review:"Cambio strategia",stop:"Risposta senza strumenti",text:"Testo ripetuto fermato",reasoning:"Ragionamento ripetuto fermato"}:
   {clear:"Active",watch:"Script check",script:"Different results · Script check",progress:"Different results · Progress check",review:"Reassessing",stop:"Answer without tools",text:"Repeated text stopped",reasoning:"Repeated reasoning stopped"};
 const state=info?.state;
 node.hidden=!state;
 if(!state)return;
 const detail=info.cycles?" · "+info.cycles+" × "+info.period+((state==="text"||state==="reasoning")?(it?" parole":" words"):(it?" chiamate":" calls")):"";
 node.textContent="Anti-loop · "+labels[state]+detail;
 node.style.color=state==="stop"?"var(--danger-ink)":state==="clear"?"var(--muted)":"var(--ink)";
 node.style.fontWeight=state==="clear"?"500":"650";
 node.title=it?"Due cicli suggeriscono uno script, tre richiedono una verifica dei progressi. Solo quattro cicli con azioni e risultati identici sospendono gli strumenti per una risposta.":"Two cycles suggest a script, three prompt a progress check. Only four identical action and result cycles pause tools for one answer.";
}
export function createActivity(state,hybrid){
 const view=$("pf-api"),box=$("api-output"),list=$("api-calls"),hold=$("api-hold"),copy=$("api-copy");
 const indicator=document.createElement("span");
 indicator.setAttribute("role","status");
 $("api-count").after(indicator);
 const last=$("api-latest"),alert=$("api-alert");
 let active=false,paused=false,pinned="",reading="",data=null,pending=false,timer,copyTimer;
 const local=["localhost","127.0.0.1","[::1]"].includes(location.hostname);
 const panel=document.createElement("section"),title=document.createElement("strong"),preview=document.createElement("pre");
 const controlsBox=document.createElement("label"),guard=document.createElement("input"),note=document.createElement("div");
 const tr=(it,en)=>locale()==="it"?it:en;
 let supported=true,changing=false;
 panel.hidden=controlsBox.hidden=true;
 panel.style.cssText="margin:12px 18px;min-width:0";
 preview.style.cssText="max-height:42vh;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;background:var(--sunken);padding:12px;border:1px solid var(--line);border-radius:8px;font-size:13px";
 title.style.overflowWrap="anywhere";
 note.style.cssText="font-size:13px;margin:6px 0;color:var(--danger-ink)";
 guard.type="checkbox";
 controlsBox.style.cssText="display:flex;gap:8px;align-items:center;margin:10px 18px;font-size:13px";
 controlsBox.append(guard,document.createTextNode(tr("Interrompi solo le nuove risposte con write ripetitivo","Stop only new responses with repetitive write output")));
 controlsBox.title=tr("Solo per questo avvio. Anche i dati ripetitivi validi possono attivare il filtro.","For this run only. Valid repetitive data can also trigger the filter.");
 panel.append(title,note,preview);
 if(local)box.before(controlsBox,panel);
 guard.onchange=async()=>{
   changing=guard.disabled=true;
   try{guard.checked=(await api("performance/write",{enabled:guard.checked})).enabled}
   catch(e){guard.checked=!guard.checked;status(e.message)}
   finally{changing=guard.disabled=false}
 };
 function drawWrite(call,changed){
   if(!local)return;
   const details=data.writeInfo;
   controlsBox.hidden=!details;
   if(details&&!changing)guard.checked=details.enabled;
   const writes=details?.writes||[];
   panel.hidden=!writes.length&&!call?.tools.includes("write");
   if(panel.hidden)return;
   const follow=changed||preview.scrollHeight-preview.scrollTop-preview.clientHeight<40;
   const loop=writes.some(w=>w.loop),large=writes.some(w=>w.count>=65536);
   const stalled=call.phase==="running"&&call.ms>=180000;
   text(title,tr("Anteprima write · contenuto generato","Write preview · generated content"));
   const warning=details?.blocked?tr("Risposta interrotta per ripetizione.","Response stopped due to repetition."):
     loop?tr("Possibile loop: blocchi identici ripetuti.","Possible loop: repeating identical blocks."):
     large||stalled?tr("Generazione lunga. Verifica se il contenuto avanza.","Long generation. Check for progress."):"";
   text(note,warning+(details?.armed&&!details.blocked?tr(" · Protezione attiva"," · Guard active"):""));
   const waiting=details?tr("In attesa di contenuto…","Waiting for content…"):tr("Anteprima disponibile dopo il prossimo riavvio di Gufo.","Preview available after the next Gufo restart.");
   text(preview,writes.length?writes.map(w=>{
     const meta=[w.path||"write",num(w.count)+tr(" caratteri"," characters"),w.truncated?tr("ultimi 32.768","last 32,768"):"",w.loop?tr("periodo ","period ")+w.period:""].filter(Boolean);
     return meta.join(" · ")+"\n"+w.content;
   }).join("\n\n"):waiting);
   if(follow)preview.scrollTop=preview.scrollHeight;
 }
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
   drawLoop(indicator,selected?.loop_info);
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
   drawWrite(selected,changed);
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
     if(local&&supported){
       try{next.writeInfo=await api("performance/write?id="+(next.selected||""))}
       catch(e){if(e.status===404)supported=false;else throw e}
     }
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
