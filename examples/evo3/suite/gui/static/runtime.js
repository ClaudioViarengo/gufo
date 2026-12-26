import {text,rawText} from "./i18n.js";
import {$,api} from "./api.js";

export function createRuntime(onChange,adapters=null){
  let runtime={state:"stopped"},closed=false;
  function render(state){
    runtime=state;
    adapters?.onStatus(state);
    const generating=state.state==="ready"&&state.metrics?.requests_processing>0;
    const label=generating?"Generating":({ready:"Ready",loading:"Loading",stopping:"Stopping",stopped:"Stopped",failed:"Failed",disconnected:"Disconnected"}[state.state]||"Checking…");
    text($("status"),label);
    const active=state.pid!=null&&["loading","ready","stopping"].includes(state.state);
    const running=active?state.running:null;
    const bar=$("running-bar");
    if(bar){
      bar.dataset.live=active?"yes":"no";
      text($("running-phase"),label);
      rawText($("running-model"),active?(running?.model_label||state.model_name||"—"):"—");
      rawText($("running-template"),running?.preset_name||"—");
    }
    $("status").className="status "+state.state;
    const port=$("port").value||18080;
    const direct=state.base_url||"http://127.0.0.1:"+port;
    rawText($("api-url"),direct.replace(/\/v1\/?$/,"")+"/v1");
    const error=state.error||"";
    $("runtime-note").hidden=!error;
    text($("runtime-note"),error);
    const logs=$("logs");
    const value=(state.logs||[]).join("\n");
    if(logs.textContent!==value){
      const bottom=logs.scrollTop+logs.clientHeight>=logs.scrollHeight-32;
      if(value)rawText(logs,value);else text(logs,"No log entries.");
      if(bottom)logs.scrollTop=logs.scrollHeight;
    }
    onChange(state);
  }
  async function poll(){
    if(closed)return;
    try{const state=await api("status");if(!closed)render(state)}
    catch{if(!closed)render({...runtime,state:"disconnected",metrics:null,props:null,error:"Connection lost. Retrying…"})}
    if(!closed)setTimeout(poll,1000);
  }
  return {get state(){return runtime},render,poll,close(){
    closed=true;adapters?.close();render({state:"stopped"});
  }};
}
