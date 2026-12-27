import {createDashboard} from "./suite.js";
import { text, rawText, t, initLanguage } from "./i18n.js";
import { $, api, notice } from "./api.js";
import { createSettingsForm, sameSettings } from "./settings-form.js";
import { createPresets } from "./presets.js";
import { initFilePicker } from "./file-picker.js";
import { createRuntime } from "./runtime.js";
import { createLiveAdapters } from "./live-adapters.js";
import { confirmBusyAction } from "./busy-actions.js";
import { createExtensionsDialog } from "./extensions-dialog.js";
import { createSetupView } from "./setup.js";
import { ask } from "./dialogs.js";

import { createPerformance } from "./performance.js";
import {createHybrid} from "./hybrid.js";
let performanceView,devices,dashboard;
initLanguage();

// Also handle the previous launcher template cached by an already running server.
$("unload-model")?.remove();
text($("stop-button").querySelector("span"),"Stop model");
const serverMenu=document.createElement("details");
serverMenu.id="server-menu";
const serverToggle=document.createElement("summary");
serverToggle.textContent="Server";
const serverItems=document.createElement("div");
serverItems.className="menu-items";
const shutdown=$("exit-button");
text(shutdown,"Stop server");
shutdown.before(serverMenu);
for(const id of ["nav-server","nav-models","nav-lan","nav-updates"]){
  const item=$(id);
  if(item)serverItems.append(item);
}
serverItems.append(shutdown);
serverMenu.append(serverToggle,serverItems);
document.addEventListener("click",event=>{
  if(!serverMenu.contains(event.target))serverMenu.open=false;
});
document.addEventListener("keydown",event=>{
  if(event.key==="Escape"&&serverMenu.open){serverMenu.open=false;serverToggle.focus()}
});

let form, presets, extensionsDialog, setupView, defaultSettings, busy = false, closed = false;
let currentView = "launcher", executableExists = true;
let previewTimer, previewVersion = 0, copiedTimer;
let extensionsTimer, extensionsVersion = 0, inspectedExecutable = null, extensionInfo = null;
const liveAdapters = createLiveAdapters({ action: (callback) => action(callback) });
const runtime = createRuntime(updateControls, liveAdapters);

function isServerActive() {
  const state = runtime.state;
  return state.pid != null || ["loading", "ready", "stopping"].includes(state.state);
}

function setView(view) {
  currentView = view;
  for (const key of ["launcher","performance","setup","server","models","lan","updates"]) {
    const button = $("nav-"+key);
    $(key+"-view").hidden = view !== key;
    button.classList.toggle("active",view === key);
    if(view === key) button.setAttribute("aria-current","page");
    else button.removeAttribute("aria-current");
  }
  dashboard?.show(view);
  performanceView?.show(view === "performance");
  if (view === "performance") window.dispatchEvent(new Event("gufo-performance-open"));
  if(view === "setup") setupView?.open();
  updateControls();
}

function updateInstallBanner() {
  const banner = $("install-banner");
  if (!banner) return;
  const setupRunning = Boolean(setupView?.isRunning());
  banner.hidden = executableExists || setupRunning;
}

function updateSetupPill() {
  const pill = $("setup-running-pill");
  if (!pill) return;
  const setupRunning = Boolean(setupView?.isRunning());
  pill.hidden = !setupRunning || currentView === "setup";
  if (!pill.hidden) {
    const phase = setupView.phaseLabel();
    text(pill, phase ? "Setup · {detail}" : "Setup running…", phase ? { detail: phase } : {});
  }
}

