import {createPolicy} from "./template-controls.js";
import { text,t,locale } from "./i18n.js";
import { $, api, apiWithHeaders, notice } from "./api.js";
import { sameSettings } from "./settings-form.js";
import { ask } from "./dialogs.js";

export function createPresets(initial, form, action, onChange, devices) {
  let document = initial.document;
  let selectedId = document.selected_preset;
  let pendingId = selectedId;
  let hasSaved = initial.saved;
  let renderedRevision = -1;

  function selected() { return document.presets.find((preset) => preset.id === selectedId); }
  function savedValues() { return { ...selected().settings, ...document.launcher }; }
  const local=globalThis.document.querySelector('meta[name="gufo-token"]').content!=="lan";
  const npuSearch=$("template-npu-search");
  const body=$("prompt-body"),enabled=$("prompt-enabled"),model=$("model-select");
  const modelKey=row=>row.settings.model.replaceAll("\\","/").toLowerCase();
  const fields=["prompt","negative"].map(id=>({
    id,area:$(id+"-body"),toggle:$(id+"-enabled"),
    saved:()=>(id==="prompt"?selected().prompt:selected().prompt?.negative)??{text:"",enabled:false}
  }));
  const read=({area,toggle})=>({text:area.value,enabled:toggle.checked});
  const promptData=()=>local?{prompt:{...read(fields[0]),negative:read(fields[1])}}:{};
  const promptDirty=()=>local&&fields.some(({area,toggle,saved})=>area.value!==saved().text||toggle.checked!==saved().enabled);
  $("template-prompt").hidden=!local;
  const policy=createPolicy(initial,local,selected,onChange);
  function showPrompt(){
    policy.load();
    npuSearch.checked=selected().npu_search!==false;
    for(const {area,toggle,saved} of fields){
      area.value=saved().text;toggle.checked=saved().enabled;
    }
  }
  showPrompt();
  function promptState(){
    $("prompt-state").textContent=selected().name+" · System "+t(enabled.checked?"On":"Off")+" · Negative "+t(fields[1].toggle.checked?"On":"Off");
    for(const {id,area,toggle} of fields){
      $(id+"-count").textContent=area.value.length.toLocaleString(locale())+" / "+area.maxLength.toLocaleString(locale());
      $(id+"-clear").disabled=!area.value&&!toggle.checked;
      area.setCustomValidity(toggle.checked&&!area.value.trim()?t("Enter instructions or turn off the prompt."):"");
    }
  }
  function updatePrompt(value,area=body){
    area.value=value;
    area.dispatchEvent(new Event("input",{bubbles:true}));
    area.focus();
  }
  for(const {id,area,toggle} of fields){
    area.addEventListener("input",()=>{toggle.checked=!!area.value.trim();promptState()});
    toggle.addEventListener("change",promptState);
    $(id+"-clear").onclick=()=>updatePrompt("",area);
  }
  for(const [id,value] of [
    ["coding","Inspect the relevant code before editing. Prefer small, focused edits. Verify changes with targeted tests and report what you could not verify."],
    ["loop","If two attempts produce the same result, stop repeating them. Check the latest evidence and choose a different approach. Write large files in small, verifiable steps. Never repeat a block merely to extend output."]
  ])$("prompt-"+id).onclick=()=>{
    const next=[body.value.trimEnd(),value].filter(Boolean).join("\n\n");
    if(next.length<=body.maxLength&&!body.value.includes(value))updatePrompt(next);
  };
  $("new-template").hidden=!local;
  let activeGroup=null;
  function dirty() { return policy.dirty() || npuSearch.checked!==(selected().npu_search!==false) || promptDirty() || devices.dirty() || !sameSettings(form.values(), savedValues()); }

  function render() {
    promptState();
    $("new-template").disabled=!selected().settings.model;
    const group=modelKey(selected());
    if (renderedRevision !== document.revision || activeGroup!==group) {
      const byModel=new Map();
      for(const row of document.presets){
        if(row.available===false && row.id!==selectedId)continue;
        const id=modelKey(row);
        if(!byModel.has(id))byModel.set(id,row);
      }
      model.replaceChildren(...[...byModel].map(([key,row])=>new Option(row.model_label||row.name,row.id)));
      model.value=byModel.get(group).id;
      activeGroup=group;
      $("preset-select").replaceChildren(...document.presets.filter(row=>modelKey(row)===group).map((preset) => new Option(preset.name, preset.id)));
      renderedRevision = document.revision;
    }
    const first=document.presets.find(row=>modelKey(row)===group);
    if(model.value!==first.id)model.value=first.id;
    if ($("preset-select").value !== pendingId) $("preset-select").value = pendingId;

    $("delete-preset").disabled = document.presets.length === 1;
    text($("saved-state"), dirty() ? "Unsaved changes" : hasSaved ? "" : "Not saved yet");
  }

  async function change(request) {
    if(request.action==="save"||request.action==="create")Object.assign(request,policy.data(),promptData(),{npu_search:npuSearch.checked});
    const result = await api("presets", { ...request, revision: document.revision });
    document = result.document;
    hasSaved = true;
  }

  async function save() {
    if (!form.valid()) return false;
    if(!devices.valid())return false;
    await change({ action: "save", id: selectedId, settings: form.values() });
    await devices.save(selectedId);
    form.apply(savedValues());showPrompt();
    onChange();
    notice("Changes saved.", true);
    return true;
  }

  async function mayLeave() {
    if (!dirty()) return true;
    const choice = await ask($("unsaved-dialog"));
    return choice === "discard" || (choice === "save" && await save());
  }

  const select=$("preset-select");
  async function choose(next){
    if(next===selectedId)return true;
    pendingId=next;
    try{
      return await action(async()=>{
        if(!await mayLeave())return false;
        const latest=await api("settings");
        if(!latest.document.presets.some(row=>row.id===next))throw Error("Preset unavailable");
        document=latest.document;
        if(local && document.selected_preset!==next)
          await change({action:"select",id:next});
        selectedId=pendingId=next;
        form.apply(savedValues());showPrompt();
        await devices.refresh();
        devices.reset(selectedId);
        onChange();
        return true;
      });
    }finally{
      pendingId=selectedId;
      render();
    }
  }
  model.onchange=()=>choose(model.value);
  select.oninput=()=>{pendingId=select.value};
  select.onchange=()=>choose(select.value);
  $("save-button").addEventListener("click", () => action(save));

  for (const [button, operation] of [["new-template", "create"], ["rename-preset", "rename"]]) {
    $(button).addEventListener("click", () => action(async () => {
      if (operation === "create" && (!form.valid() || !devices.valid())) return;
      text($("preset-name-title"), operation === "create" ? "Save as a new preset" : "Rename preset");
      $("preset-name").value = operation === "create" ? "" : selected().name;
      if (await ask($("preset-name-dialog")) !== "save") return;
      await change({ action: operation, id: selectedId, name: $("preset-name").value,
                     ...(operation === "create" ? { settings: form.values() } : {}) });
      if (operation === "create") {
        selectedId = pendingId = document.selected_preset;
        form.apply(savedValues());showPrompt();
        await devices.save(selectedId);
        devices.reset(selectedId);
      }
      onChange();
      notice(operation === "create" ? "New preset saved." : "Preset renamed.", true);
    }));
  }

  $("delete-preset").addEventListener("click", () => action(async () => {
    if (!await mayLeave()) return;
    $("delete-preset-name").textContent = selected().name;
    if (await ask($("delete-dialog")) !== "delete") return;
    await change({ action: "delete", id: selectedId });
    selectedId = pendingId = document.selected_preset;
    form.apply(savedValues());showPrompt();
    devices.reset(selectedId);
    onChange();
    notice("Preset deleted.", true);
  }));

  $("export-presets").addEventListener("click", () => action(async () => {
    const { data: backup, headers } = await apiWithHeaders("presets/export");
    const link = Object.assign(window.document.createElement("a"), {
      href: URL.createObjectURL(new Blob([`${JSON.stringify(backup, null, 2)}
`], { type: "application/json" })),
      download: `gufo-presets-${new Date().toISOString().slice(0, 10)}.json`,
    });
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    if (headers.has("X-Gufo-Export-Warning")) {
      notice("Presets backed up: {count}. Unsaved form edits are not included. This backup is too large to import in one request (over 16 MiB); the download is still complete.",
        false, { count: backup.presets.length });
    } else {
      notice("Presets backed up: {count}. Unsaved form edits are not included.", true, { count: backup.presets.length });
    }
  }));

  $("import-presets").addEventListener("click", () => $("import-file").click());
  $("import-file").addEventListener("change", () => action(async () => {
    const [file] = $("import-file").files;
    $("import-file").value = "";
    if (!file) return;
    let data;
    try { data = JSON.parse(await file.text()); }
    catch { throw new Error("This is not a Gufo preset backup file."); }
    const result = await api("presets/import", { data, revision: document.revision });
    document = result.document;
    await devices.refresh();
    onChange();
    notice("Presets imported: {count}. Existing presets were not changed.", true, { count: result.imported });
  }));

  let applied = null;
  function acceptContext(update) {
    if (!update || update.revision < document.revision) return;
    const key = JSON.stringify(update);
    if (applied === key) return;
    const row = document.presets.find(p => p.id === update.id);
    if (!row) return;
    if (update.revision > document.revision) {
      // Only adopt the one server-side context edit. Preserve stale-tab protection.
      if (update.revision !== document.revision + 1 || row.settings.context !== update.previous) return;
      row.settings.context = update.actual;
      document.revision = update.revision;
      hasSaved = true;
    }
    applied = key;
    if (selectedId !== update.id) return;
    const field = $("context");
    if (field.value !== "" && [update.requested, update.previous].includes(Number(field.value))) {
      field.value = String(update.actual);
      queueMicrotask(onChange);
    }
    if (update.actual !== update.requested) {
      notice("Context updated to {count} tokens.",true,{count:update.actual});
    }
  }

  return { rows:()=>document.presets, get id() { return selectedId; }, dirty, render, acceptContext, save, choose, available:()=>selected().available!==false&&!!selected().settings.model, model:()=>savedValues().served_model_name };
}
