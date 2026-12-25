import { text } from "./i18n.js";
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
  function dirty() { return devices.dirty() || !sameSettings(form.values(), savedValues()); }

  function render() {
    if (renderedRevision !== document.revision) {
      $("preset-select").replaceChildren(...document.presets.map((preset) => new Option(preset.name, preset.id)));
      renderedRevision = document.revision;
    }
    if ($("preset-select").value !== pendingId) $("preset-select").value = pendingId;

    $("delete-preset").disabled = document.presets.length === 1;
    text($("saved-state"), dirty() ? "Unsaved changes" : hasSaved ? "" : "Not saved yet");
  }

  async function change(request) {
    const result = await api("presets", { ...request, revision: document.revision });
    document = result.document;
    hasSaved = true;
  }

  async function save() {
    if (!form.valid()) return false;
    if(!devices.valid())return false;
    await change({ action: "save", id: selectedId, settings: form.values() });
    await devices.save(selectedId);
    form.apply(savedValues());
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
  select.oninput=()=>{pendingId=select.value};
  select.onchange=()=>{
    const next=select.value;
    pendingId=selectedId;
    if(next===selectedId)return;
    action(async()=>{
      if(!await mayLeave())return;
      selectedId=pendingId=next;
      form.apply(savedValues());
      devices.reset(selectedId);
      onChange();
    });
  };
  $("save-button").addEventListener("click", () => action(save));

  for (const [button, operation] of [["save-as-preset", "create"], ["rename-preset", "rename"]]) {
    $(button).addEventListener("click", () => action(async () => {
      if (operation === "create" && (!form.valid() || !devices.valid())) return;
      text($("preset-name-title"), operation === "create" ? "Save as a new preset" : "Rename preset");
      $("preset-name").value = operation === "create" ? "" : selected().name;
      if (await ask($("preset-name-dialog")) !== "save") return;
      await change({ action: operation, id: selectedId, name: $("preset-name").value,
                     ...(operation === "create" ? { settings: form.values() } : {}) });
      if (operation === "create") {
        selectedId = pendingId = document.selected_preset;
        form.apply(savedValues());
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
    form.apply(savedValues());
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
      notice("Presets backed up: {count}. Unsaved form edits are not included. This backup is too large to import in one request (over 1 MiB); the download is still complete.",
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

  return { get id() { return selectedId; }, dirty, render, acceptContext, save };
}