function updateControls() {
  const state = runtime.state;
  const active = isServerActive();
  if(form){
    const live=state.running?.settings,mem=$("memory-active");
    const info=[];
    const addMetric=(key,value)=>info.push({key,value});
    if(active&&(live?.kv_offload||live?.kv_q8||live?.weight_offload))addMetric("stat-kv",live.kv_q8?"KV Q8":"KV FP16");
    if(active&&live?.weight_offload&&!live.kv_q8){
      const metrics=state.expert_stats||{};
      const released=((metrics.freed_bytes||0)/2**30).toLocaleString(document.documentElement.lang,{maximumFractionDigits:2});
      addMetric("stat-space",$("weight_offload").nextElementSibling.textContent+" · "+(state.expert_layers||0)+"/"+(state.expert_limit||40)+" · "+released+" GiB");
      if(metrics.fetched){
        const number=n=>(n||0).toLocaleString(document.documentElement.lang);
        addMetric("stat-loaded",t("Experts loaded")+" "+number(metrics.fetched)+" · "+t("Replaced")+" "+number(metrics.evicted));
        addMetric("stat-hits",t("Expert cache hits")+" "+number(metrics.hits));
        if(metrics.predicted)addMetric("stat-predicted",t("Prefetches used")+" "+number(metrics.useful)+"/"+number(metrics.predicted));
        if(metrics.dma)addMetric("stat-dma",t("Async copies")+" "+number(metrics.dma));
      }
    }
    if(active&&(live?.kv_offload||(live?.weight_offload&&!live.kv_q8))){
      const gpuTokens=(state.kv_gpu_rows??0).toLocaleString(document.documentElement.lang);
      const levels=["GPU · "+gpuTokens+" token"];
      if(state.kv_tiers?.includes("ram"))levels.push("RAM");
      if(state.kv_offload_bytes>0)levels.push("SSD "+(state.kv_offload_bytes/2**20).toLocaleString(undefined,{maximumFractionDigits:1})+" MiB");
      addMetric("stat-gpu",levels.join(" → "));
    }
    if(active&&live?.dynamic_memory)addMetric("stat-reserve",$("dynamic_memory").nextElementSibling.textContent+" · "+live.memory_reserve_gib+" GiB");
    mem.hidden=!info.length;
    // Keep the active help target stable while the counters update.
    info.forEach(({key,value},i)=>{
      let item=mem.children[i];
      if(item?.dataset.paramHelp!==key){
        const span=document.createElement("span");
        span.dataset.paramHelp=key;
        span.tabIndex=0;
        if(item)item.replaceWith(span);
        else mem.append(span);
        item=span;
      }
      if(item.textContent!==value)item.textContent=value;
    });
    while(mem.children.length>info.length)mem.lastElementChild.remove();
    const context=Number($("context").value);
    const features=[context?context.toLocaleString(document.documentElement.lang)+" token":"",
      $("speculative").value==="dflash2"?"DFlash2":"",$("mmproj").value?"Vision":""].filter(Boolean).join("  ·  ");
    if($("preset-features").textContent!==features)$("preset-features").textContent=features;
  }
  const setupRunning = Boolean(setupView?.isRunning());
  $("settings-form").inert = !form || busy || closed;
  $("clear-settings").disabled = !form || busy || closed;
  $("start-button").disabled = !form || !presets?.available() || busy || active || setupRunning || closed;
  $("stop-button").disabled = busy || !active || state.state === "stopping" || closed;
  $("start-button").hidden=active;
  $("save-button").disabled=!presets||busy||closed||!presets.dirty();
  text($("start-button").querySelector("span"),presets?.dirty()?"Save and start":"Start server");
  $("shutdown-server").disabled=$("exit-button").disabled = busy || closed;
  if (state.state === "ready") presets?.acceptContext(state.running?.context_update);
  presets?.render();
  extensionsDialog?.syncServerState();
  setupView?.syncServerState();
  liveAdapters.sync({ busy, closed });
  updateInstallBanner();
  updateSetupPill();
  const note=$("next-launch-note");
  const other=active&&state.running&&presets&&presets.id!==state.running.preset_id;
  const changed=active&&state.running&&form&&!sameSettings(form.values(),state.running.settings);
  note.hidden=!other&&!changed;
  if(other)text(note,"Running {name}. Choose Stop model to switch models.",{name:state.running.preset_name});
  else if(changed){
    const liveContext=state.props?.default_generation_settings?.n_ctx??state.running.settings.context;
    if(liveContext && liveContext!==form.values().context)text(note,"Current context · {count} tokens. Changes apply at the next start.",{count:liveContext.toLocaleString(document.documentElement.lang)});
    else text(note,"Changes apply at the next start.");
  }
}

async function preview(version) {
  try {
    const result = await api("preview", form.values());
    if (version === previewVersion) rawText($("command"), result.command);
  } catch (error) {
    if (version === previewVersion) text($("command"), error.message);
  }
}

