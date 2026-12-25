const get=id=>document.getElementById(id);
const headers={'X-Gufo-Token':document.querySelector('meta[name=gufo-token]').content,'Content-Type':'application/json'};
async function api(mode){
 const r=await fetch('/api/turbo',{headers,cache:'no-store',...(mode?{method:'POST',body:JSON.stringify({mode})}:{})});
 if(!r.ok)throw Error('Impossibile aggiornare Turbo Brilliance');
 return r.json();
}
async function init(){
 const data=await api(), select=get('tb-mode'), msg=get('tb-msg');
 for(const [id,title] of [['auto','Auto · Coder in OpenCode'],['manual','Solo tag espliciti'],['disabled','Disattivato, ignora i tag'],...data.names.filter(n=>!['high','medium','low','off','xhigh'].includes(n)).map(n=>[n,n])])select.add(new Option(title,id));
 let saved=select.value=data.mode,prev='';
 function update(){
  const current=get('model').value.replaceAll('/','\\').toLowerCase();
  const ok=!!current&&(data.models||[data.model]).some(m=>current===m.replaceAll('/','\\').toLowerCase());
  select.parentElement.hidden=!ok;
  if(!ok){prev='';return}
  const level=get('think').value==='off'?'off':get('reasoning_effort').value;
  const name=select.value==='auto'?'coder':select.value;
  const tag=({off:'i',low:'0',xhigh:'x'})[level]||'';
  const state=[ok,level,name].join();
  if(state===prev)return;
  prev=state;
  msg.textContent=name==='disabled'?'Turbo Brilliance disattivato.':name==='manual'?'Usa un tag a inizio messaggio, ad esempio {REASON:xcoder}.':(level==='auto'?'high':level)+' · {REASON:'+tag+name+'}. Il livello richiesto dal client può prevalere sul preset.';
 }
 select.onchange=async()=>{
  select.disabled=true;
  try {saved=(await api(select.value)).mode;get('tb-save').textContent='Salvato · attivo dalla prossima richiesta'}
  catch(e){select.value=saved;get('tb-save').textContent=e.message}
  finally{select.disabled=false;prev='';update()}
 };
 update();setInterval(update,700);
}
init().catch(e=>{get('tb-msg').textContent=e.message});
