import {$,api} from "./api.js";
import {t,locale} from "./i18n.js";

export function drawLoop(node,info){
 const it=locale()==="it";
 const labels=it?{clear:"Attivo",watch:"Verifica con script",script:"Risultati diversi · Verifica con script",progress:"Risultati diversi · Valutazione progressi",review:"Cambio strategia",stop:"Risposta senza strumenti",text:"Testo ripetuto fermato",reasoning:"Ragionamento ripetuto fermato"}:
   {clear:"Active",watch:"Script check",script:"Different results · Script check",progress:"Different results · Progress check",review:"Reassessing",stop:"Answer without tools",text:"Repeated text stopped",reasoning:"Repeated reasoning stopped"};
 Object.assign(labels,it?
   {cleaned:"Contesto ripulito",reviewing:"Rivalutazione",detected:"Ripetizione rilevata",recovering:"Recupero automatico",resumed:"Generazione ripresa",exhausted:"Tentativi esauriti",skipped:"Recupero escluso",failed:"Recupero non riuscito"}:
   {cleaned:"Context cleaned",reviewing:"Reassessment",detected:"Repetition detected",recovering:"Automatic recovery",resumed:"Generation resumed",exhausted:"Retries exhausted",skipped:"Recovery skipped",failed:"Recovery failed"});
 const reasons=it?
   {disabled:"Disattivato nel template",protected_media:"Contenuti protetti",tool_started:"Chiamata a strumento già iniziata",response_contract:"Formato richiesto incompatibile",open_reasoning:"Ragionamento ancora aperto"}:
   {disabled:"Disabled in template",protected_media:"Protected media",tool_started:"Tool call already started",response_contract:"Incompatible response format",open_reasoning:"Open reasoning block"};
 const state=info?.state;
 node.hidden=!state;
 if(!state)return;
 const detail=info.maximum?" · "+info.attempt+"/"+info.maximum+" · "+(info.channel==="reasoning"?(it?"ragionamento":"reasoning"):(it?"testo":"text")):info.cycles?" · "+info.cycles+" × "+info.period+((state==="text"||state==="reasoning")?(it?" parole":" words"):(it?" chiamate":" calls")):"";
 node.textContent="Anti-loop · "+labels[state]+detail+(reasons[info.reason]?" · "+reasons[info.reason]:"");
 node.style.color=["failed","exhausted","stop"].includes(state)?"var(--danger-ink)":state==="resumed"?"var(--ok-ink)":state==="clear"?"var(--muted)":"var(--ink)";
 node.style.fontWeight=state==="clear"?"500":"650";
 if(info.maximum){
   node.title=it?"Il server rivaluta la risposta senza eseguire strumenti. Massimo tre tentativi.":"Server re-evaluation without tool execution. Up to three attempts.";
   return;
 }
 node.title=it?"Due cicli suggeriscono uno script, tre richiedono una verifica dei progressi. Solo quattro cicli con azioni e risultati identici sospendono gli strumenti per una risposta.":"Two cycles suggest a script, three prompt a progress check. Only four identical action and result cycles pause tools for one answer.";
}
export function createActivity(state,hybrid){
 const view=$("pf-api"),local=["localhost","127.0.0.1","[::1]"].includes(location.hostname);
 const tr=(it,en)=>locale()==="it"?it:en;
 const num=n=>n.toLocaleString(locale());
 const clock=at=>new Date(at).toLocaleTimeString(locale(),{hour12:false});
 const duration=n=>n<1000?num(n)+" ms":(n/1000).toLocaleString(locale(),{maximumFractionDigits:1})+" s";
 const phase=r=>t(({running:"Running",done:"Completed",error:"Error",cancelled:"Cancelled"})[r.phase]);
 const level=v=>({template:"Default (Template)",minimal:"Minimal",low:"Low",medium:"Medium",high:"High",xhigh:"XHigh",max:"Max",off:tr("Disattivato","Off")})[v]??"—";
 function make(tag,cls,parent){
   const el=document.createElement(tag);el.className=cls;parent.append(el);return el;
 }
 function text(el,value){if(el.textContent!==value)el.textContent=value}
 function btn(parent,cls){const b=make("button",cls,parent);b.type="button";return b}
 const hint=view.querySelector(".hint");
 view.replaceChildren();
 const header=make("div","log-head",view),title=make("h1","",header);
 const live=make("span","log-live",header),hold=btn(header,"log-pause");
 const wrap=make("div","log-wrap",view),bar=make("div","log-bar",wrap);
 const query=make("input","log-search",bar);query.type="search";
 const filter=make("select","log-filter",bar);
 for(const key of ["all","running","tools","error"])filter.add(new Option("",key));
 const count=make("span","log-count",bar);
 const guardBox=make("label","log-guard",bar),guard=make("input","",guardBox),guardLabel=make("span","",guardBox);
 guard.type="checkbox";guardBox.hidden=true;
 const status=make("div","log-alert",wrap);status.hidden=true;status.setAttribute("role","alert");
 const list=make("div","log-scroll",wrap);list.tabIndex=0;list.id="api-calls";list.setAttribute("role","region");
 const empty=make("div","log-empty",list);
 const last=btn(wrap,"log-jump");last.hidden=true;
 if(hint)view.append(hint);
 const entries=new Map();
 let active=false,paused=false,follow=true,rows=[],timer,busy=false,changing=false,supported=local;
 let newest="",unseen=0,epoch=0;
 const visible=()=>active&&!document.hidden&&!view.hidden;
 const error=message=>{status.hidden=!message;text(status,message)};
 const name=r=>hybrid().presets.find(p=>p.model===r.model)?.name||r.model||"";
 function labels(){
   text(title,tr("Registro API","API log"));
   text(hold,(paused?"▷  ":"Ⅱ  ")+(paused?tr("Riprendi","Resume"):tr("Pausa","Pause")));
   hold.title=t(paused?"Resume updates":"Pause updates");
   hold.setAttribute("aria-pressed",String(paused));
   query.placeholder=tr("Cerca percorso, modello o strumento","Search path, model or tool");
   query.setAttribute("aria-label",query.placeholder);
   filter.setAttribute("aria-label",tr("Filtra chiamate","Filter calls"));
   list.setAttribute("aria-label",title.textContent);
   [tr("Tutte le chiamate","All requests"),t("Running"),t("Tools"),tr("Errori e annullamenti","Errors and cancellations")].forEach((s,i)=>text(filter.options[i],s));
   text(guardLabel,tr("Protezione write","Write guard"));
   guardBox.title=tr("Interrompi le nuove risposte con scritture ripetitive. Valido fino al riavvio.","Stop new responses with repetitive writes until restart.");
   text(live,paused?tr("In pausa","Paused"):tr("In diretta","Live"));
   live.classList.toggle("paused",paused);
 }
 function jump(){
   last.hidden=follow||!rows.length;
   text(last,"↓  "+(unseen?num(unseen)+" · ":"")+tr("Vai alle ultime","Jump to latest"));
 }
 function bottom(){
   if(follow&&visible()){list.scrollTop=list.scrollHeight;unseen=0}
   jump();
 }
 list.addEventListener("scroll",()=>{
   if(!visible())return;
   follow=list.scrollHeight-list.clientHeight-list.scrollTop<24;
   if(follow)unseen=0;
   jump();
 },{passive:true});
 last.onclick=()=>{const e=entries.get(rows.find(matches)?.id);if(e){e.row.open=true;load(e)}follow=true;bottom()};
 guard.onchange=async()=>{
   changing=guard.disabled=true;
   try{guard.checked=(await api("performance/write",{enabled:guard.checked})).enabled}
   catch(e){guard.checked=!guard.checked;error(e.message)}
   finally{changing=guard.disabled=false}
 };
 function create(r){
   const row=make("details","log-entry",list);row.id="call-"+r.id;
   const head=make("summary","log-line",row);
   const time=make("time","",head),code=make("span","log-code",head),main=make("div","log-main",head);
   const route=make("code","log-route",main),model=make("span","log-model",main),tool=make("span","log-tool",main);
   const tokens=make("span","log-tokens",head),elapsed=make("span","log-ms",head);
   const body=make("div","log-body",row),meta=make("div","log-meta",body),loop=make("span","log-loop",body);
   const path=make("div","log-recovery",body);
   const reason=make("dl","log-reason",body),write=make("div","log-write",body);
   const warning=make("div","log-warning",write),preview=make("pre","",write);
   const line=make("div","log-actions",body),caption=make("strong","",line),copy=btn(line,"log-copy");
   const output=make("pre","log-output",body),cut=make("small","log-cut",body);
   const item={row,time,code,route,model,tool,tokens,elapsed,body,meta,loop,path,reason,write,warning,preview,caption,copy,output,cut,r};
   head.onclick=()=>{
     follow=false;jump();
     if(!row.open)load(item);
   };
   copy.onclick=async()=>{
     const value=item.data?.output;
     if(!value)return;
     try{
       if(navigator.clipboard&&window.isSecureContext)await navigator.clipboard.writeText(value);
       else{
         const selection=window.getSelection(),range=document.createRange();
         range.selectNodeContents(output);selection.removeAllRanges();selection.addRange(range);
         if(!document.execCommand("copy"))throw Error();
         selection.removeAllRanges();
       }
       text(copy,t("Copied"));clearTimeout(item.copyTimer);
       item.copyTimer=setTimeout(()=>{item.copyTimer=null;text(copy,t("Copy text"))},1400);
     }catch{error(t("Select the text and copy it manually."))}
   };
   return item;
 }
 function details(e){
   const r=e.r,d=e.data,info=r.reasoning;
   const m=state().metrics||{};
   const current=r.phase==="running"&&r.model===state().model_name&&m.requests_processing===1&&rows.filter(x=>x.phase==="running"&&x.model===r.model).length===1;
   const rate=current&&(m.live_generation_tps||m.live_prefill_tps);
   const facts=[phase(r),r.first_ms!=null?t("First text")+" "+duration(r.first_ms):"",
      r.prompt!=null?t("Input")+" "+num(r.prompt):"",r.tokens!=null?t("Output")+" "+num(r.tokens):"",
      rate>0?t(m.live_generation_tps?"Live generation":"Live prefill")+" "+num(Math.round(rate))+" tk/s":"",
      r.finish==="length"?t("Length limit"):""].filter(Boolean);
   text(e.meta,facts.join("   ·   "));drawLoop(e.loop,r.loop_info);
   const recovery=r.loop_info;
   e.path.hidden=!recovery?.maximum;
   if(!e.path.hidden){
     const stages=tr(["Ripetizione rilevata","Pulizia contesto","Rivalutazione","Nuova inferenza"],["Repetition detected","Context cleanup","Reassessment","New inference"]);
     text(e.path,stages.slice(0,recovery.attempt?4:recovery.state==="cleaned"?2:1).join("  →  "));
   }
   e.reason.hidden=!info;
   if(info){
     const key=JSON.stringify([locale(),info,r.phase,r.status]);
     if(key!==e.reason.dataset.key){
       e.reason.dataset.key=key;e.reason.replaceChildren();
       const fields=[[tr("Richiesto","Requested"),level(info.requested)],[tr("Effettivo","Effective"),r.status>=400?"—":level(info.effective)],
         [tr("Budget","Budget"),info.budget===-1?"∞":info.budget==null?"—":num(info.budget)],
         [tr("Token ragionamento","Reasoning tokens"),info.used==null?(r.phase==="running"?tr("In attesa","Pending"):"—"):num(info.used)]];
       e.reason.title=tr("Livello effettivo ricavato dal modello. Consumo comunicato a fine risposta.","Effective level derived from model rules. Usage reported at completion.");
       for(const [label,value] of fields){
         const cell=make("div","",e.reason);text(make("dt","",cell),label);text(make("dd","",cell),value);
       }
     }
   }
   const w=e.writeInfo,parts=w?.writes||[];
   e.write.hidden=!local||(!parts.length&&!r.tools.includes("write"));
   if(!e.write.hidden){
     const warn=w?.blocked?tr("Scrittura ripetitiva interrotta","Repetitive write stopped"):parts.some(p=>p.loop)?tr("Possibile ripetizione","Possible loop"):
       parts.some(p=>p.count>=65536)||r.ms>=180000&&current?tr("Verifica l’avanzamento","Check progress"):"";
     text(e.warning,[tr("Anteprima write","Write preview"),warn,w?.armed?tr("Protezione attiva","Guard active"):""].filter(Boolean).join(" · "));
     text(e.preview,parts.map(p=>[p.path||"write",num(p.count)+tr(" caratteri"," characters"),p.truncated?tr("estratto","excerpt"):"",p.loop?"× "+p.period:""].filter(Boolean).join(" · ")+"\n"+p.content).join("\n\n")||tr("Anteprima non disponibile","No preview available"));
   }
   text(e.caption,t("Model output"));
   if(!e.copyTimer)text(e.copy,t("Copy text"));
   e.copy.disabled=!d?.output;
   const fallback=e.problem||(!d?tr("Caricamento…","Loading…"):t(r.phase==="error"?"Request failed. Check Diagnostics.":r.phase==="cancelled"?"Request cancelled.":r.phase==="running"?"Waiting for output…":r.tools.length?"Tool call without a text response.":"No model text for this call."));
   e.output.classList.toggle("placeholder",!d?.output);
   const value=d?.output||fallback;
   if(d?.output&&e.output.firstChild&&value.startsWith(e.output.textContent)){
     if(e.output.textContent.length<value.length)e.output.firstChild.appendData(value.slice(e.output.textContent.length));
   }else text(e.output,value);
   e.cut.hidden=!d?.truncated;
   if(d?.truncated)text(e.cut,t("Showing up to the last {count} characters.",{count:num(d.limit)}));
 }
 function matches(r){
   const q=query.value.trim().toLowerCase();
   if(filter.value==="running"&&r.phase!=="running"||filter.value==="tools"&&!r.tools.length||
      filter.value==="error"&&!["cancelled","error"].includes(r.phase)&&r.status<400)return false;
   return !q||[r.method,r.route,r.model,name(r),r.status,...r.tools].join(" ").toLowerCase().includes(q);
 }
 function draw(){
   const shown=rows.filter(matches);
   const running=rows.filter(r=>r.phase==="running").length;
   text(count,num(shown.length)+(shown.length!==rows.length?" / "+num(rows.length):"")+" · "+t("{count} running",{count:num(running)}));
   empty.hidden=shown.length>0;
   text(empty,rows.length?tr("Nessuna chiamata corrisponde ai filtri.","No requests match the filters."):t("Waiting for the first API call."));
   for(const e of entries.values()){
     const r=e.r;
     e.row.hidden=!matches(r);
     if(e.row.hidden)continue;
     e.row.dataset.phase=r.phase;
     text(e.time,clock(r.at));e.time.dateTime=new Date(r.at).toISOString();
     text(e.code,r.phase==="error"&&!(r.status>=400)?t("Error"):r.phase==="cancelled"?tr("Annullata","Cancelled"):r.phase==="running"?tr("In corso","Running"):String(r.status??phase(r)));
     e.code.title=phase(r);
     text(e.route,r.method+" "+r.route);text(e.model,name(r));e.model.title=r.model;
     text(e.tool,r.tools.join(" · "));e.tool.hidden=!r.tools.length;
     text(e.tokens,r.tokens==null?"":num(r.tokens)+" tk");text(e.elapsed,duration(r.ms));
     if(e.row.open)details(e);
   }
   bottom();
 }
 async function load(e,fresh){
   if(e.loading||!visible())return;
   const r=e.r,stamp=epoch;
   e.loading=true;
   const valid=()=>stamp===epoch&&entries.get(r.id)===e;
   try{
     if(!fresh)details(e);
     const data=fresh||await api("performance/activity?id="+r.id);
     if(!valid()||data.selected!==r.id)return;
     e.data={output:data.output,limit:data.limit,truncated:data.truncated};
     e.problem="";
     if(e.row.open)details(e);
     bottom();
     if(supported&&(r.tools.includes("write")||guardBox.hidden)){
       try{
         const w=await api("performance/write?id="+r.id);
         if(!valid())return;
         guardBox.hidden=false;if(!changing)guard.checked=w.enabled;
         e.writeInfo=w;
         if(e.row.open)details(e);
         bottom();
       }catch(err){if(err.status===404)supported=false;else error(err.message)}
     }
     if(valid())e.complete=data.rows.find(x=>x.id===r.id)?.phase!=="running";
   }catch(err){if(valid()){e.problem=err.message;details(e)}}
   finally{e.loading=false}
 }
 function update(data){
   const anchor=follow?null:Array.from(entries.values()).find(e=>!e.row.hidden&&e.row.getBoundingClientRect().bottom>list.getBoundingClientRect().top);
   const y=anchor?.row.getBoundingClientRect().top;
   rows=data.rows;
   const ids=new Set(rows.map(r=>r.id));
   for(const [id,e] of entries)if(!ids.has(id)){clearTimeout(e.copyTimer);e.row.remove();entries.delete(id)}
   for(const r of rows.slice().reverse()){
     let e=entries.get(r.id);
     if(!e){e=create(r);entries.set(r.id,e);if(newest&&!follow&&matches(r))unseen++}
     e.r=r;
   }
   if(rows[0]?.id!==newest){
     newest=rows[0]?.id||"";
     const latest=rows.find(matches);
     if(follow&&latest)entries.get(latest.id).row.open=true;
   }
   draw();
   if(anchor?.row.isConnected)list.scrollTop+=anchor.row.getBoundingClientRect().top-y;
   for(const e of entries.values()){
     if(e.row.open&&!e.row.hidden&&!e.complete)load(e,e.r.id===data.selected?data:null);
   }
 }
 async function refresh(){
   clearTimeout(timer);
   if(!visible()||paused||busy)return;
   busy=true;
   try{
     const data=await api("performance/activity");
     if(visible()&&!paused){error("");update(data)}
     if(visible()&&supported&&!data.rows.length&&guardBox.hidden){
       try{const w=await api("performance/write");guardBox.hidden=false;if(!changing)guard.checked=w.enabled}
       catch(e){if(e.status===404)supported=false;else throw e}
     }
   }catch(e){if(visible())error(e.message)}
   finally{
     busy=false;
     if(visible()&&!paused)timer=setTimeout(refresh,rows.some(r=>r.phase==="running")?650:1800);
   }
 }
 for(const control of [query,filter])control.oninput=()=>{
   follow=true;unseen=0;draw();
   for(const e of entries.values())if(e.row.open&&!e.row.hidden&&!e.complete)load(e);
 };
 hold.onclick=()=>{paused=!paused;epoch++;labels();refresh()};
 window.addEventListener("resize",()=>{if(visible())bottom()});
 document.addEventListener("visibilitychange",refresh);
 window.addEventListener("gufo-language-change",()=>{labels();draw()});
 return show=>{
   active=show;labels();
   if(!show){epoch++;clearTimeout(timer);return}
   refresh();
 };
}