async function inspectExtensions(executable, refresh = false) {
  const version = ++extensionsVersion;
  try {
    const info = await api("extensions", { executable, refresh });
    if (version !== extensionsVersion || !form) return;
    inspectedExecutable = executable;
    extensionInfo = info;
    if (info?.available) executableExists = true;
    form.setExtensions(info);
    updateControls();
    const pv = ++previewVersion;
    preview(pv);
  } catch (error) {
    if (version === extensionsVersion && refresh) notice(error.message);
  }
}

function edited() {
  updateControls();
  window.dispatchEvent(new Event("gufo-launch-settings"));
  clearTimeout(previewTimer);
  const version = ++previewVersion;
  if(!$("file-options").hidden)previewTimer = setTimeout(() => preview(version), 250);
  if (form) {
    const currentExe = form.values().executable;
    if (inspectedExecutable !== null && currentExe !== inspectedExecutable) {
      clearTimeout(extensionsTimer);
      extensionsTimer = setTimeout(() => inspectExtensions(currentExe, false), 400);
    }
  }
}

async function action(callback) {
  if (busy || closed) return;
  // The form is inert while busy, which drops focus from its buttons and
  // from dialogs that return focus to them.
  const focused = document.activeElement;
  busy = true; updateControls(); notice("");
  try { return await callback(); }
  catch (error) { notice(error.message, false, error.i18nValues); }
  finally {
    busy = false; updateControls();
    if ((!document.activeElement || document.activeElement === document.body) && focused?.isConnected) {
      focused.focus({ preventScroll: true });
    }
  }
}

$("settings-form").addEventListener("submit", (event) => {
  event.preventDefault();
  action(async () => {
    if(isServerActive())return;
    if(presets.dirty() && !await presets.save())return;
    runtime.render(await api("start",{settings:form.values(),preset_id:presets.id}));
  });
});
$("clear-settings").addEventListener("click", () => {
  if (!form || !defaultSettings || busy || closed) return;
  const current=form.values();
  const preserve=["host","port","executable","models_dir","model_family","model","served_model_name","mmproj","dflash_model","dspark_model","mtp_model","cache_disk_dir","lora_adapters","provider_options"];
  form.apply({...defaultSettings,...Object.fromEntries(preserve.map(k=>[k,current[k]]))});
  edited();
  notice("Fields reset. Save to keep the changes.", true);
});

$("stop-button").addEventListener("click", () => action(async () => {
  if (await confirmBusyAction(runtime.state, "stop")) runtime.render(await api("stop", {}));
}));
function stopServer() { return action(async () => {
  serverMenu.open=false;
  serverToggle.focus();
  const metrics=runtime.state.metrics||{};
  const processing=runtime.state.state==="ready"&&(metrics.requests_processing>0||metrics.requests_deferred>0);
  if(!processing&&!confirm(t("Stop the server, model, NPU search and dashboard? Remote clients will disconnect.")))return;
  if (setupView?.isRunning()) {
    const choice = await ask($("setup-cancel-dialog"));
    if (choice !== "confirm") return;
  }
  if (!await confirmBusyAction(runtime.state, "exit")) return;
  await api("stop", {scope:"all"});
  closed = true;
  setupView?.dispose();
  runtime.close();
  notice("Launcher closed.", true);
}); }
shutdown.addEventListener("click",stopServer);
$("shutdown-server").onclick=stopServer;
$("nav-server").onclick=()=>{serverMenu.open=false;setView("server")};
$("server-diagnostics").onclick=()=>{setView("performance");performanceView.diagnostics()};
for(const key of ["lan","updates"]){
 const item=$("server-"+key);
 item.hidden=document.querySelector('meta[name="gufo-token"]').content==="lan";
 item.onclick=()=>setView(key);
}
$("nav-launcher")?.addEventListener("click", () => setView("launcher"));
$("nav-setup")?.addEventListener("click", () => setView("setup"));
$("install-banner-button")?.addEventListener("click", () => setView("setup"));
$("setup-running-pill")?.addEventListener("click", () => setView("setup"));
for(const [id,target] of [["copy-url","api-url"],["copy-gateway","gateway-url"]]){
  $(id).onclick=async()=>{
    try{await navigator.clipboard.writeText($(target).textContent);text($(id),"Copied")}
    catch{const range=document.createRange();range.selectNodeContents($(target));const selection=getSelection();selection.removeAllRanges();selection.addRange(range);text($(id),"Selected")}
    setTimeout(()=>text($(id),"Copy"),1600);
  };
}
$("refresh-extensions")?.addEventListener("click", () => {
  if (!form || busy || closed) return;
  inspectExtensions(form.values().executable, true);
});
window.addEventListener("beforeunload", (event) => {
  if (!closed && presets?.dirty()) { event.preventDefault(); event.returnValue = ""; }
});

