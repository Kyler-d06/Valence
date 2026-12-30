"use strict";
const $=id=>document.getElementById(id);
let selected,serial=0,navigation=0;
let activeThread=localStorage.getItem("valence.thread")||"main";
let current,loaded=false,stamp="",busy=false;
const resultCache=new Map();
const add=(box,tag,t="")=>{const n=document.createElement(tag);n.textContent=t;box.append(n);return n};
function button(box,text,fn){const n=add(box,"button",text);n.onclick=fn;return n}
async function api(op,data={}){
 if(["state","start","chat","control","wake","inspect"].includes(op)&&activeThread!=="main")data={thread:activeThread,...data};
 const r=await fetch("/api/center",{method:"POST",headers:{"Content-Type":"application/json","X-Valence":"1"},body:JSON.stringify({op,...data})});
 const v=await r.json();if(!r.ok)throw Error(v.error);return v
}
function error(e){$("error").textContent=e.message}
function openView(title){selected=null;serial++;$("title").textContent=title;$("view").replaceChildren();$("error").textContent="";if(!$("view").parentElement.open)$("view").parentElement.showModal();return $("view")}
function details(box,title,data){const d=add(box,"details");add(d,"summary",title);add(d,"pre",JSON.stringify(data,null,2))}
async function act(op,data){
 try{document.querySelector("dialog").close();$("error").textContent="";draw(await api(op,data))}catch(e){error(e)}
}
async function inspect(j,focus=true){
 const v=openView(j.objective),ticket=serial;selected=j;
 try{
 const data=await api("inspect",focus?{job:j.id,focus:true,workspace:$("workspace").value}:{job:j.id});if(ticket!==serial)return;
 if(focus)add(v,"small",data.context_bound===true?"Job selected for read-only chat follow-ups.":"Job not bound to this conversation/workspace; follow-up needs clarification.");
 add(v,"small","Queue wait "+data.timeline.queue_seconds+"s · Deadline "+new Date(data.timeline.deadline*1000).toLocaleString());
 details(v,"Timeline & decisions",data.timeline);
 add(v,"p",data.state+" · "+data.reason+(data.independent_replay?" · Passed local replay · shared custody":" · No current release proof"));
 add(v,"small",data.attempts.length+" tool attempts · "+data.calls+" model calls · "+data.tokens+" recorded tokens");
 if(data.document){add(v,"h3","Deliverable");add(v,"pre",data.document)}
 if(data.notes.length){add(v,"h3","Working notes");for(const note of data.notes)add(v,"p",note)}
 for(const [name,text] of Object.entries(data.patches)){
  if(name.endsWith(".html"))details(v,name+" · offline HTML source",text);
  else add(v,"pre",name+"\n"+text)
 }
 if(data.artifacts)add(v,"p",data.artifacts);
 for(const a of data.attempts)details(v,a.step+" · "+a.state+" · "+a.seconds+"s",a);
 details(v,"Frozen plan",data.plan);
 if(j.state==="review"&&j.reason!=="release")add(v,"p","Approve this checkpoint to continue with the remaining steps.");
 else if(j.state==="review")add(v,"p","Approval records a review decision only. Live deployment requires a separate explicit action.");
 if(j.state==="approved_for_review_copy"&&data.independent_replay)button(v,"Stage approved copy",async()=>{
  try{add(v,"pre",(await api("stage",{job:j.id})).path)}catch(e){add(v,"p",e.message)}
 });
 let opts={queued:["pause","cancel"],pressure:["resume","cancel"],paused:["resume","cancel"],review:["approve","reject","cancel"]}[j.state]||[];
 if(j.reason==="release"&&!data.independent_replay)opts=opts.filter(c=>c!=="approve");
 for(const command of opts)button(v,command,()=>act("control",{command,job:j.id,revision:j.revision}));
 }catch(e){add(v,"pre",e.message)}
}
function resultEligible(j){return j.state==="review"&&j.reason==="release"&&j.total>0&&j.done===j.total}
function resultCurrent(j,key){
 const live=current?.jobs.find(x=>x.id===j.id);
 return live&&resultEligible(live)&&live.id+":"+live.revision===key;
}
function renderResult(body,r){
 body.replaceChildren();
 if(!r){add(body,"p","No currently replay-verified document. Open evidence to review.");return}
 add(body,"small","Verified local result · snapshot at "+new Date(r.checked).toLocaleTimeString()+" · review required; not deployed");
 // Bounded safe text presentation. No HTML, URL parsing or executable Markdown.
 const lines=r.document.slice(0,2400).split(/\r?\n/).slice(0,40);
 for(let i=0;i<lines.length;i++){
  const line=lines[i].trim();
  if(!line)continue;
  if(/^\|.+\|$/.test(line)&&i+1<lines.length&&/^\|[\s:|\-]+\|$/.test(lines[i+1])){
   const table=add(body,"table");table.className="result-table";
   const row=add(table,"tr");for(const cell of line.slice(1,-1).split("|").slice(0,8))add(row,"th",cell.trim());
   i++;
   while(i+1<lines.length&&/^\|.+\|$/.test(lines[i+1])){
    const tr=add(table,"tr");for(const cell of lines[++i].trim().slice(1,-1).split("|").slice(0,8))add(tr,"td",cell.trim())
   }
  }else if(/^#{1,6}\s+/.test(line))add(body,"h3",line.replace(/^#{1,6}\s+/,""));
  else add(body,"p",line);
 }
 if(r.document.length>2400||r.document.split(/\r?\n/).length>40)add(body,"small","Preview shortened. Open full evidence for the complete result.")
}
async function loadResult(j,body,key){
 if(!resultCurrent(j,key))return;
 let pending=resultCache.get(key);
 if(!pending){
  pending=api("inspect",{job:j.id}).then(r=>{
   if(r.job!==j.id||r.timeline?.revision!==j.revision||r.state!=="review"||r.reason!=="release"||r.independent_replay!==true||typeof r.document!=="string"||!r.document.trim()||/^\s*(?:<|\{|\[)/.test(r.document))return null;
   return {document:r.document,checked:Date.now()}
  }).catch(()=>null);
  resultCache.set(key,pending)
 }
 body.replaceChildren();add(body,"small","Checking independent result…");
 const r=await pending;
 // Discard asynchronous output on a rebuilt card, changed state, revision, workspace or job binding.
 if(!body.isConnected||!resultCurrent(j,key)||resultCache.get(key)!==pending)return;
 const thread=$("thread"),follow=thread.scrollHeight-thread.scrollTop-thread.clientHeight<110;
 renderResult(body,r);if(follow)thread.scrollTop=thread.scrollHeight
}
const modelNames={CPU:"CPU tools",auto:"Auto (local CPU)"};
function modelName(k){return modelNames[k]||"Unavailable model"}
function syncModels(data,initial){
 const sel=$("model");
 if(sel.dataset.choices!=="cpu-only"){sel.dataset.choices="cpu-only";sel.replaceChildren();const n=add(sel,"option","CPU tools");n.value="CPU";}
 sel.value="CPU";
}
function modelAvailable(data,key){return key==="CPU"}
function renderModelStatus(data){$("modelStatus").textContent="Local deterministic CPU tools only. No model or external service is enabled."}
function fillComposer(value){
 if(busy)return false;
 if(text.value.trim()){error(Error("Send or clear the current message before choosing a starting point."));return false}
 text.value=value;text.oninput();text.focus();return true
}
function jobStatus(j){
 if(j.state==="review")return j.reason==="release"?"Ready for evidence review":"Paused for your review";
 return ({queued:"Queued",running:"Working",pressure:"Waiting for resources",paused:"Paused",held:"Held for review",failed:"Failed checks",cancelled:"Cancelled",rejected:"Rejected",approved_for_review_copy:"Approved review copy"})[j.state]||"Recorded: "+j.state;
}
function recoveryHint(j){
 return ({pressure:"Wait for resources or review the job before resuming.",paused:"Review progress before deciding whether to resume.",held:"Inspect the reason and evidence before revising the request.",failed:"Inspect the failed checks before proposing a new attempt.",queued:"Work is queued; review progress or cancel if needed.",approved_for_review_copy:"Approved for a review copy only; not deployed."})[j.state]||"";
}
let locationPending=false,locationGeneration=0;
function locationMenu(open=false){
 $("locationChoices").hidden=!open;
 $("locationMenu").setAttribute("aria-expanded",String(open));
}
function locationMatches(item,thread,workspace){
 return item&&typeof item==="object"&&item.thread===thread&&item.workspace===workspace&&
  ["file","folder"].includes(item.kind)&&typeof item.name==="string"&&item.name.length>0&&
  item.name.length<=255&&!/[\\/\x00-\x1f]/.test(item.name)&&
  item.metadata_only===true&&typeof item.id==="string"&&/^[a-f0-9]{32,64}$/.test(item.id)&&
  Number.isFinite(item.expires_at)&&Number.isFinite(item.modified_at)&&
  (item.kind==="folder"?item.size_bytes===null:Number.isSafeInteger(item.size_bytes)&&item.size_bytes>=0);
}
function currentLocation(data=current){
 const item=data?.input_selection;
 return locationMatches(item,activeThread,$("workspace").value)?item:null;
}
function memberMatches(set,item){
 return set&&item&&item.kind==="folder"&&set.parent===item.id&&set.thread===item.thread&&
  set.workspace===item.workspace&&set.metadata_only===true&&set.expires_at===item.expires_at&&
  Number.isSafeInteger(set.revision)&&set.revision>=0&&Array.isArray(set.members)&&set.members.length<=8&&
  set.members.every(m=>m&&m.metadata_only===true&&typeof m.id==="string"&&/^[a-f0-9]{32}$/.test(m.id)&&
    typeof m.name==="string"&&m.name.length>0&&m.name.length<=180&&!/[\\/\x00-\x1f]/.test(m.name)&&
    Number.isSafeInteger(m.size_bytes)&&m.size_bytes>=0&&m.size_bytes<=65536&&Number.isFinite(m.modified_at))&&
  new Set(set.members.map(m=>m.id)).size===set.members.length;
}
function currentMembers(data=current){
 const item=currentLocation(data),set=data?.member_set;
 return memberMatches(set,item)&&set.expires_at>Date.now()/1000?set:null;
}
function drawMembers(data){
 const item=currentLocation(data),visible=data?.members_available===true&&item?.kind==="folder";
 $("memberControls").hidden=!visible;
 $("memberChips").replaceChildren();
 const set=visible?currentMembers(data):null;
 const guideEligible=data?.guided_review_available===true&&set&&set.members.length>0&&(set.members.every(m=>/\.(?:txt|md)$/i.test(m.name))||set.members.every(m=>m.name.endsWith(".csv")));
 $("guidedBegin").hidden=!guideEligible;$("guidedBegin").disabled=busy||locationPending||!guideEligible;
 $("memberAdd").disabled=busy||locationPending||!set||set.members.length>=8;
 if(!visible)$("memberNotice").textContent="";
 if(!set){$("memberHelp").textContent=visible?"Member selection unavailable; replace the folder to refresh.":"";return;}
 $("memberHelp").textContent=set.members.length&&set.members.every(m=>m.name.endsWith(".csv"))?
  "Metadata only. Choose Use selected files with an empty message or ask Analyze the selected CSV files. Enter exact headers yourself. Separate plan and file approvals.":
  "Metadata only. Typed study or knowledge: specify all chip numbers in source order, e.g. knowledge selected sources 1,2 literal \"term\". Separate plan and file approvals.";
 for(const [index,m] of set.members.entries()){
  const chip=add($("memberChips"),"div");chip.className="location-chip";
  add(chip,"span",(index+1)+": "+m.name);
  const b=add(chip,"button","Remove");b.type="button";b.setAttribute("aria-label","Remove "+m.name);
  b.disabled=busy||locationPending;b.onclick=()=>chooseMember("input-remove-member",m.id);
 }
}
async function refreshMembers(thread,workspace,item){
 if(!item||item.kind!=="folder")return null;
 const r=await api("input-members",{thread,workspace,folder_selection_id:item.id});
 return r.status==="current"&&memberMatches(r.member_set,item)?r.member_set:null;
}
async function chooseMember(op,id){
 const item=currentLocation(),set=currentMembers();
 if(busy||locationPending||!item||!set)return;
 const thread=activeThread,workspace=$("workspace").value,ticket=++locationGeneration;
 const same=()=>ticket===locationGeneration&&thread===activeThread&&workspace===$("workspace").value&&currentLocation()?.id===item.id;
 locationPending=true;navigation++;drawLocation(current);
 $("memberNotice").textContent=op==="input-add-members"?"Waiting for local file chooser…":"Removing local member…";
 try{
  const r=await api(op,{thread,workspace,folder_selection_id:item.id,expected_revision:set.revision,
   ...(op==="input-remove-member"?{member_id:id}:{})});
  if(!same())return;
  const result=memberMatches(r.member_set,item)?r.member_set:await refreshMembers(thread,workspace,item);
  if(!same())return;
  current={...current,member_set:result};
  $("memberNotice").textContent=r.status==="added"?"Local metadata members added.":r.status==="removed"?"Local member removed.":
   r.status==="cancelled"?"Selection cancelled. No members changed.":"Member selection held. Check the exact folder and refresh.";
 }catch(e){if(same())$("memberNotice").textContent="Member selection unavailable. No new members confirmed."}
 finally{if(same()){locationPending=false;drawLocation(current)}}
}
function guidedMatches(g,data=current){
 const file=g?.schema==="guided-selected-constants/1";
 const item=file?currentLocation(data):null;
 if(file&&(!item||item.kind!=="file"||!item.name.endsWith(".py")||g.source?.selection_id!==item.id||
    g.source.name!==item.name||g.source.size_bytes!==item.size_bytes||g.source.expires_at!==item.expires_at||
    !/^[a-f0-9]{64}$/.test(g.source.identity_sha)))return false;
 const set=file?{parent:item.id,revision:null,expires_at:item.expires_at,members:[item]}:currentMembers(data);
 const csv=g?.schema==="guided-selected-study/2";
 const csvInput=/^(?:key_[1-8]|filter_field|literal|measure|second|group_field)$/;
 const slots=file?["name","old","new","expected","narrowing"]:csv?["order","key_type","cardinality","filter","comparison","aggregate","arithmetic","group","narrowing"]:
  ["category","operation","order","term","governing","narrowing"];
 return data?.guided_review_available===true&&g&&(file|| (csv?set?.members.every(m=>m.name.endsWith(".csv")):g.schema==="guided-selected-knowledge/2"))&&
  set&&g.thread===activeThread&&g.workspace===$("workspace").value&&g.parent===set.parent&&g.member_revision===set.revision&&
  typeof g.id==="string"&&/^[a-f0-9]{32}$/.test(g.id)&&Number.isSafeInteger(g.revision)&&g.revision>0&&typeof g.proposal_sha==="string"&&/^[a-f0-9]{64}$/.test(g.proposal_sha)&&
  Number.isFinite(g.expires_at)&&g.expires_at>Date.now()/1000&&g.expires_at<=set.expires_at&&g.authority===false&&g.execution===false&&g.model_calls===0&&
  typeof g.original==="string"&&g.original.length<=500&&typeof g.question==="string"&&g.question.length<=500&&
  Array.isArray(g.source_names)&&g.source_names.length===set.members.length&&g.source_names.every((x,i)=>x?.ordinal===i+1&&x.name===set.members[i].name)&&
  ["edit","ready"].includes(g.stage)&&g.slots&&typeof g.slots==="object"&&!Array.isArray(g.slots)&&
  Array.isArray(g.fields)&&g.fields.length<=(csv?22:6)&&g.fields.every(f=>(slots.includes(f?.slot)||csv&&csvInput.test(f?.slot))&&
   typeof f.label==="string"&&f.label.length<=200&&typeof f.filled==="boolean"&&Array.isArray(f.choices)&&f.choices.length<=(csv?6:3)&&
   f.choices.every(x=>typeof x?.id==="string"&&/^[a-z0-9-]{1,32}$/.test(x.id)&&typeof x.label==="string"&&x.label.length<=180)&&
   new Set(f.choices.map(x=>x.id)).size===f.choices.length&&
   (f.input===null||f.input&&f.input.slot===f.slot&&(file?f.slot!=="narrowing":csv?f.slot==="order"||csvInput.test(f.slot):["term","order"].includes(f.input.slot))&&typeof f.input.label==="string"&&Number.isSafeInteger(f.input.maxlen)&&f.input.maxlen>0&&f.input.maxlen<=100))&&
  new Set(g.fields.map(f=>f.slot)).size===g.fields.length&&Array.isArray(g.unresolved)&&g.unresolved.length<=1&&g.unresolved.every(x=>x?.text===g.original&&typeof x.reason==="string"&&x.reason.length<=300)&&
  typeof g.narrowing_required==="boolean"&&g.narrowing_required===(g.unresolved.length>0)&&typeof g.narrowing_accepted==="boolean"&&typeof g.can_prepare==="boolean"&&
  (g.stage==="ready"?g.can_prepare&&g.plan&&typeof g.plan.canonical==="string"&&g.plan.canonical.startsWith(file?"/project change ":csv?"study selected sources ":"knowledge selected sources ")&&(!csv||g.plan.resolved?.schema==="selected-study/1"&&g.plan.resolved.stage===false&&g.plan.resolved.authority===false)&&g.plan.canonical.length<=500&&typeof g.plan.plan_sha==="string"&&/^[a-f0-9]{64}$/.test(g.plan.plan_sha)&&typeof g.plan.summary==="string"&&typeof g.plan.limits==="string":g.plan===null);
}
// Only local unapplied input for this exact observed revision. No persistence
// or API authority; changed server identity invalidates the local draft.
let guidedDraft={sha:null,values:new Map()};
function clearGuidedDraft(){guidedDraft={sha:null,values:new Map()}}
function guidedDirty(g){return guidedDraft.sha===g?.proposal_sha&&guidedDraft.values.size>0}
async function guidedAction(op,g,extra={}){
 if(busy||locationPending)return;
 const set=currentMembers(),item=currentLocation();
 const file=item?.kind==="file"&&item.name.endsWith(".py");
 if((!file&&!set)||!item||op!=="guided-begin"&&(!guidedMatches(g)||current.guided_review?.proposal_sha!==g.proposal_sha))return;
 const active=current.guided_review;
 const applying=guidedDirty(active)&&(op==="guided-choice"||op==="guided-edit")&&guidedDraft.values.has(extra.slot);
 if(guidedDirty(active)&&op!=="guided-cancel"&&!applying){
  error(Error("Apply field edits first."));return;
 }
 const remaining=applying?[...guidedDraft.values].filter(([slot])=>slot!==extra.slot):[];
 const thread=activeThread,workspace=$("workspace").value,ticket=++navigation;
 const data={thread,workspace,...(file?{input_selection_id:item.id}:{folder_selection_id:item.id,member_set_revision:set.revision}),
  ...(op==="guided-begin"?{}:{proposal_id:g.id,proposal_revision:g.revision,proposal_sha:g.proposal_sha}),...extra};
 busy=true;$("send").disabled=true;$("error").textContent="";
 try{
  const r=await api(op,data);
  if(ticket!==navigation||thread!==activeThread||workspace!==$("workspace").value||currentLocation()?.id!==item.id)return;
  let dropped=false;
  if(remaining.length&&r.guided_status==="proposal"&&r.guided_review?.id===active.id&&r.guided_review.proposal_sha!==active.proposal_sha){
   const kept=remaining.filter(([slot])=>{
    const before=active.fields.find(f=>f.slot===slot),after=r.guided_review.fields.find(f=>f.slot===slot);
    return before?.input&&after?.input&&JSON.stringify(before.value)===JSON.stringify(after.value);
   });
   dropped=kept.length!==remaining.length;
   guidedDraft={sha:r.guided_review.proposal_sha,values:new Map(kept)};
  }
  draw(r);
  if(r.guided_status==="held")error(Error(r.guided_reason||"Guided review held. Choose the current exact plan."));
  else if(dropped)error(Error("A different field changed in the returned plan. Recheck its value before reviewing."));
  else if(op==="guided-begin"){text.value="";text.oninput()}
  $("thread").scrollTop=$("thread").scrollHeight;
 }catch(e){error(e)}finally{busy=false;$("send").disabled=false;drawLocation(current)}
}
$("constantsBegin").onclick=()=>guidedAction("guided-begin",null,{request_text:text.value});
$("guidedBegin").onclick=()=>guidedAction("guided-begin",null,{request_text:text.value});
function renderGuided(box,g){
 if(!guidedMatches(g))return;
 if(guidedDraft.sha!==g.proposal_sha){clearGuidedDraft();guidedDraft.sha=g.proposal_sha}
 const panel=add(box,"article");panel.className="assistant guided-review";panel.setAttribute("aria-label","Guided local review");
 add(panel,"strong","Guided local review - no contents read");
 const constants=g.schema==="guided-selected-constants/1";
 add(panel,"p",g.original||(constants?"Review a constants change":"Use selected files"));
 if(constants){
  add(panel,"small","Owned synthetic constants only. No source execution, write or automatic apply.");
  add(panel,"small",g.source.size_bytes+" bytes | modified "+g.source.modified_ns+" ns | expires "+new Date(g.expires_at*1000).toISOString());
  details(panel,"Exact selection metadata and prior version",g.source);
 }
 add(panel,"p","Selected: "+g.source_names.map(s=>s.ordinal+": "+s.name).join(", "));
 for(const x of g.unresolved){add(panel,"strong","Unresolved original (not claimed complete)");add(panel,"p",x.text);add(panel,"p",x.reason)}
 add(panel,"p",g.question);
 let review=null;
 const draftNotice=add(panel,"small");draftNotice.setAttribute("role","status");
 const updateNotice=()=>{
  const dirty=guidedDirty(g);
  draftNotice.textContent=dirty?"Apply field edits first.":"";
  if(review)review.disabled=!g.can_prepare||dirty;
 };
 function changed(slot,value,base){
  if(JSON.stringify(value)===JSON.stringify(base))guidedDraft.values.delete(slot);
  else guidedDraft.values.set(slot,value);
  updateNotice();
 }
 for(const f of g.fields){
  const row=add(panel,"section");row.className="guided-field";row.setAttribute("aria-label",f.slot+" field");
  add(row,"strong",f.label);
  if(f.filled)add(row,"p","Current: "+(Array.isArray(f.value)?f.value.map(n=>g.source_names[n-1]?.name||n).join(", "):f.value===null?"None":String(f.value)));
  if(g.stage==="ready"){
   // The ready plan is immutable in the UI. Explicit edit returns to a new
   // server revision; no live term/order input next to the old confirmation.
   if(f.filled)button(row,"Edit "+f.slot,()=>guidedAction("guided-edit",g,{slot:f.slot}));
   continue;
  }
  const options=add(row,"div");options.className="chat-options";
  for(const choice of f.choices)button(options,choice.label,()=>guidedAction("guided-choice",g,{slot:f.slot,choice_id:choice.id}));
  if(f.input&&f.slot!=="order"){
   const input=add(row,"input");input.type="text";input.maxLength=f.input.maxlen;input.setAttribute("aria-label",f.input.label);
   const base=typeof f.value==="string"?f.value:"";
   input.value=guidedDraft.values.has(f.slot)?guidedDraft.values.get(f.slot):base;
   input.oninput=()=>changed(f.slot,input.value,base);
   const submit=()=>guidedAction("guided-choice",g,{slot:f.slot,value:input.value});
   button(row,constants?"Set "+f.slot:"Use exact text",submit);input.onkeydown=e=>{if(e.key==="Enter"){e.preventDefault();submit()}};
  }else if(f.input?.slot==="order"){
   const selectors=[];
   const base=Array.isArray(f.value)?f.value:g.source_names.map(x=>x.ordinal);
   const draft=guidedDraft.values.has("order")?guidedDraft.values.get("order"):base;
   for(const [i,source] of g.source_names.entries()){
    const select=add(row,"select");select.setAttribute("aria-label","Source position "+(i+1));
    for(const x of g.source_names){const option=add(select,"option",x.name);option.value=String(x.ordinal)}
    select.value=String(draft[i]);selectors.push(select);
   }
   const value=()=>selectors.map(s=>Number(s.value));
   for(const select of selectors)select.onchange=()=>changed("order",value(),base);
   button(row,"Use custom order",()=>guidedAction("guided-choice",g,{slot:"order",value:value()}));
  }
  if(f.filled)button(row,"Clear "+f.slot,()=>guidedAction("guided-edit",g,{slot:f.slot}));
 }
 if(g.plan){
  add(panel,"p",g.plan.summary);add(panel,"small",g.plan.limits);
  add(panel,"small","Exact typed plan");add(panel,"pre",g.plan.canonical);
  if(constants)add(panel,"small","Plan SHA-256 "+g.plan.plan_sha);
  if(g.plan.resolved){
   add(panel,"pre",g.plan.resolved.goal);
   add(panel,"small","Compiler plan SHA-256 "+g.plan.plan_sha);
   details(panel,"Resolved study, prerequisites and acceptance",g.plan.resolved);
  }
  button(panel,"Confirm exact plan",()=>guidedAction("guided-confirm",g,{plan_sha:g.plan.plan_sha}));
 }else{
  review=button(panel,"Review plan",()=>guidedAction("guided-prepare",g));updateNotice();
 }
 button(panel,"Cancel review",()=>guidedAction("guided-cancel",g));
}

function knowledgeCardMatches(review,data){
 if(review?.constant_plan){
  const item=currentLocation(data),p=review.constant_plan,origin=review.guided_origin;
  return item?.kind==="file"&&item.id===p.source.selection_id&&item.name===p.source.name&&
   item.thread===p.thread&&item.workspace===p.workspace&&origin?.expires_at>Date.now()/1000&&
   origin.expires_at<=item.expires_at&&origin.canonical===p.canonical&&
   (!review.result||review.result.source?.selection_id===item.id&&review.result.source.name===item.name&&
    review.result.source.workspace===item.workspace&&review.result.applied===false&&
    review.result.verification?.reverse_exact===true&&review.result.verification.source_unchanged===true);
 }
 const plan=review?.knowledge_plan||review?.member_study;
 if(review?.shelf&&!(review.shelf.expires_at>Date.now()/1000))return false;
 if(!plan)return true;
 const set=currentMembers(data);
 return set!==null&&plan.parent===set.parent&&plan.revision===set.revision;
}
function drawLocation(data){
 const available=data?.input_selection_available===true;
 $("chatLocation").hidden=!available;
 const item=available?currentLocation(data):null;
 if(!guidedMatches(data?.guided_review,data)){clearGuidedDraft();$("thread").querySelector(".guided-review")?.remove()}
 const constants=available&&data?.guided_review_available===true&&item?.kind==="file"&&item.name.endsWith(".py")&&item.expires_at>Date.now()/1000;
 $("copyHistory").hidden=!constants;
 $("constantsBegin").hidden=!constants;$("constantsBegin").disabled=!constants||busy||locationPending;
 $("locationChip").hidden=!item;
 $("projectAction").hidden=!item;
 $("projectAction").disabled=busy||locationPending;
 if(projectCard&&(projectCard.id!==item?.id||!knowledgeCardMatches(projectCard.review,data)||(projectCard.review.shelf||projectCard.review.constant_plan)&&data.history.at(-1)?.at!==projectCard.at)){
  projectCard=null;stamp="";$("thread").querySelector(".project-review")?.remove();
 }
 if(savedCard&&(!item||savedCard.id!==item.id||savedCard.thread!==activeThread||savedCard.workspace!==$("workspace").value))clearSaved();
 $("locationLabel").textContent=item?(item.kind==="folder"?"Folder: ":"File: ")+item.name+
  (item.expires_at<=Date.now()/1000?" (expired; replace or remove)":" (metadata only)"):"";
 $("locationMenu").textContent=item?"Replace local item":"+ Local file or folder";
 $("locationMenu").disabled=locationPending||!available;
 $("locationFile").disabled=locationPending||!available;
 $("locationFolder").disabled=locationPending||!available;
 $("locationRemove").disabled=locationPending||!item;
 drawMembers(data);
 if(!available)locationMenu(false);
 else if(!$("locationNotice").textContent)
  $("locationNotice").textContent="Choose within your approved workspace. Metadata only; no upload or write.";
}
let projectCard=null;
let savedCard=null;
function clearSaved(){
 if(savedCard)savedCard.panel.remove();
 savedCard=null;
}
function studyTable(panel,r){
 const wrap=add(panel,"div");wrap.className="study-table";
 const table=add(wrap,"table"),head=add(table,"tr");
 for(const title of ["Group","Exact value","Contributing lines"])add(head,"th",title);
 for(const group of Object.keys(r.values).sort()){
  const row=add(table,"tr");
  add(row,"td",group);add(row,"td",r.values[group]);add(row,"td",r.citations[group].join(", "));
 }
 add(panel,"strong","Source SHA-256");
 for(const name of r.contract.sources)add(panel,"pre",name+"  "+r.sources[name]);
}
function selectable(box,text,label="Select text to copy"){
 const pre=add(box,"pre",text);pre.tabIndex=0;pre.className="study-copy";
 button(box,label,()=>{
  if(!pre.isConnected)return;
  const range=document.createRange();range.selectNodeContents(pre);
  const selection=window.getSelection();selection.removeAllRanges();selection.addRange(range);
 });
 add(box,"small",label==="Select text to copy"?"Use your system copy shortcut. Import CSV as text to preserve decimals. Withdrawal cannot recall copies.":"Use your system copy shortcut. Copying may normalize line endings. Check the exact hash before use.");
}
async function textDigest(text){
 const bytes=new TextEncoder().encode(text);
 const hash=await crypto.subtle.digest("SHA-256",bytes);
 return Array.from(new Uint8Array(hash),v=>v.toString(16).padStart(2,"0")).join("");
}
// Match the server's compact ASCII JSON, including Unicode group-key ordering.
function reviewJSON(value){
 if(Array.isArray(value))return "["+value.map(reviewJSON).join(",")+"]";
 if(value!==null&&typeof value==="object"){
  const keys=Object.keys(value).sort((a,b)=>{
   const x=Array.from(a),y=Array.from(b);
   for(let i=0;i<Math.min(x.length,y.length);i++){
    const delta=x[i].codePointAt(0)-y[i].codePointAt(0);
    if(delta)return delta;
   }
   return x.length-y.length;
  });
  return "{"+keys.map(k=>reviewJSON(k)+":"+reviewJSON(value[k])).join(",")+"}";
 }
 return JSON.stringify(value).replace(/[\u007f-\uffff]/g,c=>"\\u"+c.charCodeAt(0).toString(16).padStart(4,"0"));
}
async function shelfRequest(op,args,live,show){
 if(busy||locationPending||!live())return;
 const item=currentLocation(),thread=activeThread,workspace=$("workspace").value;
 if(!item||item.kind!=="folder"||!(item.expires_at>Date.now()/1000))return;
 const ticket=++navigation;
 const valid=()=>ticket===navigation&&thread===activeThread&&workspace===$("workspace").value&&
  currentLocation()?.id===item.id&&item.expires_at>Date.now()/1000&&live();
 busy=true;$("send").disabled=true;$("error").textContent="";
 try{
  if(args.ticket){
   const result=projectCard.review.result,{member_binding,...review}=result;
   if(member_binding.binding_sha!==args.ticket.binding_sha||member_binding.plan_sha!==args.ticket.plan_sha||
      member_binding.revision!==args.ticket.revision||await textDigest(reviewJSON(review))!==args.ticket.result_sha||
      await textDigest(reviewJSON(review.contract))!==args.ticket.plan_sha)throw Error();
   if(!valid())return;
  }
  const r=await api(op,{thread,workspace,folder_selection_id:item.id,...args});
  if(!valid())return;
  if(r.status==="held"||r.authority!==false||r.folder_selection_id!==item.id||
     r.thread!==thread||r.workspace!==workspace)throw Error();
  if(op==="study-keep"){
   if(r.status!=="staged"||r.result_sha!==args.ticket.result_sha||!/^[a-f0-9]{64}$/.test(r.artifact?.id))throw Error();
  }else{
   const saved=op==="study-saved";
   if(r.status!=="review"||r.historical!==saved||r.format!==args.format||typeof r.text!=="string"||
      r.text.length>262144||
      (saved?r.artifact_id!==args.artifact_id:r.result_sha!==args.ticket.result_sha)||
      await textDigest(r.text)!==r.text_sha||(args.format==="json"&&r.text_sha!==r.result_sha))throw Error();
  }
  if(valid())show(r);
 }catch(e){
  if(valid())error(Error(args.format==="csv"?"CSV unavailable or unsafe. Try JSON for the exact review.":
   "Review unavailable, changed or declined. Check the scope and ID or start a fresh review."));
 }finally{busy=false;$("send").disabled=false}
}
function studyControls(panel,source){
 const ticket=Object.freeze({...source});
 const live=()=>panel.isConnected&&projectCard?.review?.shelf?.id===ticket.id&&
  projectCard.id===currentLocation()?.id&&currentMembers()?.revision===ticket.revision&&ticket.expires_at>Date.now()/1000;
 const out=add(panel,"div"),notice=add(panel,"div");
 add(panel,"small","Review SHA-256 "+ticket.result_sha);
 for(const format of ["json","csv"])button(panel,"Reveal "+format.toUpperCase(),()=>{
  out.replaceChildren();
  return shelfRequest("study-reveal",{ticket,format},live,r=>selectable(out,r.text));
 });
 add(panel,"p","Keep only owned synthetic inputs. Repeats all approvals and creates a retained review with a pending lesson reference.");
 button(panel,"Keep synthetic review",()=>shelfRequest("study-keep",{ticket},live,r=>{
  notice.replaceChildren();
  add(notice,"strong","Saved synthetic review");add(notice,"pre",r.artifact.id);
  add(notice,"pre","/project undo study "+r.artifact.id);
 }));
 setTimeout(()=>{
  if(projectCard?.review?.shelf?.id===ticket.id){
   projectCard=null;stamp="";$("thread").querySelector(".project-review")?.remove();
  }
 },Math.max(0,ticket.expires_at*1000-Date.now()));
}
$("savedArtifact").oninput=clearSaved;
$("savedArtifact").onkeydown=e=>{if(e.key==="Enter"){e.preventDefault();$("viewSaved").click()}};
$("viewSaved").onclick=()=>{
 clearSaved();
 const id=$("savedArtifact").value;
 if(!/^[a-f0-9]{64}$/.test(id)){error(Error("Enter the exact lowercase SHA-256 artifact ID."));return}
 const live=()=>$("savedArtifact").value===id;
 return shelfRequest("study-saved",{artifact_id:id,format:"json"},live,r=>{
  const result=JSON.parse(r.text),item=currentLocation(),box=$("thread");
  const panel=add(box,"section");panel.className="job-panel saved-study";
  savedCard={panel,id:item.id,thread:activeThread,workspace:$("workspace").value};
  add(panel,"strong","Historical synthetic review | "+id);
  add(panel,"p","Integrity checked at retrieval. Current source contents were not read or verified.");
  add(panel,"pre",result.contract.goal);studyTable(panel,result);
  const out=add(panel,"div");
  for(const format of ["json","csv"])button(panel,"Reveal saved "+format.toUpperCase(),()=>{
   out.replaceChildren();
   return shelfRequest("study-saved",{artifact_id:id,format},()=>live()&&panel.isConnected&&savedCard?.panel===panel,
    fresh=>{if(fresh.result_sha===r.result_sha)selectable(out,fresh.text)});
  });
  add(panel,"pre","/project undo study "+id);
  button(panel,"Dismiss saved result",clearSaved);
  setTimeout(()=>{if(savedCard?.panel===panel)clearSaved()},Math.max(0,item.expires_at*1000-Date.now()));
  box.scrollTop=box.scrollHeight;
 });
};
async function copyAction(op,args,live,show){
 const item=currentLocation();
 if(busy||locationPending||item?.kind!=="file"||!live())return;
 const ticket=++navigation,thread=activeThread,workspace=$("workspace").value;
 const valid=()=>ticket===navigation&&thread===activeThread&&workspace===$("workspace").value&&
  currentLocation()?.id===item.id&&item.expires_at>Date.now()/1000&&live();
 busy=true;$("send").disabled=true;$("error").textContent="";
 try{
  if(!valid())return;
  const r=await api(op,{thread,workspace,input_selection_id:item.id,...args});
  if(!valid())return;
  const expected={"copy-prepare":"prepared","copy-confirm":"created","copy-cancel":"cancelled",
   "copy-open":"verified","copy-withdraw":"withdrawn"}[op];
  if(r.status==="held"&&r.authority===false&&r.recovery?.automatic_cleanup===false&&
      ["pending","outcome_uncertain"].includes(r.recovery.state)&&
      ["publish","withdraw","unknown"].includes(r.recovery.kind)){
   error(Error("Working copy needs separate receipt and file reconciliation. Do not retry or delete the pending copy."));
   return;
  }
  if(r.status!==expected||r.authority!==false)throw Error();
  if(r.status==="prepared"){
   const p=r.plan;
   if(p.thread!==thread||p.workspace!==workspace||p.input_selection_id!==item.id||
      p.ticket.id!==args.ticket.id||p.expires_at!==args.ticket.expires_at||
      p.original_unchanged!==true||p.synthetic_only!==true||p.authority!==false||p.execution!==false)throw Error();
  }else if(r.status!=="cancelled"){
   if(!/^[a-f0-9]{64}$/.test(r.receipt_id)||r.receipt?.schema!=="verified-constants-copy/1"||
      r.receipt.original_unchanged!==true||r.receipt.authority!==false||r.receipt.execution!==false||
      (args.receipt_id&&args.receipt_id!==r.receipt_id)||
      (args.plan&&(r.receipt.plan_sha!==args.plan.plan_sha||r.target!==args.plan.target||
       r.receipt.candidate_sha256!==args.plan.ticket.candidate_sha256))||
      await textDigest(reviewJSON(r.receipt))!==r.receipt_id)throw Error();
  }
  if(valid())show(r);
 }catch(e){
  if(valid())error(Error("Working copy held, declined or unconfirmed. Check the exact scope and receipt before retrying. Never replace an occupied target."));
 }finally{busy=false;$("send").disabled=false}
}
function showCopyReceipt(panel,r){
 add(panel,"strong",r.status==="withdrawn"?"Working copy withdrawn":r.status==="created"?"Verified working copy retained":"Working copy reverified");
 add(panel,"p","Original unchanged. No execution or deployment.");
 add(panel,"pre",r.target);add(panel,"small","Exact receipt ID");add(panel,"pre",r.receipt_id);
 details(panel,"Copy identity and verified hashes",r.receipt);
 if(r.verification)details(panel,"Replay checks",r.verification);
 if(r.status!=="withdrawn")add(panel,"small","Save this ID. Reopening or withdrawal requires this same unchanged source and workspace.");
}
function copyControls(panel,review){
 const t=review.working_copy,card=projectCard;
 const live=()=>panel.isConnected&&projectCard===card&&card?.review===review&&t.expires_at>Date.now()/1000&&
  knowledgeCardMatches(review,current);
 const box=add(panel,"div");
 function prepared(plan){
  box.replaceChildren();add(box,"strong","Retain a separate owned synthetic copy?");
  add(box,"p","Rereads the exact original and verifies both diffs. No overwrite or change to the original.");
  add(box,"pre",plan.target);add(box,"pre","Candidate SHA-256 "+t.candidate_sha256);
  add(box,"small","Expires "+new Date(plan.expires_at*1000).toISOString());
  details(box,"Exact working-copy plan",plan);
  const finish=async op=>{
   if(!live()||busy||locationPending||card.copyPlan!==plan)return;
   try{
    await copyAction(op,{plan},live,response=>{
     delete card.copyPlan;box.replaceChildren();
     if(response.status==="cancelled"){add(box,"p","Cancelled. Run a new preview to prepare again.");return}
     showCopyReceipt(box,response);
    });
   }finally{
    if(card.copyPlan===plan){
     delete card.copyPlan;stamp="";
     if(panel.isConnected){box.replaceChildren();add(box,"small","Confirmation not completed. Check the receipt or pending reconciliation; do not retry blindly.")}
    }
   }
  };
  button(box,"Confirm working copy",()=>finish("copy-confirm"));
  button(box,"Cancel working copy",()=>finish("copy-cancel"));
 }
 if(live()&&card.copyPlan?.ticket?.id===t.id&&card.copyPlan.expires_at===t.expires_at){
  prepared(card.copyPlan);return;
 }
 button(box,"Prepare verified working copy",async()=>{
  if(!live())return;
  const p=review.result;
  if(t.plan_sha!==review.guided_origin.plan_sha||t.source_sha256!==p.source.sha256||
     t.candidate_sha256!==p.candidate_sha256||await textDigest(p.diff)!==t.diff_sha256||
     await textDigest(p.rollback)!==t.rollback_sha256){error(Error("Preview changed. Review again."));return}
  return copyAction("copy-prepare",{ticket:t},live,r=>{
   card.copyPlan=r.plan;
   prepared(r.plan);
  });
 });
}
function copyHistoryAction(op){
 const id=$("copyReceipt").value;
 clearSaved();
 if(!/^[a-f0-9]{64}$/.test(id)){error(Error("Enter an exact lowercase working copy receipt ID."));return}
 return copyAction(op,{receipt_id:id},()=>$("copyReceipt").value===id,r=>{
  const item=currentLocation(),thread=$("thread");
  if(r.status==="withdrawn"&&projectCard?.review?.working_copy){
   projectCard=null;stamp="";thread.querySelector(".project-review")?.remove();
  }
  const panel=add(thread,"section");panel.className="job-panel saved-copy";
  savedCard={panel,id:item.id,thread:activeThread,workspace:$("workspace").value};
  showCopyReceipt(panel,r);
  button(panel,"Dismiss receipt",clearSaved);
  setTimeout(()=>{if(savedCard?.panel===panel)clearSaved()},Math.max(0,item.expires_at*1000-Date.now()));
  thread.scrollTop=thread.scrollHeight;
 });
}
$("copyReceipt").oninput=clearSaved;
$("copyReceipt").onkeydown=e=>{if(e.key==="Enter"){e.preventDefault();$("reopenCopy").click()}};
$("reopenCopy").onclick=()=>copyHistoryAction("copy-open");
$("withdrawCopy").onclick=()=>copyHistoryAction("copy-withdraw");
$("projectAction").onchange=ev=>{
 const value=ev.target.value;ev.target.value="";
 if(value&&currentLocation()&&fillComposer("/project "+value))$("mode").value="Ask";
};
function renderProject(box,r){
 const panel=add(box,"section");panel.className="job-panel project-review";
 panel.setAttribute("aria-label","Local project review");
 add(panel,"strong",r.tool+" | "+r.status+" | "+r.elapsed_ms+" ms");
 add(panel,"small","Local CPU | No model | No deployment");
 for(const check of r.checks)add(panel,"div","Checked - "+check);
 if(r.member_study)details(panel,"Exact member-study proposal",r.member_study);
 if(r.knowledge_plan)details(panel,"Exact selected knowledge plan",r.knowledge_plan);
 if(r.interpretation){
  add(panel,"p",r.interpretation.original);
  add(panel,"p","Proposed local operation - "+r.interpretation.canonical);
  details(panel,"Exact selection and arguments",r.intent_scope);
 }
 const result=r.result;
 if(result){
  if(result.knowledge?.schema==="selected-knowledge-result/1"){
   const k=result.knowledge;
   add(panel,"h4","Selected knowledge | "+k.status+" | "+k.finding?.kind);
   if(k.finding?.status)add(panel,"p",k.finding.status);
   if(Number.isSafeInteger(k.finding?.match_count))add(panel,"p",k.finding.match_count+" matching lines"+(k.finding.truncated?"; first 12 citations shown":""));
   for(const field of k.finding?.fields||[])add(panel,"p",field.source+": "+field.status+(field.values?.length?" — "+field.values.join(" | "):""));
   if(k.finding?.governing){const g=k.finding.governing;add(panel,"p",g.source?"User-designated governing source: "+g.source+" — "+g.status+(g.value!==null?" — "+g.value:""):"No governing source designated.");}
   if(Number.isSafeInteger(k.finding?.removed_count))add(panel,"p",k.finding.removed_count+" removed line occurrences; "+k.finding.added_count+" added. Mechanical comparison only.");
   for(const step of k.finding?.steps||[])add(panel,"p",step.number+". "+step.text+" (L"+step.line+")");
   for(const c of k.citations||[])add(panel,"div",c.source+":L"+c.line+" ["+c.role+"] "+c.quote);
   details(panel,"Exact findings and verification", {finding:k.finding,sources:k.sources,verification:result.verification});
   add(panel,"small",result.limitation);
  }
  if(result.contract?.schema==="selected-study/1"){
   add(panel,"h4","Checked study results");
   details(panel,"Independent computation",result.verification);
   studyTable(panel,result);
   add(panel,"small","Verified at review time. Showing this result does not recheck current source bytes.");
   if(r.shelf)studyControls(panel,r.shelf);
   details(panel,"Mission contract",result.contract);
  }
  if(result.artifact)add(panel,"p","Synthetic review "+result.artifact.state+" | "+result.artifact.id);
  if(result.finding)add(panel,"h4",result.finding+" ("+result.matches+" matches)");
  for(const e of result.evidence||[])add(panel,"div",e.line+"  "+e.quote);
  if(result.truncated)add(panel,"small","First 12 excerpts shown. Narrow the search for more.");
  if(result.source)add(panel,"small",result.source.name+" | SHA-256 "+result.source.sha256);
  if(r.constant_plan&&result.diff){
   const proof=result.verification;
   add(panel,"h4","Verified memory preview | original unchanged");
   add(panel,"p","Line "+proof.changed_line+" | expected "+result.acceptance.expected+" | observed "+result.acceptance.actual+
    " | "+proof.unchanged+" unchanged | "+proof.line_ending);
   add(panel,"pre","Candidate SHA-256 "+result.candidate_sha256);
   add(panel,"strong","Forward diff");selectable(panel,result.diff,"Select forward diff");
   add(panel,"strong","Reverse diff");selectable(panel,result.rollback,"Select reverse diff");
   details(panel,"Exact line endings, patch hashes and checks",{proof,diff:result.diff,reverse:result.rollback});
   if(r.working_copy)copyControls(panel,r);
   const origin=r.guided_origin;
   setTimeout(()=>{
    if(projectCard?.review?.guided_origin?.origin_sha===origin.origin_sha){
     projectCard=null;stamp="";$("thread").querySelector(".project-review")?.remove();
    }
   },Math.max(0,origin.expires_at*1000-Date.now()));
  }else if(result.diff){add(panel,"pre",result.diff);add(panel,"p",(result.acceptance.cases?result.acceptance.cases+" compatibility cases":"Accepted fixture value "+result.acceptance.actual)+" | Memory copy only");details(panel,"Reverse patch",result.rollback)}
  if(result.commit)add(panel,"p","Commit "+result.commit+" | "+result.license.spdx+" | "+result.files.length+" selected files");
  if(result.proposal)add(panel,"p","Proposed mapping to "+result.proposal.candidate.capability);
  if(result.steps)add(panel,"p",result.steps.map(step=>step.capability||step).join(" > "));
  if(result.derived_transpose)add(panel,"p","The intermediate transpose was inferred.");
  if(!r.shelf&&!r.constant_plan)details(panel,"Review evidence and limitations",result);
 }
 if(!result&&r.contract)details(panel,"Requested study",r.contract);
 add(panel,"p",r.next);
 details(panel,"Resources and approval state",{available_mib:r.available_mib,independently_tested:r.independently_tested,promoted:r.promoted,live:r.live});
}
function invalidateLocation(){
 clearSaved();$("savedArtifact").value="";$("copyReceipt").value="";
 clearGuidedDraft();
 if(current)current={...current,guided_review:null};stamp="";$("thread").querySelector(".guided-review")?.remove();
 projectCard=null;stamp="";$("thread").querySelector(".project-review")?.remove();
 locationGeneration++;locationPending=false;locationMenu(false);
 $("locationNotice").textContent="";
 $("memberNotice").textContent="";
}
async function chooseLocation(op){
 if(busy||locationPending||current?.input_selection_available!==true||op==="input-remove"&&!currentLocation())return;
 const thread=activeThread,workspace=$("workspace").value,ticket=++locationGeneration;
 locationPending=true;navigation++;locationMenu(false);drawLocation(current);
 $("locationNotice").textContent=op==="input-remove"?"Removing local selection…":"Waiting for the local file chooser. Cancel in the chooser to keep your draft.";
 const same=()=>ticket===locationGeneration&&thread===activeThread&&workspace===$("workspace").value;
 try{
  const item=currentLocation();
  const r=await api(op,{thread,workspace,...(op==="input-remove"&&item?{selection_id:item.id}:{})});
  if(!same())return;
  if(r.status==="selected"&&locationMatches(r.selection,thread,workspace)){
   $("memberNotice").textContent="";
   current={...current,input_selection:r.selection,member_set:null};
   if(r.selection.kind==="folder"&&current.members_available===true){const members=await refreshMembers(thread,workspace,r.selection);if(!same())return;current={...current,member_set:members};}
   $("locationNotice").textContent="Selected for this conversation and workspace. Metadata only; no upload or write.";
  }else if(r.status==="removed"){
   $("memberNotice").textContent="";
   current={...current,input_selection:null,member_set:null};$("locationNotice").textContent="Local selection removed.";
  }else if(r.status==="cancelled"){
   $("locationNotice").textContent="Selection cancelled. Your message is unchanged.";
  }else{
   $("locationNotice").textContent="Selection unavailable. Choose or approve an existing workspace first. No new item attached.";
  }
 }catch(e){if(same())$("locationNotice").textContent="Local chooser unavailable. Your message is unchanged."}
 finally{if(same()){locationPending=false;drawLocation(current);$("locationMenu").focus()}}
}
function draw(data){
 current=data;
 $("currentChat").textContent=data.threads?"+ New conversation":"Current conversation";
 $("locations").hidden=!data.threads;
 if(data.threads){
  const list=$("conversations");
  const key=JSON.stringify([data.threads,activeThread]);
  if(list.dataset.key!==key){
   list.dataset.key=key;list.replaceChildren();
   for(const t of data.threads){
    const b=button(list,t.title,()=>switchThread(t.id));
    if(t.id===activeThread)b.setAttribute("aria-current","page");
   }
  }
 }
 if(selected&&document.querySelector('dialog').open){const fresh=data.jobs.find(x=>x.id===selected.id);if(fresh&&fresh.revision!==selected.revision)inspect(fresh,false)}
 if(!loaded){
  for(const name of data.spaces)add($("workspace"),"option",name);
  syncModels(data,true);
  for(const [key,value] of Object.entries(data.settings)){const control=$(key);if(control){if(key!=="model"||Array.from(control.options).some(o=>o.value===String(value)))control.value=value}}
  loaded=true;
 }else syncModels(data,false);
 renderModelStatus(data);
 drawLocation(data);
 $("status").textContent=(data.busy?"Working":"Local")+" · "+data.available.ram+" MiB free";
 const latest=data.history.at(-1)?.meta;
 const space=$("workspace").value;
 const frame=latest?.space===space?latest?.frame:null;
 const age=Date.now()/1000-frame?.since;
 const fresh=age>=0&&age<600;
 const project=fresh&&frame?.project?.name;
 $("context").textContent=[space,project|| (latest?.space===space&&latest?.draft?"Preview":"")].filter(Boolean).join(" / ");
 $("jobs").replaceChildren();
 if(!data.jobs.length)add($("jobs"),"p","No jobs yet");
 for(const j of data.jobs){
  const n=button($("jobs"),j.objective,()=>inspect(j));
  n.dataset.status=j.state;add(n,"br");add(n,"small",jobStatus(j)+" · "+j.done+"/"+j.total);
 }
 const matches=["model","priority","seconds"].every(k=>String(data.settings[k])===$(k).value);
 if(data.project_review&&data.conversation===activeThread&&latest?.space===space){
  if(knowledgeCardMatches(data.project_review,data))
   projectCard={id:currentLocation(data)?.id,at:data.history.at(-1)?.at,review:data.project_review};
  else{projectCard=null;stamp="";}
  delete data.project_review;
 }
 const sig=JSON.stringify([data.history,space,projectCard?.at,guidedMatches(data.guided_review,data)?data.guided_review.proposal_sha:null,matches,data.jobs.map(j=>[j.id,j.state,j.reason,j.revision,j.done,j.total])]);
 if(sig===stamp)return;
 clearSaved();stamp=sig;const box=$("thread");const follow=box.scrollHeight-box.scrollTop-box.clientHeight<100;box.replaceChildren();
 for(const m of data.history){
  const raw=m.role==="user"&&/^(Engineer |Workflow )/.test(m.text);
  const a=add(box,"article",raw?"":m.text);a.className=m.role;
  if(m.role==="assistant"){
   a.dataset.kind=m.meta.verified?"Verified at replay":m.meta.draft?"Plan for review":
     m.meta.started_jobs?"Job recorded":m.meta.unresolved?"Needs detail":m.meta.routing?.execution==="held"?"Held":
     m.meta.plans?"Preview only":"Answer";
   if(m.meta===latest&&fresh&&frame?.paused&&matches&&$("model").value==="auto"){
    const label=frame.paused.project?"project review":frame.paused.jobs?"job status":"preview summary";
    const resume=button(a,"Return to "+label,()=>{
     if(busy||text.value.trim()||!resume.isConnected)return;
     text.value="Resume";text.oninput();text.focus();
    });
    resume.title="Fill the composer to recheck the previous context. No job will start.";
   }
   if(m.meta===latest&&m.meta.space===space){
    if(m.meta.unresolved){
     const hint=add(a,"p","Reply with the missing detail, or ask what Valence can do. Nothing starts from this message.");hint.className="next-step";
     button(a,"Ask what I can do",()=>fillComposer("Options"));
    }
    if(!m.meta.draft&&Array.isArray(m.meta.menu)&&m.meta.menu.length<=30&&m.meta.menu.every(v=>typeof v==="string")){
     const options=add(a,"div");options.className="chat-options";
     m.meta.menu.forEach((label,i)=>button(options,label,()=>fillComposer(String(i+1))));
    }
   }
   if(m.meta.evidence?.length)details(a,"Evidence · "+m.meta.evidence.map(x=>x.source).join(", ").slice(0,98),m.meta.evidence);
  }
  if(raw){add(a,"p",m.text.startsWith("Engineer ")?"Engineering request":"Workflow specification");details(a,"Submitted specification",m.text)}
  if(m.meta.routing?.schema==="valence-chat-route/1")routeCard(a,m.meta.routing);
  if(m.meta.clauses?.length)details(a,"Understood steps",m.meta.clauses);
  if(m.meta.experience?.length)details(a,"Experience · prior evidence",m.meta.experience);
  if(m.meta.correction)details(a,"Correction",m.meta.correction);
  if(m.meta.acceptance)details(a,"Requirements & evidence",m.meta.acceptance);
  if(m.meta.plans)details(a,"Exact execution graph",m.meta.plans);
  if(m.meta.draft&&m===data.history.at(-1)&&m.meta.space===space&&matches){
   add(a,"small",space+" · "+m.meta.profile+" · Review copy only");
   const start=button(a,"Start reviewed plan",()=>{if(!text.value.trim()&&!busy){start.disabled=true;busy=true;act("start",{id:m.meta.draft}).finally(()=>{busy=false;refresh()})}});
   start.className="primary";start.disabled=!!text.value.trim()&&!busy;
  }
  if(m.meta.model&&!m.meta.routing)add(a,"small",modelName(m.meta.model)+" · "+m.meta.tokens+" recorded tokens");
 }
 if(projectCard&&projectCard.at===data.history.at(-1)?.at&&latest?.space===space)renderProject(box,projectCard.review);
 if(guidedMatches(data.guided_review,data))renderGuided(box,data.guided_review);
 // Use the most recent native Start in this conversation and workspace, not unrelated global jobs.
 const bound=data.history.filter(m=>m.role==="assistant"&&m.meta.space===space&&Array.isArray(m.meta.started_jobs)).at(-1)?.meta.started_jobs||[];
 const relevant=data.threads?data.jobs.filter(j=>bound.includes(j.id)):data.jobs.slice(0,1);
 for(const j of relevant.slice(0,3)){
  const eligible=bound.includes(j.id)&&resultEligible(j);
  const card=add(box,"section");card.className="job-panel"+(eligible?" inline-result":"");
  card.setAttribute("aria-label",eligible?"Verified result":"Latest job");
  add(card,"strong",j.objective);
  if(eligible){
   const body=add(card,"div");body.className="result-body";
   const key=j.id+":"+j.revision;
   const load=()=>loadResult(j,body,key);
   button(card,"Recheck result",()=>{resultCache.delete(key);load()});
   button(card,"View progress & evidence",()=>inspect(j));load();
  }else{
   add(card,"small",jobStatus(j)+" · "+j.done+"/"+j.total+" verified steps");
   const hint=recoveryHint(j);if(hint)add(card,"p",hint);
   button(card,"View progress & evidence",()=>inspect(j));
   if(["queued","pressure","paused"].includes(j.state))
    button(card,"Cancel job",()=>act("control",{command:"cancel",job:j.id,revision:j.revision}));
  }
 }
 // Drop receipts whenever known job state or revision changes.
 for(const k of resultCache.keys())if(!data.jobs.some(j=>j.id+":"+j.revision===k&&resultEligible(j)))resultCache.delete(k);

 if(follow)box.scrollTop=box.scrollHeight
}
$("close").onclick=()=>document.querySelector("dialog").close();
$("wake").onclick=()=>act("wake");
$("locations").onclick=async()=>{
 const workspace=$("workspace").value;
 const v=openView("Read-only locations");
 add(v,"p","Approved for "+workspace+". Choose a project folder or a single ZIP on this computer. These grants allow metadata and documentation discovery only.");
 const list=add(v,"section"),status=add(v,"p");
 status.setAttribute("role","status");
 let pending=false;
 async function change(op){
  if(pending)return;
  pending=true;
  status.textContent=op==="locations"?"Loading…":"Waiting for local selection…";
  try{
   const r=await api(op,{workspace});list.replaceChildren();
   for(const name of r.locations)add(list,"p",name);
   status.textContent=r.locations.length?"Existing conversation history is retained.":"No locations approved.";
  }catch(e){status.textContent=e.message}finally{pending=false}
 }
 button(v,"Choose folder",()=>change("locations-folder"));
 button(v,"Choose ZIP",()=>change("locations-zip"));
 button(v,"Remove all for this workspace",()=>{
  if(confirm("Revoke all discovery grants for "+workspace+"? Existing chat history stays local."))change("locations-clear")
 });
 await change("locations");
};
const text=$("prompt");
$("discover").onclick=()=>fillComposer("What can you do?");
text.oninput=()=>{if(current){renderModelStatus(current);for(const b of document.querySelectorAll("article.assistant button.primary"))b.disabled=!!text.value.trim()}};
for(const k of ["workspace","priority","seconds","model"])$(k).oninput=()=>{if(k==="workspace"){navigation++;invalidateLocation()}if(current)draw(current)};
$("locationMenu").onclick=()=>{if(!locationPending)locationMenu($("locationChoices").hidden)};
$("memberAdd").onclick=()=>chooseMember("input-add-members");
$("locationFile").onclick=()=>chooseLocation("input-select-file");
$("locationFolder").onclick=()=>chooseLocation("input-select-folder");
$("locationRemove").onclick=()=>chooseLocation("input-remove");
$("locationCancel").onclick=()=>{locationMenu(false);$("locationMenu").focus()};
$("chatLocation").addEventListener("keydown",e=>{if(e.key==="Escape"&&!$("locationChoices").hidden){e.preventDefault();locationMenu(false);$("locationMenu").focus()}});
$("mode").onchange=()=>{
 $("modeHelp").textContent={Ask:"Ask naturally. Work starts only after you review a plan.",Ideas:"Explore local suggestions. No job starts.",Plan:"Plan creates a preview. Start requires a separate click.",Run:"Review the proposed run, then select Start reviewed plan."}[$("mode").value];
};
for(const b of $("quick").children)b.onclick=()=>{text.value=b.textContent;text.oninput();text.focus()};
$("workflow").onchange=ev=>{
 let q=ev.target.value;
 if(!q)return;
 $("hint").textContent=q.startsWith("Review time budget")?"Archived portfolio or append for A 3000 1800, B 9000 5500 (job, wall ms, active ms)":q.startsWith("Print quote")?"grams, $/kg, hours, $/h, markup %":q.startsWith("Size batch")?"axes (1 or 3), then lengths":q.startsWith("Engineer")?"CPU searches integer expressions. Replace the example with your contract.":"Edit the example before sending.";
 if(q.startsWith("Engineer"))q="Engineer "+JSON.stringify({goal:"Triple an input",specs:[{path:"maths.py",function:"triple",examples:[{args:[5],expected:15},{args:[2],expected:6}],regressions:[{args:[0],expected:0}],holdout:[{args:[7],expected:21}]}]});
 text.value=q;text.oninput();text.focus();ev.target.value=""
};
text.onkeydown=e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();$("ask").requestSubmit()}};
$("ask").onsubmit=async ev=>{
 ev.preventDefault();if(busy||!current||!text.value.trim())return;
 if(locationPending){error(Error("Finish or cancel the local chooser before sending."));return}
 const localItem=currentLocation();
 if(localItem&&localItem.expires_at<=Date.now()/1000){error(Error("The local selection expired. Replace or remove it before sending."));return}
 const mode=$("mode").value;
 const request=({Ideas:"Ideas "}[mode]||"")+text.value;
 if(!modelAvailable(current,$("model").value)){error(Error("Only CPU tools are available in this release."));return}
 busy=true;$("send").disabled=true;$("error").textContent="";text.disabled=true;
 if(request.startsWith("/project "))$("locationNotice").textContent="Checking scope and waiting for any required local approval...";
 clearSaved();
 try{navigation++;const memberSet=currentMembers();draw(await api("chat",{...(localItem?{input_selection_id:localItem.id}:{}),...((/^(?:study|knowledge) selected sources(?:\b|$)/i.test(request)||/\b(?:(?:selected|chosen|picked|attached|these|those|this) (?:csv )?(?:files?|documents?|docs?|sources?|manuals?|versions?|notes)|(?:files?|documents?|docs?|sources?|manuals?|versions?|notes) (?:that )?I (?:selected|picked|chose|attached)|(?:my|the) selection)\b/i.test(request))&&memberSet?{member_set_revision:memberSet.revision}:{}),text:request,model:$("model").value,workspace:$("workspace").value,priority:+$("priority").value,seconds:+$("seconds").value}));text.value="";text.oninput();$("thread").scrollTop=$("thread").scrollHeight;
 if(mode==="Run"&&current.history.at(-1)?.meta.draft)document.querySelector("article:last-child button")?.focus()}
 catch(e){error(e)}finally{busy=false;
 if(request.startsWith("/project "))$("locationNotice").textContent="Review evidence stays in this turn. Pending demonstrations are retained if approved.";
 $("projectAction").disabled=false;text.disabled=false;$("send").disabled=false;text.focus()}
};

function routeCard(box,r){
 const card=add(box,"details");card.className="route-card";
 const model=r.selected_model?modelName(r.selected_model):"No model selected";
 const phase=({"preview-only":"Planned, not started","advice-only":r.model_calls>0?"Model used":"Local answer","held":"Held"})[r.execution]||"Not executed";
 add(card,"summary",phase+" · "+model);
 if(r.requested_model&&r.selected_model&&r.requested_model!==r.selected_model)
  add(card,"small","Requested: "+modelName(r.requested_model)+" · "+(r.execution==="preview-only"?"Planned: ":"Selected: ")+model);

 if(typeof r.reason==="string")add(card,"p",r.reason);
 if(typeof r.recommendation==="string")add(card,"p",r.recommendation);
 if(r.recommendation&&typeof r.recommendation==="object"){add(card,"p",r.recommendation.reason||"Candidate route not eligible for automatic selection.");if(typeof r.recommendation.candidate==="string")add(card,"small","Shadow candidate: "+r.recommendation.candidate)}
 if(Number.isInteger(r.model_calls))add(card,"small",r.model_calls+" model calls"+(r.external===false?" · No external submission":""));
 if(Array.isArray(r.capabilities)&&r.capabilities.length)add(card,"p","Steps: "+r.capabilities.join(", "));
 if(typeof r.canonical_request==="string")details(card,"Canonical request",r.canonical_request);
}
const sidebar=$("sidebar"),navToggle=$("toggleSidebar");
function closeNav(){sidebar.classList.remove("mobile-open");navToggle.setAttribute("aria-expanded","false");navToggle.setAttribute("aria-label","Show navigation")}
navToggle.onclick=()=>{
 const on=sidebar.classList.toggle("mobile-open");navToggle.setAttribute("aria-expanded",String(on));
 navToggle.setAttribute("aria-label",on?"Hide navigation":"Show navigation");
};
async function switchThread(id){
 if(busy)return;
 if(text.value.trim()){error(Error("Send or clear the current message before switching."));return}
 busy=true;navigation++;
 try{
  const g=current?.guided_review;
  if(guidedMatches(g))await api("guided-cancel",{thread:g.thread,workspace:g.workspace,
   ...(g.schema==="guided-selected-constants/1"?{input_selection_id:g.parent}:{folder_selection_id:g.parent,member_set_revision:g.member_revision}),
   proposal_id:g.id,proposal_revision:g.revision,proposal_sha:g.proposal_sha});
  const data=id?await api("state",{thread:id}):await api("new-thread");
  invalidateLocation();
  activeThread=data.conversation;
  localStorage.setItem("valence.thread",activeThread);
  selected=null;resultCache.clear();stamp="";
  $("workspace").value=data.settings.workspace||data.spaces[0];
  $("model").value="CPU";
  $("priority").value=data.settings.priority||80;
  $("seconds").value=data.settings.seconds||180;
  $("error").textContent="";draw(data);closeNav();text.focus();
  $("thread").scrollTop=$("thread").scrollHeight;
 }catch(e){error(e)}finally{busy=false}
}
$("currentChat").onclick=()=>{
 closeNav();
 if(current?.threads)return switchThread();
 text.focus()
};
sidebar.addEventListener("click",e=>{if(e.target.closest("button:not(#currentChat),a"))closeNav()});
document.addEventListener("keydown",e=>{if(e.key==="Escape"&&sidebar.classList.contains("mobile-open")){closeNav();navToggle.focus()}});
async function refresh(){
 if(busy||locationPending)return;
 const ticket=navigation;
 try{
  const data=await api("state");
  if(!busy&&ticket===navigation&&data.input_selection_available===true&&loaded&&data.settings.workspace!==$("workspace").value){
   const thread=activeThread,workspace=$("workspace").value;
   const scoped=await api("input-selection",{thread,workspace});
   if(ticket!==navigation||thread!==activeThread||workspace!==$("workspace").value)return;
   data.input_selection=scoped.status==="current"&&locationMatches(scoped.selection,thread,workspace)?scoped.selection:null;
   data.member_set=data.members_available===true?await refreshMembers(thread,workspace,data.input_selection):null;
  }
  if(!busy&&!locationPending&&ticket===navigation)draw(data)
 }
 catch(e){
  if(e.message==="Unknown conversation"&&activeThread!=="main"){
   invalidateLocation();activeThread="main";localStorage.removeItem("valence.thread");return refresh()
  }
  error(e)
 }
}
refresh();setInterval(refresh,4000);

