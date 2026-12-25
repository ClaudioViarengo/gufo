import { $, api } from "./api.js";
const field=$("evo-idle"), save=$("evo-idle-save"), note=$("evo-idle-note");
async function update(write) {
  save.disabled=true;
  try {
    const data=await api("performance/vision",write?{seconds:field.valueAsNumber}:undefined);
    field.value=data.seconds;
    field.disabled=false;
    if(write)note.textContent="Salvato per entrambi i modelli. Il valore si applica al prossimo avvio del motore EVO 2.";
  }catch(e){note.textContent=e.message}
  finally{save.disabled=field.disabled}
}
save.onclick=()=>{if(field.value && field.reportValidity())update(true)};
update(false);