updateControls();
(async () => {
  try {
    const result = await api("settings");
    defaultSettings = result.defaults || result.settings;
    if (result.setup) {
      executableExists = Boolean(result.setup.executable_exists || result.setup.default_executable_exists);
    }
    inspectedExecutable = result.settings.executable;
    extensionInfo = result.extensions;
    form = createSettingsForm(result.settings, result.families, result.modes, edited, result.extensions);
    devices=await createHybrid(edited);
    presets = createPresets(result, form, action, edited, devices);
    performanceView = createPerformance({
      state: () => runtime.state, values: () => form.values(), hybrid:()=>devices.state, setView,
      apply(patch) {
        setView("launcher");
        form.apply({...form.values(), ...patch});
        edited();
        setView("launcher");
        notice("Modifiche pronte. Salva il preset e riavvia il modello.",true);
      }
    });
    dashboard=createDashboard(setView,presets,()=>{setView("performance");performanceView.benchmarks()});
    $("nav-performance").onclick = () => setView("performance");
    const menu=$("preset-menu");
    document.addEventListener("click",e=>{if(!menu.contains(e.target)||e.target.closest(".menu-items button"))menu.open=false});
    document.addEventListener("keydown",e=>{if(e.key==="Escape"&&menu.open){menu.open=false;menu.querySelector("summary").focus()}});
    window.addEventListener("gufo-language-change",()=>{updateControls();form.update();performanceView.redraw()});
    extensionsDialog = createExtensionsDialog({
      getExecutable: () => form.values().executable,
      getExtensionInfo: () => extensionInfo,
      isServerActive: () => isServerActive() || Boolean(setupView?.isRunning()),
      onExtensionsUpdated: (info) => {
        inspectedExecutable = form.values().executable;
        extensionInfo = info;
        form.setExtensions(info);
        edited();
      },
    });
    setupView = createSetupView({
      isServerActive,
      onStateChange: () => {
        updateInstallBanner();
        updateSetupPill();
        $("start-button").disabled = !form || !presets?.available() || busy || isServerActive() || Boolean(setupView?.isRunning()) || closed;
        extensionsDialog?.syncServerState();
      },
      onGoToLauncher: () => setView("launcher"),
      onEngineBuilt: (builtExecutable) => {
        if (builtExecutable) {
          executableExists = true;
          if (defaultSettings) defaultSettings = { ...defaultSettings, executable: builtExecutable };
          const currentExe = form.values().executable;
          if (!currentExe || currentExe !== builtExecutable) {
            $("executable").value = builtExecutable;
            $("executable").dispatchEvent(new Event("change", { bubbles: true }));
          }
          inspectExtensions(builtExecutable, true);
          notice(t("Gufo engine built at {path}.", { path: builtExecutable }), true);
        }
        updateInstallBanner();
      },
    });
    setupView.seedSummary(result.setup);
    initFilePicker(result.home);
    rawText($("settings-location"), result.path);
    edited();
    if (result.warning) notice("{detail} Defaults are shown; your saved file has not been changed.", false, { detail: result.warning });
    const params = new URLSearchParams(window.location.search);
    const target=params.get("view");
    if (["setup","performance","server","models","lan","updates"].includes(target)&&!$("nav-"+target).hidden)setView(target);
    else if(!presets.available()&&!$("nav-models").hidden)setView("models");
    runtime.poll();
  } catch (error) { notice("Could not load settings. {detail}", false, { detail: error.message }); }
})();
import "./parameter-help.js";
