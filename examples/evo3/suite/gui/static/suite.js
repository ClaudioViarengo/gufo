import {$,api,notice} from "./api.js";
import {t} from "./i18n.js";

const box=$("suite-dialog"),bank=$("suite-bank"),client=$("suite-opencode"),manage=$("suite-manage");
const remote=document.querySelector('meta[name="gufo-token"]').content==="lan";
let loading=false,timer;
async function refresh(){
  clearTimeout(timer);
  const state=await api("suite");
  bank.hidden=!state.bench;
  client.hidden=!state.desktop;
  manage.hidden=!state.release;
  if(state.release)$("nav-setup").hidden=true;
  const note=state.desktop?"":" · "+t("Install OpenCode Desktop to run coding tests.");
  $("suite-info").textContent=state.busy?t("Preparing files…"):
    t("Local models")+" · "+state.models+" / NPU · "+t(state.embedding?"Ready":"Off")+note;
  $("suite-error").textContent=state.error||"";
  for(const node of box.querySelectorAll("[data-suite]")){
    node.disabled=state.busy||(node.dataset.suite==="embedding"&&state.embedding);
  }
  if(state.busy){loading=true;timer=setTimeout(()=>refresh().catch(e=>notice(e.message)),1800)}
  else if(loading&&!state.error){location.reload();return}
  else loading=false;
  return state;
}
async function run(action){
 try{
   if(["standard","uncensored","embedding"].includes(action)&&!confirm(t(action==="embedding"?
     "Download the NPU search model (1.5 GB)?":"Download or convert this model? Allow up to 170 GB of free space for conversion.")))return;
   await api("suite",{action});
   if(["scan","standard","uncensored","embedding"].includes(action)){loading=true;await refresh()}
 }catch(e){if(box.open)$("suite-error").textContent=e.message;else notice(e.message)}
}
if(remote){
 bank.hidden=false;
 bank.onclick=()=>window.open("http://"+location.hostname+":51551/banco/","_blank","noopener");
}else{
 bank.onclick=()=>run("bank");
 client.onclick=()=>run("opencode");
 manage.onclick=()=>{box.showModal();refresh().catch(e=>notice(e.message))};
 $("suite-close").onclick=()=>box.close();
 for(const node of box.querySelectorAll("[data-suite]"))node.onclick=()=>run(node.dataset.suite);
 refresh().then(s=>{if(s?.release&&!s.models&&!location.search&&!box.open)box.showModal()}).catch(e=>notice(e.message));
}
