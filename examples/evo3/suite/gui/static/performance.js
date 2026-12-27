import {createActivity} from "./api-activity.js";
import {$,api} from "./api.js";
import {t,locale} from "./i18n.js";
import {createResourceGraphs,resourceHistory} from "./resource-graphs.js";
const el=id=>$("pf-"+id);
const fmt=(x,u="")=>Number.isFinite(x)?x.toLocaleString(locale(),{maximumFractionDigits:2})+u:"—";
const put=(key,v)=>{const box=el(key);if(box.textContent!==v)box.textContent=v;box.hidden=!v};
const cache=x=>x==="auto"?t("Auto"):x==="off"?t("Off"):fmt(+x/2**30," GiB");
const phase=name=>({iniziale:"Initial",riuso:"Reuse",Preparazione:"Preparing",Interrotto:"Interrupted","Iniziale":"Initial","Freddo":"Cold","Riuso":"Reuse","Ripetizione":"Repeat","Estensione":"Extension","In attesa":"Waiting","Attivo":"Running","Pronto":"Ready","Completato":"Completed","Annullato":"Cancelled","Errore":"Error","In corso":"Running"}[name]||name);
function facts(box,items){
 const key=JSON.stringify([locale(),items]);if(box.dataset.key===key)return;
 box.dataset.key=key;
 box.replaceChildren(...items.map(([name,value])=>{
   const row=document.createElement("div"),v=document.createElement("b");
   row.textContent=t(name);v.textContent=value||"—";row.append(v);return row;
 }));
}
function table(id,headers,rows){
 const box=el(id),key=JSON.stringify([locale(),headers,rows]);if(key===box.dataset.key)return;
 box.dataset.key=key;
 if(!rows.length){box.textContent=t("No measurements yet.");return}
 const tab=document.createElement("table"),left=box.scrollLeft,top=box.scrollTop;
 for(const [i,row] of [headers.map(h=>t(h)),...rows].entries()){
   const tr=tab.insertRow();
   for(const v of row){
     const cell=document.createElement(i?"td":"th");if(!i)cell.scope="col";cell.textContent=v;tr.append(cell);
   }
 }
 box.replaceChildren(tab);box.scrollLeft=left;box.scrollTop=top;
}
export function createPerformance({state,values,apply,hybrid,setView}){
 const resources=createResourceGraphs(),activity=createActivity(state,hybrid);
 let data,visible=false,index=0,pending=false,patch,actionError="";
 const buttons=[...el("nav").querySelectorAll('button')],panes=document.querySelectorAll(".pf-pane");
 // Keep old performance deep links working while exposing the log directly.
 const logButton=buttons[4],performanceButton=$("nav-performance");
 logButton.removeAttribute("data-i18n");
 logButton.className="nav-tab";logButton.id="nav-api";
 logButton.type="button";logButton.textContent="API";
 performanceButton.after(logButton);
 performanceButton.addEventListener("click",()=>{if(index===4)index=0});
 function navigation(){
   const log=visible&&index===4;
   $("performance-view").classList.toggle("show-log",log);
   for(const [button,on] of [[logButton,log],[performanceButton,visible&&!log]]){
     button.classList.toggle("active",on);
     if(on)button.setAttribute("aria-current","page");else button.removeAttribute("aria-current");
   }
 }
 function select(i){
   index=i;buttons.forEach((v,k)=>v.setAttribute("aria-pressed",String(k===i)));
   navigation();
   panes.forEach((v,k)=>v.hidden=k!==i);activity(visible&&i===4);render();
   if(visible){
     const u=new URL(location.href);
     u.searchParams.set("view","performance");
     u.searchParams.set("tab",["monitor","benchmarks","diagnostics","npu","api"][i]);
     window.history.replaceState(null,"",u);
   }
 }
 buttons.forEach((b,i)=>b.onclick=()=>select(i));
 logButton.onclick=()=>{index=4;setView("performance")};
 el("config").onclick=()=>{setView("server");$("tuning").open=true;el("size").focus()};
 el("results-link").onclick=()=>{setView("performance");select(1);buttons[1].focus()};
 function render(){
   if(!data)return;
   const s=state(),m=s.metrics||{},active=s.running?.settings||{},v=values();
   const {ram,series,job,rows}=data,hw=series.at(-1)||{};
   const ctx=s.props?.default_generation_settings?.n_ctx||active.context;
   const busy=m.requests_processing||m.requests_deferred;
   const history=job.history.slice().reverse();
   const synthetic=new Set([...history.filter(h=>h.model===s.model_name).flatMap(h=>h.rows),...(job.rows||[])].map(x=>x.prompt+"/"+x.generated));
   const isTest=x=>synthetic.has(x.prompt_tokens+"/"+x.generated_tokens);
   const usage=rows.filter(x=>!isTest(x)),real=usage.at(-1)||{};
   const currentBudget=active.cache_ram_off?"off":active.cache_ram_gib?String(active.cache_ram_gib*2**30):"auto";
   const unsafe=(job.failures||[]).some(f=>f.model===s.model_name&&f.mode===active.speculative&&f.context===ctx&&f.cache===currentBudget&&f.vision===!!active.mmproj);
   const info=hybrid(),preset=info.presets.find(p=>p.model===s.model_name);
   put("info",data.pid?[index===4?"":preset?.name||s.model_name,ctx?fmt(ctx)+" "+t("tokens"):""].filter(Boolean).join(" · "):t("Server stopped"));
   el("export").disabled=false;
   if(visible && index===0){
    const live=data.state==="ready"&&m.requests_processing>0;
    const cards=[[live&&m.live_prefill_tps?"Live prefill":"Last prefill",fmt((live&&m.live_prefill_tps)||real.prefill_tps||m.prefill_tps||null," tk/s")],
      [live&&m.live_generation_tps?"Live generation":"Last generation",fmt((live&&m.live_generation_tps)||real.decode_tps||m.generation_tps||null," tk/s")],
      ["Time to first token",fmt(real.ttft_ms/1000," s")],["Cache reuse",fmt(real.reuse,"%")]];
    facts(el("cards"),cards);
    resources(data);
    facts(el("sys"),[["CPU",fmt(hw.cpu,"%")],["GPU memory",fmt(hw.dedicated," GiB")],["Shared memory",fmt(hw.shared," GiB")],
      ["Disk read",fmt(hw.read," MiB/s")],["Disk write",fmt(hw.write," MiB/s")],["Pages in",fmt(hw.pages,"/s")],
      ["Prompt tokens",fmt(m.prompt_tokens_total)],["Generated tokens",fmt(m.generated_tokens_total)],
      ["Processing",fmt(m.requests_processing)],["Queued",fmt(m.requests_deferred)],["Draft acceptance",fmt(real.acceptance_pct,"%")],
      ["Cache in use",fmt(real.cache_global_ledger_bytes/2**30," GiB")],["N-gram hits",fmt(real.ngram_cache_hits)],["N-gram reads",fmt(real.ngram_disk_reads)]].filter(([,v])=>v!=="—"));
    put("sensors",data.sensors.map(x=>x.Name+" "+fmt(x.Value,x.SensorType==="Power"?" W":" °C")).join("  ·  "));
    table("live",["Time","Type","Input","Reuse","Queue (ms)","TTFT (ms)","Prefill (tk/s)","Decode (tk/s)","Output"],rows.slice().reverse().map(x=>[x.at,isTest(x)?t("Test"):"API",fmt(x.prompt_tokens),fmt(x.reuse,"%"),fmt(x.queue_ms),fmt(x.ttft_ms),fmt(x.prefill_tps),fmt(x.decode_tps),fmt(x.generated_tokens)]));
   }
   if(visible && index===1){
    const recent=history[0];
    el("result").hidden=!job.rows?.length&&!recent;
    $("pf-latest").hidden=el("result").hidden;
    table("result",["Phase","Input","Reuse","TTFT (ms)","Prefill (tk/s)","Decode (tk/s)","Free RAM"],(job.rows?.length?job.rows:recent?.rows||[]).map(x=>[t(phase(x.phase)),fmt(x.prompt),fmt(x.reuse,"%"),fmt(x.ttft),fmt(x.prefill),fmt(x.decode),fmt(x.available," GiB")]));
    const other=recent&&history.find(h=>h.model===recent.model&&h.target===recent.target&&h.context===recent.context&&h.mode===recent.mode&&h.vision===recent.vision&&h.cache!==recent.cache);
    put("comparison",other?t("Warm TTFT at {size}K",{size:recent.target/1024})+" · "+cache(other.cache)+" "+fmt(other.rows[1].ttft," ms")+" / "+cache(recent.cache)+" "+fmt(recent.rows[1].ttft," ms"):"");
    table("history",["Date","Test","Cache","Cold TTFT","Warm TTFT","Reuse","Input","Context","Draft","Model"],history.map(h=>[h.at.replace("T"," "),h.target/1024+"K",cache(h.cache),fmt(h.rows[0].ttft," ms"),fmt(h.rows[1].ttft," ms"),fmt(h.rows[1].reuse,"%"),fmt(h.rows[0].prompt),fmt(h.context),h.mode,h.model]));
   }
   if(!visible && $("tuning").open){
    const blocked=data.state!=="ready"?t("Start the server first."):busy?t("Server busy."):+el("size").value>ctx?t("Test exceeds the active context."):"";
    el("run").disabled=!!blocked||job.active;el("run").hidden=!!job.active;el("stop").hidden=!job.active;el("stop").disabled=!job.active;
    put("progress",actionError||(job.active?t(phase(job.stage.replace(/^Passaggio (\d)\/2 · (.*)/,"$2")))+" · "+Math.floor(Date.now()/1000-job.since)+" s":(job.error?t(job.error):"")||blocked||(unsafe?t("Previous GPU error. Check diagnostics."):"")));
    const model=v.served_model_name,peak=+el("peak").value||(model===s.model_name?Math.max(0,...usage.map(x=>x.prompt_tokens)):0);
    const context=[131072,196608,262144].find(n=>n>=peak+8192)||262144;
    const excluded=(job.failures||[]).filter(f=>f.model===model&&f.mode===v.speculative&&f.context===context&&f.vision===!!v.mmproj);
    const runs=history.filter(h=>!excluded.some(f=>f.cache===h.cache)&&h.model===model&&h.mode===v.speculative&&h.vision===!!v.mmproj&&h.context===context&&h.target>=Math.min(peak,262144)&&h.target>=102400&&h.rows[1].available>=3&&["auto",String(8*2**30)].includes(h.cache));
    const target=Math.min(...runs.map(h=>h.target)),comparable=runs.filter(h=>h.target===target);
    const scores=[...new Set(comparable.map(h=>h.cache))].map(cache=>{
      const times=comparable.filter(h=>h.cache===cache).map(h=>h.rows[1].ttft).sort((a,b)=>a-b);
      return {cache,ttft:(times[Math.floor(times.length/2)]+times[Math.floor((times.length-1)/2)])/2};
    }).sort((a,b)=>a.ttft-b.ttft);
    const best=scores[0],automatic=scores.find(x=>x.cache==="auto");
    const faster=automatic&&best&&best.ttft<automatic.ttft*.9;
    const valid=!excluded.some(f=>f.cache==="auto")&&peak>0&&v.model_family==="qwen4_35b_a3b"&&peak<262144;
    const size=faster&&best.cache!=="auto"&&(ram.avail>=4||active.cache_ram_gib===8)?8:0;
    patch={context,sessions:1,cache_ram_off:false,cache_ram_gib:size};
    const changed=Object.keys(patch).some(k=>v[k]!==patch[k]);
    put("plan",valid?(changed?t("Reserved headroom · {count} tokens",{count:fmt(context-peak)}):t("Settings match this workload.")):
      v.model_family!=="qwen4_35b_a3b"?t("Available for Qwen4 35B."):!peak?t("Choose a peak input size."):t("No safe configuration for this workload."));
    el("diff").hidden=!(valid&&changed);
    if(valid&&changed)table("diff",["Parameter","Current","Proposed"],[["Context",fmt(v.context),fmt(context)],["Sessions",v.sessions,1],["RAM cache",v.cache_ram_off?t("Off"):v.cache_ram_gib?v.cache_ram_gib+" GiB":t("Auto"),size?size+" GiB":t("Auto")]].filter(row=>row[1]!==row[2]).map(([k,a,b])=>[t(k),a,b]));
    put("basis",valid&&changed?(best?t("Median warm TTFT")+" · "+scores.map(x=>cache(x.cache)+" "+fmt(x.ttft," ms")).join(" · "):t("Estimate based on the input size.")):"");
    el("apply").disabled=!valid||job.active||!changed;
   }
   if(visible && index===2){
    const h=info.chat,phases=h.stages||{};
    const fields=[["Process ID",data.pid],["Build",s.props?.build_info?.split(" (")[0]],["Free disk",fmt(data.disk," GiB")],
      ["Cache allocation",fmt(data.grant," GiB")],["Memory per session",fmt(data.session," GiB")],
      ["Vision",s.props?.modalities?.vision==null?"—":s.props.modalities.vision?t("On"):t("Off")],["Active budget",fmt(info.budget?.limit)],
      ["Prefix restored",fmt(+data.lookup?.selected_tokens)],["Recomputed tokens",fmt(+data.lookup?.unretained_tokens)]];
    if(h.stage&&h.stage!=="gpu")for(const stage of h.stage.split("_"))fields.push([stage==="dflash"?"DFlash2 FC":stage==="prefill"?"Prefill":"Vision projection",phases[stage]==="npu"?"NPU":phases[stage]==="fallback"?"GPU":t("Pending")]);
    facts(el("identity"),fields);
    const warnings=[];
    if(ram.avail<3)warnings.push(t("Low available memory."));
    if(unsafe)warnings.push(t("Previous GPU error for this configuration."));
    if(data.refused)warnings.push(t("Cache snapshots declined · {count}",{count:data.refused}));
    if(real.prompt_tokens>ctx*.95)warnings.push(t("Context over 95% full."));
    if(real.prompt_tokens>=100000&&real.reuse<80)warnings.push(t("Cache reuse below 80%."));
    if(data.cache_warning)warnings.push(data.cache_warning);
    el("check").replaceChildren(...warnings.map(value=>{const li=document.createElement("li");li.textContent=value;li.className="warning";return li}));
    const failures=(job.failures||[]).slice(-5).reverse().map(f=>[f.at.replace("T"," "),f.model,f.target/1024+"K",cache(f.cache),f.error].join(" · "));
    put("log",[...data.errors,...failures].join("\n")||t("No recent errors."));
   }
   if(visible && index===3){
     const idx=info.index,totals=idx.search_stats||{},stats=idx.retrieval||{};
     const date=(at,short=false)=>new Date(at*1000).toLocaleTimeString(locale(),{hour12:false,hour:"2-digit",minute:"2-digit",...(!short?{second:"2-digit"}:{})});
     const remote=idx.remote||{},c=remote.counts||{};
     const labels={tool:"Model tool",guard:"Required check",prefetch:"Automatic",legacy:"Unclassified",index:"Indexing"};
     const searches=(c.tool||0)+(c.guard||0)+(c.prefetch||0)+(c.legacy||0);
     facts(el("remote-counts"),[["Remote searches",fmt(searches)],["Model tool",fmt(c.tool||0)],["Required check",fmt(c.guard||0)],["Automatic",fmt(c.prefetch||0)]]);
     facts(el("remote-detail"),[["Indexing",fmt(c.index||0)],["Unclassified",fmt(c.legacy||0)],["Failed calls",fmt(c.error||0)]]);
     table("remote-table",["Time","Client IP","Trigger","Inputs","Duration","Status"],(remote.recent||[]).map(r=>[date(r.at),r.client,t(labels[r.kind]),fmt(r.inputs),fmt(r.ms," ms"),r.ok?"OK":t("Failed")]));
     const count=totals.npu||0;
     put("since",stats.started?t("Since {time}",{time:date(stats.started)}):"");
     facts(el("search-metrics"),[["NPU searches",fmt(count)],["Median NPU latency",fmt(stats.median_ms," ms")],["NPU latency · p95",count>=20?fmt(stats.p95_ms," ms"):"—"],["With results",fmt(stats.result_pct,"%")]]);
     facts($("x3-counts"),[["Model requests",fmt(totals.tool)],["Automatic",fmt(totals.prefetch)],["Manual",fmt(totals.manual??0)],["Text only",fmt(totals.fts5)],["Cache hits",fmt(totals.cache)],["Excerpts returned",fmt(stats.hits)]]);
     const scope=[t("Result rate and excerpts exclude cache hits."),count<20?t("p95 appears after 20 NPU searches."):""].filter(Boolean).join(" ");
     put("scope",scope+(count>2048?" "+t("Latency uses the latest 2,048 NPU searches."):""));
     const methods={npu:"NPU + FAISS",fts5:"FTS5",cache:t("Cache")};
     const draw=(id,series,methods)=>{
       const holder=el(id),keys=Object.keys(methods);
       const sum=row=>keys.reduce((n,k)=>n+row[k],0);
       const key=JSON.stringify([locale(),series]);
       if(holder.dataset.key!==key){
         const end=Math.max(1,...series.map(p=>sum(p)));
         const column=(row,i)=>{
           const col=document.createElement("div"),bar=document.createElement("div"),txt=document.createElement("span");
           col.className="activity-col";bar.className="activity-bar";
           const total=sum(row);
           col.title=date(row.at,true)+" · "+Object.entries(methods).map(([k,label])=>label+" "+row[k]).join(" · ");
           col.setAttribute("aria-label",col.title);col.setAttribute("role","img");
           const value=document.createElement("strong");
           value.textContent=total?fmt(total):"";
           bar.append(value);
           for(const k of keys.slice().reverse()){
             if(!row[k])continue;
             const block=document.createElement("span");
             block.className="bar-"+k;
             block.style.height=(104*row[k]/end)+"px";
             bar.append(block);
           }
           txt.textContent=date(row.at,true);txt.className="bar-time"+(i%7===0?" anchor":"");
           col.append(bar,txt);return col;
         };
         holder.replaceChildren(...series.map(column));
         el(id+"-legend").replaceChildren(...Object.entries(methods).map(([k,label])=>{
           const item=document.createElement("span"),swatch=document.createElement("i");
           swatch.className="bar-"+k;
           item.append(swatch,document.createTextNode(label));return item;
         }));
         holder.dataset.key=key;
       }
     };
     draw("activity",stats.series||[],methods);
     if(!el("remote-activity")){
       const title=document.createElement("h3"),plot=document.createElement("div"),legend=document.createElement("div");
       title.id="pf-remote-title";plot.id="pf-remote-activity";legend.id="pf-remote-activity-legend";
       el("remote-table").before(title,plot,legend);
     }
     put("remote-title",t("Remote searches per minute"));
     // Older servers only expose the last 32 calls, including indexing.
     const buckets=new Map((stats.series||[]).map(({at})=>[at,{at,tool:0,guard:0,prefetch:0,legacy:0}]));
     for(const r of remote.recent||[]){
       const row=buckets.get(Math.floor(r.at/60)*60);
       if(row && r.ok && ["tool","guard","prefetch","legacy"].includes(r.kind))row[r.kind]++;
     }
     draw("remote-activity",remote.series||Array.from(buckets.values()),{
       tool:t(labels.tool),guard:t(labels.guard),prefetch:t(labels.prefetch),legacy:t(labels.legacy)
     });
     table("retrieval",["Time","Trigger","Source","Results","Duration"],(stats.recent||[]).map(r=>[date(r.at),t(r.kind==="tool"?"Model":r.kind==="manual"?"Manual":"Automatic"),methods[r.source],fmt(r.hits),fmt(r.ms," ms")]));
   }
 }
 async function refresh(){
   if((!visible&&!$("tuning").open)||pending||document.hidden||visible&&index===4)return;
   pending=true;
   try{const next=await api("performance");await resourceHistory(next);data=next;render();put("error","")}
   catch(e){put(visible?"error":"progress",e.message)}finally{pending=false}
 }
 async function run(path,body){
   actionError="";el("run").disabled=true;
   try{await api("performance/"+path,body)}catch(e){actionError=e.message}
   finally{await refresh()}
 }
 el("run").onclick=()=>run("test",{target:+el("size").value});
 el("stop").onclick=()=>run("cancel",{});
 el("size").onchange=el("peak").onchange=render;
 el("apply").onclick=()=>apply(patch);
 $("tuning").ontoggle=()=>{if($("tuning").open)refresh()};
 window.addEventListener("gufo-launch-settings",()=>{if(!visible&&$("tuning").open)render()});
 el("export").onclick=()=>{
   if(!data)return;
   const a=document.createElement("a"),{errors,...safe}=data;
   const {error,...summary}=safe.job;safe.job=summary;
   const {search_stats,retrieval,remote}=hybrid().index;safe.search={counts:search_stats,...retrieval,remote};
   a.href=URL.createObjectURL(new Blob([JSON.stringify(safe,null,2)],{type:"application/json"}));
   a.download="gufo-performance.json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
 };
 setInterval(refresh,2000);
 const initial=new URLSearchParams(location.search);
 if(initial.get("view")==="performance"){
   const tab=["monitor","benchmarks","diagnostics","npu","api"].indexOf(initial.get("tab"));
   if(tab>=0)select(tab);
 }
 return {diagnostics:()=>select(2),benchmarks:()=>select(1),show(on){
   visible=on;navigation();
   if(!visible)activity(false);
   if(on){select(index);refresh()}
   else if(new URLSearchParams(location.search).get("view")==="performance"){
     const u=new URL(location.href);u.searchParams.delete("view");u.searchParams.delete("tab");
     window.history.replaceState(null,"",u);
   }
 },redraw:render};
}
