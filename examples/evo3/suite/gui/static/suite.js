import {$,api,notice} from "./api.js";
import {locale} from "./i18n.js";

const tr=(it,en)=>locale()==="it"?it:en;
const put=(id,value)=>{$(id).textContent=value};
const gb=n=>n>0&&n<1e8?(n/1e6).toFixed(1)+" MB":(n/1e9).toLocaleString(locale(),{maximumFractionDigits:2})+" GB";
function el(tag,value,cls){
 const node=document.createElement(tag);
 if(cls)node.className=cls;
 node.textContent=value;
 return node;
}
function button(label,fn,disabled=false,cls=""){
 const b=el("button",label,cls);
 b.type="button";b.onclick=fn;b.disabled=disabled;
 return b;
}
function facts(id,pairs){
 $(id).replaceChildren(...pairs.map(([label,value])=>{
  const item=el("div",label);item.append(el("strong",value));return item;
 }));
}
export function createDashboard(setView,presets,benchmarks){
 const bank=$("suite-bank"),client=$("suite-opencode");
 if(document.querySelector('meta[name="gufo-token"]').content==="lan"){
  bank.hidden=false;
  bank.onclick=()=>window.open("http://"+location.hostname+":51551/banco/","_blank","noopener");
  return null;
 }
 let view="launcher",refreshing=false,task=false,latest=null,expanded="",signature="";
 function labels(){
  put("nav-models",tr("Gestione modelli","Manage models"));
  put("nav-lan",tr("Configurazione LAN","LAN settings"));
  put("nav-updates",tr("Aggiornamenti","Updates"));
  put("library-title",tr("Gestione modelli","Manage models"));
  put("lib-scan",tr("Rileva modelli locali","Scan local models"));
  put("lib-pause",tr("Pausa download","Pause download"));
  put("library-intro",tr("Gufo dà priorità alla libreria locale e rileva anche LM Studio. Apri un modello per vedere componenti, template e prestazioni.","Gufo prefers its own library and also scans LM Studio. Expand a model for components, templates and benchmarks."));
  put("lan-title",tr("Configurazione LAN","LAN settings"));
  put("lan-heading",tr("Abbinamento e firewall","Pairing and firewall"));
  put("lan-how",tr("Per cambiare indirizzo o abbinamento, attendi la fine delle richieste. Scegli Server → Ferma server, poi esegui il comando in PowerShell.","Wait for requests to finish. Choose Server → Stop server, then run this command in PowerShell to change the address or pairing."));
  put("lan-privacy",tr("Scegli prima l’IP di questo PC, poi quello del client. Condividi solo Gufo-pair.json con il client autorizzato. Riavvia Gufo dopo la configurazione.","Select this PC’s IP first, then the client IP. Share only Gufo-pair.json with the approved client. Restart Gufo when finished."));
  put("lan-configure",tr("Configura LAN","Configure LAN"));
  put("lan-copy",tr("Copia comando PowerShell","Copy PowerShell command"));
  put("updates-title",tr("Aggiornamenti","Updates"));
  put("update-explainer",tr("La verifica confronta i file del catalogo con Hugging Face e la versione della Suite con GitHub. Le modifiche a monte richiedono una verifica di compatibilità prima dell’installazione.","Checks the catalog against Hugging Face and the Suite against GitHub. Changed files require compatibility testing before installation."));
 }
 function updateLabel(v){
  return ({same:tr("File invariati","Files unchanged"),changed:tr("File modificati · da validare","Changed · review required"),unknown:tr("Verifica incompleta","Check incomplete")})[v]||tr("Da verificare","Not checked");
 }
 function details(m,s){
  const area=el("div","","model-info"),b=m.benchmark;
  const lines=[
    [tr("Origine","Source"),m.sources.join(" + ")||"Hugging Face"],
    [tr("File in Gufo","Gufo files"),gb(m.local)],
    [tr("Librerie esterne","External libraries"),gb(m.external)],
    ["Template",m.templates.join(", ")||"—"],
    [tr("Aggiornamenti","Updates"),updateLabel(s.updates.models?.[m.key])]
  ];
  for(const part of m.parts){
    const src=part.source==="External"?tr("Esterno","External"):part.source;
    lines.push([part.kind,src+" · "+gb(part.size)+(part.exclusive?"":tr(" · protetto"," · protected"))]);
  }
  if(b){
   const last=b.rows.at(-1),first=b.rows[0];
   lines.push(["Benchmark",b.at.replace("T"," ")+" · "+b.target+" token"],
    ["Prefill",first.prefill!=null?first.prefill+" tk/s":"—"],
    [tr("Generazione","Generation"),last.decode!=null?last.decode+" tk/s":"—"],
    [tr("Primo token","First token"),first.ttft!=null?first.ttft+" ms":"—"]);
  }else lines.push(["Benchmark",tr("Nessuna misura","No measurements")]);
  const dl=el("dl","");
  for(const [k,v] of lines)dl.append(el("dt",k),el("dd",v));
  area.append(dl);
  const actions=el("div","","lib-head");
  if(m.id){
   const active=m.api_ids.includes(s.running);
   actions.append(button(active?tr("Esegui benchmark","Run benchmark"):tr("Storico benchmark","Benchmark history"),async()=>{
    if(!active)return benchmarks();
    if(!confirm(tr("Eseguire due passaggi a 4.096 token sul modello attivo?","Run two 4,096-token passes on the active model?")))return;
    try{await api("performance/test",{target:4096});benchmarks()}catch(e){put("lib-status",e.message)}
   },s.measuring||s.busy));
   if(!active)area.append(el("p",tr("Avvia il modello dal Launcher per eseguire il benchmark.","Start this model in Launcher to benchmark it."),"hint"));
  }
  if(m.reclaim>0){
   actions.append(button(tr("Rimuovi da Gufo · ","Remove from Gufo · ")+gb(m.reclaim),()=>run("remove",m),!s.idle||s.busy||!!task,"lib-remove"));
  }else if(m.id)area.append(el("p",tr("File esterni o condivisi protetti.","External or shared files are protected."),"hint"));
  area.append(actions);
  return area;
 }
 function library(s){
  const pending=!!(s.busy||task),blocked=!s.idle||pending;
  const item=s.items.find(m=>m.key===s.current),download=s.download;
  const label=s.current==="embedding"?"EmbeddingGemma 2":item?.name||"";
  const progress=download?" · "+gb(download.bytes)+" / "+gb(download.total):"";
  const space=s.storage;
  facts("lib-space",[[tr("Disponibili","Installed"),s.models+" / "+s.items.length],
   [tr("Pesi Gufo","Gufo weights"),gb(space.weights)],["EmbeddingGemma",gb(space.embedding)],
   [tr("Download parziali","Partial downloads"),gb(space.partial)],[tr("Spazio libero","Free space"),gb(space.free)]]);
  put("lib-status",s.error||(pending?(download?tr("Download","Downloading"):tr("Preparazione","Preparing"))+" "+label+progress:
    s.paused?tr("Download in pausa. Seleziona Riprendi.","Download paused. Choose Resume."):
    !s.idle?tr("Per installare o rimuovere scegli Ferma modello nel Launcher.","Choose Stop model before installing or removing files."):""));
  $("lib-progress").hidden=$("lib-pause").hidden=!download;
  $("lib-pause").disabled=!download;
  if(download)$("lib-progress").value=100*download.bytes/download.total;
  $("lib-scan").disabled=blocked;
  $("lib-embedding").disabled=blocked||s.embedding;
  put("lib-embedding",s.embedding?tr("Pronto","Ready"):s.paused==="embedding"?tr("Riprendi","Resume"):tr("Installa","Install"));
  put("lib-search",tr("Ricerca NPU · 1,53 GB","NPU search · 1.53 GB"));
  const sig=JSON.stringify([locale(),s.items,s.idle,s.running,s.measuring,pending,s.paused,s.updates.at,expanded],(k,v)=>k==="partial"?!!v:v);
  if(sig===signature)return;
  signature=sig;
  $("model-list").replaceChildren(...s.items.map(m=>{
    const row=el("div","","lib-row");
    const info=button("",()=>{expanded=expanded===m.key?"":m.key;library(latest||s);$("lib-"+m.key).focus()} ,false,"model-toggle");
    info.id="lib-"+m.key;
    info.setAttribute("aria-expanded",String(expanded===m.key));
    const cap=[m.vision?"Vision":tr("Solo testo","Text only"),m.draft?"DFlash2":"","NPU Prefill",m.conversion?tr("Conversione locale","Local conversion"):"",m.templates.length+" template"].filter(Boolean);
    info.append(el("strong",m.name),el("small",cap.join(" · ")));
    const status=m.ready?(m.api_ids.includes(s.running)?tr("In uso","In use"):tr("Pronto","Ready")):m.id?tr("Incompleto","Incomplete"):tr("Fino a ","Up to ")+gb(m.size);
    const action=m.ready?tr("Seleziona","Select"):m.partial||s.paused===m.key?tr("Riprendi","Resume"):m.id?tr("Completa","Complete"):tr("Installa","Install");
    const b=button(action,async()=>{
      if(m.ready){if(await presets.choose(m.id))setView("launcher")}
      else run(m.key,m);
    },m.ready?pending:blocked,m.ready?"quiet":"primary");
    row.append(info,el("span",status,m.ready?"lib-ready":"lib-size"),b);
    if(expanded===m.key)row.append(details(m,s));
    return row;
  }));
 }
 function render(s){
   if(view==="models")library(s);
   if(view==="lan")facts("lan-info",[[tr("Servizio","Service"),s.lan.online?"HTTPS":tr("Inattivo","Inactive")],["IPv4",s.lan.host||"—"],["TCP",s.lan.port]]);
   if(view==="updates"){
     const u=s.updates;
     $("lib-check").disabled=s.checking;
     put("lib-check",s.checking?tr("Verifica…","Checking…"):tr("Verifica ora","Check now"));
     put("update-status","Gufo "+s.version+" · "+(u.at?new Date(u.at*1000).toLocaleString(locale()):tr("Mai verificato","Not checked yet")));
     const entries=[["Gufo Suite",u.latest?(u.newer?tr("Disponibile ","Available "):tr("Ultima release ","Latest release "))+u.latest:updateLabel(u.at?"unknown":null)],...s.items.map(m=>[m.name,updateLabel(u.models?.[m.key])])];
     $("update-list").replaceChildren(...entries.map(([a,b])=>{const row=el("div","","lib-head");row.append(el("strong",a),el("span",b));return row}));
   }
 }
 async function refresh(){
  if(refreshing)return;
  refreshing=true;
  try{
   const s=await api("suite");
   bank.hidden=!s.bench;client.hidden=!s.desktop;
   if(s.release)$("nav-setup").hidden=true;
   latest=s;render(s);
   if(task===true&&!s.busy){
    task=false;signature="";
    if(!s.error&&!s.paused){
     if(!presets.dirty()){location.href=location.pathname+"?view=models";return}
     put("lib-status",tr("Salva le modifiche e aggiorna la pagina.","Save edits and reload."));
     return;
    }
    library(s);
   }
  }catch(e){put(view==="updates"?"update-status":"lib-status",e.message)}
  finally{refreshing=false}
 }
 async function run(action,m){
   if(task)return;
   if(presets.dirty()){put("lib-status",tr("Salva le modifiche al template prima di procedere.","Save template changes first."));return}
   if(action==="remove"){
    if(!confirm(m.name+"\n"+tr("Eliminare definitivamente solo i componenti esclusivi di Gufo? Template e file esterni resteranno disponibili. ","Permanently remove only Gufo-exclusive files? Templates and external files will be kept. ")+gb(m.reclaim)))return;
   }else if(m||action==="embedding"){
    const label=m?.name||"EmbeddingGemma 2";
    const amount=m?(m.size/1e9).toFixed(1):"1.53";
    const space=m?.conversion?tr(" Per la conversione possono servire 175 GB liberi."," Conversion may require 175 GB of free space."):"";
    if(!confirm(label+"\n"+tr("Utilizzare i file locali e scaricare i componenti mancanti? Massimo ","Reuse local files and download missing assets? Up to ")+amount+" GB."+space))return;
   }
   task="sending";if(latest)library(latest);
   try{await api("suite",action==="remove"?{action,key:m.key,confirmed:m.key}:{action});task=true;await refresh()}
   catch(e){task=false;signature="";if(latest)library(latest);put("lib-status",e.message)}
 }
 $("lib-scan").onclick=()=>run("scan");
 $("lib-embedding").onclick=()=>run("embedding");
 $("lib-pause").onclick=async()=>{try{await api("suite",{action:"pause"});await refresh()}catch(e){put("lib-status",e.message)}};
 $("lib-check").onclick=async()=>{try{await api("suite",{action:"updates"});await refresh()}catch(e){put("update-status",e.message)}};
 $("lan-configure").onclick=async()=>{
  if(presets.dirty()||!latest?.idle||latest.busy){
    put("lan-how",tr("Salva le modifiche, ferma il modello e attendi la fine delle operazioni.","Save edits, stop the model and wait for jobs to finish."));
    return;
  }
  if(!confirm(tr("Chiudere il server e aprire la configurazione LAN su questo PC?","Close the server and open LAN setup on this PC?")))return;
  try{
    await api("exit",{configure_lan:true});
    put("lan-how",tr("Completa la configurazione e riapri Gufo.","Complete setup and reopen Gufo."));
  }catch(e){put("lan-how",e.message)}
 };
 $("lan-copy").onclick=async()=>{
  const cmd='& "$env:LOCALAPPDATA\\Gufo Suite\\Server.cmd"';
  try{await navigator.clipboard.writeText(cmd);put("lan-copy",tr("Copiato","Copied"))}catch{$("lan-how").textContent=cmd}
 };
 for(const [node,action] of [[bank,"bank"],[client,"opencode"]])node.onclick=()=>api("suite",{action}).catch(e=>notice(e.message));
 for(const name of ["models","lan","updates"]){
   $("nav-"+name).hidden=false;
   $("nav-"+name).onclick=()=>{$("server-menu").open=false;setView(name)};
 }
 labels();refresh();
 window.addEventListener("gufo-language-change",()=>{labels();signature="";if(latest)render(latest)});
 setInterval(()=>{if(!document.hidden&&(["models","updates","lan"].includes(view)||task))refresh()},1800);
 return {show(next){view=next;if(latest)render(latest);if(["models","updates","lan"].includes(next))refresh()}};
}
