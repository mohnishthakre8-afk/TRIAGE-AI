const $ = (id) => document.getElementById(id);
const nowTime = () => new Date().toLocaleTimeString([], {hour:"2-digit", minute:"2-digit"});
let patients = [];
let audit = [];
let currentAssessment = null;
let currentUser = null;
let csrfToken = "";
let photoPreviewUrl;
const MAX_PHOTO_BYTES = 5 * 1024 * 1024;
const PHOTO_TYPES = ["image/jpeg","image/png"];
const priorityOrder = {P1:1,P2:2,P3:3,P4:4,P5:5};
function escapeHTML(s){return String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));}
function initials(name){return name.split(" ").map(x=>x[0]).slice(0,2).join("").toUpperCase();}
function priorityLabel(p){return ({P1:"Immediate",P2:"Very urgent",P3:"Urgent",P4:"Less urgent",P5:"Routine"})[p];}
function sorted(){return [...patients].sort((a,b)=>priorityOrder[a.priority]-priorityOrder[b.priority]);}
function canWrite(){return currentUser&&currentUser.role!=="doctor";}
async function apiFetch(url,options={}){
 const headers=new Headers(options.headers||{});
 const method=(options.method||"GET").toUpperCase();
 if(["POST","PUT","PATCH","DELETE"].includes(method)&&csrfToken)headers.set("X-CSRF-Token",csrfToken);
 const response=await fetch(url,{...options,headers,credentials:"same-origin"});
 if(response.status===401)window.location.replace("/login");
 return response;
}
function patientAvatar(p){
 const avatar=p.hasPhoto?`<img src="/api/patients/${encodeURIComponent(p.id)}/photo" alt="" loading="lazy">`:escapeHTML(initials(p.name));
 if(!canWrite())return `<span class="patient-initial">${avatar}</span>`;
 const action=p.hasPhoto?"Change":"Upload";
 return `<button type="button" class="patient-initial photo-button" data-photo-upload="${escapeHTML(p.id)}" title="${action} patient photo" aria-label="${action} profile photo for ${escapeHTML(p.name)}">${avatar}</button>`;
}
function addActivity(title,detail){const el=document.createElement("div");el.className="activity-item";el.innerHTML=`<div class="activity-dot">◷</div><div><b>${escapeHTML(title)}</b><p>${escapeHTML(detail)}</p><small>${nowTime()} · Just now</small></div>`;$("activityList").prepend(el);}
function renderStats(){
 const pending=patients.filter(p=>p.status==="Pending review").length;
 const p1=patients.filter(p=>p.priority==="P1").length;
 $("statQueue").textContent=String(patients.length).padStart(2,"0");
 $("statImmediate").textContent=String(p1).padStart(2,"0");
 $("statReview").textContent=String(pending).padStart(2,"0");
 $("statAudit").textContent=String(audit.length).padStart(2,"0");
 $("criticalCount").textContent=p1;
 $("navQueueCount").textContent=patients.length;
 $("queueTotal").textContent=patients.length;
}
function patientCell(p){return `<div class="patient-cell">${patientAvatar(p)}<div><b>${escapeHTML(p.name)}</b><small>${escapeHTML(p.id)} · ${p.age} yrs</small></div></div>`;}
function renderOverview(){
 const rows=sorted().slice(0,5).map(p=>`<tr><td>${patientCell(p)}</td><td>${escapeHTML(p.symptoms)}</td><td><span class="priority ${p.priority.toLowerCase()}">${p.priority} · ${priorityLabel(p.priority)}</span></td><td>${escapeHTML(p.wait)}</td><td><span class="status ${p.status==="Pending review"?"pending":p.status.toLowerCase()}">${escapeHTML(p.status)}</span></td></tr>`).join("");
 $("overviewRows").innerHTML=rows||`<tr><td colspan="5" class="empty-state">No patients in queue.</td></tr>`;
}
function renderQueue(){
 const q=($("queueSearch").value||"").toLowerCase(), pr=$("priorityFilter").value, st=$("statusFilter").value;
 const list=sorted().filter(p=>(pr==="all"||p.priority===pr)&&(st==="all"||p.status===st)&&[p.id,p.name,p.symptoms].join(" ").toLowerCase().includes(q));
 $("queueRows").innerHTML=list.map(p=>`<tr><td>${patientCell(p)}</td><td>${escapeHTML(p.symptoms)}</td><td>${escapeHTML(p.vitals||"Not recorded")}<br><small>${p.missing.length?`Missing: ${escapeHTML(p.missing.join(", "))}`:"Available data entered"}</small></td><td><span class="priority ${p.priority.toLowerCase()}">${p.priority} · ${priorityLabel(p.priority)}</span></td><td><span class="status ${p.status==="Pending review"?"pending":p.status.toLowerCase()}">${escapeHTML(p.status)}</span></td><td>${canWrite()?(p.status==="Pending review"?`<button class="action-btn" data-review="${escapeHTML(p.id)}">Review</button>`:`<span class="muted">Recorded</span>`):`<span class="muted">Read only</span>`}</td></tr>`).join("")||`<tr><td colspan="6" class="empty-state">No matching patients found.</td></tr>`;
 $("queueRows").querySelectorAll("[data-review]").forEach(b=>b.addEventListener("click",()=>openReview(b.dataset.review)));
}
function renderAudit(){
 $("auditRows").innerHTML=audit.map(a=>`<tr><td>${escapeHTML(a.time)}</td><td><b>${escapeHTML(a.id)}</b></td><td>${escapeHTML(a.event)}</td><td>${escapeHTML(a.detail)}</td><td>${escapeHTML(a.actor)}</td></tr>`).join("");
}
function renderAll(){renderStats();renderOverview();renderQueue();renderAudit();}
function showView(name){
 if(name==="intake"&&!canWrite())return;
 document.querySelectorAll(".view").forEach(v=>v.classList.remove("active"));
 const view=$("view-"+name); if(view)view.classList.add("active");
 document.querySelectorAll(".nav-item[data-view]").forEach(b=>b.classList.toggle("active",b.dataset.view===name));
 $("crumb").textContent=({overview:"Overview",intake:"Patient intake",queue:"Triage queue",audit:"Audit trail",settings:"Settings"})[name]||name;
 $("sidebar").classList.remove("open");window.scrollTo({top:0,behavior:"smooth"});
}
document.querySelectorAll("[data-view]").forEach(b=>b.addEventListener("click",()=>showView(b.dataset.view)));
document.querySelectorAll("[data-go]").forEach(b=>b.addEventListener("click",()=>showView(b.dataset.go)));
$("mobileMenu").addEventListener("click",()=>$("sidebar").classList.toggle("open"));
$("queueSearch").addEventListener("input",renderQueue);$("priorityFilter").addEventListener("change",renderQueue);$("statusFilter").addEventListener("change",renderQueue);
function applyRolePermissions(){
 const writable=canWrite();
 document.querySelectorAll("[data-write-role]").forEach(element=>{element.hidden=!writable;});
 $("profileName").textContent=currentUser.email;
 $("profileRole").textContent=`${currentUser.role} · signed in`;
 const avatar=initials(currentUser.email);
 $("profileAvatar").textContent=avatar;
 $("topAvatar").textContent=avatar;
}
$("logoutButton").addEventListener("click",async()=>{
 try{
  const response=await apiFetch("/api/auth/logout",{method:"POST"});
  if(!response.ok)throw new Error("Could not sign out.");
  window.location.replace("/login");
 }catch(error){showToast(error.message||"Could not sign out.");}
});
function showToast(msg){const t=$("toast");t.textContent=msg;t.classList.add("show");setTimeout(()=>t.classList.remove("show"),2600);}
function clearPhotoPreview(){
 if(photoPreviewUrl)URL.revokeObjectURL(photoPreviewUrl);
 photoPreviewUrl=undefined;
 $("photoPreview").removeAttribute("src");
 $("photoPreviewWrap").hidden=true;
}
function photoFileError(file){
 if(file.size>MAX_PHOTO_BYTES)return "Photo must be 5 MB or smaller.";
 if(file.type&&!PHOTO_TYPES.includes(file.type))return "Choose a JPEG or PNG photo.";
 return "";
}
$("patientPhoto").addEventListener("change",()=>{
 clearPhotoPreview();
 const file=$("patientPhoto").files[0];
 if(!file)return;
 const validationError=photoFileError(file);
 if(validationError){
  $("patientPhoto").value="";
  showToast(validationError);
  return;
 }
 photoPreviewUrl=URL.createObjectURL(file);
 $("photoPreview").src=photoPreviewUrl;
 $("photoPreviewWrap").hidden=false;
});
$("patientForm").addEventListener("reset",clearPhotoPreview);
let photoTargetId="";
document.addEventListener("click",event=>{
 const button=event.target.closest("[data-photo-upload]");
 if(!button)return;
 photoTargetId=button.dataset.photoUpload;
 $("patientPhotoUpdate").value="";
 $("patientPhotoUpdate").click();
});
$("patientPhotoUpdate").addEventListener("change",async()=>{
 const file=$("patientPhotoUpdate").files[0],patientId=photoTargetId;
 photoTargetId="";
 if(!file||!patientId)return;
 const validationError=photoFileError(file);
 if(validationError){showToast(validationError);return;}
 const formData=new FormData();
 formData.append("photo",file);
 try{
  const response=await apiFetch(`/api/patients/${encodeURIComponent(patientId)}/photo`,{method:"POST",body:formData});
  const result=await response.json();
  if(!response.ok)throw new Error(result.error||"Could not save patient photo.");
  await loadDatabaseData();
  showToast("Patient photo updated.");
 }catch(error){
  console.error("Photo upload failed:",error);
  showToast(error.message||"Could not save patient photo.");
 }finally{
  $("patientPhotoUpdate").value="";
 }
});
function triageDemo(data){
 const s=data.symptoms.toLowerCase(), spo2=Number(data.spo2), hr=Number(data.hr), temp=Number(data.temp), reasons=[];
 // Explicitly illustrative thresholds for synthetic UI testing only; not a clinical protocol.
 if(s.includes("chest")||s.includes("breathlessness")) reasons.push("Chest discomfort or breathlessness reported");
 if(data.spo2!==""&&spo2<90) reasons.push("SpO₂ below illustrative demo threshold (90%)");
 if(data.hr!==""&&hr>120) reasons.push("Heart rate above illustrative demo threshold (120 BPM)");
 if(data.temp!==""&&temp>=39) reasons.push("Temperature at or above illustrative demo threshold (39°C)");
 let priority="P5";
 if(reasons.some(r=>r.includes("SpO₂")||r.includes("Chest")||r.includes("breathlessness"))) priority="P1";
 else if(reasons.length>=2) priority="P2";
 else if(reasons.length===1) priority="P3";
 else if(s.includes("pain")||s.includes("fever")||s.includes("dizz")) priority="P4";
 const missing=[];["BP","HR","SpO₂","Temperature","Respiratory rate"].forEach((v,i)=>{const vals=[data.bp,data.hr,data.spo2,data.temp,data.rr];if(!vals[i])missing.push(v);});
 return {priority,reasons:reasons.length?reasons:["No configured demo red flags matched the entered information"],missing};
}
$("patientForm").addEventListener("submit", async e=>{
 e.preventDefault();
 const data={id:$("patientId").value.trim(),name:$("patientName").value.trim(),age:Number($("age").value),sex:$("sex").value,symptoms:$("symptoms").value.trim(),duration:$("duration").value.trim(),history:$("history").value.trim(),bp:$("bp").value.trim(),hr:$("hr").value.trim(),spo2:$("spo2").value.trim(),temp:$("temp").value.trim(),rr:$("rr").value.trim()};
 if(patients.some(p=>p.id.toLowerCase()===data.id.toLowerCase())){showToast("That patient ID already exists.");return;}
 try {
  const photoFile=$("patientPhoto").files[0],formData=new FormData();
  Object.entries({...data,patient_id:data.id}).forEach(([key,value])=>formData.append(key,String(value)));
  if(photoFile)formData.append("photo",photoFile);
  const response=await apiFetch("/api/triage/assess",{method:"POST",body:formData});
  const result=await response.json();
  if(!response.ok){showToast(result.error||"Assessment failed");return;}
  const vitals=[data.bp?`BP ${data.bp}`:"",data.hr?`HR ${data.hr}`:"",data.spo2?`SpO₂ ${data.spo2}%`:"",data.temp?`Temp ${data.temp}°C`:""].filter(Boolean).join(" · ")||"No vitals entered";
  const p={...data,vitals,priority:result.priority,reason:result.reasons,wait:"Just now",status:"Pending review",missing:result.missing,hasPhoto:Boolean(photoFile)};
  patients.push(p);currentAssessment=p;
  await loadDatabaseData();
  addActivity("New assessment generated",`${p.id} · ${p.priority} suggested · awaiting nurse review`);
  renderAll();showAssessment(p);$("patientForm").reset();
 } catch(error){
  console.error("Backend error:",error);
  showToast("Backend connection failed");
 }
});
function showAssessment(p){
 const cls=p.priority.toLowerCase();
 $("assessmentContent").innerHTML=`<div class="patient-cell" style="margin:15px 0">${patientAvatar(p)}<div><b>${escapeHTML(p.name)}</b><small>${escapeHTML(p.id)} · ${p.age} yrs</small></div></div><div class="result-priority" style="color:${p.priority==="P1"?"#d34d50":p.priority==="P2"?"#ce8128":"#3977d5"}">${p.priority} · ${priorityLabel(p.priority)}</div><p>This is an illustrative decision-support suggestion. A qualified nurse must review the case and decide the next action.</p><div class="reason-box"><b>Why this was flagged</b><ul>${p.reason.map(r=>`<li>${escapeHTML(r)}</li>`).join("")}</ul>${p.missing.length?`<p><b>Missing information:</b> ${escapeHTML(p.missing.join(", "))}. Missing values are not assumed normal.</p>`:""}</div><div class="modal-actions"><button class="btn btn-primary" id="modalReview">Review decision</button><button class="btn btn-ghost" id="modalClose2">Close</button></div>`;
 $("assessmentModal").classList.add("show");$("assessmentModal").setAttribute("aria-hidden","false");
 $("modalReview").onclick=()=>{closeModal();openReview(p.id);};$("modalClose2").onclick=closeModal;
}
function closeModal(){$("assessmentModal").classList.remove("show");$("assessmentModal").setAttribute("aria-hidden","true");}
$("closeModal").addEventListener("click",closeModal);$("assessmentModal").addEventListener("click",e=>{if(e.target===$("assessmentModal"))closeModal();});
function openReview(id){
 if(!canWrite())return;
 const p=patients.find(x=>x.id===id);if(!p)return;
 $("assessmentContent").innerHTML=`<div class="modal-kicker">DEMO REVIEW · ${escapeHTML(p.id)}</div><h2>Record review decision</h2><p>Suggested priority: <span class="priority ${p.priority.toLowerCase()}">${p.priority} · ${priorityLabel(p.priority)}</span></p><div class="reason-box"><b>System rationale</b><ul>${p.reason.map(r=>`<li>${escapeHTML(r)}</li>`).join("")}</ul>${p.missing.length?`<p>Missing: ${escapeHTML(p.missing.join(", "))}</p>`:""}</div><label style="font-size:10px;color:#68798e">Reviewer note (optional)<textarea id="nurseNote" rows="2" style="width:100%;margin-top:7px;border:1px solid #e1e7ef;border-radius:6px;padding:9px;font:11px 'DM Sans'" placeholder="Add review note..."></textarea></label><div class="modal-actions"><button class="btn btn-primary" id="confirmBtn">Confirm</button><button class="btn btn-ghost" id="overrideBtn">Override</button><button class="btn btn-ghost" id="abstainBtn">Abstain</button></div><p style="font-size:9px">Authenticated prototype action; this does not route or treat a real patient.</p>`;
 $("assessmentModal").classList.add("show");$("assessmentModal").setAttribute("aria-hidden","false");
 [["confirmBtn","Confirmed",`${currentUser.email} confirmed suggestion`],["overrideBtn","Overridden",`${currentUser.email} recorded override`],["abstainBtn","Abstained",`${currentUser.email} abstained; further assessment needed`]].forEach(([bid,status,detail])=>$(bid).onclick=()=>{
  const note=$("nurseNote").value.trim();
  apiFetch(`/api/patients/${encodeURIComponent(p.id)}/review`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({status,note})})
   .then(async response=>{const result=await response.json();if(!response.ok)throw new Error(result.error||"Review failed");p.status=status;addActivity(`Review ${status.toLowerCase()}`,`${p.id} · ${detail}`);return loadDatabaseData();})
   .then(()=>{renderAll();closeModal();showToast(`Review decision recorded for ${p.id}.`);})
   .catch(error=>{console.error("Backend error:",error);showToast(error.message||"Review could not be saved");});
 });
}
$("exportAudit").addEventListener("click",()=>{
 const rows=[["Time","Patient ID","Event","Details","Actor"],...audit.map(a=>[a.time,a.id,a.event,a.detail,a.actor])];
 const csv=rows.map(r=>r.map(v=>`"${String(v).replace(/"/g,'""')}"`).join(",")).join("\n");
 const blob=new Blob([csv],{type:"text/csv"}),url=URL.createObjectURL(blob),a=document.createElement("a");a.href=url;a.download="triageai-audit-log.csv";a.click();URL.revokeObjectURL(url);showToast("Audit CSV exported.");
});
function parseJsonArray(value,fallback=[]){try{return JSON.parse(value||"[]")}catch{return fallback}}
async function loadDatabaseData(){
 try{
  const [patientResponse,auditResponse]=await Promise.all([apiFetch("/api/patients"),apiFetch("/api/audit")]);
  if(!patientResponse.ok||!auditResponse.ok)throw new Error("API request failed");
  const patientData=await patientResponse.json();
  const auditData=await auditResponse.json();
  patients=patientData.patients.map(row=>{
   const vitals=[row.bp?`BP ${row.bp}`:"",row.hr?`HR ${row.hr}`:"",row.spo2?`SpO₂ ${row.spo2}%`:"",row.temp?`Temp ${row.temp}°C`:""].filter(Boolean).join(" · ")||"No vitals entered";
   return {id:row.id,name:row.name,age:row.age,sex:row.sex,symptoms:row.symptoms,duration:row.duration,history:row.history,bp:row.bp,hr:row.hr,spo2:row.spo2,temp:row.temp,rr:row.rr,vitals,priority:row.priority||"P5",reason:parseJsonArray(row.reasons_json,["Assessment pending"]),wait:"Just now",status:row.review_status||"Pending review",missing:parseJsonArray(row.missing_json),hasPhoto:Boolean(row.has_photo)};
  });
  audit=auditData.audit.map(row=>({time:row.created_at?new Date(row.created_at).toLocaleTimeString([],{hour:"2-digit",minute:"2-digit"}):"",id:row.patient_id,event:row.event,detail:row.details||"",actor:row.actor}));
  $("activityList").innerHTML=audit.slice(0,8).map(a=>`<div class="activity-item"><div class="activity-dot">◷</div><div><b>${escapeHTML(a.event)}</b><p>${escapeHTML(a.id)} · ${escapeHTML(a.detail)}</p><small>${escapeHTML(a.time)} · Today</small></div></div>`).join("")||`<div class="activity-item"><div class="activity-dot">◷</div><div><b>No activity yet</b><p>Database actions will appear here.</p></div></div>`;
  renderAll();
 }catch(error){console.error("Database load failed:",error);showToast("Could not load SQLite data");}
}
$("todayLabel").textContent=new Date().toLocaleDateString(undefined,{weekday:"long",day:"numeric",month:"long",year:"numeric"}).toUpperCase();
$("currentYear").textContent=String(new Date().getFullYear());
async function initializeSession(){
 try{
  const userResponse=await apiFetch("/api/auth/me");
  if(!userResponse.ok){window.location.replace("/login");return;}
  currentUser=(await userResponse.json()).user;
  const csrfResponse=await apiFetch("/api/auth/csrf");
  if(!csrfResponse.ok)throw new Error("Could not initialize the secure session.");
  csrfToken=(await csrfResponse.json()).csrf_token;
  applyRolePermissions();
  await loadDatabaseData();
 }catch(error){
  console.error("Session initialization failed:",error);
  showToast(error.message||"Could not initialize the secure session.");
 }
}
initializeSession();