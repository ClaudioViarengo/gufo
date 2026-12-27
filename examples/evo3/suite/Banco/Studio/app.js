'use strict';
const $=id=>document.getElementById(id);
const esc=v=>String(v??'').replace(/[<>"'&]/g,c=>({'<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;','&':'&amp;'}[c]));
const int=v=>v==null?'—':Number(v).toLocaleString('it-IT');
const rate=v=>v==null?'—':v.toLocaleString('it-IT',{minimumFractionDigits:2,maximumFractionDigits:2});
const pages={queue:'Coda di test',create:'Nuova suite',results:'Risultati',projects:'Progetti React'};
const icons={queue:'M8 5h13M8 12h13M8 19h13M3 5h.2M3 12h.2M3 19h.2',create:'M12 5v14M5 12h14',results:'M3 4v17h18M8 17v-6m5 6V5m5 12V8',projects:'M3 6h7l2 3h9v11H3Z'};
const levels=['auto','minimal','low','medium','high','xhigh','max'];
const statuses={coda:'In coda',avvio:'Caricamento',attivo:'In esecuzione',arresto:'Arresto…',finito:'Concluso',archivio:'Archivio',fermato:'Fermato',pronto:'Pronto',errore:'Errore'};
const busy=j=>['attivo','avvio','arresto'].includes(j.state);
const pending=j=>busy(j)||['coda','pronto'].includes(j.state);
let s, tab='queue', chosen=new Set(), modelPrefs=new Map(),catalog='',promptList='',toastTimer,scope='recent',projectScope='recent',query='',fetching=false;
const job=id=>s.jobs.find(j=>j.id===id);
const status=j=>'<span class="chip '+j.state+'">'+(j.exit==='loop'?'Fermato · ciclo':statuses[j.state])+'</span>';
const productionId=id=>id?.replace(/^gufo-evox[23]\//,(s.gufoProvider||'gufo-evox3')+'/');
const engine=j=>{
 const label=j.engine==='Vulkan'?'Vulkan':j.model?.startsWith('gufo-evox2/')?'Gufo X2':j.model?.startsWith('gufo-evox3/')?'Gufo X3':'Gufo';
 return '<span class="engine '+(j.engine=='Vulkan'?'vulkan':'')+'">'+label+'</span>';
};
const effort=j=>j.sent==='n/a'?'N/D':esc(j.sent)+(j.level!==j.sent?' (da '+esc(j.level)+')':'');
const duration=j=>{
 if(!j.started)return '—';
 let seconds=Math.max(0,Math.floor(((j.end?Date.parse(j.end):Date.now())-Date.parse(j.started))/1000));
 return [Math.floor(seconds/3600),Math.floor(seconds/60)%60,seconds%60].map(n=>String(n).padStart(2,'0')).join(':');
};
function btn(label,action,id='',style='',disable=false){
 return '<button class="'+style+'" data-do="'+action+'" data-id="'+esc(id)+'" '+(disable?'disabled':'')+'>'+label+'</button>';
}
function opts(items,key){return items.map(v=>'<option value="'+esc(v)+'" '+(v===key?'selected':'')+'>'+esc(v==='auto'?'Auto':v)+'</option>').join('')}
function toast(text){$('toast').textContent=text;$('toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,5500)}
async function api(action,args={}){
 const r=await fetch('/api',{method:'POST',headers:{'Content-Type':'application/json','X-Studio':document.querySelector('meta[name=studio]').content},body:JSON.stringify({action,...args})});
 if(action==='csv' && r.ok)return r.blob();
 const val=await r.json();if(!r.ok)throw Error(val.error||'Servizio non disponibile');return val;
}
function openDialog(html){$('modalBody').innerHTML=html;if(!$('modal').open)$('modal').showModal()}
function confirmAction(title,text,label,fn,style='primary'){
 openDialog('<h2>'+esc(title)+'</h2><p>'+esc(text)+'</p><div class="row">'+btn('Annulla','close')+'<button class="'+style+'" id="ok">'+esc(label)+'</button></div>');
 $('ok').onclick=()=>{$('modal').close();safe(fn)};
}
async function safe(fn){try{await fn()}catch(err){if($('modal').open)$('modal').close();toast(err.message)}}
async function sync(force=false){
 if(fetching&&!force)return;
 fetching=true;
 try{s=await api('state');draw();$('service').innerHTML='<span class="dot"></span>Servizio attivo'}
 catch(err){$('service').textContent='Servizio disconnesso';$('alert').innerHTML='<p class="notice err">Connessione interrotta. Riapri il collegamento sul desktop.</p>';if(force)throw err}
 finally{fetching=false}
}
function go(next){tab=next;chosen.clear();window.scrollTo(0,0);draw()}
function draw(){
 if(!s)return;
 for(const p of Object.keys(pages))$(p).hidden=tab!==p;
 $('title').textContent=pages[tab];
 $('production').textContent='Locale · '+(s.gufoVersion||'Gufo');
 const waiting=s.jobs.filter(j=>j.state==='coda').length;
 $('nav').innerHTML=Object.keys(pages).map(p=>'<button class="'+(p===tab?'active':'')+'" data-do="go" data-id="'+p+'"><svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="'+icons[p]+'"/></svg>'+pages[p]+(p==='queue'?'<em>'+waiting+'</em>':'')+'</button>').join('');
 $('alert').innerHTML=[s.status,...s.warnings].filter(Boolean).map(w=>'<div class="notice err">'+esc(w)+'</div>').join('');
 $('external').innerHTML=tab==='queue'&&s.external?'<div class="notice row spread"><span class="fill"><b>Coda originale in esecuzione.</b> Passa alla gestione manuale per cambiare ordine o fermare le prove. La generazione in corso proseguirà.</span>'+btn('Gestisci la coda','takeover','','small')+'</div>':'';
 $('tools').innerHTML=tab==='queue'?(!s.external?btn(s.paused?'Riprendi coda':'Pausa dopo la prova',s.paused?'play':'pause')+btn('Ferma tutto','stopAll','','warn'):'')+btn('＋ Nuova suite','go','create','primary'):tab==='results'?btn('Report originale','report')+btn('Scarica CSV','csv','','primary'):tab==='projects'?btn('Apri selettore Python','suite'):'';
 if(tab==='queue')drawQueue();
 if(tab==='results')drawResults();
 if(tab==='projects')drawProjects();
 if(tab==='create')drawCreate();
}
function renderTable(id,headers,rows,empty,foot=''){
 const previous=$(id).querySelector('.scroll'), x=previous?.scrollLeft||0,y=previous?.scrollTop||0;
 $(id).innerHTML=rows.length?'<div class="scroll"><table><thead><tr>'+headers.map(t=>'<th>'+t+'</th>').join('')+'</tr></thead><tbody>'+rows.join('')+'</tbody></table></div>'+(foot?'<div class="footnote">'+esc(foot)+'</div>':''):'<p class="empty">'+esc(empty)+'</p>';
 const area=$(id).querySelector('.scroll');if(area){area.scrollLeft=x;area.scrollTop=y}
}
function selected(){return Array.from(chosen).map(job).filter(Boolean)}
const budgetText=(v)=>{
 if(!v||v.mode==='preset')return 'Da preset Gufo';
 if(v.mode==='fixed')return 'Fisso · '+int(v.base)+' token';
 return 'Adattivo · '+[1,2,4].map(f=>int(Math.max(1,Math.floor(v.base/f)))).join(' → ')+' token';
};
function readBudget(prefix='budget'){
 const mode=$(prefix+'Mode').value;
 const base=mode==='preset'?8192:$(prefix+'Base').valueAsNumber;
 if(!Number.isInteger(base)||base<1||base>2147483647)throw Error('Inserisci un budget intero positivo.');
 return {mode,base};
}
function budgetHint(){
 const mode=$('budgetMode').value;
 $('budgetInput').hidden=mode==='preset';
 try{
   $('budgetHint').textContent=(mode==='preset'?'Usa i valori salvati per ciascun modello.':budgetText(readBudget())+' per richiesta.')+
     (mode==='fixed'?'':' Con il budget adattivo, le ripetizioni riducono il limite e una modifica riuscita lo ripristina.')+
     ' Il limite di output resta invariato. Si applica solo a Gufo X3 con ragionamento attivo.';
 }catch(error){$('budgetHint').textContent=error.message}
}
$('budgetMode').onchange=budgetHint;
$('budgetBase').oninput=budgetHint;
budgetHint();
let liveFetching=false,latestLive=null;
function clockTime(t){return new Date(t*1000).toLocaleTimeString('it-IT',{hour12:false})}
function paintLive(){
 if(!s)return;
 const active=s.jobs.find(busy);
 const target=$(tab==='queue'?'live-readings':'result-live');
 if(!target||!['queue','results'].includes(tab))return;
 if(!active){target.replaceChildren();return}
 const snapshot=[active.live,latestLive].filter(x=>x?.id===active.id).sort((a,b)=>b.time-a.time)[0];
 const stale=snapshot&&Date.now()/1000-snapshot.time>5;
 const native=active.engine==='Gufo';
 const d=stale?null:snapshot?.device, g=snapshot?.guard, m=active.metrics||{};
 const stage=stale?'Telemetria in ritardo':active.state!=='attivo'?statuses[active.state]:
    d?.processing?(d.current?'Generazione':'Lettura del prompt'):d?'Attesa di OpenCode':
    native?'Connessione al motore':'Aggiornamento a fine risposta';
 const stat=(n,label)=>'<div><strong>'+n+'</strong><span>'+label+'</span></div>';
 const elapsed=g?Math.floor(g.idle_s/60)+' min '+String(g.idle_s%60).padStart(2,'0')+' s':'—';
 const last=g?.last_edit?clockTime(g.last_edit):'nessuna';
 const icon=g?.warning?'Attenzione · possibili ripetizioni':'Controllo cicli attivo';
 const now=(!stale&&snapshot)?' · '+clockTime(snapshot.time):'';
 const head='<div class="pulse-heading"><b>'+esc(active.name)+'</b><span>'+stage+now+' · '+duration(active)+'</span></div>';
 const device=native?'<div class="pulse-grid">'+
     stat(int(d?.generated),'Token del motore')+stat(int(d?.current),'Richiesta attiva')+
     stat(rate(d?.tps),'tk/s ora')+stat(int(d?.prompt),'Input elaborato')+
     stat(int(d?.cached),'Input da cache')+stat(int(d?.pending),'Richieste in attesa')+'</div>'+
     '<div class="pulse-note">Contatori Gufo del modello caricato, comprese compattazioni ed eventuali richieste parallele. Il totale include la richiesta in corso.</div>':'';
 const confirmed='<div class="confirmed"><b>OpenCode · risposte concluse</b><span>Output <b>'+int(m.output)+'</b></span><span>Ragionamento <b>'+int(m.reasoning)+'</b></span><span>Totale <b>'+int(m.total)+'</b></span><span>Media <b>'+rate(m.rate)+' tk/s</b></span><span>Compattazioni <b>'+int(m.compact)+'</b></span></div>';
 const guard=g?'<div class="guard-note '+(g.warning?'caution':'')+'"><b>'+icon+'</b> · Ultima modifica '+last+' · '+elapsed+' senza progressi · '+g.repeats+' ripetizioni su '+g.probes+' operazioni'+(g.last_tool?' · Ultimo strumento '+esc(g.last_tool):'')+
     (g.uncertain?' · Cartella non verificabile':g.warning?'<br>Arresto della sola prova dopo '+Math.floor(g.limit_s/60)+' min senza progressi, almeno '+g.min_probes+' operazioni e '+g.min_repeats+' ripetizioni. La coda continua.':'')+'</div>':'';
 const limit=snapshot?.budget;
 const reasoning=active.model.startsWith('gufo-evox3/')?'<div class="budget-live">'+
    (limit?'<b>Budget ultima richiesta · '+int(limit.limit)+' token</b> · '+(limit.adaptive?['Normale','Ridotto','Minimo'][limit.tier]:'Fisso')+
      ' · '+int(limit.repeats)+' ripetizioni · '+new Date(limit.ts*1000).toLocaleTimeString('it-IT'):
      'Budget · '+esc(budgetText(active.budget))+' · In attesa di una richiesta con ragionamento')+'</div>':'';
 target.innerHTML=head+device+confirmed+reasoning+guard;
}
async function liveTick(){
 if(liveFetching||!s||!['queue','results'].includes(tab)||!s.jobs.some(busy)||document.hidden)return;
 liveFetching=true;
 try{
  const result=await api('live');
  latestLive=result.live;
  if(result.active!==s.jobs.find(busy)?.id&&!s.external)await sync();
 }catch{latestLive=null}
 finally{liveFetching=false;paintLive()}
}
function drawQueue(){
 const active=s.jobs.find(busy);
 const items=s.jobs.filter(pending).sort((a,b)=>{const order=j=>busy(j)?0:j.state==='coda'?1:2;return order(a)-order(b)});
 for(const id of chosen)if(!items.some(j=>j.id===id))chosen.delete(id);
 $('live').innerHTML=active?'<div class="live"><div class="fill"><div class="over"><span class="dot"></span>'+statuses[active.state].toUpperCase()+' · '+active.engine.toUpperCase()+'</div><h2>'+esc(active.name)+'</h2><div class="hint">'+esc(active.id)+' · '+effort(active)+'</div></div>'+btn('Ferma','stop',active.id,'',active.state==='arresto')+'</div><div class="pulse" id="live-readings"></div>':
 '<div class="live"><div><h2>'+(s.paused?'Coda in pausa':items.some(j=>j.state==='coda')?'Preparazione della prossima prova':'Nessuna prova attiva')+'</h2><p class="hint">Una sola prova alla volta sulla GPU. Le altre restano in attesa.</p></div></div>';
 paintLive();
 controls();
 const header='<input id="all" type="checkbox" aria-label="Seleziona tutte le prove" '+(items.length&&chosen.size===items.length?'checked':'')+'>';
 renderTable('list',[header,'Prova / Suite','Modello','Motore','Livello','Stato','Azioni'],items.map(j=>{
 const id=esc(j.id);
 return '<tr class="'+(chosen.has(j.id)?'picked':'')+'"><td><input type="checkbox" class="pick" value="'+id+'" aria-label="Seleziona '+id+'" '+(chosen.has(j.id)?'checked':'')+'></td><td class="title">'+btn(id,'details',j.id,'link')+'<small>'+esc(j.batch)+'</small></td><td class="title">'+esc(j.name)+(j.presetId?'<small>'+esc(presetText(j))+'</small>':'')+'</td><td>'+engine(j)+'</td><td>'+effort(j)+(j.turbo?'<small>'+esc(j.turbo)+'</small>':'')+'</td><td>'+status(j)+'</td><td>'+(j.state==='pronto'?btn('Avvia','start',j.id,'small')+' ':'')+btn('Ferma','stop',j.id,'small warn',j.state==='arresto')+'</td></tr>'}),
 'La coda è vuota. Crea una suite per aggiungere altre prove.',items.length+' prove · I test pronti aspettano un avvio manuale. I risultati restano disponibili nella cronologia.');
}
function controls(){
 let rows=selected();
 $('controls').innerHTML='<strong class="fill">'+rows.length+' selezionate</strong>'+btn('Avvia selezionate','start','','small',!rows.some(j=>j.state==='pronto'))+
 btn('Avvia solo queste','only','','small',!rows.some(j=>['coda','pronto'].includes(j.state)))+btn('Modifica','configure','','small',!rows.length||rows.some(j=>busy(j)||j.source))+btn('Porta in cima','front','','small',!rows.some(j=>j.state==='coda'))+btn('Nuova suite da selezione','copy','','small',!rows.length)+btn('Ferma selezionate','stop','','small warn',!rows.length);
}
const markedReports=new Set();
function drawResults(){
 if(!$('result-live')){
   const panel=document.createElement('div');panel.id='result-live';panel.className='pulse';
   $('results').prepend(panel);
 }
 paintLive();
 if(!$('filters').children.length)$('filters').innerHTML='<select id="scope" aria-label="Mostra risultati"><option value="recent">Tutte le prove attuali</option><option value="done">Concluse</option><option value="interrupted">Interrotte e archiviate</option><option value="all">Tutto lo storico</option><option value="trash">Cestino dei report</option></select><input id="query" class="search" placeholder="Cerca per modello, suite o ID"><span id="reportTools"></span>';
 const trash=scope==='trash';
 let results=s.jobs.filter(j=>!!j.removed===trash&&!['coda','pronto'].includes(j.state)&&
 (trash||scope==='all'||scope==='recent'&&j.state!=='archivio'||scope==='done'&&j.state==='finito'||scope==='interrupted'&&['fermato','errore','archivio'].includes(j.state))&&
 [j.name,j.batch,j.id,j.model,j.engine].join(' ').toLowerCase().includes(query.toLowerCase()))
 .sort((a,b)=>Number(busy(b))-Number(busy(a))||String(b.started).localeCompare(a.started));
 const available=new Set(results.filter(j=>!pending(j)).map(j=>j.id));
 for(const id of markedReports)if(!available.has(id))markedReports.delete(id);
 const op=trash?'restoreReports':'deleteReports',label=trash?'Ripristina':'Elimina';
 const all=available.size&&markedReports.size===available.size;
 $('reportTools').innerHTML=btn(label+' selezionati ('+markedReports.size+')',op,'',trash?'':'warn',!markedReports.size);
 renderTable('resultList',['<input type="checkbox" id="allReports" aria-label="Seleziona tutti i report visibili" '+(all?'checked ':'')+(!available.size?'disabled':'')+'>','Prova / Modello','Motore','Livello','Stato','Azioni','Output','Ragionamento','Totale','tk/s','Compattazione','Durata'],results.map(j=>{
 const m=j.metrics;
 return '<tr><td>'+(!pending(j)?'<input type="checkbox" class="reportPick" aria-label="Seleziona '+esc(j.id)+'" value="'+esc(j.id)+'" '+(markedReports.has(j.id)?'checked':'')+'>':'')+'</td><td class="title">'+btn(esc(j.id),'details',j.id,'link')+'<small>'+esc(j.name)+' · '+esc(j.batch)+'</small></td><td>'+engine(j)+'</td><td>'+effort(j)+'</td><td>'+status(j)+'</td><td>'+(!pending(j)?(trash?'':(m.resume?btn('Continua','resume',j.id,'small primary')+' ':'')+btn('Ripeti','again',j.id,'small')+' ')+btn(label,op,j.id,trash?'small':'small warn'):'')+'</td>'+
 [int(m.output),int(m.reasoning),'<b>'+int(m.total)+'</b>','<b>'+rate(m.rate)+'</b>',int(m.compact),duration(j)].map(c=>'<td class="num">'+c+'</td>').join('')+'</tr>'}),
 'Nessun risultato per questo filtro.',results.length+' prove · Seleziona un ID per vedere prompt, impostazioni, cartella e diagnostica.');
}
function drawProjects(){
 $('projectTools').innerHTML=btn(projectScope==='recent'?'Mostra anche archivio':'Nascondi archivio','toggleArchives')+(s.preview?'<span class="fill">Anteprima · '+esc(s.preview)+'</span>'+btn('Ferma anteprima','previewStop','','warn'):'');
 const items=s.jobs.filter(j=>j.exists&&(projectScope==='all'||j.state!=='archivio')&&(j.built||j.metrics.count)).sort((a,b)=>Number(b.built)-Number(a.built));
 $('cards').innerHTML=items.map(j=>'<article class="panel pad card"><div class="row spread">'+engine(j)+status(j)+'</div><h2>'+esc(j.name)+'</h2><small>'+esc(j.id)+' · '+effort(j)+'<br>'+esc(j.folder)+'</small><div class="row">'+btn(j.built?'Avvia nel browser':'Build assente','preview',j.id,'primary',!j.built)+btn('Cartella','folder',j.id)+'</div></article>').join('')||'<p class="empty">Nessun progetto da aprire.</p>';
}
function defaultFor(m,level){
 level=m.aliases?.[level]??level;
 if(m.levels.includes(level))return level;
 if(level==='high'&&m.levels.includes('medium'))return 'medium';
 return 'auto';
}
function turboControl(model,pref){
 if(!model.turbo||model.offline)return '';
 const choices=[['','Predefinito'],['coder','Coder'],['xcoder','XCoder']];
 const options=choices.map(([value,label])=>'<option value="'+value+'" '+(value===(pref.turbo??'coder')?'selected':'')+'>'+label+'</option>').join('');
 return '<label class="turboControl" '+(pref.checked?'':'hidden')+'>Turbo Brilliance<select data-turbo="'+esc(model.id)+'" aria-label="Turbo Brilliance · '+esc(model.engine)+' · '+esc(model.name)+'">'+options+'</select></label>';
}
function modelGroups(){
 const groups=new Map();
 for(const m of s.models){
   const key=m.group||m.id;
   if(!groups.has(key))groups.set(key,{...m,variants:[]});
   groups.get(key).variants.push(m);
 }
 return [...groups.values()];
}
const specName=value=>({dflash2:'DFlash2',mtp:'MTP',off:'Off'})[value]||value;
const presetText=m=>(m.context?int(m.context):'Nativo')+' · '+specName(m.spec);
const selectedPreset=(m,p)=>m.variants.find(x=>x.presetId===p.presetId);
function presetField(m,pref){
 if(m.offline)return '<small>Offline</small>';
 if(m.engine==='Vulkan')return '<small>Impostazioni LM Studio</small>';
 if(!m.presetId)return '<small>'+esc(presetText(m))+'</small>';
 const selected=selectedPreset(m,pref);
 const variants=m.variants.map(v=>'<option value="'+esc(v.presetId)+'" '+(selected===v?'selected':'')+'>'+esc(v===m.variants[0]?presetText(v)+' · '+v.name:v.name+' · '+presetText(v))+'</option>').join('');
 return '<div class="presetLine"><select data-preset="'+esc(m.id)+'" aria-label="Preset Gufo per '+esc(m.name)+'" title="'+esc(selected?.name||'Scegli un preset')+'">'+
 (!selected?'<option value="" selected disabled>Seleziona un preset</option>':'')+variants+'</select>'+
 (selected?.modes?.length?btn('+ Nuovo','newPreset',m.id,'link small'):'')+'</div>';
}
function choosePreset(id,pid){
 const pref=modelPrefs.get(id);
 pref.presetId=pid;pref.level='auto';
 refreshChoices();
}
function createPreset(id){
 const group=modelGroups().find(m=>m.id===id);
 const base=selectedPreset(group,modelPrefs.get(id));
 if(!base)return;
 const modes=base.modes.map(v=>'<option value="'+esc(v)+'" '+(base.spec===v?'selected':'')+'>'+esc(specName(v))+'</option>').join('');
 openDialog('<h2>Nuovo preset Gufo</h2><p>'+esc(group.name)+'</p><label>Nome del preset<input id="presetName" maxlength="80" placeholder="Es. Coding lungo"></label>'+
 '<label>Contesto in token<input type="number" id="presetContext" min="0" step="1" value="'+Number(base.context)+'" required></label>'+
 '<label>Speculazione<select id="presetSpec">'+modes+'</select></label>'+
 '<p class="hint">Le altre impostazioni vengono copiate da «'+esc(base.name)+'». Il nuovo preset viene salvato e selezionato in Gufo. Il salvataggio non avvia il modello.</p>'+
 '<div class="row">'+btn('Annulla','close')+'<button id="savePreset" class="primary">Salva e seleziona</button></div>');
 $('presetName').focus();
 $('savePreset').onclick=()=>safe(async()=>{
   if(!$('presetName').value.trim()){$('presetName').focus();return}
   if(!$('presetContext').reportValidity())return;
   $('savePreset').disabled=true;
   const res=await api('newPreset',{model:base.id,presetId:base.presetId,name:$('presetName').value.trim(),context:$('presetContext').valueAsNumber,spec:$('presetSpec').value});
   $('modal').close();await sync(true);choosePreset(id,res.presetId);
   toast('Preset salvato in Gufo e selezionato per questa prova.');
 });
}
function drawCreate(){
 const names=Object.keys(s.prompts);
 if(promptList!==JSON.stringify(names)){
   let old=$('prompts').value;
   $('prompts').innerHTML='<option value="">Scegli un prompt…</option>'+opts(names,old);
   if(!promptList&&!$('prompt').value&&names.length){$('prompts').value=names[0];$('prompt').value=s.prompts[names[0]]}
   promptList=JSON.stringify(names);
 }
 $('budgetBox').hidden=s.gufoProvider!=='gufo-evox3';
 const newCatalog=JSON.stringify(s.models);
 if(newCatalog!==catalog){
   catalog=newCatalog;
   const available=levels.filter(v=>v==='auto'||s.models.some(m=>!m.offline&&m.levels.includes(v)));
   $('default').innerHTML=opts(available,available.includes($('default').value)?$('default').value:'auto');
   $('models').innerHTML=['Gufo','Vulkan'].map(engine=>{
     let group=modelGroups().filter(m=>m.engine===engine);
     return '<div class="group row spread"><strong>'+(engine==='Gufo'?'Gufo '+esc(s.gufoVersion||''):engine)+' · '+group.length+'</strong>'+btn('Tutti / Nessuno','toggleEngine',engine,'link')+'</div>'+
     group.map(m=>{
       const pref=modelPrefs.get(m.id)||{level:m.presetId?'auto':defaultFor(m,$('default').value),checked:false,
         presetId:(m.variants.find(v=>v.current)||m).presetId};
       if(m.presetId&&!selectedPreset(m,pref)){pref.checked=false;pref.presetId=''}
       if(m.offline)pref.checked=false;
       modelPrefs.set(m.id,pref);
       const current=selectedPreset(m,pref)||m;
       pref.level=defaultFor(current,pref.level);
       const effortOptions=opts(current.levels,pref.level).replace('>Auto<',m.presetId?'>Da preset<':'>Auto<');
       return '<div class="model" title="'+esc(current.id)+'"><input class="modelCheck" type="checkbox" aria-label="'+esc(m.name)+'" data-model="'+esc(m.id)+'" '+(pref.checked?'checked':'')+(m.offline||(m.presetId&&!pref.presetId)?' disabled':'')+'><div class="modelInfo">'+esc(m.name)+presetField(m,pref)+'</div><select data-level="'+esc(m.id)+'" aria-label="Ragionamento per '+esc(m.name)+'" title="'+esc(m.presetId?'Ragionamento del preset · '+current.presetEffort:'Ragionamento')+'" '+(current.levels.length===1||m.offline?'disabled':'')+'>'+effortOptions+'</select>'+turboControl(m,pref)+'</div>'
     }).join('');
   }).join('');
   $('catalogInfo').textContent='Scegli il preset sotto il nome del modello. Da preset usa il ragionamento salvato in Gufo. Puoi cambiarlo per la singola prova.';
 }
 count();
}
function plans(){
 return modelGroups().filter(m=>!m.offline&&modelPrefs.get(m.id)?.checked&&(!m.presetId||selectedPreset(m,modelPrefs.get(m.id)))).map(m=>{
   const pref=modelPrefs.get(m.id);
   const current=selectedPreset(m,pref)||m;
   const plan={model:current.id,level:pref.level};
   if(current.presetId)plan.presetId=current.presetId;
   if(current.id.startsWith('gufo-evox3/'))plan.budget={mode:$('budgetMode').value,base:$('budgetMode').value==='preset'?8192:$('budgetBase').valueAsNumber};
   if(m.turbo)plan.turbo=pref.turbo??'coder';
   return plan;
 });
}
function count(){
 $('length').textContent=int($('prompt').value.length)+' / 24.000 caratteri';
 let n=plans().length;
 $('planCount').textContent=n+(n===1?' prova selezionata':' prove selezionate');
 $('draft').disabled=$('schedule').disabled=!n||!$('prompt').value.trim();
}
function refreshChoices(){catalog='';drawCreate()}
async function submit(start){
 const list=plans();if(!list.length)return;
 if(list.some(x=>x.budget))readBudget();
 $('draft').disabled=$('schedule').disabled=true;
 try{
  await api('create',{title:$('suite').value,prompt:$('prompt').value,plans:list,start});
  await sync(true);go('queue');toast(start?(s.paused?'Prove accodate. Premi Riprendi coda quando vuoi partire.':s.external?'Suite accodata dopo le prove originali.':'Suite accodata.'):'Suite salvata. Seleziona le prove da avviare.');
 }finally{count()}
}
function takeover(){
 confirmAction('Gestisci la coda originale','Il controllo passa al banco prove. La generazione in corso continua. Le successive restano in pausa finché premi Riprendi coda.','Passa a manuale',()=>command('takeover',[]));
}
async function command(action,ids,extra={}){
 await api(action,{ids,...extra});
 chosen.clear();await sync(true);
 if(['again','resume','start'].includes(action)){
    go('queue');
    toast(s.paused?'Aggiunta in coda, ora in pausa.':s.external?'In coda dopo le prove originali. Puoi prendere il controllo per darle priorità.':'Prova aggiunta alla coda.');
 }else toast('Coda aggiornata');
}
async function configure(ids){
 const d=await api('details',{id:ids[0]});
 const selected=s.jobs.filter(j=>ids.includes(j.id)).map(j=>s.models.find(m=>m.id===j.model)).filter(Boolean);
 const common=levels.filter(v=>selected.every(m=>m.levels.includes(v)));
 openDialog('<h2>Modifica '+ids.length+' prove</h2><p>Lo stesso prompt verrà assegnato a tutte le prove selezionate.</p><label>Prompt comune<textarea id="editText" rows="9" maxlength="24000">'+esc(d.prompt)+'</textarea></label><label>Ragionamento<select id="editLevel"><option value="">Mantieni i singoli livelli</option>'+opts(common,'')+'</select></label><p class="hint">Sono disponibili i livelli comuni ai modelli selezionati.</p><div class="row">'+btn('Annulla','close')+'<button id="commit" class="primary">Applica modifiche</button></div>');
 $('commit').onclick=()=>{const args={prompt:$('editText').value,level:$('editLevel').value};$('modal').close();safe(()=>command('configure',ids,args))};
}
async function details(j){
 const d=await api('details',{id:j.id});
 const m=j.metrics;
 openDialog('<h2>'+esc(j.id)+'</h2><p>'+status(j)+' &nbsp; '+engine(j)+' · '+effort(j)+' · Contesto '+int(j.context||null)+'</p><p>'+esc(j.model)+'</p>'+(j.presetId?'<p>Preset Gufo · '+esc(j.presetName)+' · '+esc(specName(j.spec))+'</p>':'')+(j.budget?'<p>Budget · '+esc(budgetText(j.budget))+(j.lastBudget?' · Ultima richiesta '+int(j.lastBudget.limit):'')+'</p>':'')+'<p>'+esc(d.note)+'</p><p>'+int(m.count)+' risposte · '+int(m.calls)+' strumenti · '+int(m.errors)+' errori · '+rate(m.rate)+' tk/s</p><b>Prompt originale</b><pre>'+esc(d.prompt)+'</pre>'+(d.follow?'<b>Indicazioni di ripresa</b><pre>'+esc(d.follow)+'</pre>':'')+
 ((!m.resume&&!pending(j))?'<p class="hint">Per continuare servono la cartella e la sessione originale di OpenCode. Puoi ripetere il test in una nuova cartella.</p>':'')+
 '<div class="row">'+(j.exists?btn('Cartella','folder',j.id):'')+(m.count!=null?btn('Log','logs',j.id):'')+(j.built?btn('Anteprima','preview',j.id):'')+(j.source&&j.started?btn('Backup','backup',j.id):'')+btn('Usa prompt','use',j.id)+btn('Chiudi','close')+'</div>');
}
async function action(a,id){
 let j=job(id), ids=id?[id]:Array.from(chosen);
 if(a==='go'){go(id);return}
 if(a==='close'){$('modal').close();return}
 if(a==='takeover'){takeover();return}
 if(a==='details')return details(j);
 if(a==='newPreset')return createPreset(id);
 if(a==='deleteReports'||a==='restoreReports'){
   const targets=id?[id]:[...markedReports];
   if(!targets.length)return;
   const remove=a==='deleteReports';
   const apply=async()=>{
     await api(a,{ids:targets});markedReports.clear();await sync(true);
     toast(remove?'Report spostati nel cestino.':'Report ripristinati.');
   };
   if(!remove)return apply();
   const title=id?'Eliminare il report '+id+'?':'Eliminare '+targets.length+' report?';
   confirmAction(title,'I report saranno esclusi dai risultati e dal CSV. Puoi recuperarli nel Cestino dei report. Progetti, log e sessioni OpenCode restano disponibili.','Elimina',apply,'warn');return;
 }
 if(a==='preview'){
   const page=window.open('about:blank','_blank');if(page)page.opener=null;
   try{const r=await api(a,{id});if(page)page.location.replace(r.url);else window.location.assign(r.url)}
   catch(e){if(page)page.close();throw e}await sync(true);return;
 }
 if(['previewStop','folder','logs','report','suite','backup'].includes(a)){await api(a,{id});await sync(true);return}
 if(a==='toggleArchives'){projectScope=projectScope==='recent'?'all':'recent';drawProjects();return}
 if(a==='csv'){
   let url=URL.createObjectURL(await api('csv'));let link=document.createElement('a');link.href=url;link.download='metriche-gufo.csv';link.click();setTimeout(()=>URL.revokeObjectURL(url),2000);return;
 }
 if(a==='use'||a==='copy'){
   const rows=a==='use'?[j]:selected();if(!rows.length)return;
   const d=await api('details',{id:rows[0].id});
   $('modal').close();go('create');$('prompt').value=d.prompt;$('prompts').value='';$('suite').value=rows[0].batch+' · copia';
   for(const m of modelGroups()){
     const x=rows.find(k=>m.variants.some(v=>productionId(k.model)===v.id));
     const v=m.variants.find(v=>v.id===productionId(x?.model))||m.variants.find(v=>v.current)||m;
     modelPrefs.set(m.id,{checked:!!x,presetId:x?.presetId||v.presetId,level:defaultFor(m,x?.sent||(m.presetId?'auto':$('default').value)),turbo:x?.turbo??'coder'});
   }
   refreshChoices();return;
 }
 if(a==='toggleEngine'){
   const group=modelGroups().filter(m=>m.engine===id&&!m.offline&&(!m.presetId||modelPrefs.get(m.id).presetId));
   const v=!group.every(m=>modelPrefs.get(m.id).checked);
   for(const m of group)modelPrefs.get(m.id).checked=v;
   refreshChoices();return;
 }
 if(a==='again'){
    confirmAction('Ripeti in una nuova cartella','Verranno usati il prompt originale e le impostazioni di '+j.id+'. Il progetto precedente rimane intatto.','Ripeti',()=>command(a,ids));return;
 }
 if(a==='resume'){
    openDialog('<h2>Continua il progetto</h2><p>'+esc(j.id)+' · '+esc(j.name)+'</p><p>OpenCode riprenderà la sessione nella stessa cartella, con una copia preventiva dei sorgenti. I nuovi tempi saranno separati dai precedenti.</p><label>Indicazioni per OpenCode<textarea id="follow" rows="5">Riprendi il lavoro interrotto dal punto raggiunto. Controlla i file già presenti, completa le parti mancanti e verifica il risultato senza ricominciare da zero.</textarea></label><div class="row">'+btn('Annulla','close')+'<button id="continue" class="primary">Accoda continuazione</button></div>');
    const enabled=j.engine==='Gufo'&&s.gufoProvider==='gufo-evox3';
    if(enabled){
      const mode=j.budget?.mode||'preset';
      $('follow').parentElement.insertAdjacentHTML('beforebegin','<div class="row"><label class="fill">Budget di ragionamento<select id="resumeMode"><option value="preset">Da preset Gufo</option><option value="adaptive">Adattivo</option><option value="fixed">Fisso</option></select></label><label class="fill">Massimo per richiesta<input type="number" id="resumeBase" min="1" step="1"></label></div><p class="hint" id="resumeHint"></p>');
      $('resumeMode').value=mode;$('resumeBase').value=j.budget?.base||8192;
      const hint=()=>{$('resumeBase').disabled=$('resumeMode').value==='preset';try{$('resumeHint').textContent=budgetText(readBudget('resume'))}catch(e){$('resumeHint').textContent=e.message}};
      $('resumeMode').onchange=hint;$('resumeBase').oninput=hint;hint();
    }
    $('continue').onclick=()=>safe(async()=>{
      const payload={follow:$('follow').value};
      if(enabled)payload.budget=readBudget('resume');
      $('modal').close();await command(a,ids,payload);
    });return;
 }
 if(s.external&&(['front','only'].includes(a)||ids.some(k=>job(k)?.legacy))){
   const label=a==='stop'?'Passa a manuale e ferma':a==='only'?'Passa a manuale e avvia':'Passa a manuale';
   const what=a==='stop'?'Le prove selezionate verranno fermate e la coda resterà in pausa.':a==='only'?'La generazione attuale continua. Partiranno poi solo le prove selezionate. Le altre resteranno pronte.':'La generazione attuale continua. Le successive restano in pausa finché premi Riprendi coda.';
   confirmAction('Gestione manuale',what,label,async()=>{
     await api('takeover');await sync(true);
     if(a==='configure'){await configure(ids);return}
     await command(a,ids);
   },a==='stop'?'warn':'primary');return;
 }
 if(a==='configure')return configure(ids);
 if(a==='only'){
    confirmAction('Avvia solo le prove selezionate','La prova in corso continua. Le altre prove in attesa saranno lasciate nello stato Pronto.','Avvia',()=>command(a,ids));return;
 }
 if(a==='stop'||a==='stopAll'){
   confirmAction(a==='stopAll'?'Fermare tutta la coda?':'Fermare '+ids.length+' prove?',(a==='stopAll'?'Anche le prove in attesa saranno fermate. ':'')+'I file e le sessioni già registrate resteranno disponibili. Se il modello è in caricamento, lo stop verrà completato appena possibile.','Ferma',()=>command(a,ids),'warn');return;
 }
 await command(a,ids);
}
document.addEventListener('click',e=>{
 let button=e.target.closest('button[data-do]');
 if(button)safe(()=>action(button.dataset.do,button.dataset.id));
});
document.addEventListener('change',e=>{
 const el=e.target;
 if(el.id==='all'){chosen=new Set(el.checked?s.jobs.filter(pending).map(j=>j.id):[]);drawQueue()}
 if(el.classList.contains('pick')){if(el.checked)chosen.add(el.value);else chosen.delete(el.value);drawQueue()}
 if(el.classList.contains('modelCheck')){
   modelPrefs.get(el.dataset.model).checked=el.checked;
   const control=el.closest('.model').querySelector('.turboControl');
   if(control)control.hidden=!el.checked;
   count();
 }
 if(el.dataset.preset)choosePreset(el.dataset.preset,el.value);
 if(el.dataset.turbo)modelPrefs.get(el.dataset.turbo).turbo=el.value;
 if(el.dataset.level){modelPrefs.get(el.dataset.level).level=el.value;count()}
 if(el.id==='allReports'){
   markedReports.clear();
   if(el.checked)for(const box of document.querySelectorAll('.reportPick'))markedReports.add(box.value);
   drawResults();
 }
 if(el.classList.contains('reportPick')){
   if(el.checked)markedReports.add(el.value);else markedReports.delete(el.value);
   drawResults();
 }
 if(el.id==='scope'){scope=el.value;drawResults()}
});
document.addEventListener('input',e=>{if(e.target.id==='query'){query=e.target.value;drawResults()}});
$('default').innerHTML=opts(levels,'high');
$('apply').onclick=()=>{for(const m of modelGroups()){const p=modelPrefs.get(m.id);p.level=defaultFor(selectedPreset(m,p)||m,$('default').value)};refreshChoices()};
$('prompt').oninput=count;
$('prompts').onchange=()=>{if($('prompts').value){$('prompt').value=s.prompts[$('prompts').value];count()}};
$('savePrompt').onclick=()=>safe(async()=>{
 const name=window.prompt('Nome del prompt', $('suite').value);if(!name)return;
 if(Object.hasOwn(s.prompts,name)&&!window.confirm('Aggiornare il prompt salvato?'))return;
 await api('savePrompt',{title:name,prompt:$('prompt').value});await sync(true);$('prompts').value=name;toast('Prompt salvato');
});
$('import').onclick=()=>$('file').click();
$('file').onchange=()=>safe(async()=>{const f=$('file').files[0];if(!f)return;$('prompt').value=await f.text();$('prompts').value='';$('file').value='';count()});
$('draft').onclick=()=>safe(()=>submit(false));
$('schedule').onclick=()=>safe(()=>submit(true));
$('refresh').onclick=()=>safe(async()=>{$('refresh').disabled=true;try{await api('discover');await sync(true);toast('Catalogo aggiornato')}finally{$('refresh').disabled=false}});
sync();setInterval(()=>sync(),4500);setInterval(liveTick,1000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)liveTick()});
