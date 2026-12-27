import { $, api } from "./api.js";
import { locale } from "./i18n.js";

const tr=(a,b)=>locale()==="it"?a:b;
const groups=[
 ["Istruzioni e strumenti","Instructions and tools",[
  ["script_hint","Suggerisci script per verifiche ripetute","Suggest scripts for repeated checks"],
  ["repeat_hint","Avvisa il modello quando ripete le operazioni","Notify model of repeated actions"],
  ["review_hint","Chiedi un cambio di strategia dal terzo ciclo","Request reassessment from the third cycle"],
  ["tool_stop","Sospendi gli strumenti per una risposta dopo cicli identici","Pause tools for one answer after identical cycles"],
  ["tool_cycles","Cicli con azioni e risultati identici","Cycles with identical actions and results"],
  ["release_lm","Libera i modelli inattivi di LM Studio all’avvio da API","Unload idle LM Studio models on API startup"]
 ]],
 ["Risposte e recupero","Responses and recovery",[
  ["text_loop","Rileva risposte ripetitive","Detect repeated output"],
  ["reasoning_loop","Rileva ragionamenti ripetitivi","Detect repeated reasoning"],
  ["stream_cycles","Ripetizioni prima dell’intervento","Repetitions before intervention"],
  ["near_match","Riconosci anche piccole variazioni del testo","Match minor text changes"],
  ["recover","Riprova automaticamente senza eseguire strumenti","Retry automatically without running tools"],
  ["attempts","Tentativi massimi","Maximum attempts"],
  ["retry_prefix","Riusa la parte utile della risposta in streaming","Reuse the useful part of a streamed answer"],
  ["tune_temperature","Temperatura del recupero · 0,85","Recovery temperature · 0.85"],
  ["tune_min_p","Min-p del recupero · 0,03","Recovery min-p · 0.03"],
  ["tune_repeat_penalty","Penalità di ripetizione del recupero · 1,15","Recovery repeat penalty · 1.15"],
  ["tune_repeat_last_n","Finestra di ripetizione del recupero · 2.048","Recovery repeat window · 2,048"],
  ["retry_tuning","Modifica il campionamento durante i tentativi","Adjust sampling on retries"],
  ["retry_output","Token di risposta per recupero o pausa strumenti","Output tokens for recovery or tool pause"],
  ["retry_reasoning","Token di ragionamento per recupero o pausa","Reasoning tokens for recovery or pause"],
  ["write_guard","Interrompi le scritture ripetitive in corso","Stop repetitive writes in progress"],
  ["preview_write","Mostra anteprime write nel registro API","Show write previews in the API log"]
 ]],
 ["Budget adattivo e cronologia","Adaptive budget and history",[
  ["halve","Dimezza dopo 6 verifiche, 3 ripetizioni e 2 turni","Halve after 6 checks, 3 repeats and 2 turns"],
  ["quarter","Riduci a un quarto dopo 16 verifiche, 8 ripetizioni e 4 turni","Quarter after 16 checks, 8 repeats and 4 turns"],
  ["summary_cap","Limita il ragionamento durante la compattazione","Cap reasoning during compaction"],
  ["summary_tokens","Limite per compattazione in token","Compaction token cap"],
  ["clean_context","Ometti il ragionamento dei turni con strumenti se la conservazione è disattivata","Omit tool-turn reasoning when history retention is off"]
 ]],
 ["OpenCode · letture e contesto","OpenCode · reads and context",[
  ["targeted","Suggerisci letture mirate per Uncensored o in caso di ripetizioni","Suggest focused reads for Uncensored or repeated work"],
  ["page_reads","Limita le letture senza intervallo esplicito","Limit reads without an explicit range"],
  ["page_lines","Righe per lettura standard","Default lines per read"],
  ["focus_lines","Righe in caso di molte ripetizioni","Lines after frequent repeats"],
  ["dedup","Sostituisci blocchi già letti e identici con un riferimento","Replace identical reads with a reference"],
  ["restore_request","Ripristina la richiesta dopo un riassunto","Restore request after summarization"],
  ["handoff","Aggiungi istruzioni per riassunti e passaggi di consegne","Add handoff and summary instructions"],
  ["pause_reads","Sospendi temporaneamente read e glob dopo letture ripetute","Temporarily pause read and glob after repeated reads"],
  ["pause_search","Estendi la pausa a ricerca e shell quando si deve modificare codice","Extend the pause to search and shell for editing tasks"],
  ["check_once","Invita a non ripetere verifiche a codice invariato","Discourage repeat checks on unchanged code"],
  ["progress_hint","Richiedi una valutazione dei progressi dopo letture ripetute","Request a progress assessment after repeated reads"]
 ]],
 ["OpenCode · ricerca NPU","OpenCode · NPU search",[
  ["npu_required","Richiedi la ricerca prima di esplorare il progetto","Require search before project exploration"],
  ["npu_rules","Aggiungi istruzioni sulla ricerca obbligatoria","Add instructions for mandatory search"],
  ["npu_pages","Adatta le letture locali alle righe trovate","Focus local reads on matching lines"],
  ["npu_prefetch","Precarica estratti pertinenti nella richiesta","Prefetch relevant snippets into the request"]
 ]],
 ["Diagnostica locale","Local diagnostics",[
  ["inspect_prompt","Conserva in memoria le istruzioni delle ultime chiamate","Keep recent request instructions in memory"]
 ]]
];
const el=(tag,parent,cls="")=>{
 const node=document.createElement(tag);node.className=cls;parent.append(node);return node;
};
export function createPolicy(initial,local,selected,onChange){
 const defaults=initial.control_defaults;
 if(!local||!defaults)return {load(){},dirty:()=>false,data:()=>({})};
 const panel=document.createElement("details");
 panel.id="control-panel";panel.className="fold";
 $("template-prompt").after(panel);
 const words=[];
 const label=(node,it,en)=>{words.push(()=>{node.textContent=tr(it,en)});return node};
 const heading=label(el("summary",panel),"Controlli del template e prompt effettivo","Template controls and effective prompt");
 const wrap=el("div",panel,"control-wrap");
 const hint=(it,en)=>label(el("p",wrap,"hint"),it,en);
 const title=el("strong",wrap);
 hint("Salva le modifiche con il template. Le nuove regole valgono dalla richiesta successiva. Le opzioni OpenCode richiedono i plugin aggiornati su ogni PC.","Save changes with the template. New rules apply from the next request. OpenCode options require updated plugins on each PC.");
 const refs=new Map();
 for(const [it,en,items] of groups){
   const fold=el("details",wrap,"control-group");
   label(el("summary",fold),it,en);
   if(items[0][0]==="halve")label(el("p",fold,"hint"),"Le riduzioni richiedono Budget adattivo. OpenCode può segnalare anche un livello di ripetizione.","Reductions require Adaptive budget. OpenCode can also report a repetition tier.");
   if(items[0][0]==="npu_required")label(el("p",fold,"hint"),"Dipende da Ricerca NPU nel progetto, in Accelerazione. La verifica dei risultati NPU resta obbligatoria quando si usa lo strumento.","Requires NPU project search in Acceleration. Results are verified whenever the tool is used.");
   if(items[0][0]==="text_loop")label(el("p",fold,"hint"),"Con risultati diversi gli strumenti restano disponibili. Il recupero automatico riguarda Chat Completions. La protezione write temporanea nel registro API ha precedenza.","Different results leave tools available. Automatic retries cover Chat Completions. The temporary API log write guard takes precedence.");
   const grid=el("div",fold,"control-grid");
   for(const [key,a,b] of items){
     const row=el("label",grid,"control-field");
     const input=el("input",row);
     input.id="policy-"+key;
     input.dataset.policy=key;
     const range=initial.control_ranges[key];
     if(range){
       input.type="number";input.min=range[1];input.max=range[2];input.required=true;
       row.classList.add("numeric");
     }else input.type="checkbox";
     const text=label(el("span",row),a,b);
     if(range)input.setAttribute("placeholder",range[1]+"–"+range[2]);
     refs.set(key,input);
   }
 }
 const fixed=el("details",wrap,"control-group");
 label(el("summary",fixed),"Regole condivise e vincoli fissi","Shared rules and fixed limits");
 for(const [it,en] of [
  ["Contenuti protetti · Un riferimento DRM nella cronologia o nella generazione esclude il recupero automatico. Il registro API mostra la causa.","Protected media · DRM references in history or output exclude automatic recovery. The API log shows the reason."],
  ["Recupero · Nessuna riesecuzione degli strumenti. Sono esclusi formati vincolati, più risposte, strumenti già avviati e ragionamento inline ancora aperto.","Recovery · No tool replay. Constrained formats, multiple answers, started tools and unclosed inline reasoning are excluded."],
  ["Ricerca · Gli estratti sono dati non attendibili. Validazione dei percorsi, autorizzazioni e protezione dei segreti sono condivise tra i template.","Search · Snippets are untrusted data. Path validation, authorization and secret protection are shared across templates."],
  ["Progetti · Cancellazione su rimozione e scadenza degli indici dopo 14 giorni di inattività. Autenticazione, HTTPS e isolamento dei progetti restano a livello server.","Projects · Removal on deletion and index expiry after 14 days of inactivity. Authentication, HTTPS and project isolation remain server-wide."],
  ["Motore · Controlli di integrità, compatibilità, memoria e richieste in corso proteggono il servizio. Le impostazioni della KV e dei pesi sono in Memoria e cache.","Engine · Integrity, compatibility, memory and active-request checks protect the service. KV and weight settings are in Memory and cache."]
 ])label(el("p",fixed,"hint"),it,en);
 const viewer=el("section",wrap,"instruction-view");
 label(el("h3",viewer),"Prompt effettivo","Effective prompt");
 label(el("p",viewer,"hint"),"Solo su questo PC. Mostra system, developer e instructions inviati al motore, inclusi i tentativi. Istruzioni in RAM nelle ultime 40 chiamate, senza messaggi utente o risultati degli strumenti. Possono contenere dati privati.","Local only. Shows system, developer and instructions sent to the engine, including retries. Held in RAM for the last 40 calls without user messages or tool results. May contain private data.");
 const bar=el("div",viewer,"control-actions");
 function button(a,b,fn){const btn=label(el("button",bar),a,b);btn.type="button";btn.onclick=fn;return btn}
 const preview=button("Anteprima template","Template preview",()=>{
   clear();
   const main=$("prompt-enabled").checked?$("prompt-body").value:"";
   const neg=$("negative-enabled").checked?"Avoid the following behaviors and content:\n"+$("negative-body").value:"";
   status.textContent=tr("Anteprima locale, prima delle istruzioni del client e del server.","Local preview before client and server instructions.");
   show([main,neg].filter(Boolean).join("\n\n")||tr("Nessuna istruzione attiva.","No active instructions."));
 });
 const refresh=button("Aggiorna chiamate","Refresh calls",async()=>{
   clear();
   const seq=version;
   try{
     const data=await api(route());
     if(seq!==version)return;
     for(const r of data.rows)list.add(new Option(new Date(r.at).toLocaleString()+" · "+r.route+" · "+r.id.slice(0,8),r.id));
     list.hidden=read.hidden=!list.options.length;
     status.textContent=data.disabled?tr("Registrazione disattivata.","Recording off."):list.hidden?tr("Nessuna chiamata registrata per questo template.","No recorded calls for this template."):"";
   }catch(e){if(version===seq)status.textContent=e.message}
 });
 const list=el("select",bar);list.id="instruction-call";list.hidden=true;
 words.push(()=>list.setAttribute("aria-label",tr("Chiamata API","API request")));
 const read=button("Mostra istruzioni","Show instructions",async()=>{
   const seq=++version;
   out.replaceChildren();
   try{
     const data=await api(route()+"&id="+encodeURIComponent(list.value));
     if(seq!==version)return;
     status.textContent=data.requests?tr("Inviato al motore prima della formattazione interna del modello.","Sent to the engine before internal model formatting."):tr("Chiamata non più disponibile.","Request no longer available.");
     for(const item of data.requests||[]){
       el("strong",out).textContent=item.attempt?tr("Tentativo ","Retry ")+item.attempt:tr("Richiesta iniziale","Initial request");
       if(item.oversize)show(tr("Oltre 256 KiB. Istruzioni non conservate.","Over 256 KiB. Instructions not retained."));
       else if(!item.parts.length)show(tr("Nessun messaggio di sistema esplicito.","No explicit system message."));
       for(const part of item.parts){
          el("small",out).textContent=part.role;
          show(typeof part.content==="string"?part.content:JSON.stringify(part.content,null,2));
       }
     }
   }catch(e){if(seq===version)status.textContent=e.message}
 });
 read.hidden=true;
 button("Nascondi","Hide",()=>clear());
 const status=el("p",viewer,"hint");status.role="status";
 const out=el("div",viewer);out.id="instruction-output";
 let version=0;
 function route(){return "effective-instructions?template="+encodeURIComponent(selected().id)}
 function show(value){el("pre",out).textContent=value}
 function clear(){version++;list.replaceChildren();list.hidden=read.hidden=true;out.replaceChildren();status.textContent=""}
 list.onchange=()=>{version++;out.replaceChildren();status.textContent=""};
 panel.ontoggle=()=>{if(!panel.open)clear()};
 function translate(){words.forEach(fn=>fn());clear()}
 window.addEventListener("gufo-language-change",translate);
 translate();
 function reveal(){
   if(location.hash!=="#control-panel")return;
   panel.open=true;
   requestAnimationFrame(()=>panel.scrollIntoView({block:"start"}));
 }
 window.addEventListener("hashchange",reveal);
 reveal();
 const values=()=>Object.fromEntries([...refs].map(([k,input])=>[k,input.type==="checkbox"?input.checked:input.valueAsNumber]));
 const saved=()=>({...defaults,...selected().controls});
 function load(){
   clear();title.textContent=selected().name;
   const v=saved();
   refs.forEach((input,k)=>{if(input.type==="checkbox")input.checked=v[k];else input.value=v[k]});
 }
 return {load,dirty:()=>{const v=saved();return Object.entries(values()).some(([k,x])=>x!==v[k])},data:()=>({controls:values()})};
}
