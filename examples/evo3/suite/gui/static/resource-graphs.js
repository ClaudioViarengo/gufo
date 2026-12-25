import {t,locale} from "./i18n.js";
// Resource history for Gufo. Times are supplied by the PC, independent of the client's clock.
const $=id=>document.getElementById("pf-"+id);
const number=(value,unit="")=>{
  if(!Number.isFinite(value))return "—";
  if(unit==="%" && value>0 && value<0.01)return "<0,01%";
  return value.toLocaleString(locale(),{maximumFractionDigits:2})+unit;
};
const clock=stamp=>new Date(stamp*1000).toLocaleTimeString(locale(),{hour12:false});
const percent=v=>number(v,"%");
const duration=180;

export async function resourceHistory(data){
  data.npu_series=data.series.map(({at,pid,npu,npu_model,npu_search})=>({at,pid,npu,npu_model,npu_search}));
}

function scale(peak){
  return [1,2,5,10,20,50,100].find(n=>n>=peak)??100;
}
function chart(key,name,unit){
  const canvas=$(key),panel=canvas.closest("article"),title=panel.querySelector("h3");
  const heading=document.createElement("span"),value=document.createElement("strong");
  heading.textContent=name;
  title.replaceChildren(heading,value);
  panel.classList.add("resource","resource-"+key);
  const details=panel.querySelector("small"),summary=document.createElement("div");
  summary.className="resource-summary";
  details.before(summary);
  const hint=document.createElement("output");
  hint.className="resource-tip";hint.hidden=true;
  const graph=document.createElement("div");
  graph.className="resource-chart";
  canvas.before(graph);graph.append(canvas,hint);
  canvas.tabIndex=0;
  canvas.setAttribute("role","img");

  const show=x=>number(x,unit);
  let rows=[],pointer=null,timer;
  function paint(){
    if(!canvas.clientWidth)return;
    const box=canvas.getBoundingClientRect(),width=box.width,height=box.height,dpr=devicePixelRatio||1;
    const ctx=canvas.getContext("2d");
    canvas.width=Math.round(width*dpr);canvas.height=Math.round(height*dpr);
    ctx.scale(dpr,dpr);
    const css=getComputedStyle(canvas),color=css.getPropertyValue("--trace").trim();
    const top=10,bottom=height-21,left=44,right=width-10,end=rows.at(-1)?.at??0;
    const axisMax=key==="r"?total:key==="g"?100:scale(max);
    const x=t=>left+(right-left)*(1-(end-t)/duration);
    const y=v=>bottom-(bottom-top)*Math.min(1,Math.max(0,v/axisMax));
    ctx.lineWidth=1;ctx.font="11px system-ui";ctx.fillStyle=css.getPropertyValue("--muted").trim();
    ctx.strokeStyle=css.getPropertyValue("--line").trim();ctx.textAlign="right";
    ctx.setLineDash([3,3]);
    for(const fraction of [0,.5,1]){
      const pos=y(axisMax*fraction);
      ctx.beginPath();ctx.moveTo(left,pos);ctx.lineTo(right,pos);ctx.stroke();
      ctx.fillText(number(axisMax*fraction,unit==="%"?"%":""),left-6,pos+3.5);
    }
    ctx.setLineDash([]);ctx.textAlign="left";ctx.fillText("−3 min",left,height-5);
    ctx.textAlign="center";ctx.fillText("−90 s",(left+right)/2,height-5);
    ctx.textAlign="right";ctx.fillText(t("Now"),right,height-5);
    ctx.lineWidth=1.9;ctx.lineJoin="round";ctx.lineCap="round";
    function draw(run){
      if(!run.length)return;
      const a=run[0],z=run.at(-1);
      const path=new Path2D();path.moveTo(x(a.at),y(a.v));
      for(const row of run.slice(1))path.lineTo(x(row.at),y(row.v));
      const area=new Path2D(path);
      area.lineTo(x(z.at),bottom);area.lineTo(x(a.at),bottom);area.closePath();
      ctx.fillStyle=color;ctx.globalAlpha=.12;ctx.fill(area);
      ctx.globalAlpha=1;ctx.strokeStyle=color;ctx.stroke(path);
      ctx.beginPath();ctx.arc(x(z.at),y(z.v),2.6,0,Math.PI*2);ctx.fill();
    }
    let run=[];
    for(const row of rows){
      if(!Number.isFinite(row.v) || (run.length && row.at-run.at(-1).at>5.5)){
        draw(run);run=[];
      }
      if(Number.isFinite(row.v))run.push(row);
    }
    draw(run);
    const measured=rows.filter(p=>Number.isFinite(p.v));
    hint.hidden=true;
    if(!measured.length){
      ctx.fillStyle=css.getPropertyValue("--muted").trim();ctx.textAlign="center";
      ctx.fillText(t("Waiting for data"),(left+right)/2,bottom-13);
    }else if(pointer!=null){
      const hit=measured.reduce((a,b)=>Math.abs(x(a.at)-pointer)<Math.abs(x(b.at)-pointer)?a:b);
      ctx.lineWidth=1;ctx.strokeStyle=color;
      ctx.beginPath();ctx.moveTo(x(hit.at),top);ctx.lineTo(x(hit.at),bottom);ctx.stroke();
      ctx.fillStyle=color;ctx.beginPath();ctx.arc(x(hit.at),y(hit.v),3.7,0,Math.PI*2);ctx.fill();
      hint.textContent=clock(hit.at)+" · "+show(hit.v);
      hint.hidden=false;
      hint.style.left=Math.max(2,Math.min(width-hint.offsetWidth-2,x(hit.at)-hint.offsetWidth/2))+"px";
      hint.style.top=(y(hit.v)<44?bottom-25:3)+"px";
    }
  }
  function release(){pointer=null;paint()}
  function inspect(e){
    pointer=e.clientX-canvas.getBoundingClientRect().left;
    clearTimeout(timer);
    if(e.pointerType!=="mouse")timer=setTimeout(release,3500);
    paint()
  }
  canvas.addEventListener("pointermove",inspect);
  canvas.addEventListener("pointerdown",inspect);
  canvas.addEventListener("pointerleave",e=>{if(e.pointerType==="mouse")release()});
  canvas.addEventListener("blur",release);
  canvas.addEventListener("keydown",e=>{
    if(e.key==="Escape")return release();
    if(!["ArrowLeft","ArrowRight"].includes(e.key))return;
    e.preventDefault();
    const right=canvas.clientWidth-10;
    pointer=Math.max(44,Math.min(right,(pointer??right)+(e.key==="ArrowLeft"?-1:1)*2.1*(right-44)/duration));
    paint()
  });
  new ResizeObserver(paint).observe(canvas);
  let total=1,max=0;
  return function update(samples,field,base,legend){
    heading.textContent=t(name);
    canvas.title=t("Tap or use the arrow keys to inspect samples.");
    total=base||1;
    const end=samples.at(-1)?.at??0;
    rows=samples.filter(p=>end-p.at<=duration).map(p=>({at:p.at,v:p[field]}));
    const valid=rows.map(p=>p.v).filter(Number.isFinite);
    max=valid.length?Math.max(...valid):0;
    const latest=rows.at(-1)?.v;
    value.textContent=show(latest);
    summary.textContent=valid.length?
      t("Average")+" "+show(valid.reduce((s,n)=>s+n,0)/valid.length)+" · "+(key==="r"?t("Minimum")+" "+show(Math.min(...valid)):t("Peak")+" "+show(max)):
      t("Measurement unavailable");
    details.textContent=legend;
    canvas.setAttribute("aria-label",t(name)+" "+value.textContent+". "+summary.textContent+". "+legend);
    paint()
  };
}

export function createResourceGraphs(){
  const grid=$("g").closest(".pf-grid");
  grid.classList.add("resource-grid");
  const npu=document.createElement("article");
  npu.innerHTML='<h3 id="pf-npu"></h3><canvas id="pf-n" height="90"></canvas><small id="pf-npu-detail"></small>';
  $("g").closest("article").after(npu);
  const gpu=chart("g","Gufo GPU","%"),neural=chart("n","System NPU","%"),ram=chart("r","Available RAM"," GiB");
  return function render(data){
    const live=data.series.filter(p=>p.pid===data.pid);
    const nSeries=data.npu_series??data.series;
    const last=nSeries.at(-1);
    gpu(live,"gpu",100,t("Busiest engine in the process"));
    neural(nSeries,"npu",100,Number.isFinite(last?.npu)?
      t("Model")+" "+percent(last.npu_model)+" · "+t("Search")+" "+percent(last.npu_search)+" · "+t("Auto scale"):
      (last?t("NPU counter unavailable"):t("Detecting NPU…")));
    ram(data.series,"avail",data.ram.total,t("Total")+" "+number(data.ram.total," GiB")+" · "+data.series.length+" "+t("samples"));
  };
}
