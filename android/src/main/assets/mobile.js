"use strict";
(() => {
  const main = document.getElementById("main");
  const sheetLayer = document.getElementById("sheet-layer");
  const dash = "\u2014";
  const icons = {
    scorecard: "M3 19h18M5 16v-4h3v4M11 16V8h3v8M17 16V4h3v12",
    tests: "M6 5h12v16H6zM9 5V3h6v2M9 10h6M9 14h6M9 18h4",
    trends: "M3 4v16h18M5 15l4-4 4 2 7-8",
    changes: "M3 7h14m-4-4 4 4-4 4M21 17H7m4-4-4 4 4 4",
    whatif: "M3 6h7m4 0h7M3 12h11m4 0h3M3 18h3m4 0h11M10 4v4m4 2v4m-8 2v4",
    models: "M12 3l9 5-9 5-9-5zM3 12l9 5 9-5M3 16l9 5 9-5"
  };
  const labels = {scorecard:"Scorecard",tests:"Test log",trends:"Trends",changes:"Changes",whatif:"What if?",models:"Models"};
  const session = {page:"scorecard", state:null, metric:null, original:null, dirty:false, fields:null,
    term:"", mode:"Body score", trendTarget:null, compare:null, days:null, changePending:false};
  let toastTimer;
  let sheetTrigger = null;
  let sheetFocus = null;
  function el(tag, props = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, val] of Object.entries(props || {})) {
      if (val === null || val === undefined) continue;
      if (key === "class" || key === "className") node.className = val;
      else if (key.startsWith("on") && typeof val === "function") node.addEventListener(key.slice(2).toLowerCase(), val);
      else if (key === "style" && typeof val === "object") Object.assign(node.style,val);
      else if (key === "dataset" && typeof val === "object") Object.assign(node.dataset,val);
      else if (key in node && !key.startsWith("aria")) node[key] = val;
      else node.setAttribute(key,String(val));
    }
    for (const child of children.flat(Infinity)) {
      if (child !== null && child !== undefined) node.append(child instanceof Node ? child : String(child));
    }
    return node;
  }
  function button(label, callback, css = "", props = {}) {
    return el("button",{type:"button",class:css,onClick:callback,...props},label);
  }
  function icon(path) {
    const node = document.createElementNS("http://www.w3.org/2000/svg","svg");
    node.setAttribute("viewBox","0 0 24 24");
    node.setAttribute("aria-hidden","true");
    const shape=document.createElementNS(node.namespaceURI,"path");
    shape.setAttribute("d",path);node.append(shape);return node;
  }
  function toast(text, error = false) {
    const node=document.getElementById("notice");
    node.textContent=text;node.className=error ? "error" : "";node.hidden=false;
    clearTimeout(toastTimer);toastTimer=setTimeout(()=>{node.hidden=true;},error?6500:3400);
  }
  function api(method,payload={}) {
    const reply=JSON.parse(window.TrackMeat.call(method,JSON.stringify(payload)));
    if (!reply.ok) throw new Error(reply.error || "Could not complete this action.");
    return reply.data;
  }
  function perform(fn) {
    try { return fn(); }
    catch(error){toast(error.message || String(error),true);return false;}
  }
  const num = new Intl.NumberFormat("en-US",{maximumFractionDigits:2});
  const fixed = new Intl.NumberFormat("en-US",{minimumFractionDigits:2,maximumFractionDigits:2});
  const pts = value => typeof value === "number" && Number.isFinite(value) ? fixed.format(value) : dash;
  const delta = value => typeof value === "number" && Number.isFinite(value) ? (value>0?"+":"")+fixed.format(value) : dash;
  function rawText(metric,value) {
    if(value==null)return "";
    if(value==="U")return "U";
    if(metric.kind==="duration") {
      const whole=Math.floor(value);
      const minutes=Math.floor(whole/60);
      const secs=whole%60;
      let decimal=String(value);
      const fraction=decimal.includes(".") ? decimal.slice(decimal.indexOf(".")+1) : "";
      return minutes+":"+String(secs).padStart(2,"0")+(fraction?"."+fraction:"");
    }
    return String(value);
  }
  function fmt(metric,value,units=true) {
    if(value==null || !metric)return dash;
    if(value==="U")return "Unable";
    const text=rawText(metric,value);
    return text+(units && metric.kind!=="duration" ? " "+metric.unit : "");
  }
  function stamp(date=new Date()) {
    const pad=n=>String(n).padStart(2,"0");
    return date.getFullYear()+"-"+pad(date.getMonth()+1)+"-"+pad(date.getDate())+" "+
      pad(date.getHours())+":"+pad(date.getMinutes())+":"+pad(date.getSeconds());
  }
  const metricById=id=>session.state.catalog.find(m=>m.id===Number(id));
  const version=()=>session.state.models.find(v=>v.id===session.state.selected_model);
  const eventFor=id=>version().events.find(e=>e.ids.includes(id));
  const rows=()=>session.state.observations.filter(r=>r.timestamp<=(session.state.cutoff || stamp()));
  const byNewest=(a,b)=>b.timestamp.localeCompare(a.timestamp);
  const card=(...children)=>el("section",{class:"card"},...children);
  const head=(text,action)=>el("div",{class:"page-head"},el("h1",{},text),action);
  const stat=(label,value)=>el("div",{class:"stat"},el("small",{},label),el("strong",{},value));
  function selectField(name,opts,value,change) {
    const select=el("select",{"aria-label":name,onChange:e=>change(e.target.value)});
    for(const [key,text] of opts)select.append(el("option",{value:key},text));
    select.value=value == null ? "" : String(value);
    return el("label",{class:"field"},name,select);
  }
  function gridTable(headers,records) {
    return el("div",{class:"scroll-table"},el("table",{},
      el("thead",{},el("tr",{},headers.map(h=>el("th",{scope:"col"},h)))),
      el("tbody",{},records.map(row=>el("tr",{},row.map(c=>el("td",{},c)))))));
  }
  function refreshState(){
    const previous=session.state;
    const next=api("state");
    session.state=next;
    const changedFile=previous && previous.file_name!==next.file_name;
    if(changedFile||session.changePending){
      session.metric=null;session.original=null;session.fields=null;session.dirty=false;session.term="";
      if(window.TMAnalysis?.reset)window.TMAnalysis.reset();
    }
    session.changePending=false;
    updateContext();
  }
  function updateContext(){
    const state=session.state;
    const ctl=document.getElementById("model-button");
    ctl.textContent=version().name+(state.cutoff?"  \u00b7  "+state.cutoff:"")+"  \u25be";
    document.getElementById("filename").textContent=state.file_name || "Workbook";
  }
  function refresh() {
    return perform(()=>{
      const editing=session.page==="tests" && session.dirty;
      refreshState();
      if(!(editing && session.dirty))render();
      return true;
    });
  }
  function go(page) {
    if(!(page in labels))return false;
    if(!commitDraft())return false;
    if(page==="tests"){session.metric=null;session.original=null;session.fields=null;}
    session.page=page;closeSheet();render();window.scrollTo(0,0);return true;
  }
  function showTest(id,record=null) {
    if(!commitDraft())return false;
    if(!metricById(id))return false;
    session.page="tests";session.metric=Number(id);session.original=record;session.fields=null;session.dirty=false;
    render();window.scrollTo(0,0);return true;
  }
  function showTrend(mode,target) {
    session.mode=mode;session.trendTarget=target;go("trends");
  }
  function fileAction(action) {
    if(!commitDraft())return false;
    closeSheet();
    if(["open","new","demo","migrate"].includes(action))session.changePending=true;
    return perform(()=>{window.TrackMeat.pick(action);return true;});
  }
  function closeSheet() {
    if(sheetLayer.hidden)return;
    if (sheetFocus?.querySelector("#peer-panel")) window.TMPeer?.closed();
    sheetLayer.hidden=true;sheetLayer.replaceChildren();
    document.body.style.overflow="";
    if(sheetTrigger && sheetTrigger.isConnected)sheetTrigger.focus({preventScroll:true});
    sheetTrigger=null;sheetFocus=null;
  }
  function openSheet(title,...content) {
    const trigger=document.activeElement;
    closeSheet(); sheetTrigger=trigger;
    const dismiss=button("Close",closeSheet,"quiet");
    const dialog=el("section",{class:"sheet",role:"dialog","aria-modal":"true","aria-label":title},
      el("div",{class:"sheet-title"},el("h2",{},title),dismiss),...content);
    sheetLayer.replaceChildren(dialog);sheetLayer.hidden=false;
    document.body.style.overflow="hidden";sheetFocus=dialog;dismiss.focus({preventScroll:true});
  }
  function workbookMenu() {
    if(!commitDraft())return;
    openSheet("Workbook",session.state?el("p",{class:"muted"},session.state.file_name || "Current workbook"):null,
      el("div",{class:"file-grid"},...[["open","Open workbook"],["new","New workbook"],["copy","Save a copy"],["demo","Open demo"],["migrate","Migrate old log"],["calc","Open in Calc"],["reload","Reload workbook"]].map(([a,t])=>button(t,()=>fileAction(a))), button("Device sync",()=>window.TMPeer.open())));
  }
  function settings(){
    if(!session.state || !commitDraft())return;
    const s=session.state;
    const models=selectField("Scoring model",s.models.map(v=>[v.id,v.name+" ["+v.id+"]"]),s.selected_model,
      id=>perform(()=>{api("select_model",{id});refreshState();render();settings();}));
    const cutoff=el("input",{type:"text",value:s.cutoff || "",placeholder:"YYYY-MM-DD HH:MM:SS",autocapitalize:"off","aria-label":"As of"});
    const apply=v=>perform(()=>{api("set_cutoff",{cutoff:v||null});closeSheet();refresh();});
    openSheet("Scoring model & time",models,el("label",{class:"field"},"As of",cutoff),
      el("div",{class:"actions"},button("Apply time",()=>apply(cutoff.value.trim()),"primary"),button("Latest",()=>apply(null))));
  }
  function buildNav(){
    const inner=el("div",{class:"nav-inner"});
    for(const key of Object.keys(labels)){
      const b=button("",()=>go(key),"",{"aria-label":labels[key],id:"nav-"+key});
      b.replaceChildren(icon(icons[key]),el("span",{},labels[key]));inner.append(b);
    }
    document.getElementById("navigation").replaceChildren(inner);
  }
  function render(){
    for(const key of Object.keys(labels)){
      const b=document.getElementById("nav-"+key);
      b.classList.toggle("active",session.page===key);
      if(session.page===key)b.setAttribute("aria-current","page");else b.removeAttribute("aria-current");
    }
    main.replaceChildren();
    if(!session.state) return;
    if(session.page==="scorecard")drawScorecard();
    else if(session.page==="tests")session.metric===null ? drawTestList() : drawEditor();
    else if(session.page==="trends")drawTrends();
    else if(window.TMAnalysis)perform(()=>window.TMAnalysis.render(session.page,app));
  }
  function drawScorecard(){
    const s=session.state.snapshot;
    const data=session.state.timeline || [];
    const eligible=data.map(r=>r.overall).filter(Number.isFinite);
    const top=el("section",{class:"card hero"},
      el("div",{class:"hero-top"},el("div",{},el("h1",{},"Body score"),el("div",{class:"hero-number"},pts(s.overall))),
        el("div",{class:"hero-detail"},el("span",{},"Left"),el("b",{},pts(s.left)),el("span",{},"Right"),el("b",{},pts(s.right)))),
      el("div",{class:"small"},s.count+" / "+s.total+" measurements recorded"),
      el("span",{class:"coverage"},el("i",{style:{width:(s.total?s.count/s.total*100:0)+"%"}})),
      el("div",{class:"hero-chart-head"},button("Score history  \u2197\uFE0E",()=>showTrend("Body score",null)),
        el("span",{},eligible.length?"Best  "+pts(eligible.reduce((a,b)=>Math.max(a,b))):"")),
      plot([{name:"Body",values:data.map(r=>[r.timestamp,r.overall])}],{dark:true,steps:true,small:true}));
    const groups=Object.entries(s.groups);
    const weight=groups.reduce((a,[,g])=>a+g.weight,0);
    const max=groups.reduce((a,[,g])=>Math.max(a,g.combined || 0),1000);
    const scores=el("div",{class:"score-list"});
    for(const [name,g] of groups) {
      const b=button("",()=>showTrend("Category",name),"score-row");
      b.append(el("span",{class:"score-name"},name),el("strong",{},pts(g.combined)),
        el("small",{class:"score-meta"},(g.weight/weight*100).toFixed(0)+"% weight  \u00b7  "+g.count+"/"+g.total+" tested"),
        el("span",{class:"bar-track span-2"},el("span",{style:{width:((g.combined||0)/max*100)+"%"}})));
      scores.append(b);
    }
    const pairs=version().events.filter(e=>e.ids.length===2);
    const details=el("details",{},el("summary",{},"Left and right grades"),
      gridTable(["Measurement","Left","Right","Combined"],pairs.map(e=>{
        const pair=s.events[e.name];
        const weak=Number(pair.left||0)<=Number(pair.right||0)?e.ids[0]:e.ids[1];
        return [button(e.name,()=>showTest(weak),"cell-button"),pts(pair.left),pts(pair.right),pts(pair.combined)];
      })));
    const recent=rows().sort(byNewest).slice(0,40);
    const recentPanel=card(el("div",{class:"section-head"},el("h2",{},"Recent results"),button("Log a result",()=>go("tests"),"primary")));
    if(s.oldest)recentPanel.append(el("p",{class:"muted"},"Oldest input in this score: "+s.oldest));
    recentPanel.append(recent.length ? el("div",{class:"records"},recent.map(r=>{
      const m=metricById(r.id);
      const btn=button("",()=>showTest(r.id,r),"record-row");
      btn.append(el("span",{},m.name),el("strong",{},fmt(m,r.value)),el("small",{},r.timestamp),el("small",{class:"score"},pts(r.grade)+" pts"));
      return btn;
    })) : el("p",{class:"empty"},"Your first test starts your score history."));
    recentPanel.append(button("Explain the score change",()=>go("changes"),"quiet"));
    main.append(top,card(el("h2",{},"Category scores"),scores,details),recentPanel);
  }
  function latestRow(m){return session.state.snapshot.metrics[m.id]?.current || null;}
  function drawTestList(){
    const list=el("section",{class:"card panel-flat","aria-label":"Measurements"});
    const search=el("input",{type:"search",value:session.term,placeholder:"Find a measurement","aria-label":"Find a measurement"});
    const fill=()=>{
      list.replaceChildren(el("div",{class:"log-header"},el("span",{},"Measurement"),el("span",{},"Latest Result"),el("span",{},"Latest Score")));
      const matches=session.state.catalog.filter(m=>m.name.toLowerCase().includes(session.term.trim().toLowerCase()));
      for(const m of matches) {
        const r=latestRow(m);
        const b=button("",()=>showTest(m.id),"test-item");
        b.append(el("span",{},m.name),el("span",{},r?fmt(m,r.value):dash),el("span",{},r?pts(r.grade):dash));list.append(b);
      }
      if(!matches.length)list.append(el("p",{class:"empty",style:{padding:"12px"}},"No matching measurements."));
    };
    search.addEventListener("input",()=>{session.term=search.value;fill();});
    fill();
    main.append(head("Test log",button("Add test",()=>{
      if(window.TMAnalysis?.addTest){go("models");window.TMAnalysis.addTest(app);}
    })),search,list);
  }
  function backToList(){
    if(!commitDraft())return false;
    session.metric=null;session.original=null;session.fields=null;
    render();window.scrollTo(0,0);return true;
  }
  function editInput(label,initial,opts={}){
    const input=el(opts.multi?"textarea":"input",{value:initial==null?"":String(initial),"aria-label":label,autocapitalize:"off",autocomplete:"off"});
    if(opts.inputmode)input.inputMode=opts.inputmode;
    if(opts.placeholder)input.placeholder=opts.placeholder;
    if(opts.maxLength)input.maxLength=opts.maxLength;
    input.addEventListener("input",()=>{session.dirty=true;});
    return {input,wrap:el("label",{class:"field"+(opts.wide?" span-2":"")},label,input)};
  }
  function drawEditor(){
    const m=metricById(session.metric);
    if(!m){session.metric=null;drawTestList();return;}
    const e=eventFor(m.id);
    const history=rows().filter(r=>r.id===m.id).sort(byNewest);
    const current=latestRow(m);
    const valid=history.filter(r=>typeof r.value==="number");
    const best=valid.reduce((a,b)=>a==null || (m.direction==="lower"?b.value<a.value:b.value>a.value)?b:a,null);
    const r=session.original;
    const time=editInput("Date/Time",r?.timestamp || session.state.cutoff || stamp(),{wide:true,placeholder:"YYYY-MM-DD HH:MM:SS"});
    const value=editInput("Result ("+m.unit+")",r?rawText(m,r.value):"",{wide:true,placeholder:m.kind==="duration"?"m:ss or seconds":"Result or U"});
    const bw=editInput("Body weight (lb)",r?.body_weight,{inputmode:"decimal"});
    const assist=editInput("Six-rep assistance (lb)",r?.assistance,{inputmode:"decimal"});
    const notes=editInput("Notes",r?.notes || "",{wide:true,multi:true});
    const assistContainer=el("div",{class:"form-grid span-2"},bw.wrap,assist.wrap);
    const support=session.state.models.some(v=>v.events.some(ev=>ev.assist && ev.ids.includes(m.id)));
    function showAssist(){
      const text=value.input.value.trim();
      assistContainer.hidden=!(support && text!=="" && Number(text)===0);
    }
    value.input.addEventListener("input",showAssist);showAssist();
    session.fields={time:time.input,value:value.input,notes:notes.input,bw:bw.input,assist:assist.input,assistContainer};
    const form=el("form",{class:"card",onSubmit:ev=>{ev.preventDefault();saveEditor(true);}},
      el("div",{class:"section-head"},el("h2",{},r?"Edit result":"New result"),r?button("New",()=>newObservation()):null),
      el("div",{class:"form-grid"},time.wrap,value.wrap,assistContainer,notes.wrap),
      el("p",{class:"muted"},"U records an attempt you could not complete."),
      el("div",{class:"actions"},el("button",{class:"primary",type:"submit"},"Save result"),
        button("Discard edits",()=>{session.dirty=false;render();},"quiet"),
        r?button("Delete",()=>confirmDelete(),"danger"):null));
    const summary=el("div",{class:"stat-grid"},stat("Latest Result",current?fmt(m,current.value):dash),
      stat("Latest Score",current?pts(current.grade):dash),stat("Best to date",best?fmt(m,best.value):dash));
    const about=card(el("h1",{},m.name),el("p",{class:"muted"},(e?e.group:"Outside this scoring model")+"  \u00b7  Test "+m.id),summary);
    if(e && e.ids.length===2){
      const paired=session.state.snapshot.events[e.name];
      about.append(el("p",{class:"muted"},"Left "+pts(paired.left)+"   /   Right "+pts(paired.right)+"   /   Combined "+pts(paired.combined)));
    }
    about.append(el("details",{},el("summary",{},"Test protocol"),el("p",{class:"small"},m.protocol)));
    const historyCard=card(el("h2",{},"Result history"));
    if(history.length) historyCard.append(el("div",{class:"records"},history.map(row=>{
      const b=button("",()=>showTest(m.id,row),"record-row",{"aria-label":"Edit result at "+row.timestamp});
      b.append(el("span",{},row.timestamp),el("strong",{},fmt(m,row.value)),
        el("small",{},row.notes || ""),el("small",{class:"score"},pts(row.grade)+" pts"));
      return b;
    })));else historyCard.append(el("p",{class:"empty"},"No results for this test at the selected time."));
    main.append(button("\u2190  All measurements",backToList,"back-link"),about,form,historyCard);
  }
  function newObservation(){
    if(!commitDraft())return;
    session.original=null;session.fields=null;session.dirty=false;
    render();
    session.fields?.value.focus();
  }
  function commitDraft(){return !session.dirty || saveEditor(false);}
  function saveEditor(redraw){
    if(!session.fields || session.metric===null)return true;
    return perform(()=>{
      const f=session.fields;
      if(!f.value.value.trim()){
        if(!session.original&&!f.notes.value.trim()&&!redraw){session.dirty=false;return true;}
        throw new Error("Enter a result or U.");
      }
      const rec={id:session.metric,timestamp:f.time.value.trim(),value:f.value.value.trim(),notes:f.notes.value.trim()};
      if(!f.assistContainer.hidden){
        for(const [k,entry] of [["body_weight",f.bw],["assistance",f.assist]]){
          const text=entry.value.trim();
          if(text){const val=Number(text);if(!Number.isFinite(val))throw new Error("Enter numeric pounds.");rec[k]=val;}
        }
      }
      const original=session.original;
      const next=api("save",{record:rec,original});
      session.dirty=false;
      if(next?.catalog){session.state={...next,file_name:next.file_name || session.state.file_name};updateContext();}
      else refreshState();
      let key=rec.timestamp.replace("T"," ");
      if(key.length===10)key+=" 00:00:00";
      else if(key.length===16)key+=":00";
      session.original=session.state.observations.find(item=>item.id===rec.id && item.timestamp===key)||null;
      if(redraw){render();toast("Result saved.");}
      return true;
    })===true;
  }
  function confirmDelete(){
    const original=session.original;
    if(!original)return;
    openSheet("Delete this result?",el("p",{},metricById(original.id).name+"  \u00b7  "+original.timestamp),
      el("div",{class:"actions"},button("Cancel",closeSheet),button("Delete result",()=>perform(()=>{
        api("delete",{original});session.original=null;session.dirty=false;session.fields=null;closeSheet();refresh();toast("Result deleted.");
      }),"danger")));
  }
  function plot(series, {dark=false,small=false,steps=false,format=pts}={}){
    const box=el("figure",{class:"plot"});
    const normalizeTime=t=>Date.parse(t.replace(" ","T")+"Z");
    const stamped=series.map(s=>({name:s.name,values:s.values.map(([t,y])=>({t,y,x:normalizeTime(t)})).filter(p=>Number.isFinite(p.x))}));
    const points=stamped.flatMap(s=>s.values.filter(p=>Number.isFinite(p.y)));
    if(!points.length){
      box.append(el("figcaption",{class:"empty"},small?"Record a result to start the chart.":"No results in this time range."));
      return box;
    }
    const W=420,H=small?104:213,l=small?5:48,r=10,t=8,b=small?21:25;
    const xmin=points.reduce((a,p)=>Math.min(a,p.x),Infinity),xmax=points.reduce((a,p)=>Math.max(a,p.x),-Infinity);
    const lo=points.reduce((a,p)=>Math.min(a,p.y),Infinity),hi=points.reduce((a,p)=>Math.max(a,p.y),-Infinity);
    const pad=hi===lo?Math.max(Math.abs(hi)*.03,1):(hi-lo)*.1;
    const ymin=lo>=0?Math.max(0,lo-pad):lo-pad,ymax=hi+pad;
    const y=v=>H-b-(v-ymin)/(ymax-ymin)*(H-b-t);
    const x=v=>xmin===xmax?(l+W-r)/2:l+(v-xmin)/(xmax-xmin)*(W-r-l);
    const axis=dark?"#d4e7d5":"#53675e";
    const grid=dark?"#49695b":"#dae3d9";
    const colors=dark?["#c5ef96","#ffd399"]:["#236a51","#a3582b"];
    const svgNS="http://www.w3.org/2000/svg";
    const shape=(tag,attrs,text)=>{
      const n=document.createElementNS(svgNS,tag);
      for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));
      if(text!=null)n.textContent=text;
      return n;
    };
    const graph=shape("svg",{viewBox:"0 0 "+W+" "+H,role:"img","aria-label":series.map(s=>s.name).join(" and ")+" over time"});
    for(let i=0;i<(small?2:4);i++){
      const frac=i/(small?1:3);
      const yy=t+frac*(H-b-t);
      graph.append(shape("line",{x1:l,x2:W-r,y1:yy,y2:yy,stroke:grid}));
      if(!small)graph.append(shape("text",{x:l-5,y:yy+3,"text-anchor":"end",fill:axis},format(ymax-frac*(ymax-ymin))));
    }
    const stamps=Array.from(new Map(stamped.flatMap(s=>s.values.map(p=>[p.x,p.t])))).sort((a,b)=>a[0]-b[0]).filter(([v])=>v>=xmin&&v<=xmax);
    const first=stamps[0][1],last=stamps[stamps.length-1][1];
    const firstText=first.slice(0,10)===last.slice(0,10)&&first!==last?first.slice(11,19):first.slice(0,10);
    const lastText=first.slice(0,10)===last.slice(0,10)&&first!==last?last.slice(11,19):last.slice(0,10);
    graph.append(shape("text",{x:l,y:H-3,fill:axis},firstText));
    if(first!==last)graph.append(shape("text",{x:W-r,y:H-3,fill:axis,"text-anchor":"end"},lastText));
    stamped.forEach((s,i)=>{
      let segment=[],isolated=[];
      function draw(){
        if(segment.length===1)isolated.push(segment[0]);
        if(segment.length>1){
          let d="M"+x(segment[0].x)+","+y(segment[0].y);
          for(const p of segment.slice(1)){
            d+=steps?" H"+x(p.x)+" V"+y(p.y):" L"+x(p.x)+","+y(p.y);
          }
          graph.append(shape("path",{d,fill:"none",stroke:colors[i],"stroke-width":small?2.6:2.2,"stroke-linejoin":"round","stroke-dasharray":i?"5 4":"none"}));
        }
        segment=[];
      }
      for(const p of s.values){
        if(Number.isFinite(p.y))segment.push(p);else draw();
      }
      draw();
      const end=s.values.filter(p=>Number.isFinite(p.y)).pop();
      if(end)isolated.push(end);
      for(const p of isolated)graph.append(shape("circle",{cx:x(p.x),cy:y(p.y),r:2.8,fill:colors[i]}));
    });
    const guide=shape("line",{y1:t,y2:H-b,stroke:axis,"stroke-dasharray":"2,3",visibility:"hidden"});
    graph.append(guide);box.append(graph);
    const readout=el("figcaption",{class:"readout","aria-live":"polite"});readout.hidden=true;box.append(readout);
    function inspect(event){
      if(!stamps.length)return;
      const rect=graph.getBoundingClientRect(),px=(event.clientX-rect.left)/rect.width*W;
      const target=xmin+(px-l)/(W-l-r)*(xmax-xmin);
      const nearest=stamps.reduce((a,v)=>Math.abs(v[0]-target)<Math.abs(a[0]-target)?v:a);
      const entries=stamped.map(s=>{
        const p=s.values.find(p=>p.x===nearest[0]);
        return p ? s.name+" "+format(p.y):null;
      }).filter(Boolean);
      guide.setAttribute("x1",x(nearest[0]));guide.setAttribute("x2",x(nearest[0]));
      guide.setAttribute("visibility","visible");
      readout.textContent=nearest[1]+"  \u00b7  "+entries.join("   /   ");readout.hidden=false;
    }
    graph.addEventListener("pointerdown",inspect);
    graph.addEventListener("pointermove",e=>{if(e.buttons===1)inspect(e);});
    return box;
  }
  function drawTrends(){
    const s=session.state,v=version();
    const category=session.mode==="Category";
    const isMetric=session.mode==="Test grade"||session.mode==="Raw test result";
    const raw=session.mode==="Raw test result";
    const targetOptions=category?v.groups.map(g=>[g.name,g.name]):isMetric?s.catalog.map(m=>[String(m.id),m.name]):[["","Whole body"]];
    if(!targetOptions.some(([id])=>id===String(session.trendTarget??"")))session.trendTarget=targetOptions[0]?.[0] || "";
    if(raw || session.compare===s.selected_model || !s.models.some(item=>item.id===session.compare))session.compare=null;
    const modes=["Body score","Category","Test grade","Raw test result"];
    const filter=(name,opts,initial,apply)=>selectField(name,opts,initial,value=>{apply(value);render();});
    const targets=filter(category?"Category":isMetric?"Measurement":"Target",targetOptions,session.trendTarget,val=>session.trendTarget=val);
    if(!category&&!isMetric)targets.querySelector("select").disabled=true;
    const comparison=filter("Compare model",[["","None"],...s.models.filter(item=>item.id!==s.selected_model).map(item=>[item.id,item.name])],session.compare,val=>session.compare=val || null);
    if(raw)comparison.querySelector("select").disabled=true;
    const filters=el("div",{class:"trend-filters"},
      filter("Series",modes.map(m=>[m,m]),session.mode,val=>{session.mode=val;session.trendTarget=null;}),
      targets,comparison,filter("Period",[["","All history"],["30","30 days"],["90","90 days"],["365","365 days"]],session.days,val=>session.days=val?Number(val):null));
    const data=api("trends",{mode:session.mode,target:isMetric?Number(session.trendTarget):session.trendTarget,compare:session.compare,days:session.days});
    const metric=isMetric?metricById(session.trendTarget):null;
    const compareModel=s.models.find(item=>item.id===session.compare);
    const title=category?session.trendTarget:isMetric?metric.name:"Whole body";
    const format=val=>val===null || val===undefined ? dash : raw && metric.kind==="duration" ? fmt(metric,Math.max(0,Math.round(val*100)/100),false) : pts(val);
    const primary=data.primary || [], secondary=data.comparison || [];
    const series=[{name:raw?metric.name:v.name,values:primary}];
    if(compareModel)series.push({name:compareModel.name,values:secondary});
    const chart=card(el("h2",{},title),el("div",{class:"legend"},series.map(item=>el("span",{},item.name))),
      plot(series,{steps:!isMetric,format}));
    const stats=data.stats;
    const unit=data.unit || (raw?metric.unit:"points");
    const summary=card(el("h2",{},"Statistics"));
    if(stats){
      const cells=[stat("Results",String(stats.count)),stat("Mean",format(stats.mean)),stat("Minimum",format(stats.min)),stat("Maximum",format(stats.max)),
        stat("Change",delta(stats.change)),stat("From best",pts(stats.off_best)),stat("Sample variance",pts(stats.variance)),
        stat("Improvement streak",String(stats.streak)),stat("Longest streak",String(stats.longest))];
      summary.append(el("p",{class:"muted"},unit+"  \u00b7  Variance in squared units"),el("div",{class:"stat-grid"},cells));
    }else summary.append(el("p",{class:"empty"},"No numeric results in this range."));
    const a=new Map(primary),b=new Map(secondary);
    const timestamps=Array.from(new Set([...a.keys(),...b.keys()])).sort().reverse();
    const history=card(el("details",{},el("summary",{},"Data points ("+timestamps.length+")"),
      gridTable(compareModel?["Date/Time","Primary","Comparison","Difference"]:["Date/Time","Value"],timestamps.map(t=>{
        const x=a.get(t),y=b.get(t);
        return compareModel?[t,format(x),format(y),Number.isFinite(x)&&Number.isFinite(y)?delta(x-y):dash]:[t,format(x)];
      }))));
    main.append(head("Trends"),card(filters),chart,summary,history);
  }
  function back(){
    if(!sheetLayer.hidden){closeSheet();return true;}
    if(["changes","whatif","models"].includes(session.page) && window.TMAnalysis?.back?.())return true;
    if(session.page==="tests" && session.metric!==null){backToList();return true;}
    if(session.page!=="scorecard"){go("scorecard");return true;}
    return false;
  }
  const app={api,pick:fileAction,refresh,go,showTest,root:main,el,fmt,pts,delta,localNow:stamp,toast,
    openSheet,closeSheet,button,
    get state(){return session.state;},get page(){return session.page;}};
  window.TM=app;
  window.trackMeatRefresh=refresh;
  window.trackMeatNotice=toast;
  window.trackMeatBack=back;
  document.addEventListener("DOMContentLoaded",()=>{
    buildNav();
    document.getElementById("workbook-button").addEventListener("click",workbookMenu);
    document.getElementById("model-button").addEventListener("click",settings);
    sheetLayer.addEventListener("click",e=>{if(e.target===sheetLayer)closeSheet();});
    document.addEventListener("keydown",ev=>{
      if(ev.key==="Escape" && back())ev.preventDefault();
      if(ev.key!=="Tab" || !sheetFocus)return;
      const controls=Array.from(sheetFocus.querySelectorAll("button,input,textarea,select")).filter(n=>!n.disabled);
      if(!controls.length)return;
      if(ev.shiftKey&&document.activeElement===controls[0]){ev.preventDefault();controls[controls.length-1].focus();}
      if(!ev.shiftKey&&document.activeElement===controls[controls.length-1]){ev.preventDefault();controls[0].focus();}
    });
    if(!refresh())main.append(card(el("h1",{},"Open a workbook"),button("Choose workbook",workbookMenu,"primary")));
  });
})();
