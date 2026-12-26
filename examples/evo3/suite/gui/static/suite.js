import {$,api,notice} from "./api.js";
import {locale} from "./i18n.js";

const tr=(it,en)=>locale()==="it"?it:en;
const put=(id,value)=>{$(id).textContent=value};
function element(tag,value,cls){
 const node=document.createElement(tag);
 if(cls)node.className=cls;
 node.textContent=value;
 return node;
}
export function createDashboard(setView,presets){
 const bank=$("suite-bank"),client=$("suite-opencode");
 if(document.querySelector('meta[name="gufo-token"]').content==="lan"){
  bank.hidden=false;
  bank.onclick=()=>window.open("http://"+location.hostname+":51551/banco/","_blank","noopener");
  return null;
 }
 let view="launcher",refreshing=false,task=false,latest=null;
 function labels(){
  put("library-title",tr("Modelli","Model library"));
  put("lib-scan",tr("Rileva modelli locali","Scan local models"));
  put("library-intro",tr("Gufo verifica prima i modelli locali e quelli di LM Studio. Le dimensioni indicano il download massimo.","Gufo checks local and LM Studio models first. Sizes show the maximum download."));
  $("lib-search").textContent=tr("Ricerca NPU · 1,53 GB","NPU search · 1.53 GB");
 }
 function library(s){
  const pending=!!(s.busy||task),blocked=!s.idle||pending;
  const item=s.items.find(m=>m.key===s.current);
  const label=s.current==="embedding"?"EmbeddingGemma 2":item?.name||"";
  const progress=s.download?(" · "+(s.download.bytes/1e9).toFixed(2)+" / "+(s.download.total/1e9).toFixed(2)+" GB"):"";
  put("lib-status",s.error||(pending?tr("Preparazione in corso… ","Preparing… ")+label+progress:!s.idle?
   tr("Per installare, scarica prima il modello dalla memoria nel menu del template.","To install, unload the running model from the preset menu first."):
   s.models+" "+tr("modelli disponibili","models available")));
  $("lib-scan").disabled=blocked;
  $("lib-status").classList.toggle("preparing",pending);
  $("lib-embedding").disabled=blocked||s.embedding;
  put("lib-embedding",s.embedding?tr("Pronto","Ready"):tr("Installa","Install"));
  $("model-list").replaceChildren(...s.items.map(m=>{
    const row=element("div","","lib-row");
    const info=element("div","");
    info.append(element("strong",m.name),element("small",[m.vision?"Vision":tr("Solo testo","Text only"),m.draft?"DFlash2":"",m.conversion?tr("Conversione locale","Local conversion"):""].filter(Boolean).join(" · ")));
    const status=m.ready?tr("Pronto","Ready"):m.id?tr("Da completare","Incomplete"):tr("Fino a ","Up to ")+(m.size/1e9).toLocaleString(locale(),{maximumFractionDigits:1})+" GB";
    const button=element("button",m.ready?tr("Seleziona","Select model"):m.id?tr("Completa","Complete"):tr("Installa","Install"),m.ready?"quiet":"primary");
    button.disabled=m.ready?pending:blocked;
    button.type="button";
    button.onclick=async()=>{
      if(m.ready){if(await presets.choose(m.id))setView("launcher")}
      else run(m.key,m);
    };
    row.append(info,element("span",status,m.ready?"lib-ready":"lib-size"),button);
    return row;
  }));
 }
 async function refresh(){
  if(refreshing)return;
  refreshing=true;
  try{
   const s=await api("suite");
   bank.hidden=!s.bench;client.hidden=!s.desktop;
   if(s.release)$("nav-setup").hidden=true;
   if(view==="models"&&JSON.stringify(latest)!==JSON.stringify(s))library(s);
   latest=s;
   if(task===true&&!s.busy){
    task=false;
    if(!s.error){
     if(!presets.dirty()){location.href=location.pathname+"?view=models";return}
     put("lib-status",tr("Preparazione completata. Salva le modifiche e aggiorna la pagina.","Preparation complete. Save edits and reload the page."));
     return;
    }
    library(s);
   }
  }catch(e){put("lib-status",e.message)}
  finally{refreshing=false}
 }
 async function run(action,m){
   if(task)return;
   if(presets.dirty()){put("lib-status",tr("Salva prima le modifiche al preset.","Save preset changes first."));return}
   if(m||action==="embedding"){
    const label=m?.name||"EmbeddingGemma 2";
    const amount=m?(m.size/1e9).toFixed(1):"1.53";
    const space=m?.conversion?tr(" Per la conversione possono servire 175 GB liberi."," Conversion may require 175 GB of free space."):"";
    if(!confirm(label+"\n"+tr("Riutilizzare i file locali e scaricare i componenti mancanti da Hugging Face? Massimo ","Reuse local files and download missing assets from Hugging Face? Up to ")+amount+" GB."+space))return;
   }
   task="sending";
   if(latest)library(latest);
   try{await api("suite",{action});task=true;latest=null;await refresh()}
   catch(e){task=false;if(latest)library(latest);put("lib-status",e.message)}
 }
 $("lib-scan").onclick=()=>run("scan");
 $("lib-embedding").onclick=()=>run("embedding");
 for(const [node,action] of [[bank,"bank"],[client,"opencode"]])node.onclick=()=>api("suite",{action}).catch(e=>notice(e.message));
 $("nav-models").hidden=false;
 $("nav-models").onclick=()=>setView("models");
 labels();refresh();
 window.addEventListener("gufo-language-change",()=>{labels();if(latest)library(latest)});
 setInterval(()=>{if(!document.hidden&&(view==="models"||task))refresh()},2000);
 return {
  show(next){
    view=next;
    if(next==="models"){if(latest)library(latest);refresh()}
  }
 };
}
