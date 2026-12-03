
/* E1 LIVE WIRING (frontend replacement, 2026-10-30). Transport + role gates
   for the live Python backend. No zip markup, classes, or page structure is
   changed by this block. CSRF lives in this JS variable only, never in
   localStorage. Remote-session tickets are never rendered (see adapter-map). */
let EO_CSRF = "";
const EO_SAGAR_DN = "CN=Sagar,OU=Admin,OU=KNKP,DC=Knkptravels,DC=com";
function eoLiveRole(){return currentProfile ? (currentProfile.role || "employee") : "employee";}
function eoIsSagar(){return !!(currentProfile && currentProfile.directory_id && String(currentProfile.directory_id).toLowerCase() === EO_SAGAR_DN.toLowerCase());}
function eoIsPA(){return eoLiveRole() === "platform_admin";}
function eoIsIT(){return eoLiveRole() === "it_support" || eoLiveRole() === "platform_admin";}
function eoIsAuditor(){return eoLiveRole() === "auditor";}
function eoCanApprove(){const r = eoLiveRole(); return r === "platform_admin" || r === "it_support" || eoIsSagar();}
function eoRoleLabel(r){return String(r || "employee").replaceAll("_", " ");}
function eoShowEmployeeDash(){const r = eoLiveRole(); return r === "employee" || r === "approver" || r === "remote_controller";}
const EO_EMP = ["Overview","My Apps","Web Access","My Requests","IT Support","IT Helpdesk","Knowledge Base","Service Catalog","Notifications","Employee Profile","Global Search","Mobile Access"];
const EO_MGR = EO_EMP.concat(["Access Requests","Incident Management","Problem Management","Change Management","Approval Workflows","SLA Policies"]);
function eoNavVisible(n){
  if(n === "HRMS") return true;
  const r = eoLiveRole();
  if(r === "platform_admin") return true;
  if(r === "it_support") return !["User Management","System Configuration","Organization Settings","Backup & Recovery"].includes(n);
  if(r === "auditor") return EO_EMP.includes(n) || ["Audit Logs & Activity","Device Management","Assets & Services","Reports & Analytics","Integrations","Directory","Departments","Approval Workflows","Backup & Recovery","Security Policies","Access Requests","Monitoring","Queues","SLA Policies"].includes(n);
  if(r === "manager") return EO_MGR.includes(n);
  if(eoIsSagar()) return EO_EMP.includes(n) || n === "Access Requests";
  if(r === "approver") return EO_EMP.includes(n) || n === "Access Requests";
  return EO_EMP.includes(n);
}
async function eoFetch(url, opts){
  const o = Object.assign({}, opts || {});
  o.credentials = "same-origin";
  o.headers = Object.assign({}, o.headers || {});
  const method = String(o.method || "GET").toUpperCase();
  if(method !== "GET" && EO_CSRF) o.headers["X-CSRF-Token"] = EO_CSRF;
  let r = await fetch(url, o);
  if(r.status === 403 && method !== "GET"){
    let d = null;
    try{ d = await r.clone().json(); }catch(e){}
    if(d && d.error && String(d.error).toLowerCase().indexOf("csrf") !== -1){
      try{
        const m = await fetch("/api/v1/me", {credentials: "same-origin"});
        if(m.ok){ const md = await m.json(); if(md.csrf){ EO_CSRF = md.csrf; o.headers["X-CSRF-Token"] = EO_CSRF; r = await fetch(url, o); } }
      }catch(e){}
    }
  }
  if(r.status === 401) location.replace("/login.html?next=" + encodeURIComponent(location.pathname + location.search));
  return r;
}
async function eoSignOut(){
  try{ await apiSubmit("/api/v1/auth/logout", "POST", {}); }catch(e){}
  location.replace("/login.html");
}
// Profile-chip account menu (fix 2026-11-17): the profile chip used to sign
// the user out (whole .top-user was wired to eoSignOut). Now the chip opens
// the profile page, the chevron opens this menu, and Sign out lives inside
// the menu. The menu closes on outside click or Escape.
function eoCloseUserMenu(){const m=document.querySelector(".eo-user-menu");if(m)m.remove();document.querySelectorAll(".top-user .chevron").forEach(c=>c.setAttribute("aria-expanded","false"));}
function eoToggleUserMenu(anchor){
  if(document.querySelector(".eo-user-menu")){eoCloseUserMenu();return;}
  const menu=document.createElement("div");menu.className="eo-user-menu";menu.setAttribute("role","menu");
  menu.innerHTML='<button type="button" role="menuitem" data-eo-menu="profile">My profile</button><button type="button" role="menuitem" data-eo-menu="signout" class="danger">Sign out</button>';
  document.body.append(menu);
  const r=anchor.getBoundingClientRect(),mw=menu.offsetWidth,mh=menu.offsetHeight;
  let left=Math.min(Math.max(8,r.right-mw),window.innerWidth-mw-8);
  let top=r.bottom+8;
  if(anchor.closest(".user-mini"))top=Math.max(8,r.top-mh-8);
  if(top+mh>window.innerHeight-8)top=Math.max(8,window.innerHeight-mh-8);
  menu.style.left=left+"px";menu.style.top=top+"px";
  anchor.setAttribute("aria-expanded","true");
  menu.querySelector('[data-eo-menu="profile"]').onclick=()=>{eoCloseUserMenu();go("Employee Profile");};
  menu.querySelector('[data-eo-menu="signout"]').onclick=()=>{eoCloseUserMenu();eoSignOut();};
  setTimeout(()=>{document.addEventListener("click",eoUserMenuOutside,{once:true});},0);
}
function eoUserMenuOutside(e){if(e.target.closest(".eo-user-menu"))document.addEventListener("click",eoUserMenuOutside,{once:true});else eoCloseUserMenu();}
document.addEventListener("keydown",e=>{if(e.key==="Escape")eoCloseUserMenu();});
function eoShortId(id){ const s = String(id || ""); return s.length > 12 ? s.slice(0, 8) : s; }
function eoDate(v){ if(!v) return "—"; const d = new Date(v); return isNaN(d) ? "—" : d.toLocaleDateString(); }
function eoDateTime(v){ if(!v) return "—"; const d = new Date(v); return isNaN(d) ? "—" : d.toLocaleString(); }
async function eoAssignModal(appId, appName){
  let users = [], assigned = [];
  try{
    const u = await eoFetch("/api/v1/users"); const ud = await u.json();
    if(u.ok) users = ud.users || [];
    const a = await eoFetch("/api/v1/apps/" + encodeURIComponent(appId)); const ad = await a.json();
    if(a.ok) assigned = ad.app ? (ad.app.assigned_user_ids || []) : [];
  }catch(e){ toast("Unable to load assignment data."); return; }
  const d = document.createElement("div"); d.className = "modal-backdrop";
  const rows = users.map(u => '<label class="list-row" style="cursor:pointer"><span><b>' + eoEsc(u.display_name || u.email) + '</b><small class="muted" style="display:block">' + eoEsc(u.email) + ' · ' + eoEsc(u.role || "") + '</small></span><input type="checkbox" value="' + eoEsc(u.id) + '"' + (assigned.includes(u.id) ? " checked" : "") + '></label>').join("") || '<div class="empty-note">No users available.</div>';
  d.innerHTML = '<form class="modal eo-form"><h2>Assign application ' + eoEsc(appName || "") + '</h2><p class="muted">This replaces the whole assignment set for this application. Unchecked users lose access.</p><div class="eo-form-fields">' + rows + '</div><div class="modal-actions"><button type="button" class="btn" data-cancel>Cancel</button><button type="submit" class="btn btn-primary">Save assignments</button></div><p class="form-error" role="alert" hidden></p></form>';
  d.addEventListener("click", e => { if(e.target === d || e.target.closest("[data-cancel]")) d.remove(); });
  const form = d.querySelector("form");
  form.addEventListener("submit", async e => {
    e.preventDefault();
    const btn = form.querySelector('[type="submit"]'), error = form.querySelector(".form-error");
    btn.disabled = true; btn.textContent = "Saving…"; error.hidden = true;
    const ids = [...form.querySelectorAll('input[type="checkbox"]:checked')].map(x => x.value);
    try{ await apiSubmit("/api/v1/apps/" + encodeURIComponent(appId) + "/assignments", "POST", {user_ids: ids}); d.remove(); toast("Assignments saved."); render(); }
    catch(err){ error.textContent = err.message || "Could not save assignments."; error.hidden = false; btn.disabled = false; btn.textContent = "Save assignments"; }
  });
  document.body.append(d);
}
async function eoEditApp(appId){
let app=null;
try{const r=await eoFetch("/api/v1/apps/"+encodeURIComponent(appId));const d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load application");app=d.app||null;if(!app)throw new Error("Unable to load application");}catch(e){toast(e.message||"Unable to load application.");return;}
openRecordForm("Edit application",[{name:"name",label:"Application name",required:true,value:app.name||""},{name:"description",label:"Description",type:"textarea",value:app.description||""},{name:"launch_url",label:"Launch URL",required:true,value:app.launch_url||""},{name:"sso_type",label:"SSO type",value:app.sso_type||"oidc"},{name:"logo_url",label:"Logo URL (e.g. /logos/hrms.svg)",placeholder:"/logos/hrms.svg",value:app.logo_url||""},{name:"status",label:"Status",type:"select",options:["active","suspended"],value:app.status||"active"}],async v=>{await apiSubmit("/api/v1/apps/"+encodeURIComponent(appId),"PUT",{name:v.name,description:v.description||"",launch_url:v.launch_url,sso_type:v.sso_type||"oidc",logo_url:v.logo_url||"",status:v.status||"active"});});
}
async function eoEditUser(userId){
let u=null;
try{const r=await eoFetch("/api/v1/users/"+encodeURIComponent(userId));const d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load user");u=d.user||null;if(!u)throw new Error("Unable to load user");}catch(e){toast(e.message||"Unable to load user.");return;}
openRecordForm("Edit user "+(u.display_name||u.email||""),[{name:"display_name",label:"Display name",required:true,value:u.display_name||""},{name:"department",label:"Department",value:u.department||""},{name:"role",label:"Role",type:"select",options:["employee","manager","it_support","approver","auditor","platform_admin"],value:u.role||"employee"},{name:"status",label:"Status",type:"select",options:["active","disabled"],value:u.status||"active"}],async v=>{await apiSubmit("/api/v1/users/"+encodeURIComponent(userId),"PUT",{display_name:v.display_name,department:v.department||"",role:v.role,status:v.status});});
}
/* I1 (2026-11-15): ticketing-core record detail view. eoDetail holds
   {type, id} while a detail is open; render() shows the detail instead
   of the list page, go() clears it on navigation. The detail shows the
   record fields, the legal status transitions, the convert path
   (incident -> problem, ticket -> incident), the change approval step,
   the comment thread and the linked records. Transition maps live in
   phase4.js (EO_I1_TRANSITIONS / EO_I1_CHANGE_TRANSITIONS /
   EO_I1_PROBLEM_STATUSES) and mirror the server-side maps. */
let eoDetail=null;
const EO_I1_DETAIL_META={
 incident:{plural:"incidents",key:"incident_key",single:"incident",title:"Incident"},
 helpdesk_ticket:{plural:"helpdesk",key:"ticket_key",single:"ticket",title:"Support ticket"},
 problem:{plural:"problems",key:"problem_key",single:"problem",title:"Problem"},
 change:{plural:"changes",key:"change_key",single:"change",title:"Change"}};
function eoOpenDetail(type,id){eoDetail={type:type,id:id};render();}
function eoDetailSkeleton(){const m=EO_I1_DETAIL_META[eoDetail.type]||EO_I1_DETAIL_META.incident;return '<div class="page-head"><div><div class="eyebrow">ENTERPRISE ONE / '+eoEsc(m.title.toUpperCase())+' DETAIL</div><h1 id="eo-detail-title">Loading…</h1><p id="eo-detail-sub" class="muted"></p></div><div class="head-actions"><button class="btn" id="eo-detail-back">← Back to list</button></div></div><div id="eo-detail-body"><div class="card"><p class="muted">Loading record…</p></div></div>';}
function eoI1ChangeLabel(from,to){if(to==="pending_approval")return "Submit for approval";if(to==="draft")return from==="pending_approval"?"Withdraw to draft":"Reopen as draft";if(to==="scheduled")return "Schedule";if(to==="implementing")return "Start implementation";if(to==="implemented")return "Mark implemented";if(to==="failed")return "Mark failed";if(to==="closed")return "Close";if(to==="approved")return "Back to approved";return to;}
async function eoI1UserIdByEmail(email){const r=await eoFetch("/api/v1/assignable-users");const d=await r.json();if(!r.ok)throw new Error("Unable to load users");const hit=(d.users||[]).find(u=>String(u.email||"").toLowerCase()===String(email||"").trim().toLowerCase());if(!hit)throw new Error("Unknown user email.");return hit.id;}
async function eoHydrateDetail(){
const back=$("#eo-detail-back");if(back)back.addEventListener("click",()=>{eoDetail=null;render();});
const body=$("#eo-detail-body");if(!body||!eoDetail)return;
const type=eoDetail.type,id=eoDetail.id,meta=EO_I1_DETAIL_META[type];
const fail=m=>{body.innerHTML='<div class="card"><p>'+eoEsc(m)+'</p></div>';};
let rec=null;
try{const r=await eoFetch("/api/v1/"+meta.plural+"/"+encodeURIComponent(id));const d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load record");rec=d[meta.single]||null;if(!rec)throw new Error("Unable to load record");}catch(e){fail(e.message||"Unable to load record.");return;}
/* T3-004 (sweep v2): the detail Owner field rendered the raw user id.
 * Resolve it via /api/v1/assignable-users; unresolvable ids fall back
 * to the raw value. */
let eoDetailOwnerName=null;
if((type==="incident"||type==="problem")&&rec.owner){try{const _or=await eoFetch("/api/v1/assignable-users");const _od=await _or.json();if(_or.ok){const _hit=(_od.users||[]).find(u=>String(u.id)===String(rec.owner));if(_hit)eoDetailOwnerName=_hit.display_name||_hit.email;}}catch(e){}}
const titleEl=$("#eo-detail-title"),subEl=$("#eo-detail-sub");
if(titleEl)titleEl.textContent=(rec[meta.key]||"")+" — "+(rec.title||rec.subject||"");
if(subEl)subEl.textContent=meta.title+" · status "+(rec.status||"")+" · updated "+eoDateTime(rec.updated_at);
const field=(label,value)=>'<div class="list-row"><span>'+eoEsc(label)+'</span><b>'+eoEsc(value==null||value===""?"—":String(value))+'</b></div>';
let fields="";
if(type==="incident")fields=field("Incident",rec.incident_key)+field("Title",rec.title)+field("Service",rec.service)+field("Priority",rec.priority)+field("Status",rec.status)+field("Owner",eoDetailOwnerName||rec.owner||"—")+field("Description",rec.description||"—")+field("Created by",rec.created_by||"—")+field("Created",eoDateTime(rec.created_at));
if(type==="helpdesk_ticket")fields=field("Ticket",rec.ticket_key)+field("Subject",rec.subject)+field("Requester",rec.requester_email||"—")+field("Category",rec.category)+field("Priority",rec.priority)+field("Status",rec.status)+field("Assigned to",rec.assigned_name||rec.assigned_to||"—")+field("Description",rec.description||"—")+field("SLA state",eoHdSlaState(rec))+field("SLA response due",eoDateTime(rec.sla_response_due))+field("SLA resolution due",eoDateTime(rec.sla_resolution_due))+field("First response",eoDateTime(rec.sla_first_response_at))+field("Created",eoDateTime(rec.created_at));
if(type==="problem")fields=field("Problem",rec.problem_key)+field("Title",rec.title)+field("Priority",rec.priority)+field("Status",rec.status)+field("Owner",eoDetailOwnerName||rec.owner||"—")+field("Root cause",rec.root_cause||"—")+field("Description",rec.description||"—")+field("Created by",rec.created_by||"—")+field("Created",eoDateTime(rec.created_at));
if(type==="change")fields=field("Change",rec.change_key)+field("Title",rec.title)+field("Type",rec.type)+field("Risk",rec.risk)+field("Status",rec.status)+field("Requested by",rec.requested_by||"—")+field("Approver",rec.approver||"—")+field("Scheduled start",rec.scheduled_start||"—")+field("Scheduled end",rec.scheduled_end||"—")+field("Implementation plan",rec.implementation_plan||"—")+field("Backout plan",rec.backout_plan||"—")+field("Description",rec.description||"—")+field("Created",eoDateTime(rec.created_at));
let actions="";
if(eoIsIT()){
if(type==="incident"||type==="helpdesk_ticket"){
const nexts=(EO_I1_TRANSITIONS[rec.status]||[]);
actions+=nexts.map(s=>'<button class="btn btn-small" data-i1-status="'+eoEsc(s)+'">'+eoEsc(eoI1StatusLabel(rec.status,s))+'</button>').join(" ");
if(type==="incident")actions+=' <button class="btn btn-small" data-i1-act="set-owner">Set owner</button> <button class="btn btn-small" data-i1-act="convert">Create problem from incident</button>';
else actions+=' <button class="btn btn-small" data-i1-act="assign">Assign</button> <button class="btn btn-small" data-i1-act="convert">Create incident from ticket</button>';
if(type==="helpdesk_ticket")actions+=' <span style="display:inline-flex;gap:6px;align-items:center"><select id="eo-detail-priority" aria-label="Priority">'+["low","medium","high","critical"].map(p=>'<option value="'+p+'"'+(rec.priority===p?' selected':'')+'>'+eoEsc(p)+'</option>').join('')+'</select><button class="btn btn-small" data-i1-act="set-priority">Update priority</button></span>';
}
if(type==="problem"){
actions+=EO_I1_PROBLEM_STATUSES.filter(s=>s!==rec.status).map(s=>'<button class="btn btn-small" data-i1-status="'+eoEsc(s)+'">'+eoEsc(s)+'</button>').join(" ");
actions+=' <button class="btn btn-small" data-i1-act="edit">Edit problem</button>';
}
if(type==="change"){
const nexts=(EO_I1_CHANGE_TRANSITIONS[rec.status]||[]);
actions+=nexts.map(s=>'<button class="btn btn-small" data-i1-status="'+eoEsc(s)+'">'+eoEsc(eoI1ChangeLabel(rec.status,s))+'</button>').join(" ");
if(rec.status==="pending_approval")actions+=' <button class="btn btn-small" data-i1-act="approve">Approve</button> <button class="btn btn-small" data-i1-act="reject">Reject</button>';
actions+=' <button class="btn btn-small" data-i1-act="edit">Edit change</button>';
}
actions+=' <button class="btn btn-small" data-i1-act="delete">Delete</button>';
}
body.innerHTML='<div class="card"><h3>Record</h3>'+fields+'</div>'
+'<div class="card"><h3>Status &amp; actions</h3><p>'+pill(rec.status||"")+'</p><p>'+(actions||'<span class="muted">No actions available for your role.</span>')+'</p></div>'
+'<div class="card"><h3>Comments</h3><div id="eo-comments"><p class="muted">Loading comments…</p></div>'
+'<form id="eo-comment-form" style="margin-top:12px"><div class="eo-form-fields"><label class="form-field"><span>Add a comment</span><textarea name="body" rows="3" required placeholder="Work note or reply…"></textarea></label>'
+(eoIsIT()?'<label class="form-field"><span>Visibility</span><select name="visibility"><option value="public">Public (requester can see)</option><option value="internal">Internal (IT only)</option></select></label>':"")
+'</div><div class="modal-actions"><button type="submit" class="btn btn-primary">Add comment</button></div><p class="form-error" role="alert" hidden></p></form></div>'
+'<div class="card"><h3>Linked records</h3><div id="eo-links"><p class="muted">Loading links…</p></div>'
+(eoIsIT()?'<form id="eo-link-form" style="margin-top:12px"><div class="eo-form-fields"><label class="form-field"><span>Link type</span><select name="link_type"><option value="relates_to">relates to</option><option value="caused_by">caused by</option><option value="fixes">fixes</option><option value="blocks">blocks</option><option value="duplicate_of">duplicate of</option></select></label><label class="form-field"><span>Target type</span><select name="to_type"><option value="incident">Incident</option><option value="helpdesk_ticket">Support ticket</option><option value="problem">Problem</option><option value="change">Change</option></select></label><label class="form-field"><span>Target key (e.g. PRB-XXXXXXXX)</span><input name="to_key" required placeholder="PRB-XXXXXXXX"></label></div><div class="modal-actions"><button type="submit" class="btn btn-primary">Add link</button></div><p class="form-error" role="alert" hidden></p></form>':"")
+'</div>';
const reload=()=>eoHydrateDetail();
body.querySelectorAll("[data-i1-status]").forEach(b=>b.addEventListener("click",async()=>{
b.disabled=true;try{await apiSubmit("/api/v1/"+meta.plural+"/"+encodeURIComponent(id),"PUT",{status:b.dataset.i1Status});toast("Status updated.");reload();}catch(e){toast(e.message||"Status update failed.");b.disabled=false;}
}));
body.querySelectorAll("[data-i1-act]").forEach(b=>b.addEventListener("click",async()=>{
const act=b.dataset.i1Act;
if(act==="delete"){if(!(await eoConfirm("Delete this record?","This cannot be undone.")))return;try{await apiSubmit("/api/v1/"+meta.plural+"/"+encodeURIComponent(id),"DELETE");eoDetail=null;toast("Record deleted.");render();}catch(e){toast(e.message||"Delete failed.");}return;}
if(act==="convert"){
try{
if(type==="incident"){const d=await apiSubmit("/api/v1/incidents/"+encodeURIComponent(id)+"/convert-to-problem","POST",{});toast("Problem "+(d.problem_key||"")+" created.");eoOpenDetail("problem",d.id);}
else{const d=await apiSubmit("/api/v1/helpdesk/"+encodeURIComponent(id)+"/convert-to-incident","POST",{});toast("Incident "+(d.incident_key||"")+" created.");eoOpenDetail("incident",d.id);}
}catch(e){toast(e.message||"Convert failed.");}return;}
if(act==="set-owner"){openRecordForm("Set incident owner",[{name:"owner_email",label:"Owner email",required:true}],async v=>{const uid=await eoI1UserIdByEmail(v.owner_email);await apiSubmit("/api/v1/incidents/"+encodeURIComponent(id),"PUT",{status:rec.status,owner:uid});reload();});return;}
if(act==="assign"){openRecordForm("Assign ticket",[{name:"assignee_email",label:"Assignee email",required:true}],async v=>{const uid=await eoI1UserIdByEmail(v.assignee_email);await apiSubmit("/api/v1/helpdesk/"+encodeURIComponent(id),"PUT",{status:rec.status,assigned_to:uid});reload();});return;}
if(act==="set-priority"){const sel=document.querySelector("#eo-detail-priority");if(!sel)return;try{await apiSubmit("/api/v1/helpdesk/"+encodeURIComponent(id),"PUT",{status:rec.status,priority:sel.value});toast("Priority updated.");reload();}catch(e){toast(e.message||"Priority update failed.");}return;}
if(act==="edit"&&type==="problem"){openRecordForm("Edit problem",[{name:"title",label:"Title",required:true,value:rec.title||""},{name:"description",label:"Description",type:"textarea",value:rec.description||""},{name:"priority",label:"Priority",type:"select",options:["low","medium","high","critical"],value:rec.priority||"medium"},{name:"root_cause",label:"Root cause",type:"textarea",value:rec.root_cause||""},{name:"owner_email",label:"Owner email (blank keeps current)"}],async v=>{const patch={title:v.title,description:v.description,priority:v.priority,root_cause:v.root_cause};if(v.owner_email)patch.owner=await eoI1UserIdByEmail(v.owner_email);await apiSubmit("/api/v1/problems/"+encodeURIComponent(id),"PUT",patch);reload();});return;}
if(act==="edit"&&type==="change"){openRecordForm("Edit change",[{name:"title",label:"Title",required:true,value:rec.title||""},{name:"description",label:"Description",type:"textarea",value:rec.description||""},{name:"type",label:"Change type",type:"select",options:["standard","normal","emergency"],value:rec.type||"normal"},{name:"risk",label:"Risk",type:"select",options:["low","medium","high","critical"],value:rec.risk||"medium"},{name:"implementation_plan",label:"Implementation plan",type:"textarea",value:rec.implementation_plan||""},{name:"backout_plan",label:"Backout plan",type:"textarea",value:rec.backout_plan||""},{name:"scheduled_start",label:"Scheduled start",value:rec.scheduled_start||""},{name:"scheduled_end",label:"Scheduled end",value:rec.scheduled_end||""}],async v=>{await apiSubmit("/api/v1/changes/"+encodeURIComponent(id),"PUT",v);reload();});return;}
if(act==="approve"||act==="reject"){openRecordForm((act==="approve"?"Approve change ":"Reject change ")+(rec.change_key||""),[{name:"note",label:"Decision reason",type:"textarea",required:true}],async v=>{await apiSubmit("/api/v1/changes/"+encodeURIComponent(id)+"/decision","POST",{decision:act==="approve"?"approved":"rejected",reason:v.note||""});reload();});return;}
}));
const loadComments=async()=>{
const box=$("#eo-comments");if(!box)return;
try{
const r=await eoFetch("/api/v1/"+meta.plural+"/"+encodeURIComponent(id)+"/comments");const d=await r.json();
if(!r.ok)throw new Error(d.error||"Unable to load comments");
const list=d.comments||[];
box.innerHTML=list.length?list.map(c=>'<div class="list-row"><span><b>'+eoEsc(c.author_name||c.author_id||"")+'</b>'+(c.visibility==="internal"?' <span class="pill warn">internal</span>':"")+'<small class="muted" style="display:block">'+eoEsc(eoDateTime(c.created_at))+'</small><span style="display:block;margin-top:4px">'+eoEsc(c.body||"")+'</span></span>'+((eoIsIT()||c.author_id===(currentProfile&&currentProfile.id))?'<button class="btn btn-small" data-i1-del-comment="'+eoEsc(c.id)+'">Delete</button>':"")+'</div>').join(""):'<div class="empty-note">No comments yet.</div>';
box.querySelectorAll("[data-i1-del-comment]").forEach(x=>x.addEventListener("click",async()=>{try{await apiSubmit("/api/v1/comments/"+encodeURIComponent(x.dataset.i1DelComment),"DELETE");toast("Comment deleted.");loadComments();}catch(e){toast(e.message||"Delete failed.");}}));
}catch(e){box.innerHTML='<div class="empty-note">'+eoEsc(e.message||"Comments could not be loaded.")+'</div>';}
};
loadComments();
const loadLinks=async()=>{
const box=$("#eo-links");if(!box)return;
try{
const r=await eoFetch("/api/v1/record-links?record_type="+type+"&record_id="+encodeURIComponent(id));const d=await r.json();
if(!r.ok)throw new Error(d.error||"Unable to load links");
const links=d.links||[];
if(!links.length){box.innerHTML='<div class="empty-note">No linked records yet.</div>';return;}
const rows=await Promise.all(links.map(async l=>{
const otherIsFrom=!(l.from_type===type&&l.from_id===id);
const otype=otherIsFrom?l.from_type:l.to_type,oid=otherIsFrom?l.from_id:l.to_id;
const om=EO_I1_DETAIL_META[otype];let okey=eoShortId(oid);
try{const rr=await eoFetch("/api/v1/"+om.plural+"/"+encodeURIComponent(oid));const dd=await rr.json();if(rr.ok&&dd[om.single]&&dd[om.single][om.key])okey=dd[om.single][om.key];}catch(e){}
const dir=otherIsFrom?("is "+l.link_type+" this record"):(l.link_type+" →");
return '<div class="list-row"><span><b>'+eoEsc(om.title+" "+okey)+'</b><small class="muted" style="display:block">'+eoEsc(dir)+'</small></span><span><button class="btn btn-small" data-i1-open-link="'+eoEsc(otype)+'" data-i1-link-id="'+eoEsc(oid)+'">Open</button>'+(eoIsIT()?' <button class="btn btn-small" data-i1-unlink="'+eoEsc(l.id)+'">Unlink</button>':"")+'</span></div>';
}));
box.innerHTML=rows.join("");
box.querySelectorAll("[data-i1-open-link]").forEach(x=>x.addEventListener("click",()=>eoOpenDetail(x.dataset.i1OpenLink,x.dataset.i1LinkId)));
box.querySelectorAll("[data-i1-unlink]").forEach(x=>x.addEventListener("click",async()=>{try{await apiSubmit("/api/v1/record-links/"+encodeURIComponent(x.dataset.i1Unlink),"DELETE");toast("Link removed.");loadLinks();}catch(e){toast(e.message||"Unlink failed.");}}));
}catch(e){box.innerHTML='<div class="empty-note">'+eoEsc(e.message||"Links could not be loaded.")+'</div>';}
};
loadLinks();
const cform=$("#eo-comment-form");
if(cform)cform.addEventListener("submit",async e=>{
e.preventDefault();const btn=cform.querySelector('[type="submit"]'),err=cform.querySelector(".form-error");
const vals=Object.fromEntries(new FormData(cform).entries());
btn.disabled=true;err.hidden=true;
try{await apiSubmit("/api/v1/"+meta.plural+"/"+encodeURIComponent(id)+"/comments","POST",{body:vals.body,visibility:vals.visibility||"public"});cform.reset();toast("Comment added.");loadComments();}
catch(err2){err.textContent=err2.message||"Could not add the comment.";err.hidden=false;}
btn.disabled=false;
});
const lform=$("#eo-link-form");
if(lform)lform.addEventListener("submit",async e=>{
e.preventDefault();const btn=lform.querySelector('[type="submit"]'),err=lform.querySelector(".form-error");
const vals=Object.fromEntries(new FormData(lform).entries());
btn.disabled=true;err.hidden=true;
try{
const tm=EO_I1_DETAIL_META[vals.to_type];
const lr=await eoFetch("/api/v1/"+tm.plural);const ld=await lr.json();
if(!lr.ok)throw new Error(ld.error||"Unable to load target records");
const hit=(ld[tm.single+"s"]||ld[Object.keys(ld)[0]]||[]).find(x=>String(x[tm.key]||"").toUpperCase()===String(vals.to_key||"").trim().toUpperCase());
if(!hit)throw new Error("No "+tm.title.toLowerCase()+" with key "+vals.to_key+".");
await apiSubmit("/api/v1/record-links","POST",{from_type:type,from_id:id,to_type:vals.to_type,to_id:hit.id,link_type:vals.link_type});
lform.reset();toast("Link added.");loadLinks();
}catch(err2){err.textContent=err2.message||"Could not add the link.";err.hidden=false;}
btn.disabled=false;
});
}
// I7 (Phase 3 §5.5): Delete button for User Management, mirroring
// eoEditUser above. Confirm-guarded (confirm() is the established SPA
// pattern, cf. the AD/VPN save confirms); the server enforces the real
// guards — DELETE /api/v1/users/{id} refuses self-delete and deleting
// the last platform_admin (400), non-admins (403), unknown ids (404) —
// and any such error is surfaced by toast with nothing changed.
async function eoDeleteUser(userId){
let u=null;
try{const r=await eoFetch("/api/v1/users/"+encodeURIComponent(userId));const d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load user");u=d.user||null;if(!u)throw new Error("Unable to load user");}catch(e){toast(e.message||"Unable to load user.");return;}
const who=u.display_name||u.email||userId;
if(!confirm("Delete user "+who+" ("+(u.email||"")+ ")? This permanently removes the portal account, its sessions and its assignments. This cannot be undone."))return;
try{await apiSubmit("/api/v1/users/"+encodeURIComponent(userId),"DELETE",{});toast("User "+who+" deleted.");render();}catch(e){toast(e.message||"Unable to delete user.");}
}
async function hydrateOverview(){
  const a = document.querySelector("#eo-ov-apps"), rq = document.querySelector("#eo-ov-requests"),
        dv = document.querySelector("#eo-ov-devices"), jb = document.querySelector("#eo-ov-jobs"),
        au = document.querySelector("#eo-ov-audit"), ih = document.querySelector("#eo-ov-health");
  try{
    const r = await eoFetch("/api/v1/dashboard"); const d = await r.json();
    if(!r.ok) throw new Error(d.error || "Unable to load dashboard");
    const c = d.counts || {};
    if(a) a.textContent = c.apps ?? "—";
    if(rq) rq.textContent = c.requests_open ?? "—";
    if(dv) dv.textContent = (c.devices_online ?? "—") + " / " + (c.devices_total ?? "—");
    if(jb) jb.textContent = c.jobs_pending ?? "—";
    if(au) au.innerHTML = (d.recent_audit || []).length ? (d.recent_audit || []).slice(0, 10).map(x => '<div class="list-row"><span><b>' + eoEsc(x.action || "") + '</b><small class="muted" style="display:block">' + eoEsc(x.target_type || "") + ' · ' + eoEsc(x.target_id || "") + '</small></span><span class="muted">' + eoEsc(eoDateTime(x.event_time)) + ' · ' + eoEsc(x.result || "") + '</span></div>').join("") : '<div class="empty-note">No recent audit activity.</div>';
  }catch(e){ if(au) au.textContent = e.message; }
  try{
    const r = await eoFetch("/api/v1/integrations/health"); const d = await r.json();
    if(r.ok && ih) ih.innerHTML = (d.integrations || []).map(x => '<div class="list-row"><span>' + eoEsc(x.name || x.id) + '</span>' + pill(x.status || "—") + '</div>').join("") + '<p class="muted" style="font-size:11px">Detail is shown on the Integrations screen. AD administration lives on the Directory screen; its status above comes from the live health check.</p>';
  }catch(e){}
}

const NAV=[{group:"OVERVIEW",items:[["Overview","⌂"],["My Apps","▦"],["Web Access","◎"],["My Requests","▤"],["Service Catalog","▦"],["HRMS","♙"]]},{group:"IT OPERATIONS",items:[["IT Support","◷"],["IT Helpdesk","◷"],["Problem Management","◇"],["Change Management","⇄"],["Queues","▤"],["SLA Policies","◷"],["Knowledge Base","▤"],["Remote Support","⌘"],["Device Management","▣"],["Assets & Services","▣"],["Software Management","▧"],["Security & Compliance","◇"],["Performance Monitoring","⌁"],["Monitoring","⌁"],["Audit Logs & Activity","≋"],["Reports & Analytics","▥"]]},{group:"IT Server",items:[["Applications","▦"],["Access Requests","⇧"],["User Management","♙"],["Departments","⌘"],["Roles & Permissions","⚿"],["Security Policies","◇"],["Integrations","⧉"],["Directory","⧉"],["System Configuration","⚙"],["Notifications","♧"],["Employee Profile","♙"],["Onboarding & Offboarding","⇄"],["Approval Workflows","⑂"],["Global Search","⌕"],["Backup & Recovery","◫"],["API & Integration Logs","⌘"],["Helpdesk Ticket Details","▤"],["Application Details","▦"],["Website Activity & Category Analytics","◎"],["Device Live Viewing","▣"],["Executive Dashboard","▥"],["System Health","⌁"],["Session Management","◷"],["Token Management","⚿"],["Mobile Access","▯"],["Organization Settings","⚙"],["Data Export","⇩"],["Incident Management","◇"]] }];
const EXTRA=["Helpdesk Ticket Details","Application Details","Website Activity & Category Analytics","Device Live Viewing","Executive Dashboard","System Health","Session Management","Token Management","Mobile Access","Organization Settings","Data Export","Incident Management"];
const $=s=>document.querySelector(s);let current="My Apps",searchTerm="",currentProfile=null;
const descriptions={"Overview":"Your organization at a glance. Monitor the services, people and devices that keep work moving.","My Apps":"Your approved company applications, all in one secure launchpad.","Web Access":"Manage website categories, policy access and browsing controls.","My Requests":"Track your application and website access requests.","IT Support":"Manage incidents, service requests and IT support operations.","IT Helpdesk":"Raise a support ticket, track its status, and find self-service help.","Problem Management":"Investigate the root cause of recurring incidents and track known errors.","Change Management":"Plan, approve and implement changes with risk and backout plans.","Queues":"Team queues for tickets and incidents: members, auto-assignment rules and escalation.","Remote Support":"Support enrolled company devices through approved remote assistance sessions.","Device Management":"Inventory, monitor and manage enrolled company endpoints.","Assets & Services":"CMDB-lite: asset inventory, service registry and their links, plus the tickets attached to each.","Software Management":"Review installed software, versions, updates and deployment status.","Security & Compliance":"Monitor endpoint protection, encryption, vulnerabilities and compliance posture.","Performance Monitoring":"Live ITSM performance from portal data: backlog, volumes, resolution times and SLA compliance. Latency percentiles have no data source.","Monitoring":"Live portal health from local data only: sign-ins, latency, queue depth, connectors, certificate, backups and database. Anything with no data source is shown as such.","Audit Logs & Activity":"Review security-relevant events and administrative changes.","Reports & Analytics":"Build operational, access, device and compliance reports.","Knowledge Base":"Find IT guides, troubleshooting articles and self-service help.","Applications":"Manage the enterprise application catalogue and access policies.","Access Requests":"Review and process employee access requests.","User Management":"Manage employee identities, profiles and account lifecycle.","Departments":"Manage departments, teams and organizational structure.","Roles & Permissions":"Configure role-based access and module permissions.","Security Policies":"Manage authentication, session, device and access policies.","Integrations":"Configure identity, directory, endpoint and service connectors.","Directory":"Manage the Active Directory connector: status, sync, directory browser, group mapping, sync log and VPN.","System Configuration":"Manage platform settings, environments and operational configuration.","Notifications":"Review system alerts, approvals and employee announcements.","Employee Profile":"View employee details, assigned devices and application access.","Onboarding & Offboarding":"Coordinate employee joiner, mover and leaver workflows.","Approval Workflows":"Design approval chains and automated provisioning steps.","Global Search":"Search employees, devices, applications, tickets and policies.","Backup & Recovery":"Monitor backup jobs, restore points and disaster recovery readiness.","API & Integration Logs":"Inspect API traffic, webhook events, connector health and sync history.","Helpdesk Ticket Details":"Review ticket history, assignment, SLA and resolution details.","Application Details":"Inspect application configuration, access assignments and usage.","Website Activity & Category Analytics":"Review aggregated web-category policy activity and enforcement events.","Device Live Viewing":"Open an authorized support viewer for an enrolled managed device.","Executive Dashboard":"A consolidated command centre for IT leadership.","Service Catalog":"Order IT services from the catalog. Each request becomes a support ticket; items with an approval workflow are queued for manual approval.","SLA Policies":"Response and resolution targets per queue, priority and category.","Session Management":"Live sessions and revocation require a connected identity provider. No session telemetry is currently available.","Token Management":"Secret values are never stored or displayed in this portal. Credential lifecycle management requires an approved secrets vault.","Organization Settings":"Edit the portal's stored organization defaults and operating controls. These settings do not configure external identity or endpoint providers.","Incident Management":"Record and track IT incidents. Status changes are audited; external alerting and monitoring feeds are not connected.","System Health":"Platform health checks, dependencies and service status. Live numbers now live on the Monitoring screen (IT Operations).","Mobile Access":"Employee mobile experience, device posture and mobile application access.","Data Export":"Prepare controlled exports with data minimization, authorization and audit requirements."};

function toast(m){const n=document.createElement("div");n.className="toast";n.textContent=m;$("#toast-region").append(n);setTimeout(()=>n.remove(),3000)}
function pill(s){let c=/active|online|approved|healthy|success|compliant|resolved/i.test(s)?"":/pending|warning|progress/i.test(s)?"warn":/blocked|offline|failed|critical|rejected/i.test(s)?"danger":"neutral";return '<span class="pill '+c+'">'+s+'</span>'}
function nav(){/* Sidebar removed 2026-11-18 (Manish order): navigation is via the My Apps launchpad tiles. Kept as a no-op so go() and loadShellProfile() keep working. The NAV const above stays as the tile inventory (names, icons, groups). */}
function canOpenPage(p){return eoNavVisible(p);}function go(p){
if(p==="HRMS"){location.href="/hrms/dashboard"+(document.documentElement.dataset.theme==="dark"?"?theme=dark":"");return;}
if(!canOpenPage(p)){toast("Your account does not have permission to open that area.");p="My Apps";}
current=p;eoDetail=null;$("#crumb").textContent=p;nav();render();window.scrollTo(0,0);
}
function loadShellProfile(){
eoFetch("/api/v1/me").then(r=>{if(!r.ok)throw new Error("Sign in required");return r.json();}).then(data=>{
const user=data.user;if(!user)throw new Error("Profile unavailable");
EO_CSRF=data.csrf||EO_CSRF;
currentProfile={id:user.id,display_name:user.display_name,email:user.email,department:user.department,role:user.role,directory_id:user.directory_id||"",app_role:user.role==="platform_admin"?"super_admin":user.role==="it_support"?"it_admin":user.role};
nav();render();
// IT Helpdesk app (2026-11-17): the "IT Helpdesk" catalogue row launches
// the SPA with ?page=IT Helpdesk — honour it after sign-in, gated by the
// same role visibility as a sidebar click. Unknown pages are ignored.
try{const _pg=new URLSearchParams(location.search).get("page");if(_pg&&eoNavVisible(_pg))go(_pg);}catch(e){}
const display=user.display_name||user.email||"Employee";
document.querySelectorAll(".top-user b,.user-mini b").forEach(el=>el.textContent=display);
document.querySelectorAll(".top-user small,.user-mini small").forEach(el=>el.textContent=eoRoleLabel(user.role));
const initials=display.split(/\s+/).slice(0,2).map(x=>x[0]).join("").toUpperCase();
document.querySelectorAll(".top-user .avatar,.user-mini .avatar").forEach(el=>el.textContent=initials);
/* T1-004: chip affordances only (cursor/title/aria). Clicks are wired
 * by delegation at boot (see eoWireProfileChip below) — the old code
 * assigned tu.onclick inside this /me callback, so a first click before
 * the fetch resolved hit an unwired chip (~1 in 3 fresh sessions). */
const um=document.querySelector(".user-mini .icon-btn");
if(um){um.title="Account menu";um.setAttribute("aria-label","Account menu");}
const tu=document.querySelector(".top-user");
if(tu){tu.style.cursor="pointer";tu.title="Open your profile";}
const ch=document.querySelector(".top-user .chevron");
if(ch){ch.title="Account menu";ch.setAttribute("aria-label","Account menu");ch.setAttribute("aria-haspopup","true");ch.setAttribute("aria-expanded","false");}
const umBox=document.querySelector(".user-mini");
if(umBox){umBox.style.cursor="pointer";umBox.title="Open your profile";}
}).catch(()=>location.replace("/login.html?next="+encodeURIComponent(location.pathname+location.search)));
}
async function runGlobalSearch(){
const input=$("#eo-global-query"),out=$("#eo-search-results");if(!input||!out)return;
const q=input.value.trim().toLowerCase();if(!q){out.textContent="Enter a search term.";return;}
out.textContent="Searching connected portal records…";
const endpoints=[["Applications","/api/v1/apps","apps",["name","description","sso_type"],"Applications"],["My requests","/api/v1/access-requests","requests",["category","category_path","reason","state"],"My Requests"],["Departments","/api/v1/departments","departments",["name","head_name","cost_center","status"],"Departments"],["Incidents","/api/v1/incidents","incidents",["incident_key","title","service","priority","status"],"Incident Management"]];
if(eoIsPA())endpoints.push(["Employees","/api/v1/users","users",["display_name","email","department"],"User Management"]);
const settled=await Promise.allSettled(endpoints.map(async e=>{const r=await eoFetch(e[1]);const d=await r.json();if(!r.ok)throw new Error(d.error||"Search source unavailable");return {e,d};}));
const hits=[];
settled.forEach(s=>{if(s.status!=="fulfilled")return;const {e,d}=s.value;(d[e[2]]||[]).forEach(row=>{
const hay=e[3].map(k=>row[k]??"").join(" ").toLowerCase();if(hay.includes(q))hits.push({type:e[0],label:row.name||row.category_path||row.category||row.title||row.display_name||eoShortId(row.id)||"Record",detail:e[3].map(k=>row[k]).filter(Boolean).slice(0,3).join(" · "),page:e[4]});});});
out.innerHTML=hits.length?'<div class="search-results">'+hits.slice(0,50).map(h=>'<div class="list-row"><span><b>'+eoEsc(h.label)+'</b><small class="muted" style="display:block;margin-top:3px">'+eoEsc(h.type)+' · '+eoEsc(h.detail)+'</small></span><button class="btn btn-small" data-page="'+h.page+'">Open →</button></div>').join("")+'</div>':'<div class="empty-note">No matches found in the data sources available to your role. Unavailable sources may require additional permissions or connectors.</div>';
out.querySelectorAll("[data-page]").forEach(b=>b.addEventListener("click",()=>go(b.dataset.page)));
}
function bindActions(){$("#content").querySelectorAll("[data-action]").forEach(b=>b.addEventListener("click",()=>{if(b.dataset.action==="search-module"){runGlobalSearch();return}action(b.dataset.action,b.dataset.name,b.dataset.id,b.dataset.decision,b.dataset.url)}));const pf=$("#eo-profile-form");if(pf)pf.addEventListener("submit",e=>{e.preventDefault();action("save-profile")})}
function head(title,desc,actions='<button class="btn" data-action="export">↓ Export</button><button class="btn btn-primary" data-action="new">＋ Create new</button>'){return '<div class="page-head"><div><div class="eyebrow">ENTERPRISE ONE / '+(current==="Overview"?"COMMAND CENTRE":current.toUpperCase())+'</div><h1>'+title+'</h1><p>'+desc+'</p></div><div class="head-actions">'+actions+'</div></div>'}
function kpi(label,value,trend,icon,color=""){return '<div class="card kpi"><div class="kpi-icon '+color+'">'+icon+'</div><div><div class="kpi-label">'+label+'</div><div class="kpi-value">'+value+'</div><div class="kpi-trend">'+trend+'</div></div></div>'}

function table(title,headers,rows,action="View all"){return '<div class="card"><div class="card-head"><h3>'+title+'</h3><button class="btn btn-small" data-action="view-all">'+action+' →</button></div><div class="table-wrap"><table><thead><tr>'+headers.map(x=>'<th>'+x+'</th>').join("")+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+r.map(x=>'<td>'+x+'</td>').join("")+'</tr>').join("")+'</tbody></table></div></div>'}
function overview(){
return head("Organization overview","Live portal counts and recent audit activity.",'<button class="btn" data-action="date">Last 30 days⌄</button><button class="btn btn-primary" data-action="export">↓ Export report</button>')+'<div class="grid kpi-grid">'+kpi("Applications","<span id=\"eo-ov-apps\">—</span>","From the live application catalogue","▦")+kpi("Open requests","<span id=\"eo-ov-requests\">—</span>","Awaiting a decision or provisioning","▤")+kpi("Devices online / total","<span id=\"eo-ov-devices\">—</span>","From the live device inventory","▣","green")+kpi("Provisioning jobs pending","<span id=\"eo-ov-jobs\">—</span>","Access provisioning queue","◷","amber")+'</div><div class="grid section-grid"><div class="card"><div class="card-head"><h3>Recent audit activity</h3><span>Live portal audit</span></div><div id="eo-ov-audit" class="empty-note">Loading recent audit activity…</div></div><div class="card"><div class="card-head"><h3>Integration health</h3><span>Live status registry</span></div><div id="eo-ov-health" class="empty-note">Loading integration health…</div></div></div><div class="grid split-grid"><div class="card"><div class="card-head"><h3>Live lists</h3></div><p class="muted">Employee, device, and application breakdowns live on their own screens; this overview does not invent totals for them.</p><div class="head-actions"><button class="btn btn-small" data-page="User Management">User Management</button><button class="btn btn-small" data-page="Device Management">Device Management</button><button class="btn btn-small" data-page="Applications">Applications</button></div></div><div class="card"><div class="card-head"><h3>Charts and telemetry</h3></div><div class="notice"><strong>Not available:</strong> No activity chart or performance telemetry feed is connected to this portal, so no chart is shown. Audit activity above is the live record.</div></div></div>';
}
function launchpad(){return head("Your workspace","Launch your company applications.")+'<div class="card"><div class="card-head"><h3>Assigned applications</h3><span>From your application catalogue</span></div><div class="filters"><input class="field search-field" id="app-filter" placeholder="Search assigned applications…"></div><div id="app-groups"><div class="empty-note">Loading assigned applications…</div></div></div>'}
const EO_APP_GROUPS=["Company Applications","Overview","IT Operations","IT Server"];
let eoAppsAll=[];let eoAppsLoaded=false;let eoAppsGroup=null;
const EO_GROUP_ICONS={"Company Applications":"▦","Overview":"⌂","IT Operations":"◷","IT Server":"▣"};
function eoAppCard(x){const _logo=x.icon?eoEsc(x.icon):(x.logo_url?'<img src="'+eoEsc(x.logo_url)+'" alt="" style="width:24px;height:24px;object-fit:contain;display:block">':'▦');const _admin=eoIsPA()?' <button class="btn btn-small" data-action="edit-app" data-name="'+eoEsc(x.name)+'" data-id="'+eoEsc(x.id)+'">Edit</button> <button class="btn btn-small" data-action="assign-app" data-name="'+eoEsc(x.name)+'" data-id="'+eoEsc(x.id)+'">Assign</button>':'';return '<div class="card app-card" style="box-shadow:none"><div class="kpi-icon">'+_logo+'</div><h3 style="font-size:12px;margin:10px 0 3px">'+eoEsc(x.name)+'</h3><p class="muted" style="font-size:10px;margin:0 0 8px">'+eoEsc(x.description||x.sso_type||"")+'</p><div style="display:flex;gap:6px;flex-wrap:wrap"><button class="btn btn-primary btn-small" data-action="launch" data-name="'+eoEsc(x.name)+'" data-id="'+eoEsc(x.id)+'" data-url="'+eoEsc(x.launch_url||"")+'" '+(!x.launch_url?'disabled title="Launch URL not configured"':'')+'>Launch ↗</button>'+_admin+'</div></div>';}
function eoFilterAppGroups(){eoRenderAppGroups();}
function eoGroupTile(g,n){return '<div class="card app-card group-tiles-item" data-group-open="'+eoEsc(g)+'" role="button" tabindex="0"><div class="kpi-icon" style="width:30px;height:30px;font-size:15px">'+(EO_GROUP_ICONS[g]||"▦")+'</div><h3 style="font-size:12px;margin:10px 0 3px">'+eoEsc(g)+'</h3><p class="muted" style="font-size:10px;margin:0">'+n+' application'+(n===1?"":"s")+'</p></div>';}
function eoRenderAppGroups(){
const host=$("#app-groups");if(!host||!eoAppsLoaded)return;
const f=$("#app-filter");const q=f?f.value.trim().toLowerCase():"";
const byGroup={};EO_APP_GROUPS.forEach(g=>byGroup[g]=[]);
eoAppsAll.forEach(x=>{const g=(x.group||"Company Applications");if(!byGroup[g])byGroup[g]=[];byGroup[g].push(x);});
const order=EO_APP_GROUPS.concat(Object.keys(byGroup).filter(g=>!EO_APP_GROUPS.includes(g))).filter(g=>byGroup[g].length);
if(!eoAppsAll.length){host.innerHTML='<div class="empty-note">No applications are available yet. Request access from My Requests.</div>';return;}
if(q){
const hits=order.map(g=>({g:g,list:byGroup[g].filter(x=>(x.name+" "+(x.description||"")+" "+(x.sso_type||"")).toLowerCase().includes(q))})).filter(o=>o.list.length);
host.innerHTML=hits.length?hits.map(o=>'<section class="app-group" data-group="'+eoEsc(o.g)+'"><h3 class="app-group-title">'+eoEsc(o.g)+'</h3><div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(150px,1fr))">'+o.list.map(x=>eoAppCard(x)).join("")+'</div></section>').join(""):'<div class="empty-note">No applications match "'+eoEsc(f.value.trim())+'".</div>';
}else if(!eoAppsGroup){
host.innerHTML='<div class="grid group-tiles">'+order.map(g=>eoGroupTile(g,byGroup[g].length)).join("")+'</div>';
}else{
const list=byGroup[eoAppsGroup]||[];
host.innerHTML='<div style="margin-bottom:12px"><button class="btn btn-small" data-group-back="1">← All groups</button></div><section class="app-group" data-group="'+eoEsc(eoAppsGroup)+'"><h3 class="app-group-title">'+eoEsc(eoAppsGroup)+' · '+list.length+' application'+(list.length===1?"":"s")+'</h3><div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(150px,1fr))">'+list.map(x=>eoAppCard(x)).join("")+'</div></section>';
}
host.querySelectorAll("[data-action]").forEach(b=>b.addEventListener("click",()=>action(b.dataset.action,b.dataset.name,b.dataset.id,null,b.dataset.url)));
host.querySelectorAll("[data-group-open]").forEach(b=>{const open=()=>{const sf=$("#app-filter");if(sf)sf.value="";eoAppsGroup=b.dataset.groupOpen;eoRenderAppGroups();};b.addEventListener("click",open);b.addEventListener("keydown",e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();open();}});});
host.querySelectorAll("[data-group-back]").forEach(b=>b.addEventListener("click",()=>{eoAppsGroup=null;eoRenderAppGroups();}));
}
function hydrateAssignedApps(){
const host=$("#app-groups");if(!host)return;
eoFetch("/api/v1/apps").then(async r=>{const d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load applications");
eoAppsAll=(d.apps||[]).filter(x=>x.status==="active");
eoAppsLoaded=true;eoAppsGroup=null;
eoRenderAppGroups();
const f=$("#app-filter");if(f)f.oninput=()=>eoFilterAppGroups();
}).catch(e=>host.innerHTML='<div class="empty-note">'+eoEsc(e.message)+'</div>');
}
function appCard(a){return '<div class="card app-card" style="box-shadow:none"><div style="display:flex;justify-content:space-between;align-items:center"><div class="kpi-icon">'+a[0]+'</div>'+pill("Available")+'</div><h3 style="font-size:12px;margin:13px 0 4px">'+a[1]+'</h3><p class="muted" style="font-size:10px;margin:0 0 13px">'+a[2]+'</p><button class="btn btn-primary btn-small" data-action="launch" data-name="'+a[1]+'">Launch app ↗</button></div>'}
function genericPage(){
return head(current,descriptions[current]||"Manage and review this area of your Enterprise One workspace.")+'<div class="notice"><strong>Not available in this shell:</strong> No live data source exists for this area, so no records are shown here. Use the navigation areas that carry live portal data.</div>';
}
function webAccess(){
return head("Web access governance","Browse the live category tree and its policies. These records are administrative metadata only; no browsing traffic is inspected or blocked by this screen.",(eoIsPA()?'<button class="btn btn-primary" data-action="new">＋ Add category</button>':"")+'<button class="btn" data-action="export">↓ Export</button>')+'<div class="notice" style="margin-bottom:14px">Policy records in this portal are administrative metadata only. No browsing traffic is inspected or blocked by this screen. A category policy action (allow/block/warn) is set when the category is created; there is no live endpoint to edit or disable a policy afterwards.</div><div class="card"><div class="table-wrap"><table id="data-table"><thead><tr><th>CATEGORY</th><th>PARENT</th><th>POLICY</th><th>NOTE</th><th>ACTION</th></tr></thead><tbody><tr><td colspan="5">Loading categories…</td></tr></tbody></table></div></div>';
}
function remoteSupportPage(){return head("Remote support","Consent-based support sessions for AD computers. View and control need the platform admin or IT role; every session is ticketed for 15 minutes.",'')+'<div class="grid section-grid"><div class="card"><div class="card-head"><h3>AD computers</h3><span id="eo-rs-mesh">Checking…</span></div><div id="eo-rs-computers"><div class="empty-note">Loading AD computers…</div></div></div><div class="card"><div class="card-head"><h3>People who can view / control</h3><span>From AD users + portal roles</span></div><div id="eo-rs-people"><div class="empty-note">Loading AD users…</div></div></div></div><div class="card"><div class="card-head"><h3>Active remote sessions</h3><span>E1 ticketed sessions</span></div><div id="eo-rs-sessions"><div class="empty-note">Loading sessions…</div></div></div>'}
async function hydrateRemoteSupport(){const cb=$("#eo-rs-computers"),pb=$("#eo-rs-people"),sb=$("#eo-rs-sessions"),st=$("#eo-rs-mesh");try{const r=await eoFetch("/api/v1/ad/computers");const d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load AD computers");const mc=d.meshcentral||{};if(st)st.textContent=mc.configured?("MeshCentral connected: "+(mc.base_url||"")):"MeshCentral not configured — E1 agent relay only";const rows=d.computers||[];if(cb)cb.innerHTML=rows.length?rows.map(x=>'<div class="list-row"><span><b>'+eoEsc(x.name)+'</b><small class="muted" style="display:block">'+eoEsc(x.ou||"")+' · last sync '+eoEsc(x.last_sync?eoDateTime(x.last_sync):"—")+'</small></span><span>'+eoEsc(x.agent_status)+(x.enrolled?(eoIsIT()?' <button class="btn btn-small" data-rs-remote="'+eoEsc(x.device_id)+'">Start remote</button>':"")+(x.mesh_launch_url?' <a class="btn btn-small" href="'+eoEsc(x.mesh_launch_url)+'" target="_blank" rel="noopener noreferrer">MeshCentral ↗</a>':""):"")+'</span></div>').join(""):'<div class="empty-note">No AD computers synced yet. Last sync: '+eoEsc(d.last_sync||"never")+'.</div>';if(cb)cb.querySelectorAll("[data-rs-remote]").forEach(b=>b.addEventListener("click",()=>{openRecordForm("Start remote session",[{name:"confirm_password",label:"Confirm your password (step-up)",type:"password",required:true},{name:"mode",label:"Mode",type:"select",options:["view","control"]}],async values=>{try{const s=await apiSubmit("/api/v1/devices/"+encodeURIComponent(b.dataset.rsRemote)+"/remote-sessions","POST",{confirm_password:values.confirm_password,mode:values.mode||"view"});const sess=(s&&s.session)||{};if(sess.launch_url){window.open(sess.launch_url,"_blank","noopener,noreferrer");toast("Remote session started — MeshCentral launch opened in a new tab. Ticket expires "+sess.expires_at+".");}else{toast("Remote session started (agent relay). Ticket expires "+sess.expires_at+".");}}catch(e){toast(e.message||"Remote session failed.");}});}));}catch(e){if(cb)cb.innerHTML='<div class="empty-note">'+eoEsc(e.message||"Live data could not be loaded.")+'</div>';if(st)st.textContent="Unavailable";}
try{const r=await eoFetch("/api/v1/ad/people");const d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load AD users");const can=(d.people||[]).filter(x=>x.can_remote);if(pb)pb.innerHTML='<p class="muted">'+(d.people||[]).length+' AD users synced (last sync '+eoEsc(d.last_sync||"unknown")+'); '+can.length+' can view / control.</p>'+(can.length?can.map(x=>'<div class="list-row"><span><b>'+eoEsc(x.display_name||x.sam)+'</b><small class="muted" style="display:block">'+eoEsc(x.dn)+'</small></span><span>'+eoEsc(x.portal_role||"")+'</span></div>').join(""):'<div class="empty-note">No AD user currently holds a remote-view/control portal role.</div>');}catch(e){if(pb)pb.innerHTML='<div class="empty-note">'+eoEsc(e.message||"Live data could not be loaded.")+'</div>';}
try{const r=await eoFetch("/api/v1/remote-sessions");const d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load sessions");const rows=d.sessions||[];if(sb)sb.innerHTML=rows.length?rows.map(x=>'<div class="list-row"><span><b>'+eoEsc(x.asset_tag||x.device_id||"")+'</b><small class="muted" style="display:block">'+eoEsc(x.mode||"")+' · expires '+eoEsc(x.expires_at||"")+'</small></span><span>'+eoEsc(x.status||"")+'</span></div>').join(""):'<div class="empty-note">No remote sessions yet.</div>';}catch(e){if(sb)sb.innerHTML='<div class="empty-note">'+eoEsc(e.message||"Live data could not be loaded.")+'</div>';}}
function deviceViewer(){return head("Device live viewing","Live remote viewing for AD computers. The E1-native agent relay is live; MeshCentral opens when a base URL is set.",'')+'<div class="card"><div class="card-head"><h3>Remote support readiness</h3><span id="eo-dv-mesh">Checking…</span></div><div id="eo-dv-list"><div class="empty-note">Loading AD computers…</div></div></div>'}
async function hydrateDeviceViewer(){const box=$("#eo-dv-list"),st=$("#eo-dv-mesh");if(!box)return;try{const r=await eoFetch("/api/v1/ad/computers");const d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load AD computers");const mc=d.meshcentral||{};if(st)st.textContent=mc.configured?("MeshCentral connected: "+(mc.base_url||"")):"MeshCentral not configured — E1 agent relay only";const rows=d.computers||[];if(!rows.length){box.innerHTML='<div class="empty-note">No AD computers synced yet. Last sync: '+eoEsc(d.last_sync||"never")+'.</div>';return;}box.innerHTML='<div class="table-wrap"><table id="data-table"><thead><tr><th>COMPUTER</th><th>OU</th><th>LAST SYNC</th><th>AGENT</th><th>ACTION</th></tr></thead><tbody>'+rows.map(x=>'<tr><td><b>'+eoEsc(x.name)+'</b><small class="muted" style="display:block">'+eoEsc(x.dn)+'</small></td><td>'+eoEsc(x.ou||"—")+'</td><td>'+eoEsc(x.last_sync?eoDateTime(x.last_sync):"—")+'</td><td>'+eoEsc(x.agent_status)+(x.agent_version?" ("+eoEsc(x.agent_version)+")":"")+'</td><td>'+(x.enrolled?(eoIsIT()?'<button class="btn btn-small" data-dv-remote="'+eoEsc(x.device_id)+'">Start remote</button> ':"")+(x.mesh_launch_url?'<a class="btn btn-small" href="'+eoEsc(x.mesh_launch_url)+'" target="_blank" rel="noopener noreferrer">MeshCentral ↗</a>':""):"Agent not installed")+'</td></tr>').join("")+'</tbody></table></div><p class="muted">Last directory sync: '+eoEsc(d.last_sync||"unknown")+'. Remote view and control need the platform admin or IT role and a password confirmation; every session is ticketed for 15 minutes.</p>';box.querySelectorAll("[data-dv-remote]").forEach(b=>b.addEventListener("click",()=>{openRecordForm("Start remote session",[{name:"confirm_password",label:"Confirm your password (step-up)",type:"password",required:true},{name:"mode",label:"Mode",type:"select",options:["view","control"]}],async values=>{try{const s=await apiSubmit("/api/v1/devices/"+encodeURIComponent(b.dataset.dvRemote)+"/remote-sessions","POST",{confirm_password:values.confirm_password,mode:values.mode||"view"});const sess=(s&&s.session)||{};if(sess.launch_url){window.open(sess.launch_url,"_blank","noopener,noreferrer");toast("Remote session started — MeshCentral launch opened in a new tab. Ticket expires "+sess.expires_at+".");}else{toast("Remote session started (agent relay). Ticket expires "+sess.expires_at+".");}}catch(e){toast(e.message||"Remote session failed.");}});}));}catch(e){box.innerHTML='<div class="empty-note">'+eoEsc(e.message||"Live data could not be loaded.")+'</div>';if(st)st.textContent="Unavailable";}}

function employeeDashboard(){
return head("Employee workspace","Your tools, access requests and support links in one place.",'<button class="btn" data-page="Employee Profile">My profile</button>')+'<div class="grid kpi-grid"><div class="card kpi"><div><div class="kpi-label">Available applications</div><div class="kpi-value" id="eo-app-count">—</div><div class="kpi-trend">Visible to your role</div></div></div><div class="card kpi"><div><div class="kpi-label">Open requests</div><div class="kpi-value" id="eo-request-count">—</div><div class="kpi-trend">Awaiting a decision</div></div></div><div class="card kpi"><div><div class="kpi-label">Managed devices</div><div class="kpi-value" id="eo-device-count">—</div><div class="kpi-trend">Devices assigned to you</div></div></div><div class="card kpi"><div><div class="kpi-label">Unread notifications</div><div class="kpi-value" id="eo-notif-count">—</div><div class="kpi-trend">Your personal notifications</div></div></div></div><div class="grid section-grid"><div class="card"><div class="card-head"><h3>My available applications</h3><button class="btn btn-small" data-page="My Apps">Open launchpad →</button></div><div id="eo-employee-apps" class="empty-note">Loading assigned applications…</div></div><div class="card"><div class="card-head"><h3>Recent access requests</h3><button class="btn btn-small" data-page="My Requests">View all →</button></div><div id="eo-employee-requests" class="empty-note">Loading request history…</div></div></div><div class="card"><div class="card-head"><h3>Need assistance?</h3></div><p class="muted">Use the IT Helpdesk to raise a ticket or search the knowledge centre for self-service guidance.</p><div class="head-actions"><button class="btn btn-primary" data-page="IT Helpdesk">IT Helpdesk</button><button class="btn" data-page="Knowledge Base">Knowledge centre</button></div></div>';
}
function hydrateEmployeeDashboard(){
eoFetch("/api/v1/apps").then(async r=>{const d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load applications");
const rows=(d.apps||[]).filter(x=>x.status==="active");const count=$("#eo-app-count"),list=$("#eo-employee-apps");
if(count)count.textContent=rows.length;
if(list)list.innerHTML=rows.length?rows.slice(0,5).map(x=>'<div class="list-row"><span><b>'+eoEsc(x.name)+'</b><small class="muted" style="display:block">'+eoEsc(x.description||x.sso_type||"")+'</small></span>'+pill("Available")+'</div>').join(""):'<div class="empty-note">No applications are available yet. Submit an access request to get started.</div>';}).catch(e=>{const n=$("#eo-employee-apps");if(n)n.textContent=e.message;});
eoFetch("/api/v1/access-requests").then(async r=>{const d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load requests");
const rows=d.requests||[],open=rows.filter(x=>["pending_approval","submitted","provisioning","verifying"].includes(x.state));
const count=$("#eo-request-count"),list=$("#eo-employee-requests");
if(count)count.textContent=open.length;
if(list)list.innerHTML=rows.length?rows.slice(0,5).map(x=>'<div class="list-row"><span><b>'+eoEsc(x.category_path||x.category||"")+'</b><small class="muted" style="display:block">'+eoEsc(eoShortId(x.id))+' · '+eoEsc((x.created_at||"").slice(0,10))+'</small></span>'+pill(x.state)+'</div>').join(""):'<div class="empty-note">You have not submitted any access requests.</div>';}).catch(e=>{const n=$("#eo-employee-requests");if(n)n.textContent=e.message;});
eoFetch("/api/v1/devices").then(async r=>{const d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load devices");const n=$("#eo-device-count");if(n)n.textContent=(d.devices||[]).length;}).catch(()=>{});
eoFetch("/api/v1/notifications/unread-count").then(async r=>{const d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load notifications");const n=$("#eo-notif-count");if(n)n.textContent=d.unread_count??"—";}).catch(()=>{});
}
function usersPage(){
return head("People & identity","Employee directory and portal users. Platform admins can edit name, department, role and status per user; create users with the button above.",(eoIsPA()?'<button class="btn btn-primary" data-action="new">＋ Create user</button>':"")+'<button class="btn" data-action="export">↓ Export</button>')+'<div class="card"><div class="filters"><input class="field search-field" id="table-filter" placeholder="Search name, email or department"></div><div class="table-wrap"><table id="data-table"><thead><tr><th>EMPLOYEE</th><th>EMAIL</th><th>DEPARTMENT</th><th>ROLE</th><th>STATUS</th><th>DIRECTORY ID</th><th>ACTION</th></tr></thead><tbody><tr><td colspan="7">Loading employee directory…</td></tr></tbody></table></div></div>';
}
function appsAdmin(){
return head("Application catalogue","Live application records and assignment state.",(eoIsPA()?'<button class="btn btn-primary" data-action="new">＋ Add application</button>':"")+'<button class="btn" data-action="export">↓ Export</button>')+'<div class="card"><div class="filters"><input class="field search-field" id="table-filter" placeholder="Search applications"></div><div class="table-wrap"><table id="data-table"><thead><tr><th>APPLICATION</th><th>SSO TYPE</th><th>DESCRIPTION</th><th>STATUS</th><th>ASSIGNED</th><th>ACTION</th></tr></thead><tbody><tr><td colspan="6">Loading applications…</td></tr></tbody></table></div></div>';
}
function requestsPage(){
return head("Access request centre","Review employee access requests. Approved requests enter provisioning; decisions are recorded in the portal.",'<button class="btn" data-action="export">↓ Export</button>')+'<div class="card"><div class="table-wrap"><table id="data-table"><thead><tr><th>REQUEST</th><th>EMPLOYEE</th><th>RESOURCE</th><th>TYPE</th><th>SUBMITTED</th><th>STATUS</th><th>ACTION</th></tr></thead><tbody><tr><td colspan="7">Loading access requests…</td></tr></tbody></table></div></div>';
}
function deviceAdmin(){
return head("Device fleet","Computers from the synced Active Directory. Agent status is shown honestly — a computer with no enrolled agent cannot be reached.",(eoIsPA()?'<button class="btn btn-primary" data-action="new">＋ Register device</button>':"")+'<button class="btn" data-action="export">↓ Export</button>')+'<div class="card"><div class="filters"><input class="field search-field" id="table-filter" placeholder="Search computer or OU"></div><div class="table-wrap"><table id="data-table"><thead><tr><th>COMPUTER</th><th>OU</th><th>LAST SYNC</th><th>AGENT</th><th>MESH</th><th>ACTION</th></tr></thead><tbody><tr><td colspan="6">Loading AD computers…</td></tr></tbody></table></div></div>';
}
function employeeProfilePage(){
return head("Employee profile","Review your account details and update your display name. Only the display name can be changed live.",'')+'<div class="card"><form id="eo-profile-form" class="eo-form-fields"><label class="form-field"><span>Work email</span><input id="eo-profile-email" disabled></label><label class="form-field"><span>Display name</span><input name="display_name" id="eo-profile-name" required maxlength="80"></label><label class="form-field"><span>Job title</span><input id="eo-profile-title" disabled></label><label class="form-field"><span>Department</span><input id="eo-profile-department" disabled></label><label class="form-field"><span>Employee number</span><input id="eo-profile-number" disabled></label><label class="form-field"><span>Application role</span><input id="eo-profile-role" disabled></label><div class="modal-actions"><button type="submit" class="btn btn-primary">Save profile</button></div><p id="eo-profile-error" class="form-error" role="alert" hidden></p></form></div>'+'<div class="card"><div class="card-head"><h3>Two-factor authentication (MFA)</h3><span id="eo-mfa-status">Checking…</span></div><p class="muted" id="eo-mfa-desc">Sign-in codes from your authenticator app.</p><div id="eo-mfa-setup" hidden><label class="form-field" id="eo-mfa-secret-field"><span>Authenticator secret — type this into your authenticator app</span><input id="eo-mfa-secret" readonly style="font-family:monospace"></label><label class="form-field" id="eo-mfa-otpauth-field"><span>Setup link</span><input id="eo-mfa-otpauth" readonly style="font-size:11px"></label><label class="form-field"><span>6-digit code from your authenticator app</span><input id="eo-mfa-code" inputmode="numeric" autocomplete="one-time-code" placeholder="6-digit code" maxlength="6"></label><div class="modal-actions"><button type="button" class="btn btn-primary" id="eo-mfa-confirm-btn">Confirm setup</button><button type="button" class="btn btn-primary" id="eo-mfa-disable-confirm-btn" hidden>Confirm turn-off</button></div></div><div class="head-actions"><button type="button" class="btn btn-primary" id="eo-mfa-enrol-btn">Set up authenticator app</button><button type="button" class="btn" id="eo-mfa-disable-btn" hidden>Turn off MFA</button></div><p id="eo-mfa-error" class="form-error" role="alert" hidden></p></div>'
// B3 (item 4): change-password card. Wired to POST /api/v1/me/password,
// which updates the password stored by the portal; a directory (AD)
// password is unchanged by it — that is changed in the directory itself.
+'<div class="card"><div class="card-head"><h3>Change password</h3><span>Portal sign-in password</span></div><p class="muted">Your new password must be at least 8 characters. This updates the password stored by the portal; if you sign in through Active Directory, your directory password is unchanged.</p><form id="eo-password-form" class="eo-form-fields"><label class="form-field"><span>Current password</span><input name="current" type="password" required autocomplete="current-password"></label><label class="form-field"><span>New password (8+ characters)</span><input name="new" type="password" required minlength="8" autocomplete="new-password"></label><label class="form-field"><span>Confirm new password</span><input name="confirm" type="password" required minlength="8" autocomplete="new-password"></label><div class="modal-actions"><button type="submit" class="btn btn-primary">Change password</button></div><p id="eo-password-error" class="form-error" role="alert" hidden></p></form></div>';
}
async function hydrateEmployeeProfile(){
try{
const r=await eoFetch("/api/v1/me"),d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load profile");
const p=d.user;
$("#eo-profile-email").value=p.email||"";$("#eo-profile-name").value=p.display_name||"";
$("#eo-profile-title").value="";$("#eo-profile-department").value=p.department||"";
$("#eo-profile-number").value="";$("#eo-profile-role").value=eoRoleLabel(p.role);
hydrateMfaCard(p);
hydratePasswordCard();
}catch(e){const n=$("#eo-profile-error");if(n){n.textContent=e.message;n.hidden=false;}}
}
function hydrateMfaCard(p){
const st=$("#eo-mfa-status"),desc=$("#eo-mfa-desc"),setup=$("#eo-mfa-setup"),enrolBtn=$("#eo-mfa-enrol-btn"),disableBtn=$("#eo-mfa-disable-btn"),confirmBtn=$("#eo-mfa-confirm-btn"),disableConfirmBtn=$("#eo-mfa-disable-confirm-btn"),err=$("#eo-mfa-error"),secretEl=$("#eo-mfa-secret"),otpauthEl=$("#eo-mfa-otpauth"),codeEl=$("#eo-mfa-code"),secretField=$("#eo-mfa-secret-field"),otpauthField=$("#eo-mfa-otpauth-field");
if(!st||!enrolBtn)return;
const enforced=["platform_admin","it_support","approver"].includes(p.role||"");
function showErr(m){if(err){err.textContent=m;err.hidden=false}}
function clearErr(){if(err){err.textContent="";err.hidden=true}}
function refresh(on){
st.textContent=on?"On — a code is asked at every sign-in":"Off";
desc.textContent=on?"Two-factor authentication is on for your account. Your authenticator app code is asked at every sign-in.":(enforced?"Your role ("+eoRoleLabel(p.role)+") requires two-factor authentication. Set it up now — you will be asked to enrol at your next sign-in.":"Two-factor authentication is off. Set it up to add a code check at every sign-in.");
enrolBtn.hidden=!!on;disableBtn.hidden=!on;
setup.hidden=true;confirmBtn.hidden=true;disableConfirmBtn.hidden=true;
}
refresh(!!p.mfa_enabled);
enrolBtn.onclick=async()=>{clearErr();try{const d=await apiSubmit("/api/v1/auth/mfa/enrol","POST",{});secretEl.value=d.secret||"";otpauthEl.value=d.otpauth_url||"";secretField.hidden=false;otpauthField.hidden=false;setup.hidden=false;confirmBtn.hidden=false;disableConfirmBtn.hidden=true;codeEl.value="";codeEl.focus();toast("Secret generated — enter the code from your authenticator app to confirm.");}catch(e){showErr(e.message)}};
confirmBtn.onclick=async()=>{clearErr();try{await apiSubmit("/api/v1/auth/mfa/confirm","POST",{code:codeEl.value.trim()});refresh(true);toast("Two-factor authentication is on.");}catch(e){showErr(e.message)}};
disableBtn.onclick=()=>{clearErr();secretEl.value="";otpauthEl.value="";secretField.hidden=true;otpauthField.hidden=true;setup.hidden=false;confirmBtn.hidden=true;disableConfirmBtn.hidden=false;codeEl.value="";codeEl.focus();};
disableConfirmBtn.onclick=async()=>{clearErr();try{await apiSubmit("/api/v1/auth/mfa/disable","POST",{code:codeEl.value.trim()});refresh(false);toast("Two-factor authentication is off.");}catch(e){showErr(e.message)}};
}
function hydratePasswordCard(){
// B3 (item 4): change-password form. Shows the endpoint's real errors
// (400 missing/short, 403 "current password is wrong") in the card.
const form=$("#eo-password-form");if(!form)return;
const err=$("#eo-password-error");
form.addEventListener("submit",async e=>{
e.preventDefault();
const v=Object.fromEntries(new FormData(form).entries());
const cur=String(v.current||""),nw=String(v["new"]||""),cf=String(v.confirm||"");
if(err){err.textContent="";err.hidden=true;}
if(nw!==cf){if(err){err.textContent="The new passwords do not match.";err.hidden=false;}return;}
if(nw.length<8){if(err){err.textContent="The new password must be at least 8 characters.";err.hidden=false;}return;}
const btn=form.querySelector('[type="submit"]');btn.disabled=true;btn.textContent="Changing…";
try{await apiSubmit("/api/v1/me/password","POST",{current:cur,"new":nw});form.reset();toast("Password changed.");}
catch(ex){if(err){err.textContent=ex.message||"Could not change password.";err.hidden=false;}}
btn.disabled=false;btn.textContent="Change password";});
}
/* ------------------------------------------------------------------ */
/* B3 — Directory (Active Directory) screen (item 1).               */
/* Every control here calls a real /api/v1/ad/* endpoint; nothing on */
/* this screen is a static notice. Role gates mirror the server:     */
/* the page is visible to platform_admin / it_support / auditor      */
/* (eoNavVisible), while Test, Sync, mapping writes, config and VPN  */
/* are platform_admin-only server-side and their controls are only   */
/* rendered for platform_admin. Push keys: the mint POST exists but   */
/* there is no list/revoke route yet (track B2), so this screen shows */
/* a note and offers NO create button for push keys.                 */
/* ------------------------------------------------------------------ */
function eoAgeText(v){
if(!v)return "—";const t=new Date(v).getTime();if(isNaN(t))return "—";
const s=Math.max(0,Math.floor((Date.now()-t)/1000));
if(s<60)return s+"s ago";if(s<3600)return Math.floor(s/60)+"m ago";
if(s<86400)return Math.floor(s/3600)+"h ago";return Math.floor(s/86400)+"d ago";}
function directoryPage(){
const pa=eoIsPA();
const actions=(pa?'<button class="btn" id="eo-ad-test-btn">Test connection</button><button class="btn btn-primary" id="eo-ad-sync-btn">Sync now</button>':"")+'<button class="btn" data-action="export">↓ Export</button>';
return head("Directory","Active Directory connector: live status, sync, directory browser, group mapping, sync log and VPN.",actions)
+'<div class="grid section-grid"><div class="card"><div class="card-head"><h3>Connection status</h3><span id="eo-ad-status-pill">Checking…</span></div><p id="eo-ad-detail" class="muted">Loading AD status…</p><div id="eo-ad-status-body"></div></div>'
+'<div class="card"><div class="card-head"><h3>VPN (SSTP) status</h3><span>Office link to the domain controller</span></div><div id="eo-ad-vpn-body"><div class="empty-note">Loading VPN status…</div></div></div></div>'
+'<div class="card"><div class="card-head"><h3>Directory browser</h3><span id="eo-ad-count-note">Snapshot from the last sync</span></div><div class="filters"><select class="field" id="eo-ad-type" style="max-width:180px"><option value="user">Users</option><option value="group">Groups</option><option value="device">Devices</option></select><input class="field search-field" id="eo-ad-filter" placeholder="Filter by name, SAM or email…"></div><div class="table-wrap"><table><thead><tr><th>NAME</th><th>SAM</th><th>EMAIL / MEMBERS</th><th>DISTINGUISHED NAME</th></tr></thead><tbody id="eo-ad-rows"><tr><td colspan="4">Loading directory…</td></tr></tbody></table></div></div>'
+'<div class="card"><div class="card-head"><h3>Group mapping</h3><span>Portal group → directory group</span></div><p class="muted">Mapped portal groups are provisioned into the directory group shown. Removing a mapping stops future provisioning into that group.</p><div id="eo-ad-maps-body"><div class="empty-note">Loading mappings…</div></div>'
+(pa?'<form id="eo-ad-map-form" class="eo-form-fields" style="margin-top:12px"><label class="form-field"><span>Portal group</span><select name="e1_group_id" id="eo-ad-map-group"></select></label><label class="form-field"><span>Directory group DN</span><input name="ad_dn" id="eo-ad-map-dn" required placeholder="CN=GroupName,OU=Groups,DC=…"></label><div class="modal-actions"><button type="submit" class="btn btn-primary">Save mapping</button></div><p id="eo-ad-map-error" class="form-error" role="alert" hidden></p></form>':'<p class="muted">Mapping changes are platform-admin only.</p>')+'</div>'
+'<div class="card"><div class="card-head"><h3>Sync log</h3><span>Latest runs first</span></div><div class="table-wrap"><table><thead><tr><th>STARTED</th><th>FINISHED</th><th>STATUS</th><th>USERS</th><th>GROUPS</th><th>DETAIL</th></tr></thead><tbody id="eo-ad-log-rows"><tr><td colspan="6">Loading sync log…</td></tr></tbody></table></div></div>'
+'<div class="card"><div class="card-head"><h3>Push keys</h3><span>Office sync agent</span></div><p class="muted">Push-key management lands with the API update: the mint endpoint exists, but there is no list or revoke route yet, so a key created here could not be managed afterwards. No create button is offered on this screen until then.</p></div>'
+(pa?'<div class="card"><div class="card-head"><h3>Directory configuration</h3><span>Writes live connector config</span></div><p class="muted">Saving writes the live AD connector configuration on the server. The bind password field is optional: leave it blank to keep the saved bind password.</p><form id="eo-ad-config-form" class="eo-form-fields"><label class="form-field"><span>Backend</span><select name="backend" id="eo-ad-backend"><option value="ldap">LDAP (live directory)</option><option value="mock">Mock (portal records only)</option></select></label><label class="form-field"><span>Host</span><input name="host" id="eo-ad-host" placeholder="dc.example.com"></label><label class="form-field"><span>Port</span><input name="port" id="eo-ad-port" type="number" placeholder="389"></label><label class="form-field"><span>Use TLS (LDAPS)</span><input name="use_tls" id="eo-ad-tls" type="checkbox" style="width:auto"></label><label class="form-field"><span>Bind DN</span><input name="bind_dn" id="eo-ad-binddn" placeholder="CN=svc,OU=Service,DC=…"></label><label class="form-field"><span>Base DN</span><input name="base_dn" id="eo-ad-basedn" placeholder="DC=example,DC=com"></label><label class="form-field"><span>Domain (email suffix for AD sign-in)</span><input name="domain" id="eo-ad-domain" placeholder="example.com"></label><label class="form-field"><span>Allow writes to the directory</span><input name="allow_writes" id="eo-ad-writes" type="checkbox" style="width:auto"></label><label class="form-field"><span>Bind password (blank keeps the saved one)</span><input name="bind_password" id="eo-ad-bindpw" type="password" autocomplete="new-password"></label><div class="modal-actions"><button type="submit" class="btn btn-primary">Save configuration</button></div><p id="eo-ad-config-error" class="form-error" role="alert" hidden></p></form></div>'
+'<div class="card"><div class="card-head"><h3>VPN (SSTP) settings</h3><span>Writes vpn.env, restarts SSTP</span></div><p class="muted">Saving rewrites the server VPN settings and restarts the SSTP service (sstp-e1) that carries the office link to the domain controller. The password field is optional: leave it blank to keep the saved VPN password.</p><form id="eo-ad-vpn-form" class="eo-form-fields"><label class="form-field"><span>SSTP server</span><input name="server" id="eo-ad-vpn-server" required></label><label class="form-field"><span>VPN username</span><input name="username" id="eo-ad-vpn-user" required></label><label class="form-field"><span>Domain controller IP</span><input name="dc_ip" id="eo-ad-vpn-dcip" placeholder="172.16.50.10"></label><label class="form-field"><span>VPN password (blank keeps the saved one)</span><input name="password" id="eo-ad-vpn-pw" type="password" autocomplete="new-password"></label><div class="modal-actions"><button type="submit" class="btn btn-primary">Save VPN settings</button></div><p id="eo-ad-vpn-error" class="form-error" role="alert" hidden></p></form></div>':'');
}
async function hydrateDirectory(){
const pillEl=$("#eo-ad-status-pill"),detailEl=$("#eo-ad-detail"),bodyEl=$("#eo-ad-status-body"),
vpnEl=$("#eo-ad-vpn-body"),mapsEl=$("#eo-ad-maps-body"),logEl=$("#eo-ad-log-rows");
let statusData=null,lastKind="user",lastFilter="";
const keepBrowser=()=>{const t=$("#eo-ad-type"),f=$("#eo-ad-filter");if(t)lastKind=t.value;if(f)lastFilter=f.value;};
// -- Status card (GET /api/v1/ad/status) + group mapping (same payload).
try{
const r=await eoFetch("/api/v1/ad/status");const d=await r.json();
if(!r.ok)throw new Error(d.error||"Unable to load AD status");
statusData=d;
if(pillEl)pillEl.innerHTML=pill(d.status||"—");
if(detailEl)detailEl.textContent=d.detail||"";
const c=d.counts||{},ls=d.last_sync||{},cfg=d.config||{};
if(bodyEl)bodyEl.innerHTML='<div class="list-row"><span>Users / Groups / Devices in snapshot</span><b>'+(c.user??"—")+" / "+(c.group??"—")+" / "+(c.device??"—")+'</b></div>'
+'<div class="list-row"><span>Last sync</span><b>'+(ls.finished_at?eoDateTime(ls.finished_at)+" ("+eoAgeText(ls.finished_at)+")":"Never")+'</b></div>'
+'<div class="list-row"><span>Last sync result</span><b>'+(ls.status?ls.status+" — "+(ls.users??0)+" users, "+(ls.groups??0)+" groups":"—")+'</b></div>'
+'<div class="list-row"><span>Backend</span><b>'+eoEsc(cfg.backend||"—")+'</b></div>'
+'<div class="list-row"><span>Host</span><b>'+eoEsc((cfg.host||"—")+(cfg.port?":"+cfg.port:""))+'</b></div>'
+'<div class="list-row"><span>Base DN</span><b>'+eoEsc(cfg.base_dn||"—")+'</b></div>'
+'<div class="list-row"><span>Domain</span><b>'+eoEsc(cfg.domain||"—")+'</b></div>'
+'<div class="list-row"><span>Directory writes</span><b>'+(cfg.allow_writes?"Allowed":"Disabled")+'</b></div>';
if(mapsEl){
const maps=d.maps||{},allow=d.allow_groups||[];
const rows=Object.entries(maps).map(([gid,dn])=>{
const g=allow.find(x=>x.group_id===gid);
return '<div class="list-row"><span><b>'+eoEsc(gid)+'</b><small class="muted" style="display:block">'+eoEsc(g?("Category: "+g.category):"")+'</small></span><span style="word-break:break-all;font-size:11px">'+eoEsc(dn)+'</span>'+(eoIsPA()?'<button class="btn btn-small" data-ad-unmap="'+eoEsc(gid)+'">Remove</button>':"")+'</div>';}).join("");
mapsEl.innerHTML=rows||'<div class="empty-note">No group mappings yet.</div>';
mapsEl.querySelectorAll("[data-ad-unmap]").forEach(b=>b.addEventListener("click",async()=>{
if(!confirm("Remove the mapping for portal group "+b.dataset.adUnmap+"? Future provisioning into its directory group stops."))return;
try{await apiSubmit("/api/v1/ad/map","POST",{e1_group_id:b.dataset.adUnmap});toast("Mapping removed.");keepBrowser();hydrateDirectory();}
catch(e){toast(e.message||"Could not remove mapping.");}}));
const sel=$("#eo-ad-map-group");
if(sel)sel.innerHTML=allow.map(x=>'<option value="'+eoEsc(x.group_id)+'">'+eoEsc(x.group_id)+" — "+eoEsc(x.category||"")+'</option>').join("")||'<option value="">No portal groups</option>';
}
// -- Config form prefill from the same status payload (cfg above).
const set=(id,v)=>{const el=$(id);if(el)el.value=v??"";};
set("#eo-ad-backend",cfg.backend||"mock");set("#eo-ad-host",cfg.host||"");set("#eo-ad-port",cfg.port??"");set("#eo-ad-binddn",cfg.bind_dn||"");set("#eo-ad-basedn",cfg.base_dn||"");set("#eo-ad-domain",cfg.domain||"");
const tls=$("#eo-ad-tls");if(tls)tls.checked=!!cfg.use_tls;
const wr=$("#eo-ad-writes");if(wr)wr.checked=!!cfg.allow_writes;
}catch(e){
if(detailEl)detailEl.textContent=e.message;
if(bodyEl)bodyEl.innerHTML='<div class="empty-note">'+eoEsc(e.message)+'</div>';
if(mapsEl)mapsEl.innerHTML='<div class="empty-note">'+eoEsc(e.message)+'</div>';
}
// -- VPN status card (GET /api/v1/ad/vpn-status).
try{
const r=await eoFetch("/api/v1/ad/vpn-status");const d=await r.json();
if(!r.ok)throw new Error(d.error||"Unable to load VPN status");
if(vpnEl)vpnEl.innerHTML='<div class="list-row"><span>Configured</span><b>'+(d.configured?"Yes":"No")+'</b></div>'
+'<div class="list-row"><span>SSTP server</span><b>'+eoEsc(d.server||"—")+'</b></div>'
+'<div class="list-row"><span>VPN username</span><b>'+eoEsc(d.username||"—")+'</b></div>'
+'<div class="list-row"><span>Domain controller IP</span><b>'+eoEsc(d.dc_ip||"—")+'</b></div>'
+'<div class="list-row"><span>SSTP service</span>'+pill(d.service_active?"active":"inactive")+'</div>'
+'<div class="list-row"><span>PPP link up</span>'+pill(d.ppp_up?"yes":"no")+'</div>'
+'<div class="list-row"><span>Domain controller reachable</span>'+pill(d.dc_reachable?"yes":"no")+'</div>';
const set=(id,v)=>{const el=$(id);if(el&&!el.value)el.value=v||"";};
set("#eo-ad-vpn-server",d.server);set("#eo-ad-vpn-user",d.username);set("#eo-ad-vpn-dcip",d.dc_ip);
}catch(e){if(vpnEl)vpnEl.innerHTML='<div class="empty-note">'+eoEsc(e.message)+'</div>';}
// -- Sync log (GET /api/v1/ad/log).
try{
const r=await eoFetch("/api/v1/ad/log");const d=await r.json();
if(!r.ok)throw new Error(d.error||"Unable to load sync log");
const rows=(d.log||[]).slice(0,15);
if(logEl)logEl.innerHTML=rows.length?rows.map(x=>'<tr><td>'+eoEsc(eoDateTime(x.started_at))+'</td><td>'+eoEsc(eoDateTime(x.finished_at))+'</td><td>'+pill(x.status||"—")+'</td><td>'+(x.users??"—")+'</td><td>'+(x.groups??"—")+'</td><td>'+eoEsc(x.detail||"")+'</td></tr>').join(""):'<tr><td colspan="6">No sync runs recorded yet.</td></tr>';
}catch(e){if(logEl)logEl.innerHTML='<tr><td colspan="6">'+eoEsc(e.message)+'</td></tr>';}
// -- Directory browser (GET /api/v1/ad/directory?type=…).
const loadDirectory=async()=>{
const rowsEl=$("#eo-ad-rows"),noteEl=$("#eo-ad-count-note");
const kind=($("#eo-ad-type")||{}).value||lastKind,flt=(($("#eo-ad-filter")||{}).value||lastFilter).trim().toLowerCase();
if(rowsEl)rowsEl.innerHTML='<tr><td colspan="4">Loading directory…</td></tr>';
try{
const r=await eoFetch("/api/v1/ad/directory?type="+encodeURIComponent(kind));const d=await r.json();
if(!r.ok)throw new Error(d.error||"Unable to load directory");
let entries=d.entries||[];
if(flt)entries=entries.filter(x=>[x.display_name,x.sam,x.email,x.dn].join(" ").toLowerCase().includes(flt));
if(noteEl)noteEl.textContent=entries.length+" of "+(d.entries||[]).length+" snapshot entries"+(entries.length>100?" (showing first 100)":"");
if(rowsEl)rowsEl.innerHTML=entries.length?entries.slice(0,100).map(x=>{
let third="—";
if(kind==="group"){try{third=JSON.parse(x.members_json||"[]").length+" members";}catch(e){third="—";}}
else third=x.email||"—";
return '<tr><td>'+eoEsc(x.display_name||"")+'</td><td>'+eoEsc(x.sam||"")+'</td><td>'+eoEsc(third)+'</td><td style="word-break:break-all;font-size:11px">'+eoEsc(x.dn||"")+'</td></tr>';}).join(""):'<tr><td colspan="4">No directory entries match.</td></tr>';
}catch(e){if(rowsEl)rowsEl.innerHTML='<tr><td colspan="4">'+eoEsc(e.message)+'</td></tr>';}
};
const typeSel=$("#eo-ad-type");
if(typeSel){typeSel.value=lastKind;typeSel.onchange=()=>{keepBrowser();loadDirectory();};}
const filtEl=$("#eo-ad-filter");
if(filtEl){filtEl.value=lastFilter;filtEl.oninput=()=>{keepBrowser();loadDirectory();};}
loadDirectory();
// -- Test connection + Sync now (platform_admin only; buttons exist only then).
const testBtn=$("#eo-ad-test-btn");
if(testBtn)testBtn.onclick=async()=>{
testBtn.disabled=true;testBtn.textContent="Testing…";
try{const d=await apiSubmit("/api/v1/ad/test","POST",{});if(detailEl)detailEl.textContent=d.detail||"";toast(d.ok?"Connection test passed.":"Connection test failed.");keepBrowser();hydrateDirectory();}
catch(e){toast(e.message||"Connection test failed.");}
testBtn.disabled=false;testBtn.textContent="Test connection";};
const syncBtn=$("#eo-ad-sync-btn");
if(syncBtn)syncBtn.onclick=async()=>{
syncBtn.disabled=true;syncBtn.textContent="Syncing…";
try{const d=await apiSubmit("/api/v1/ad/sync","POST",{});
if(d.ok){toast("Sync complete: "+d.users+" users, "+d.groups+" groups.");}else{toast(d.detail||"Sync failed.");}
keepBrowser();hydrateDirectory();}
catch(e){toast(e.message||"Sync failed.");}
syncBtn.disabled=false;syncBtn.textContent="Sync now";};
// -- Config form (platform_admin only; confirm dialog — writes live config).
// Bound once: hydrateDirectory() re-runs after every save, and a second
// addEventListener would double-submit the form.
const cfgForm=$("#eo-ad-config-form");
if(cfgForm&&!cfgForm.dataset.b3Bound){cfgForm.dataset.b3Bound="1";cfgForm.addEventListener("submit",async e=>{
e.preventDefault();
if(!confirm("Save the AD configuration? This writes the live directory connector config on the server."))return;
const err=$("#eo-ad-config-error");if(err){err.textContent="";err.hidden=true;}
const v=Object.fromEntries(new FormData(cfgForm).entries());
const body={backend:v.backend,host:String(v.host||"").trim(),port:Number(v.port)||389,use_tls:!!cfgForm.querySelector("#eo-ad-tls").checked,bind_dn:String(v.bind_dn||"").trim(),base_dn:String(v.base_dn||"").trim(),domain:String(v.domain||"").trim(),allow_writes:!!cfgForm.querySelector("#eo-ad-writes").checked};
if(String(v.bind_password||""))body.bind_password=v.bind_password;
const btn=cfgForm.querySelector('[type="submit"]');btn.disabled=true;btn.textContent="Saving…";
try{await apiSubmit("/api/v1/ad/config","POST",body);toast("AD configuration saved.");keepBrowser();hydrateDirectory();}
catch(ex){if(err){err.textContent=ex.message||"Could not save configuration.";err.hidden=false;}}
btn.disabled=false;btn.textContent="Save configuration";});}
// -- VPN form (platform_admin only; confirm dialog — restarts SSTP).
// Bound once (see config form above).
const vpnForm=$("#eo-ad-vpn-form");
if(vpnForm&&!vpnForm.dataset.b3Bound){vpnForm.dataset.b3Bound="1";vpnForm.addEventListener("submit",async e=>{
e.preventDefault();
if(!confirm("Save the VPN settings? This rewrites vpn.env and restarts the SSTP service (sstp-e1)."))return;
const err=$("#eo-ad-vpn-error");if(err){err.textContent="";err.hidden=true;}
const v=Object.fromEntries(new FormData(vpnForm).entries());
const body={server:String(v.server||"").trim(),username:String(v.username||"").trim(),dc_ip:String(v.dc_ip||"").trim()};
if(String(v.password||""))body.password=v.password;
const btn=vpnForm.querySelector('[type="submit"]');btn.disabled=true;btn.textContent="Saving…";
try{const d=await apiSubmit("/api/v1/ad/vpn","POST",body);toast("VPN settings saved.");if(vpnEl&&d.status){/* refreshed below */}keepBrowser();hydrateDirectory();}
catch(ex){if(err){err.textContent=ex.message||"Could not save VPN settings.";err.hidden=false;}}
btn.disabled=false;btn.textContent="Save VPN settings";});}
// -- Group-mapping add form (platform_admin only). Bound once (see above).
const mapForm=$("#eo-ad-map-form");
if(mapForm&&!mapForm.dataset.b3Bound){mapForm.dataset.b3Bound="1";mapForm.addEventListener("submit",async e=>{
e.preventDefault();
const err=$("#eo-ad-map-error");if(err){err.textContent="";err.hidden=true;}
const v=Object.fromEntries(new FormData(mapForm).entries());
const btn=mapForm.querySelector('[type="submit"]');btn.disabled=true;btn.textContent="Saving…";
try{await apiSubmit("/api/v1/ad/map","POST",{e1_group_id:v.e1_group_id,ad_dn:String(v.ad_dn||"").trim()});toast("Mapping saved.");keepBrowser();hydrateDirectory();}
catch(ex){if(err){err.textContent=ex.message||"Could not save mapping.";err.hidden=false;}}
btn.disabled=false;btn.textContent="Save mapping";});}
}

/* ------------------------------------------------------------------ */
/* B3 — Reports & Analytics (item 2). Runs real reports, not the old */
/* template catalogue (removed from phase6.js). Every figure is      */
/* computed in the browser from a live API response fetched when the  */
/* page loads; audit-based reports cover the latest 300 audit events */
/* the API returns. A report the signed-in role may not call (audit  */
/* events and provisioning jobs are admin / IT / auditor only) shows  */
/* the server's refusal instead of invented numbers. Templates with  */
/* no backing data are listed honestly under "No data source yet".   */
/* ------------------------------------------------------------------ */
function reportsPage(){
return head("Reports & analytics","Every figure below is computed live from portal APIs when this page loads. Audit-based reports cover the latest 300 audit events returned by the API.",'<button class="btn" data-action="export">↓ Export</button>')
+'<div class="grid kpi-grid">'
+kpi("Successful sign-ins","<span id=\"eo-rep-kpi-login-ok\">—</span>","Audit action “login”, latest 300 events","▣","green")
+kpi("Failed sign-ins","<span id=\"eo-rep-kpi-login-fail\">—</span>","Audit actions login_failed / login_mfa_failed","▣")
+kpi("Open access requests","<span id=\"eo-rep-kpi-requests\">—</span>","Requests awaiting a decision or provisioning","▤")
+kpi("Devices online / total","<span id=\"eo-rep-kpi-devices\">—</span>","From the live device inventory","▣","green")
+'</div><div class="grid section-grid">'
+'<div class="card"><div class="card-head"><h3>Sign-in activity</h3><span>GET /api/v1/audit-events</span></div><div id="eo-rep-signin"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>Audit event summary</h3><span>GET /api/v1/audit-events</span></div><div id="eo-rep-audit"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>Access requests &amp; decisions</h3><span>GET /api/v1/access-requests</span></div><div id="eo-rep-requests"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>App launches</h3><span>GET /api/v1/audit-events</span></div><div id="eo-rep-launches"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>Devices</h3><span>GET /api/v1/devices</span></div><div id="eo-rep-devices"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>Provisioning jobs</h3><span>GET /api/v1/provisioning-jobs</span></div><div id="eo-rep-jobs"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>Service desk</h3><span>GET /api/v1/helpdesk</span></div><div id="eo-rep-tickets"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>ITSM volumes — last 30 days</h3><span>GET /api/v1/analytics/volumes</span></div><div id="eo-rep-volumes"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>Mean time to resolve</h3><span>GET /api/v1/analytics/mttr</span></div><div id="eo-rep-mttr"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>SLA compliance</h3><span>GET /api/v1/analytics/sla</span></div><div id="eo-rep-sla"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>Agent workload</h3><span>GET /api/v1/analytics/agents</span></div><div id="eo-rep-agents"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>CMDB inventory</h3><span>GET /api/v1/assets + /api/v1/services</span></div><div id="eo-rep-cmdb"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>No data source yet</h3><span>Not runnable — shown honestly</span></div><div class="list-row"><span><b>Identity lifecycle</b><small class="muted" style="display:block">Joiner / mover / leaver reports</small></span>'+pill("No data source yet")+'</div><div class="list-row"><span><b>Endpoint compliance</b><small class="muted" style="display:block">Encryption and posture by device</small></span>'+pill("No data source yet")+'</div><p class="muted" style="font-size:11px">There is no joiner/leaver record feed and no endpoint-compliance feed in the portal, so these two reports cannot run. Everything else on this page runs against live data.</p></div>'
+'</div>';
}
function eoRepRows(pairs){return pairs.map(p=>'<div class="list-row"><span>'+eoEsc(p[0])+'</span><b>'+eoEsc(String(p[1]))+'</b></div>').join("");}
async function hydrateReports(){
const put=(sel,html)=>{const el=document.querySelector(sel);if(el)el.innerHTML=html;};
const putKpi=(sel,v)=>{const el=document.querySelector(sel);if(el)el.textContent=v;};
const fetchList=async(url,key)=>{
const r=await eoFetch(url);const d=await r.json();
if(!r.ok)throw new Error(d.error||("Unable to load "+url));
return d[key]||[];};
const fetchObj=async(url)=>{
const r=await eoFetch(url);const d=await r.json();
if(!r.ok)throw new Error(d.error||("Unable to load "+url));
return d;};
const s=await Promise.allSettled([
fetchList("/api/v1/audit-events","events"),
fetchList("/api/v1/access-requests","requests"),
fetchList("/api/v1/devices","devices"),
fetchList("/api/v1/provisioning-jobs","jobs"),
fetchList("/api/v1/apps","apps"),
fetchList("/api/v1/helpdesk","tickets"),
fetchList("/api/v1/analytics/volumes","volumes"),
fetchObj("/api/v1/analytics/mttr"),
fetchObj("/api/v1/analytics/sla"),
fetchObj("/api/v1/analytics/agents"),
fetchList("/api/v1/assets","assets"),
fetchList("/api/v1/services","services")]);
const val=i=>s[i].status==="fulfilled"?s[i].value:null;
const err=i=>s[i].status==="rejected"?(s[i].reason.message||"Unavailable"):"";
// -- Sign-in activity + audit summary + app launches (all from audit_events).
const events=val(0);
if(events){
const ok=events.filter(x=>x.action==="login"&&x.result==="ok").length;
const fail=events.filter(x=>x.action==="login_failed").length;
const mfaFail=events.filter(x=>x.action==="login_mfa_failed").length;
putKpi("#eo-rep-kpi-login-ok",ok);putKpi("#eo-rep-kpi-login-fail",fail+mfaFail);
put("#eo-rep-signin",eoRepRows([["Successful sign-ins",ok],["Failed sign-ins (wrong password / account)",fail],["Failed MFA codes",mfaFail]])
+'<h3 style="font-size:12px;margin:14px 0 6px">Recent failed sign-ins</h3>'
+(events.filter(x=>x.action==="login_failed"||x.action==="login_mfa_failed").slice(0,10).map(x=>'<div class="list-row"><span><b>'+eoEsc(x.actor_id||"")+'</b><small class="muted" style="display:block">'+eoEsc(x.action||"")+" · "+eoEsc(x.detail||"")+'</small></span><span class="muted">'+eoEsc(eoDateTime(x.event_time))+'</span></div>').join("")||'<div class="empty-note">No failed sign-ins in the latest 300 audit events.</div>'));
const byAction={};events.forEach(x=>{byAction[x.action||"—"]=(byAction[x.action||"—"]||0)+1;});
const top=Object.entries(byAction).sort((a,b)=>b[1]-a[1]).slice(0,8);
const res={ok:0,denied:0,failed:0,other:0};
events.forEach(x=>{if(x.result==="ok")res.ok++;else if(x.result==="denied")res.denied++;else if(x.result==="failed")res.failed++;else res.other++;});
put("#eo-rep-audit",eoRepRows([["Events in scope",events.length],["Successful",res.ok],["Denied",res.denied],["Failed",res.failed],["Other result",res.other]])
+'<h3 style="font-size:12px;margin:14px 0 6px">Most frequent actions</h3>'+eoRepRows(top));
const apps=val(4)||[];
const appName=id=>{const a=apps.find(x=>x.id===id);return a?a.name:id;};
const launches=events.filter(x=>x.action==="app_launch");
const denied=events.filter(x=>x.action==="app_launch_denied");
const perApp={};launches.forEach(x=>{perApp[x.target_id]=(perApp[x.target_id]||0)+1;});
const topApps=Object.entries(perApp).sort((a,b)=>b[1]-a[1]).slice(0,5);
put("#eo-rep-launches",eoRepRows([["Successful launches",launches.length],["Denied launches (not assigned)",denied.length]])
+'<h3 style="font-size:12px;margin:14px 0 6px">Launches by application</h3>'
+(topApps.length?eoRepRows(topApps.map(([id,n])=>[appName(id),n])):'<div class="empty-note">No app launches in the latest 300 audit events.</div>'));
}else{
put("#eo-rep-signin",'<div class="empty-note">Not available to your role: '+eoEsc(err(0))+'</div>');
put("#eo-rep-audit",'<div class="empty-note">Not available to your role: '+eoEsc(err(0))+'</div>');
put("#eo-rep-launches",'<div class="empty-note">Not available to your role: '+eoEsc(err(0))+'</div>');
putKpi("#eo-rep-kpi-login-ok","—");putKpi("#eo-rep-kpi-login-fail","—");
}
// -- Access requests & decisions.
const reqs=val(1);
if(reqs){
const byState={};reqs.forEach(x=>{byState[x.state||"—"]=(byState[x.state||"—"]||0)+1;});
const open=reqs.filter(x=>["pending_approval","submitted","provisioning","verifying"].includes(x.state)).length;
putKpi("#eo-rep-kpi-requests",open);
put("#eo-rep-requests",eoRepRows(Object.entries(byState).sort((a,b)=>b[1]-a[1]))
+'<h3 style="font-size:12px;margin:14px 0 6px">Most recent requests</h3>'
+(reqs.slice(0,10).map(x=>'<div class="list-row"><span><b>'+eoEsc(x.category_path||x.category||"")+'</b><small class="muted" style="display:block">'+eoEsc(eoShortId(x.id))+" · "+eoEsc((x.created_at||"").slice(0,10))+'</small></span>'+pill(x.state||"—")+'</div>').join("")||'<div class="empty-note">No access requests yet.</div>'));
}else{
put("#eo-rep-requests",'<div class="empty-note">Not available: '+eoEsc(err(1))+'</div>');
putKpi("#eo-rep-kpi-requests","—");
}
// -- Devices.
const devs=val(2);
if(devs){
const online=devs.filter(x=>x.online_status==="online").length;
putKpi("#eo-rep-kpi-devices",online+" / "+devs.length);
const byOs={};devs.forEach(x=>{byOs[x.os||"—"]=(byOs[x.os||"—"]||0)+1;});
put("#eo-rep-devices",eoRepRows([["Total devices",devs.length],["Online",online],["Offline",devs.length-online],["Remote eligible",devs.filter(x=>x.remote_eligible).length]])
+'<h3 style="font-size:12px;margin:14px 0 6px">Devices by operating system</h3>'+eoRepRows(Object.entries(byOs).sort((a,b)=>b[1]-a[1])));
}else{
put("#eo-rep-devices",'<div class="empty-note">Not available: '+eoEsc(err(2))+'</div>');
putKpi("#eo-rep-kpi-devices","—");
}
// -- Provisioning jobs.
const jobs=val(3);
if(jobs){
const byStatus={};jobs.forEach(x=>{byStatus[x.status||"—"]=(byStatus[x.status||"—"]||0)+1;});
put("#eo-rep-jobs",eoRepRows(Object.entries(byStatus).sort((a,b)=>b[1]-a[1]))
+'<h3 style="font-size:12px;margin:14px 0 6px">Most recent jobs</h3>'
+(jobs.slice(0,10).map(x=>'<div class="list-row"><span><b>'+eoEsc(x.action||"")+'</b><small class="muted" style="display:block">'+eoEsc(x.group_id||"")+" · "+eoEsc(eoDateTime(x.updated_at||x.created_at))+'</small></span>'+pill(x.status||"—")+'</div>').join("")||'<div class="empty-note">No provisioning jobs yet.</div>'));
}else{
put("#eo-rep-jobs",'<div class="empty-note">Not available to your role: '+eoEsc(err(3))+'</div>');
}
// -- Service desk.
const tickets=val(5);
if(tickets){
const byStatus={},byPri={};
tickets.forEach(x=>{byStatus[x.status||"—"]=(byStatus[x.status||"—"]||0)+1;byPri[x.priority||"—"]=(byPri[x.priority||"—"]||0)+1;});
put("#eo-rep-tickets",eoRepRows([["Total tickets",tickets.length]])
+'<h3 style="font-size:12px;margin:14px 0 6px">By status</h3>'+eoRepRows(Object.entries(byStatus).sort((a,b)=>b[1]-a[1]))
+'<h3 style="font-size:12px;margin:14px 0 6px">By priority</h3>'+eoRepRows(Object.entries(byPri).sort((a,b)=>b[1]-a[1])));
}else{
put("#eo-rep-tickets",'<div class="empty-note">Not available: '+eoEsc(err(5))+'</div>');
}
// -- I5 analytics reports (2026-11-15): volumes, MTTR, SLA, agents, CMDB.
// Role-gated sources show the server's refusal, never invented numbers.
const vols=val(6);
if(vols){
const totC=vols.reduce((a,x)=>a+x.tickets_created+x.incidents_created,0);
const totR=vols.reduce((a,x)=>a+x.tickets_resolved+x.incidents_resolved,0);
const last7=vols.slice(-7);
put("#eo-rep-volumes",eoRepRows([["Tickets + incidents created (30 days)",totC],["Tickets + incidents resolved (30 days)",totR],["Created in the last 7 days",last7.reduce((a,x)=>a+x.tickets_created+x.incidents_created,0)],["Resolved in the last 7 days",last7.reduce((a,x)=>a+x.tickets_resolved+x.incidents_resolved,0)]])
+'<h3 style="font-size:12px;margin:14px 0 6px">Created per day (last 7 days)</h3>'+eoRepRows(last7.map(x=>[x.date,x.tickets_created+x.incidents_created])));
}else{
put("#eo-rep-volumes",'<div class="empty-note">Not available to your role: '+eoEsc(err(6))+'</div>');
}
const mttr=val(7);
if(mttr){
put("#eo-rep-mttr",eoRepRows([["Mean time to first response (hours)",mttr.mean_time_to_first_response_hours??"—"],["Mean time to resolve (hours)",mttr.mean_time_to_resolve_hours??"—"],["Resolved records in scope",mttr.resolved_count]])
+'<h3 style="font-size:12px;margin:14px 0 6px">Mean time to resolve by category</h3>'+(Object.entries(mttr.by_category||{}).length?eoRepRows(Object.entries(mttr.by_category).map(([k,v])=>[k,v.mean_time_to_resolve_hours??"—"])):'<div class="empty-note">No resolved tickets or incidents yet.</div>'));
}else{
put("#eo-rep-mttr",'<div class="empty-note">Not available to your role: '+eoEsc(err(7))+'</div>');
}
const sla=val(8);
if(sla){
const ov=sla.overall||{};
put("#eo-rep-sla",eoRepRows([["SLA engine",sla.sla_engine],["Tickets + incidents in scope",ov.total??0],["Breached",ov.breached??0],["Compliance %",ov.compliance_pct??"—"]])
+(sla.sla_engine==="installed"?'<h3 style="font-size:12px;margin:14px 0 6px">Compliance by priority</h3>'+eoRepRows(Object.entries(sla.by_priority||{}).map(([k,v])=>[k,(v.compliance_pct??"—")+"% ("+v.breached+"/"+v.total+" breached)"])):'<p class="muted" style="font-size:11px">'+eoEsc(sla.note||"No SLA engine installed yet.")+'</p>'));
}else{
put("#eo-rep-sla",'<div class="empty-note">Not available to your role: '+eoEsc(err(8))+'</div>');
}
const agents=val(9);
if(agents){
const list=agents.agents||[];
put("#eo-rep-agents",list.length?eoRepRows(list.slice(0,10).map(a=>[a.assignee,"open "+a.open+" · resolved "+a.resolved+(a.mean_resolution_hours!=null?" · "+a.mean_resolution_hours+"h mean":"")])):'<div class="empty-note">No assigned tickets yet.</div>');
}else{
put("#eo-rep-agents",'<div class="empty-note">Not available to your role: '+eoEsc(err(9))+'</div>');
}
const cmdbA=val(10),cmdbS=val(11);
if(cmdbA&&cmdbS){
const byType={};cmdbA.forEach(x=>{byType[x.type||"—"]=(byType[x.type||"—"]||0)+1;});
const byCrit={};cmdbS.forEach(x=>{byCrit[x.criticality||"—"]=(byCrit[x.criticality||"—"]||0)+1;});
put("#eo-rep-cmdb",eoRepRows([["Assets",cmdbA.length],["Services",cmdbS.length]])
+'<h3 style="font-size:12px;margin:14px 0 6px">Assets by type</h3>'+eoRepRows(Object.entries(byType))
+'<h3 style="font-size:12px;margin:14px 0 6px">Services by criticality</h3>'+eoRepRows(Object.entries(byCrit)));
}else{
put("#eo-rep-cmdb",'<div class="empty-note">Not available: '+eoEsc(err(10)||err(11))+'</div>');
}
}

/* ------------------------------------------------------------------ */
/* B6 — Monitoring dashboard (2026-11-15). One fetch of the read-only */
/* GET /api/v1/monitoring/summary endpoint, rendered card by card.    */
/* Every number comes from local server data (audit trail, queue,     */
/* connectors, backup table + dir, cert files, DB, disk); anything    */
/* with no local source is shown under "No data source yet", never    */
/* invented. A role the server refuses (employee etc.) sees the       */
/* server's refusal in the cards, not invented numbers. The alert     */
/* destination stays unset (Manish's choice) — this page sends        */
/* nothing anywhere.                                                  */
/* ------------------------------------------------------------------ */
function eoMonDur(s){
s=Math.max(0,Math.floor(s||0));
if(s<60)return s+"s";if(s<3600)return Math.floor(s/60)+"m "+(s%60)+"s";
if(s<86400)return Math.floor(s/3600)+"h "+Math.floor((s%3600)/60)+"m";
return Math.floor(s/86400)+"d "+Math.floor((s%86400)/3600)+"h";}
function eoMonBytes(n){
if(n==null)return "—";const u=["B","KB","MB","GB","TB"];let v=n,i=0;
while(v>=1024&&i<u.length-1){v/=1024;i++;}return v.toFixed(i?1:0)+" "+u[i];}
function monitoringPage(){
return head("Monitoring","Live portal health, computed on the server from local data only when this page loads. Anything with no data source is shown as such — never invented.",'<button class="btn" id="eo-mon-refresh">↻ Refresh</button>')
+'<div class="grid kpi-grid">'
+kpi("Portal uptime","<span id=\"eo-mon-kpi-uptime\">—</span>","Since this app process started","⌁","green")
+kpi("Failed sign-ins (24h)","<span id=\"eo-mon-kpi-fail\">—</span>","Wrong password / account / MFA code","▣")
+kpi("Provisioning depth","<span id=\"eo-mon-kpi-depth\">—</span>","Jobs waiting for the in-process worker","▤")
+kpi("Backup age","<span id=\"eo-mon-kpi-backup\">—</span>","Newest E1 artefact on disk (daily 03:30 CET)","◫")
+kpi("Certificate","<span id=\"eo-mon-kpi-cert\">—</span>","Days until the TLS certificate expires","◇","green")
+kpi("Live sessions","<span id=\"eo-mon-kpi-sess\">—</span>","Unrevoked, unexpired sign-ins","◷")
+'</div><div class="grid section-grid">'
+'<div class="card"><div class="card-head"><h3>Portal availability</h3><span>GET /healthz + this process</span></div><div id="eo-mon-portal"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>Sign-in activity</h3><span>GET /api/v1/monitoring/summary</span></div><div id="eo-mon-signin"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>API latency</h3><span>Point measurements, this call only</span></div><div id="eo-mon-latency"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>Provisioning queue</h3><span>provisioning_jobs</span></div><div id="eo-mon-prov"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>Connectors</h3><span>AD · VPN · HRMS · network gate</span></div><div id="eo-mon-conn"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>Certificate expiry</h3><span id="eo-mon-cert-pill">Checking…</span></div><div id="eo-mon-cert"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>Backups</h3><span>Daily 03:30 CET</span></div><div id="eo-mon-backup"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>Database &amp; host</h3><span>PostgreSQL + disk</span></div><div id="eo-mon-db"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>Devices</h3><span>Inventory liveness only</span></div><div id="eo-mon-devices"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>Remote sessions</h3><span>Tickets + audit trail</span></div><div id="eo-mon-remote"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>Alerts</h3><span>No destination configured</span></div><div id="eo-mon-alerts"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>No data source yet</h3><span>Not runnable — shown honestly</span></div><div id="eo-mon-nodata"><div class="empty-note">Loading…</div></div></div>'
+'</div>';
}
async function hydrateMonitoring(){
const put=(sel,html)=>{const el=document.querySelector(sel);if(el)el.innerHTML=html;};
const putKpi=(sel,v)=>{const el=document.querySelector(sel);if(el)el.textContent=v;};
const rb=document.querySelector("#eo-mon-refresh");if(rb)rb.onclick=()=>hydrateMonitoring();
let d=null;
try{
const r=await eoFetch("/api/v1/monitoring/summary");d=await r.json();
if(!r.ok)throw new Error(d.error||("Unable to load monitoring summary"));
}catch(e){
const msg="Not available to your role: "+(e.message||"Unavailable");
["#eo-mon-portal","#eo-mon-signin","#eo-mon-latency","#eo-mon-prov","#eo-mon-conn","#eo-mon-cert","#eo-mon-backup","#eo-mon-db","#eo-mon-devices","#eo-mon-remote","#eo-mon-alerts","#eo-mon-nodata"].forEach(s=>put(s,'<div class="empty-note">'+eoEsc(msg)+'</div>'));
return;}
// -- Portal availability.
const p=d.portal||{};
putKpi("#eo-mon-kpi-uptime",eoMonDur(p.uptime_seconds));
put("#eo-mon-portal",eoRepRows([["Service",(p.service||"—")+" "+(p.version||"")],["Listener",(p.listener?p.listener.host+":"+p.listener.port:"—")],["Started",p.started_at?eoDateTime(p.started_at)+" ("+eoAgeText(p.started_at)+")":"—"],["Uptime",eoMonDur(p.uptime_seconds)],["Database backend",p.db_backend||"—"]])
+'<p class="muted" style="font-size:11px">'+eoEsc((p.healthz&&p.healthz.note)||"")+'</p>'
+'<p class="muted" style="font-size:11px"><b>Public site:</b> '+eoEsc((p.public_site&&p.public_site.note)||"")+'</p>');
// -- Sign-in activity.
const s=d.signins||{},w24=s.window_24h||{},w7=s.window_7d||{};
putKpi("#eo-mon-kpi-fail",String(w24.failed??"—"));
put("#eo-mon-signin",eoRepRows([["Successful (24h)",w24.success??"—"],["Failed (24h)",w24.failed??"—"],["Failed MFA codes (24h)",w24.mfa_failed??"—"],["Rate-limited (24h)",w24.rate_limited??"—"],["Successful (7d)",w7.success??"—"],["Failed (7d)",w7.failed??"—"],["Failed MFA codes (7d)",w7.mfa_failed??"—"]])
+'<h3 style="font-size:12px;margin:14px 0 6px">Recent failed sign-ins</h3>'
+((s.recent_failed||[]).map(x=>'<div class="list-row"><span><b>'+eoEsc(x.actor_id||"")+'</b><small class="muted" style="display:block">'+eoEsc(x.action||"")+" · "+eoEsc(x.detail||"")+'</small></span><span class="muted">'+eoEsc(eoDateTime(x.event_time))+'</span></div>').join("")||'<div class="empty-note">No failed sign-ins recorded.</div>')
+'<p class="muted" style="font-size:11px">Source: '+eoEsc(s.source||"")+'</p>');
// -- API latency (point measurements only — no percentile series exists).
const l=d.api_latency||{};
put("#eo-mon-latency",eoRepRows([["DB round-trip (SELECT 1)",l.db_roundtrip_ms==null?"—":l.db_roundtrip_ms+" ms"],["This summary took",l.handler_ms==null?"—":l.handler_ms+" ms"],["Latency percentiles (p50/p95/p99)","No data source yet"]])
+'<p class="muted" style="font-size:11px">'+eoEsc(l.note||"")+'</p>');
// -- Provisioning queue.
const pv=d.provisioning||{};
putKpi("#eo-mon-kpi-depth",String(pv.depth??"—"));
put("#eo-mon-prov",eoRepRows([["Queue depth",pv.depth??"—"],["Total jobs",pv.total??"—"]].concat(Object.entries(pv.by_status||{}).sort((a,b)=>b[1]-a[1]).map(([k,v])=>["Status: "+k,v])))
+'<h3 style="font-size:12px;margin:14px 0 6px">Most recent jobs</h3>'
+((pv.recent||[]).map(x=>'<div class="list-row"><span><b>'+eoEsc(x.action||"")+'</b><small class="muted" style="display:block">'+eoEsc(eoDateTime(x.updated_at||x.created_at))+'</small></span>'+pill(x.status||"—")+'</div>').join("")||'<div class="empty-note">No provisioning jobs yet.</div>')
+'<p class="muted" style="font-size:11px">'+eoEsc(pv.note||"")+'</p>');
// -- Connectors.
const c=d.connectors||{},ad=c.ad||{},vpn=c.vpn||{};
put("#eo-mon-conn",'<div class="list-row"><span><b>Active Directory</b><small class="muted" style="display:block">'+eoEsc(ad.detail||"")+'</small></span>'+pill(ad.status||"—")+'</div>'
+eoRepRows([["Last sync",ad.last_sync&&ad.last_sync.finished_at?eoDateTime(ad.last_sync.finished_at)+" ("+eoAgeText(ad.last_sync.finished_at)+")":"Never"],["Last sync result",ad.last_sync?((ad.last_sync.status||"—")+" · "+(ad.last_sync.users??"—")+" users, "+(ad.last_sync.groups??"—")+" groups"):"—"],["SSTP service",vpn.service_active?"active":"not active"],["VPN tunnel (ppp)",vpn.ppp_up?"up":"down"],["Domain controller reachable",vpn.dc_reachable?"yes":"no"],["HRMS (127.0.0.1:8096)",(c.hrms&&c.hrms.status)||"—"],["Network gate: active keys",(c.network_gate&&c.network_gate.active_keys)??"—"],["Network gate: last used",(c.network_gate&&c.network_gate.last_used_at)?eoDateTime(c.network_gate.last_used_at)+" ("+eoAgeText(c.network_gate.last_used_at)+")":"Never"],["AD push keys: active",(c.ad_push_keys&&c.ad_push_keys.active)??"—"],["AD push keys: last used",(c.ad_push_keys&&c.ad_push_keys.last_used_at)?eoDateTime(c.ad_push_keys.last_used_at)+" ("+eoAgeText(c.ad_push_keys.last_used_at)+")":"Never"],["Corporate IdP",(c.idp&&c.idp.status)||"—"],["Web filter",(c.web_filter&&c.web_filter.status)||"—"],["Remote engine",(c.remote_engine&&c.remote_engine.status)||"—"]])
+'<p class="muted" style="font-size:11px">'+eoEsc((c.web_filter&&c.web_filter.detail)||"")+' '+eoEsc((c.idp&&c.idp.detail)||"")+'</p>');
// -- Certificate expiry.
const cert=d.cert||{};
const cp=document.querySelector("#eo-mon-cert-pill");if(cp)cp.textContent=cert.status||"—";
putKpi("#eo-mon-kpi-cert",cert.days_left==null?"—":cert.days_left+" days");
put("#eo-mon-cert",cert.status==="no_data_source"
?'<div class="empty-note">'+eoEsc(cert.note||"No certificate data.")+'</div>'
:eoRepRows([["Status",cert.status],["Expires",cert.expires_at?eoDateTime(cert.expires_at):"—"],["Days left",cert.days_left],["Subject (CN)",cert.subject||"—"],["Certificate file",cert.path||"—"]])
+'<p class="muted" style="font-size:11px">'+eoEsc(cert.note||"")+(cert.source?'<br>Source: '+eoEsc(cert.source):"")+'</p>');
// -- Backups.
const b=d.backups||{},job=b.newest_job||{},art=b.newest_artefact||null;
putKpi("#eo-mon-kpi-backup",b.age_hours==null?"—":b.age_hours+" h");
put("#eo-mon-backup",eoRepRows([["Schedule",b.schedule||"—"],["Newest artefact",art?art.name:"None found"],["Artefact age",art?art.age_hours+" h ("+eoAgeText(art.mtime)+")":"—"],["Overdue (> "+(b.overdue_threshold_hours??26)+" h)",b.overdue?"YES":"no"],["Newest job",job?(job.status||"—")+" · "+(job.workload||""):"None"],["Job recovery point",job.recovery_point||"—"],["Job started",job.started_at?eoDateTime(job.started_at):"—"]])
+'<p class="muted" style="font-size:11px">'+eoEsc(b.note||"")+'</p>');
// -- Database & host.
const db=d.database||{},disk=db.disk||{},rows=db.row_counts||{};
putKpi("#eo-mon-kpi-sess",String(db.sessions_live??"—"));
put("#eo-mon-db",eoRepRows([["Backend",db.backend||"—"],["Database size",eoMonBytes(db.size_bytes)],["Size source",db.size_source||"—"],["Live sessions",db.sessions_live??"—"],["Audit events (24h)",db.audit_events_24h??"—"],["Disk free",eoMonBytes(disk.free_bytes)+" ("+(disk.free_percent??"—")+"%)"],["Disk total",eoMonBytes(disk.total_bytes)]].concat(Object.entries(rows).sort((a,b)=>b[1]-a[1]).map(([k,v])=>["Rows: "+k,v]))));
// -- Devices.
const dv=d.devices||{};
put("#eo-mon-devices",eoRepRows([["Total",dv.total??"—"],["Online",dv.online??"—"],["Offline",dv.offline??"—"],["Remote eligible",dv.remote_eligible??"—"]].concat(Object.entries(dv.by_os||{}).sort((a,b)=>b[1]-a[1]).map(([k,v])=>["OS: "+k,v])).concat(Object.entries(dv.by_agent_version||{}).sort((a,b)=>b[1]-a[1]).map(([k,v])=>["Agent: "+k,v]))));
// -- Remote sessions.
const rs=d.remote_sessions||{};
put("#eo-mon-remote",eoRepRows([["Active sessions",rs.active??"—"],["Denied (24h)",rs.denied_24h??"—"]])
+'<h3 style="font-size:12px;margin:14px 0 6px">Recent denials</h3>'
+((rs.recent_denied||[]).map(x=>'<div class="list-row"><span><b>'+eoEsc(x.actor_id||"")+'</b><small class="muted" style="display:block">'+eoEsc(x.action||"")+" · "+eoEsc(x.reason_code||"")+'</small></span><span class="muted">'+eoEsc(eoDateTime(x.event_time))+'</span></div>').join("")||'<div class="empty-note">No remote-session denials recorded.</div>')
+'<p class="muted" style="font-size:11px">'+eoEsc(rs.note||"")+'</p>');
// -- Alerts (destination deliberately unset) + no-data-source list.
const al=d.alerts||{};
put("#eo-mon-alerts",'<div class="list-row"><span><b>Alert destination</b><small class="muted" style="display:block">'+eoEsc(al.note||"")+'</small></span>'+pill(al.destination||"—")+'</div>');
put("#eo-mon-nodata",(d.no_data_source||[]).map(x=>'<div class="list-row"><span><b>'+eoEsc(x.metric||"")+'</b><small class="muted" style="display:block">'+eoEsc(x.reason||"")+'</small></span>'+pill("No data source yet")+'</div>').join("")||'<div class="empty-note">Nothing listed.</div>');
}

function helpdeskPage(){
return head("IT support","Create support tickets and track their status. Technicians can assign and update tickets.",(!eoIsAuditor()?'<button class="btn btn-primary" data-action="new">＋ New ticket</button>':"")+'<button class="btn" data-action="export">↓ Export</button>')+'<div class="card"><div class="table-wrap"><table id="data-table"><thead><tr><th>TICKET</th><th>SUBJECT</th><th>REQUESTER</th><th>CATEGORY</th><th>PRIORITY</th><th>STATUS</th><th>ASSIGNED TO</th><th>SLA</th><th>ACTION</th></tr></thead><tbody><tr><td colspan="9">Loading tickets…</td></tr></tbody></table></div></div>';
}
function notificationsPage(){return head("Notifications","Personal notifications associated with your signed-in account.")+'<div class="card"><div class="table-wrap"><table id="data-table"><thead><tr><th>DATE</th><th>TITLE</th><th>MESSAGE</th><th>CATEGORY</th><th>STATUS</th><th>ACTION</th></tr></thead><tbody><tr><td colspan="6">Loading notifications…</td></tr></tbody></table></div></div>'}
function knowledgePage(){
return head("Knowledge centre","Published self-service articles. Draft and publishing controls are available to platform administrators only.",(eoIsPA()?'<button class="btn btn-primary" data-action="new">＋ New article</button>':"")+'<button class="btn" data-action="export">↓ Export</button>')+'<div class="card"><div class="filters"><input class="field search-field" id="eo-kb-search" placeholder="Search knowledge articles (server search)…"></div><div class="table-wrap"><table id="data-table"><thead><tr><th>TITLE</th><th>SLUG</th><th>CATEGORY</th><th>VISIBILITY</th><th>UPDATED</th><th>ACTION</th></tr></thead><tbody><tr><td colspan="6">Loading articles…</td></tr></tbody></table></div></div>';
}
/* I4 (2026-11-15): server-side knowledge search. The old #table-filter
   box filtered only the rendered page client-side; this queries
   GET /api/v1/knowledge/search?q= (title/body/category, published-only
   for non-privileged roles) and re-renders the table. Empty query
   restores the full list via the normal hydrate. */
async function eoKbSearch(){
const box=$("#eo-kb-search");if(!box)return;
const target=document.querySelector('#data-table tbody');if(!target)return;
const q=box.value.trim();
if(!q){hydrateEnterprisePage();return;}
target.innerHTML='<tr><td colspan="6">Searching…</td></tr>';
try{
const r=await eoFetch("/api/v1/knowledge/search?q="+encodeURIComponent(q));
const d=await r.json();if(!r.ok)throw new Error(d.error||"Search failed");
const rows=(d.articles||[]).map(x=>[x.title,x.slug,x.category,x.visibility,eoDate(x.updated_at),(eoIsPA()?eoAction(x.visibility==='published'?'Unpublish':'Publish','article-visibility',x.id,x.visibility==='published'?'draft':'published')+' ':'')+eoAction('Details','record-details',x.id,'knowledge_article')]);
if(!rows.length){target.innerHTML='<tr><td colspan="6">No articles match “'+eoEsc(q)+'”.</td></tr>';return;}
target.innerHTML=rows.map(row=>'<tr>'+row.map(v=>'<td>'+(String(v).startsWith('<button')?v:eoEsc(v))+'</td>').join('')+'</tr>').join('');
target.querySelectorAll('[data-action]').forEach(b=>b.addEventListener('click',async()=>{
const a=b.dataset.action,id=b.dataset.id,value=b.dataset.decision;if(!id)return;
if(a==='record-details'){eoRecordDetail('knowledge_article',id);return;}
if(a==='article-visibility'){b.disabled=true;try{await apiSubmit('/api/v1/knowledge/'+encodeURIComponent(id),'PUT',{visibility:value});toast('Record updated.');eoKbSearch();}catch(e){toast(e.message||'Update failed.');b.disabled=false;}}
}));
}catch(e){target.innerHTML='<tr><td colspan="6">'+eoEsc(e.message||'Search failed.')+'</td></tr>';}
}
function eoFileSize(n){const u=["B","KB","MB","GB"];let v=Number(n)||0,i=0;while(v>=1024&&i<u.length-1){v/=1024;i++;}return (i?v.toFixed(1):v)+" "+u[i];}
/* I4 (2026-11-15): service catalog — browse page + request/admin flows. */
function catalogPage(){
return head("Service catalog","Order IT services from the catalog. Each request becomes a support ticket; items with an approval workflow are queued for manual approval.",(eoIsPA()?'<button class="btn btn-primary" data-action="new">＋ New catalog item</button>':"")+'<button class="btn" data-action="export">↓ Export</button>')+'<div class="grid" id="eo-catalog-grid" style="grid-template-columns:repeat(auto-fit,minmax(260px,1fr))"><div class="empty-note">Loading catalog…</div></div><div id="eo-catalog-admin" style="margin-top:16px"></div>';
}
function eoCatalogFieldSpec(f){
/* Map one catalog form_fields entry to an openRecordForm field. */
if(f.type==="select")return {name:f.key,label:f.label,type:"select",options:f.options||[],required:!!f.required};
if(f.type==="textarea")return {name:f.key,label:f.label,type:"textarea",required:!!f.required};
if(f.type==="number")return {name:f.key,label:f.label,type:"number",required:!!f.required};
if(f.type==="email")return {name:f.key,label:f.label,type:"email",required:!!f.required};
if(f.type==="date")return {name:f.key,label:f.label,type:"date",required:!!f.required};
return {name:f.key,label:f.label,required:!!f.required};
}
async function hydrateCatalog(){
const grid=$("#eo-catalog-grid");if(!grid)return;
grid.innerHTML='<div class="empty-note">Loading catalog…</div>';
let items=[];
try{
const r=await eoFetch("/api/v1/catalog");const d=await r.json();
if(!r.ok)throw new Error(d.error||"Unable to load the catalog");
items=d.items||[];
}catch(e){grid.innerHTML='<div class="empty-note">'+eoEsc(e.message||"Catalog could not be loaded.")+'</div>';return;}
if(!items.length){grid.innerHTML='<div class="empty-note">No catalog items yet. A platform administrator can add the first one.</div>';return;}
grid.innerHTML=items.map(x=>'<div class="card"><div style="display:flex;justify-content:space-between;align-items:center"><b>'+eoEsc(x.name)+'</b>'+pill(x.active?"Active":"Inactive")+'</div><p class="muted" style="font-size:11px;margin:6px 0">'+eoEsc(x.category||"General")+(x.approval_workflow_id?" · Approval required":"")+'</p><p style="font-size:12px">'+eoEsc(x.description||"")+'</p><p class="muted" style="font-size:11px">'+((x.form_fields||[]).map(f=>eoEsc(f.label)).join(" · ")||"No form fields")+'</p><div style="display:flex;gap:6px;flex-wrap:wrap"><button class="btn btn-primary btn-small" data-req="'+eoEsc(x.id)+'">Request</button>'+(eoIsPA()?'<button class="btn btn-small" data-edit="'+eoEsc(x.id)+'">Edit</button><button class="btn btn-small" data-toggle="'+eoEsc(x.id)+'">'+(x.active?"Disable":"Enable")+'</button><button class="btn btn-small" data-del="'+eoEsc(x.id)+'">Delete</button>':"")+'</div></div>').join('');
grid.querySelectorAll("[data-req]").forEach(b=>b.addEventListener("click",()=>{
const item=items.find(x=>x.id===b.dataset.req);if(!item)return;
openRecordForm("Request: "+item.name,(item.form_fields||[]).map(eoCatalogFieldSpec),async values=>{
const d=await apiSubmit("/api/v1/catalog/"+encodeURIComponent(item.id)+"/request","POST",values);
toast("Request submitted as "+(d.ticket_key||"a ticket")+(d.approval_queued?" — approval queued ("+(d.approval_workflow||"workflow")+")":"")+".");
});
}));
if(!eoIsPA())return;
grid.querySelectorAll("[data-edit]").forEach(b=>b.addEventListener("click",()=>{
const item=items.find(x=>x.id===b.dataset.edit);if(!item)return;
const fieldsText=(item.form_fields||[]).map(f=>f.key+"|"+f.label+"|"+f.type+"|"+(f.required?"yes":"no")+(f.type==="select"?"|"+(f.options||[]).join(","):"")).join("\n");
openRecordForm("Edit catalog item",[
{name:"name",label:"Item name",required:true,value:item.name},
{name:"description",label:"Description",type:"textarea",value:item.description||""},
{name:"category",label:"Category",value:item.category||"General"},
{name:"fields",label:"Fields (one per line: key|label|type|required yes/no|options for select, comma-separated)",type:"textarea",required:true,value:fieldsText},
{name:"approval_workflow_id",label:"Approval workflow id (optional, blank = none)",value:item.approval_workflow_id||""},
{name:"active",label:"Active",type:"select",options:["true","false"],value:String(!!item.active)}],
async v=>{await apiSubmit("/api/v1/catalog/"+encodeURIComponent(item.id),"PUT",{name:v.name,description:v.description,category:v.category,form_fields:eoParseCatalogFields(v.fields),approval_workflow_id:v.approval_workflow_id||"",active:v.active==="true"});render();});
}));
grid.querySelectorAll("[data-toggle]").forEach(b=>b.addEventListener("click",async()=>{
const item=items.find(x=>x.id===b.dataset.toggle);if(!item)return;
try{await apiSubmit("/api/v1/catalog/"+encodeURIComponent(item.id),"PUT",{active:!item.active});toast("Catalog item updated.");hydrateCatalog();}catch(e){toast(e.message||"Update failed.");}
}));
grid.querySelectorAll("[data-del]").forEach(b=>b.addEventListener("click",()=>{
const item=items.find(x=>x.id===b.dataset.del);if(!item)return;
openRecordForm("Delete catalog item "+item.name,[{name:"confirm",label:"Type DELETE to confirm",required:true}],async v=>{
if(v.confirm!=="DELETE")throw new Error("Type DELETE to confirm.");
await apiSubmit("/api/v1/catalog/"+encodeURIComponent(item.id),"DELETE",{});render();});
}));
}
function eoParseCatalogFields(text){
/* "key|label|type|yes|opt1,opt2" per line -> form_fields array. Throws
   on a bad line so the modal shows the error instead of saving junk. */
const out=[];
(String(text||"").split("\n")).map(s=>s.trim()).filter(Boolean).forEach(line=>{
const parts=line.split("|").map(s=>s.trim());
if(parts.length<4)throw new Error("Bad field line (need key|label|type|yes/no): "+line);
const f={key:parts[0],label:parts[1],type:parts[2],required:parts[3].toLowerCase()==="yes"};
if(f.type==="select"){f.options=(parts[4]||"").split(",").map(s=>s.trim()).filter(Boolean);}
out.push(f);
});
if(!out.length)throw new Error("At least one form field is required.");
return out;
}
/* I4 (2026-11-15): record detail modal — the detail view the audit
   found missing (§11). Shows the record, server-suggested knowledge
   articles, linked records (link/unlink), and attachments
   (upload/download/remove). Works for helpdesk_ticket, incident and
   knowledge_article today; problem/change resolve once the J1/J2
   tracks land their tables + single-item endpoints. */
async function eoRecordDetail(rtype,id){
const labels={helpdesk_ticket:"Support ticket",incident:"Incident",problem:"Problem",change:"Change",knowledge_article:"Knowledge article"};
const endpoints={helpdesk_ticket:"/api/v1/helpdesk/",incident:"/api/v1/incidents/",problem:"/api/v1/problems/",change:"/api/v1/changes/",knowledge_article:"/api/v1/knowledge/"};
const keys={helpdesk_ticket:"ticket",incident:"incident",problem:"problem",change:"change",knowledge_article:"article"};
const d=document.createElement("div");d.className="modal-backdrop";
d.innerHTML='<div class="modal eo-form" style="max-width:720px"><h2>'+eoEsc(labels[rtype]||rtype)+'</h2><div id="eo-detail-body"><p class="muted">Loading…</p></div><div class="modal-actions"><button type="button" class="btn" data-cancel>Close</button></div></div>';
d.addEventListener("click",e=>{if(e.target===d||e.target.closest("[data-cancel]"))d.remove()});
document.body.append(d);
const body=d.querySelector("#eo-detail-body");
let rec=null;
try{
const r=await eoFetch(endpoints[rtype]+encodeURIComponent(id));const jd=await r.json();
if(!r.ok)throw new Error(jd.error||"Record not found");
rec=jd[keys[rtype]];
}catch(e){body.innerHTML='<p>'+eoEsc(e.message||"Record could not be loaded.")+'</p>';return;}
const title=rec.subject||rec.title||rec.name||id;
const rows=[];
if(rec.ticket_key)rows.push(["Ticket",rec.ticket_key]);
if(rec.incident_key)rows.push(["Incident",rec.incident_key]);
if(rec.slug)rows.push(["Slug",rec.slug]);
rows.push(["Category / service",rec.category||rec.service||"—"]);
rows.push(["Priority",rec.priority||"—"]);
rows.push(["Status",rec.status||rec.visibility||"—"]);
rows.push(["Requester",rec.requester_email||rec.created_by||"—"]);
rows.push(["Updated",rec.updated_at?eoDateTime(rec.updated_at):"—"]);
body.innerHTML='<h3 style="margin:0 0 8px">'+eoEsc(title)+'</h3>'
+(rec.description?'<p style="font-size:12px;white-space:pre-wrap">'+eoEsc(rec.description)+'</p>':"")
+(rec.body?'<p style="font-size:12px;white-space:pre-wrap">'+eoEsc(String(rec.body).slice(0,2000))+'</p>':"")
+'<div class="card" style="box-shadow:none">'+rows.map(p=>'<div class="list-row"><span>'+eoEsc(p[0])+'</span><b>'+eoEsc(String(p[1]))+'</b></div>').join("")+'</div>'
+'<h3 style="font-size:13px;margin:14px 0 6px">Suggested knowledge articles</h3><div id="eo-detail-suggest"><div class="empty-note">Loading suggestions…</div></div>'
+'<h3 style="font-size:13px;margin:14px 0 6px">Linked records</h3><div id="eo-detail-links"><div class="empty-note">Loading links…</div></div>'
+'<div id="eo-detail-linkform" style="margin-top:8px"></div>'
+'<h3 style="font-size:13px;margin:14px 0 6px">Attachments</h3><div id="eo-detail-atts"><div class="empty-note">Loading attachments…</div></div>'
+'<div style="margin-top:8px;display:flex;gap:8px;align-items:center;flex-wrap:wrap"><input type="file" id="eo-detail-file"><button class="btn btn-primary btn-small" id="eo-detail-upload">Upload attachment</button><span class="muted" style="font-size:11px">Images, PDF, txt/log, md, csv, zip — max 10 MB, max 5 per record.</span></div>';
const refreshLinks=async()=>{
const box=d.querySelector("#eo-detail-links");if(!box)return;
try{
const r=await eoFetch("/api/v1/record-links?from_type="+encodeURIComponent(rtype)+"&from_id="+encodeURIComponent(id));
const jd=await r.json();if(!r.ok)throw new Error(jd.error||"Unable to load links");
const r2=await eoFetch("/api/v1/record-links?to_type="+encodeURIComponent(rtype)+"&to_id="+encodeURIComponent(id));
const jd2=await r2.json();const all=(jd.links||[]).concat(r2.ok?(jd2.links||[]):[]);
const seen={};const links=all.filter(l=>{if(seen[l.id])return false;seen[l.id]=1;return true;});
if(!links.length){box.innerHTML='<div class="empty-note">No linked records yet.</div>';return;}
box.innerHTML=links.map(l=>'<div class="list-row"><span><b>'+eoEsc(l.other_title||l.to_id||l.from_id)+'</b><small class="muted" style="display:block">'+eoEsc(l.link_type)+' · '+eoEsc(l.from_type)+' → '+eoEsc(l.to_type)+'</small></span><button class="btn btn-small" data-unlink="'+eoEsc(l.id)+'">Unlink</button></div>').join("");
box.querySelectorAll("[data-unlink]").forEach(b=>b.addEventListener("click",async()=>{
b.disabled=true;
try{await apiSubmit("/api/v1/record-links/"+encodeURIComponent(b.dataset.unlink),"DELETE",{});toast("Link removed.");refreshLinks();}
catch(e){toast(e.message||"Unlink failed.");b.disabled=false;}
}));
}catch(e){box.innerHTML='<div class="empty-note">'+eoEsc(e.message||"Links could not be loaded.")+'</div>';}
};
const refreshAtts=async()=>{
const box=d.querySelector("#eo-detail-atts");if(!box)return;
try{
const r=await eoFetch("/api/v1/attachments?record_type="+encodeURIComponent(rtype)+"&record_id="+encodeURIComponent(id));
const jd=await r.json();if(!r.ok)throw new Error(jd.error||"Unable to load attachments");
const atts=jd.attachments||[];
if(!atts.length){box.innerHTML='<div class="empty-note">No attachments yet.</div>';return;}
box.innerHTML=atts.map(a=>'<div class="list-row"><span><b>'+eoEsc(a.filename)+'</b><small class="muted" style="display:block">'+eoEsc(eoFileSize(a.size_bytes))+' · '+eoEsc(a.mime||"")+' · '+eoEsc(eoDateTime(a.created_at))+'</small></span><span><a class="btn btn-small" href="/api/v1/attachments/'+encodeURIComponent(a.id)+'">Download</a> '+((a.uploaded_by===currentProfile.id||eoIsPA())?'<button class="btn btn-small" data-delatt="'+eoEsc(a.id)+'">Remove</button>':"")+'</span></div>').join("");
box.querySelectorAll("[data-delatt]").forEach(b=>b.addEventListener("click",async()=>{
b.disabled=true;
try{await apiSubmit("/api/v1/attachments/"+encodeURIComponent(b.dataset.delatt),"DELETE",{});toast("Attachment removed.");refreshAtts();}
catch(e){toast(e.message||"Remove failed.");b.disabled=false;}
}));
}catch(e){box.innerHTML='<div class="empty-note">'+eoEsc(e.message||"Attachments could not be loaded.")+'</div>';}
};
try{
const r=await eoFetch("/api/v1/knowledge/suggest?record_type="+encodeURIComponent(rtype)+"&record_id="+encodeURIComponent(id));
const jd=await r.json();
const box=d.querySelector("#eo-detail-suggest");
if(!r.ok)throw new Error(jd.error||"Suggestions unavailable");
const sug=jd.suggestions||[];
box.innerHTML=sug.length?sug.map(a=>'<div class="list-row"><span><b>'+eoEsc(a.title)+'</b><small class="muted" style="display:block">'+eoEsc(a.category||"")+' · '+eoEsc(a.matched||"")+'</small></span><button class="btn btn-small" data-linkart="'+eoEsc(a.id)+'">Link</button></div>').join(""):'<div class="empty-note">No suggested articles for this record.</div>';
box.querySelectorAll("[data-linkart]").forEach(b=>b.addEventListener("click",async()=>{
b.disabled=true;
try{await apiSubmit("/api/v1/record-links","POST",{from_type:rtype,from_id:id,to_type:"knowledge_article",to_id:b.dataset.linkart,link_type:"relates_to"});toast("Article linked.");refreshLinks();}
catch(e){toast(e.message||"Link failed.");b.disabled=false;}
}));
}catch(e){const box=d.querySelector("#eo-detail-suggest");if(box)box.innerHTML='<div class="empty-note">'+eoEsc(e.message||"Suggestions unavailable.")+'</div>';}
const linkForm=d.querySelector("#eo-detail-linkform");
try{
const r=await eoFetch("/api/v1/knowledge");const jd=await r.json();
const arts=r.ok?(jd.articles||[]):[];
if(arts.length){
linkForm.innerHTML='<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><select id="eo-detail-artpick" style="flex:1;min-width:200px">'+arts.map(a=>'<option value="'+eoEsc(a.id)+'">'+eoEsc(a.title)+' ('+eoEsc(a.visibility)+')</option>').join("")+'</select><button class="btn btn-small" id="eo-detail-linkbtn">Link article</button></div>';
const btn=linkForm.querySelector("#eo-detail-linkbtn");
btn.addEventListener("click",async()=>{
const pick=linkForm.querySelector("#eo-detail-artpick");if(!pick||!pick.value)return;
btn.disabled=true;
try{await apiSubmit("/api/v1/record-links","POST",{from_type:rtype,from_id:id,to_type:"knowledge_article",to_id:pick.value,link_type:"relates_to"});toast("Article linked.");refreshLinks();}
catch(e){toast(e.message||"Link failed.");}
btn.disabled=false;
});
}
}catch(e){/* link picker is best-effort; suggestions + unlink still work */}
const upBtn=d.querySelector("#eo-detail-upload");
upBtn.addEventListener("click",async()=>{
const inp=d.querySelector("#eo-detail-file");
if(!inp||!inp.files||!inp.files.length){toast("Choose a file to upload.");return;}
const fd=new FormData();
fd.append("record_type",rtype);fd.append("record_id",id);fd.append("file",inp.files[0]);
upBtn.disabled=true;
try{
const r=await eoFetch("/api/v1/attachments",{method:"POST",body:fd});
const jd=await r.json().catch(()=>({}));
if(!r.ok)throw new Error(jd.error||("Upload failed ("+r.status+")"));
toast("Attachment uploaded.");inp.value="";refreshAtts();
}catch(e){toast(e.message||"Upload failed.");}
upBtn.disabled=false;
});
refreshLinks();refreshAtts();
}
function render(){if(eoDetail){$("#content").innerHTML=eoDetailSkeleton();eoHydrateDetail();return;}let html=current==="Overview"?(currentProfile&&eoShowEmployeeDash()?employeeDashboard():overview()):current==="Executive Dashboard"?overview():current==="My Apps"?launchpad():current==="Web Access"||current==="Website Activity & Category Analytics"?webAccess():current==="IT Support"||current==="Helpdesk Ticket Details"?helpdeskPage():current==="IT Helpdesk"?helpdeskAppPage():current==="SLA Policies"?slaPage():current==="Application Details"?appsAdmin():current==="Notifications"?notificationsPage():current==="Knowledge Base"?knowledgePage():current==="Employee Profile"?employeeProfilePage():current==="Remote Support"?remoteSupportPage():current==="Device Live Viewing"?deviceViewer():current==="My Requests"?myRequestsPage():current==="User Management"?usersPage():current==="Applications"?appsAdmin():current==="Access Requests"?requestsPage():current==="Device Management"?deviceAdmin():current==="Departments"?departmentsPage():current==="Roles & Permissions"?rolesPage():current==="Security Policies"?policiesPage():current==="Integrations"?integrationsPage():current==="Performance Monitoring"?performancePage():current==="Onboarding & Offboarding"?lifecyclePage():current==="Approval Workflows"?workflowPage():current==="Audit Logs & Activity"?auditPage():current==="Queues"?queuesPage():current==="Incident Management"?incidentPage():current==="Problem Management"?problemPage():current==="Change Management"?changePage():current==="Backup & Recovery"?backupPage():current==="Session Management"?sessionsPage():current==="Token Management"?tokensPage():current==="System Configuration"||current==="Organization Settings"?configPage():current==="Directory"?directoryPage():current==="Reports & Analytics"?reportsPage():current==="Assets & Services"?assetsServicesPage():current==="Monitoring"?monitoringPage():current==="Service Catalog"?catalogPage():enterpriseModulePage();$("#content").innerHTML=html;bindActions();hydrateEnterprisePage();if((current==="Overview"||current==="Executive Dashboard")&&!eoShowEmployeeDash())hydrateOverview();if(current==="My Apps")hydrateAssignedApps();if(current==="Overview"&&currentProfile&&eoShowEmployeeDash())hydrateEmployeeDashboard();if(current==="Employee Profile")hydrateEmployeeProfile();if(current==="Remote Support")hydrateRemoteSupport();if(current==="Device Live Viewing")hydrateDeviceViewer();if(current==="System Configuration"||current==="Organization Settings")hydrateSettings();if(current==="Directory")hydrateDirectory();if(current==="Reports & Analytics")hydrateReports();if(current==="Monitoring")hydrateMonitoring();if(current==="Assets & Services")hydrateAssetsServices();if(current==="Performance Monitoring")hydratePerformance();if(current==="Service Catalog")hydrateCatalog();if(current==="Knowledge Base"){const kb=$("#eo-kb-search");if(kb)kb.addEventListener("input",()=>{clearTimeout(window._eoKbT);window._eoKbT=setTimeout(eoKbSearch,300);});}if(current==="SLA Policies")hydrateSLAPage();if(current==="IT Helpdesk")hydrateHelpdeskApp();$("#content").querySelectorAll("[data-page]").forEach(b=>b.addEventListener("click",()=>go(b.dataset.page)));const f=$("#table-filter");if(f)f.addEventListener("input",()=>{document.querySelectorAll("#data-table tbody tr").forEach(tr=>tr.style.display=tr.textContent.toLowerCase().includes(f.value.toLowerCase())?"":"none")});const af=$("#app-filter");if(af)af.addEventListener("input",()=>eoFilterAppGroups());if(current==="Queues"&&eoQueueDetailId)eoQueueDetail(eoQueueDetailId);}
/* B3: the duplicate bindActions() that used to live here is removed. The
   surviving definition above carries the search-module case, so the Global
   Search button now reaches runGlobalSearch() instead of the generic toast. */
function exportVisibleTable(){const table=$("#content table");if(!table){toast("There is no table on this page to export.");return}const rows=[...table.querySelectorAll("tr")].filter(r=>r.offsetParent!==null).map(r=>[...r.querySelectorAll("th,td")].map(c=>c.innerText.replace(/\s+/g," ").trim()));if(!rows.length){toast("No visible rows to export.");return}const csv=rows.map(row=>row.map(v=>'"'+v.replace(/"/g,'""')+'"').join(",")).join("\r\n");const blob=new Blob(["\ufeff"+csv],{type:"text/csv;charset=utf-8"});const url=URL.createObjectURL(blob);const link=document.createElement("a");link.href=url;link.download=(current.toLowerCase().replace(/[^a-z0-9]+/g,"-").replace(/^-|-$/g,"")||"enterprise-one")+"-export.csv";document.body.append(link);link.click();link.remove();URL.revokeObjectURL(url);toast("CSV exported from the currently visible table.")}
function eoSsoTarget(href){
// B3: resolve a launch URL to the absolute URL to open. An inbuilt app
// that lives inside Enterprise One launches through its SSO hop, not
// straight at its page: same-host /hrms/dashboard rewrites to /sso/hrms,
// which 302s a signed-in user to /hrms/dashboard (app.py /sso/hrms).
// Returns "" when the URL is not a valid HTTPS URL.
let u=null;try{u=new URL(href,location.origin);}catch(e){return "";}
if(u.protocol!=="https:")return "";
if(u.host===location.host&&u.pathname==="/hrms/dashboard")return location.origin+"/sso/hrms";
return u.href;}
/* ------------------------------------------------------------------ */
/* I5 — Assets & Services / CMDB-lite (2026-11-15). One page, two      */
/* tables (assets + services). The detail panel shows linked services  */
/* / incidents for an asset, and linked assets / incidents / tickets   */
/* for a service. Creates/edits/links use openRecordForm + apiSubmit; */
/* writes are platform_admin / IT only (the server enforces it).      */
/* ------------------------------------------------------------------ */
function assetsServicesPage(){
return head("Assets & services","CMDB-lite: asset inventory, service registry and the links between them. Incidents link to an asset and/or a service; linked tickets are shown in the detail panel.",(eoIsIT()?'<button class="btn btn-primary" data-action="new-asset">＋ New asset</button> <button class="btn btn-primary" data-action="new-service">＋ New service</button>':"")+'<button class="btn" data-action="export">↓ Export</button>')
+'<div class="card"><div class="card-head"><h3>Assets</h3><span>GET /api/v1/assets</span></div><div class="filters"><input class="field search-field" id="table-filter" placeholder="Search assets"></div><div class="table-wrap"><table id="data-table"><thead><tr><th>ASSET TAG</th><th>NAME</th><th>TYPE</th><th>STATUS</th><th>OWNER</th><th>LOCATION</th><th>ACTION</th></tr></thead><tbody><tr><td colspan="7">Loading assets…</td></tr></tbody></table></div></div>'
+'<div class="card" style="margin-top:14px"><div class="card-head"><h3>Services</h3><span>GET /api/v1/services</span></div><div class="table-wrap"><table id="data-table-services"><thead><tr><th>SERVICE</th><th>CRITICALITY</th><th>OWNER</th><th>DESCRIPTION</th><th>ACTION</th></tr></thead><tbody><tr><td colspan="5">Loading services…</td></tr></tbody></table></div></div>'
+'<div class="card" style="margin-top:14px"><div class="card-head"><h3>Detail</h3><span>Linked services, assets and tickets</span></div><div id="eo-cmdb-detail"><div class="empty-note">Select View on an asset or a service to see its links and tickets.</div></div></div>';
}
async function eoEditAsset(assetId){
let a=null;
try{const r=await eoFetch("/api/v1/assets/"+encodeURIComponent(assetId));const d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load asset");a=d.asset||null;if(!a)throw new Error("Unable to load asset");}catch(e){toast(e.message||"Unable to load asset.");return;}
openRecordForm("Edit asset "+(a.asset_tag||""),[{name:"asset_tag",label:"Asset tag",required:true,value:a.asset_tag||""},{name:"name",label:"Name",required:true,value:a.name||""},{name:"type",label:"Type",type:"select",options:["server","workstation","laptop","network","printer","software","other"],value:a.type||"other"},{name:"status",label:"Status",type:"select",options:["active","inactive","retired"],value:a.status||"active"},{name:"location",label:"Location",value:a.location||""}],async v=>{await apiSubmit("/api/v1/assets/"+encodeURIComponent(assetId),"PUT",{asset_tag:v.asset_tag,name:v.name,type:v.type,status:v.status,location:v.location||""});});
}
async function eoEditService(serviceId){
let s=null;
try{const r=await eoFetch("/api/v1/services/"+encodeURIComponent(serviceId));const d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load service");s=d.service||null;if(!s)throw new Error("Unable to load service");}catch(e){toast(e.message||"Unable to load service.");return;}
openRecordForm("Edit service "+(s.name||""),[{name:"name",label:"Service name",required:true,value:s.name||""},{name:"description",label:"Description",type:"textarea",value:s.description||""},{name:"criticality",label:"Criticality",type:"select",options:["low","medium","high","critical"],value:s.criticality||"medium"}],async v=>{await apiSubmit("/api/v1/services/"+encodeURIComponent(serviceId),"PUT",{name:v.name,description:v.description||"",criticality:v.criticality});});
}
async function eoLinkAsset(assetId){
let services=[];
try{const r=await eoFetch("/api/v1/services");const d=await r.json();if(r.ok)services=d.services||[];}catch(e){}
if(!services.length){toast("Create a service first.");return;}
openRecordForm("Link asset to service",[{name:"service_name",label:"Service name (exact)",required:true}],async v=>{
const hit=services.find(s=>s.name===v.service_name.trim());
if(!hit)throw new Error("Unknown service name.");
await apiSubmit("/api/v1/asset-links","POST",{asset_id:assetId,service_id:hit.id});});
}
async function hydrateAssetsServices(){
const target=document.querySelector('#data-table tbody');
const targetS=document.querySelector('#data-table-services tbody');
const detail=document.querySelector('#eo-cmdb-detail');
const putDetail=html=>{if(detail)detail.innerHTML=html;};
if(target){
target.innerHTML='<tr><td colspan="7">Loading assets…</td></tr>';
try{
const r=await eoFetch("/api/v1/assets");const d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load assets");
const rows=(d.assets||[]).map(x=>{
let acts='<button class="btn btn-small" data-cmdb="asset-view" data-id="'+eoEsc(x.id)+'">View</button>';
if(eoIsIT())acts+=' <button class="btn btn-small" data-cmdb="asset-link" data-id="'+eoEsc(x.id)+'">Link</button> <button class="btn btn-small" data-cmdb="asset-edit" data-id="'+eoEsc(x.id)+'">Edit</button> <button class="btn btn-small" data-cmdb="asset-delete" data-id="'+eoEsc(x.id)+'">Delete</button>';
return '<tr><td>'+eoEsc(x.asset_tag)+'</td><td>'+eoEsc(x.name)+'</td><td>'+eoEsc(x.type)+'</td><td>'+eoEsc(x.status)+'</td><td>'+eoEsc(x.owner_name||"—")+'</td><td>'+eoEsc(x.location||"—")+'</td><td>'+acts+'</td></tr>';});
target.innerHTML=rows.length?rows.join(""):'<tr><td colspan="7">No assets yet. Use New asset to add the first one.</td></tr>';
}catch(e){target.innerHTML='<tr><td colspan="7">'+eoEsc(e.message)+'</td></tr>';}
}
if(targetS){
targetS.innerHTML='<tr><td colspan="5">Loading services…</td></tr>';
try{
const r=await eoFetch("/api/v1/services");const d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load services");
const rows=(d.services||[]).map(x=>{
let acts='<button class="btn btn-small" data-cmdb="service-view" data-id="'+eoEsc(x.id)+'">View</button>';
if(eoIsIT())acts+=' <button class="btn btn-small" data-cmdb="service-edit" data-id="'+eoEsc(x.id)+'">Edit</button> <button class="btn btn-small" data-cmdb="service-delete" data-id="'+eoEsc(x.id)+'">Delete</button>';
return '<tr><td>'+eoEsc(x.name)+'</td><td>'+eoEsc(x.criticality)+'</td><td>'+eoEsc(x.owner_name||"—")+'</td><td>'+eoEsc(x.description||"—")+'</td><td>'+acts+'</td></tr>';});
targetS.innerHTML=rows.length?rows.join(""):'<tr><td colspan="5">No services yet. Use New service to add the first one.</td></tr>';
}catch(e){targetS.innerHTML='<tr><td colspan="5">'+eoEsc(e.message)+'</td></tr>';}
}
document.querySelectorAll("[data-cmdb]").forEach(b=>b.addEventListener("click",async()=>{
const kind=b.dataset.cmdb,id=b.dataset.id;
if(kind==="asset-view"){
try{const r=await eoFetch("/api/v1/assets/"+encodeURIComponent(id));const d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load asset");
const a=d.asset;
putDetail('<h3 style="font-size:13px;margin:0 0 8px">'+eoEsc(a.asset_tag)+' — '+eoEsc(a.name)+'</h3>'
+eoRepRows([["Type",a.type],["Status",a.status],["Owner",a.owner_name||"—"],["Location",a.location||"—"],["Device",a.device_tag||"—"]])
+'<h3 style="font-size:12px;margin:14px 0 6px">Linked services</h3>'+((d.services||[]).length?eoRepRows(d.services.map(s=>[s.name,s.criticality])):'<div class="empty-note">No linked services yet.</div>')
+'<h3 style="font-size:12px;margin:14px 0 6px">Linked incidents</h3>'+((d.incidents||[]).length?eoRepRows(d.incidents.map(x=>[x.incident_key,(x.title||"")+" · "+(x.status||"")])):'<div class="empty-note">No incidents linked to this asset.</div>'));
}catch(e){putDetail('<div class="empty-note">'+eoEsc(e.message)+'</div>');}
return;}
if(kind==="service-view"){
try{const r=await eoFetch("/api/v1/services/"+encodeURIComponent(id));const d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load service");
const s=d.service;
putDetail('<h3 style="font-size:13px;margin:0 0 8px">'+eoEsc(s.name)+'</h3>'
+eoRepRows([["Criticality",s.criticality],["Owner",s.owner_name||"—"],["Description",s.description||"—"]])
+'<h3 style="font-size:12px;margin:14px 0 6px">Linked assets</h3>'+((d.assets||[]).length?eoRepRows(d.assets.map(a=>[a.asset_tag,a.name])):'<div class="empty-note">No linked assets yet.</div>')
+'<h3 style="font-size:12px;margin:14px 0 6px">Linked incidents</h3>'+((d.incidents||[]).length?eoRepRows(d.incidents.map(x=>[x.incident_key,(x.title||"")+" · "+(x.status||"")])):'<div class="empty-note">No incidents linked to this service.</div>')
+'<h3 style="font-size:12px;margin:14px 0 6px">Helpdesk tickets in this category</h3>'+((d.tickets_by_category||[]).length?eoRepRows(d.tickets_by_category.map(x=>[x.ticket_key,(x.subject||"")+" · "+(x.status||"")])):'<div class="empty-note">No helpdesk tickets in this category.</div>'));
}catch(e){putDetail('<div class="empty-note">'+eoEsc(e.message)+'</div>');}
return;}
if(kind==="asset-edit"){eoEditAsset(id);return;}
if(kind==="service-edit"){eoEditService(id);return;}
if(kind==="asset-link"){eoLinkAsset(id);return;}
if(kind==="asset-delete"){
openRecordForm("Delete asset "+id,[],async()=>{await apiSubmit("/api/v1/assets/"+encodeURIComponent(id),"DELETE",{});render();});
return;}
if(kind==="service-delete"){
openRecordForm("Delete service "+id,[],async()=>{await apiSubmit("/api/v1/services/"+encodeURIComponent(id),"DELETE",{});render();});
return;}
}));
}
function action(a,n,id,decision,url){
if(a==="approve"){
openRecordForm("Review access request "+n,[{name:"note",label:"Reviewer note",type:"textarea",required:false}],async values=>{
await apiSubmit("/api/v1/access-requests/"+encodeURIComponent(id)+"/decision","POST",{decision:"approved",reason:values.note||""});render();});
return;}
if(a==="review"){
openRecordForm("Review request "+n,[{name:"note",label:"Reviewer note",type:"textarea"}],async values=>{
await apiSubmit("/api/v1/access-requests/"+encodeURIComponent(id)+"/decision","POST",{decision:decision,reason:values.note||""});render();});
return;}
if(a==="revoke"){
openRecordForm("Revoke access "+n,[],async ()=>{
await apiSubmit("/api/v1/access-requests/"+encodeURIComponent(id)+"/revoke","POST",{});render();});
return;}
if(a==="save-settings"){
const get=k=>$("#setting-"+k);
const vals={organization_name:get("organization_name").value.trim(),timezone:get("timezone").value.trim(),locale:get("locale").value.trim(),support_contact:get("support_contact").value.trim(),session_timeout_minutes:Number(get("session_timeout_minutes").value),audit_retention_days:Number(get("audit_retention_days").value),meshcentral_base_url:get("meshcentral_base_url").value.trim(),meshcentral_device_group:get("meshcentral_device_group").value.trim(),meshcentral_sync_enabled:get("meshcentral_sync_enabled").checked?1:0};
(async()=>{try{
for(const k of Object.keys(vals)){await apiSubmit("/api/v1/settings","PUT",{setting_key:k,setting_value:vals[k]});}
const st=$("#settings-status");if(st)st.textContent="Settings recorded. These values change no live behaviour (policy targets only).";toast("Settings saved.");
}catch(e){const st=$("#settings-status");if(st)st.textContent=e.message;toast(e.message);}})();
return;}
if(a==="save-profile"){
const pf=$("#eo-profile-form");if(!pf)return;
const values=Object.fromEntries(new FormData(pf).entries());
apiSubmit("/api/v1/profile","POST",{display_name:values.display_name}).then(d=>{
document.querySelectorAll(".top-user b,.user-mini b").forEach(el=>el.textContent=d.display_name);toast("Profile updated.");}).catch(e=>toast(e.message));
return;}
if(a==="assign-app"){eoAssignModal(id,n);return;}
if(a==="edit-app"){eoEditApp(id);return;}
if(a==="edit-user"){eoEditUser(id);return;}
if(a==="delete-user"){eoDeleteUser(id);return;}
if(a==="launch"){
if(id){
apiSubmit("/api/v1/apps/"+encodeURIComponent(id)+"/launch","POST",{}).then(d=>{
const href=(d&&d.launch_url)||url;if(!href){toast("No application launch URL is configured.");return;}
const target=eoSsoTarget(href);if(!target){toast("A valid HTTPS launch URL is not configured.");return;}
window.open(target,"_blank","noopener,noreferrer");}).catch(e=>toast(e.message));
return;}
if(!url){toast("No application launch URL is configured.");return;}
const target=eoSsoTarget(url);if(!target){toast("A valid HTTPS launch URL is not configured.");return;}
window.open(target,"_blank","noopener,noreferrer");
return;}
if(a==="view-device"){$("#viewer-device").textContent=n;toast("Demo inventory selection only; no remote connection was made.");return;}
if(a==="connect-view"||a==="end-session"||a==="revoke-session"||a==="viewer-tool"){toast("Remote session provider is not connected. No remote action was taken.");return;}
if(a==="export"){exportVisibleTable();return;}
if(a==="new-asset"){
openRecordForm("New asset",[{name:"asset_tag",label:"Asset tag",required:true},{name:"name",label:"Asset name",required:true},{name:"type",label:"Type",type:"select",options:["server","workstation","laptop","network","printer","software","other"]},{name:"status",label:"Status",type:"select",options:["active","inactive","retired"]},{name:"location",label:"Location"}],async v=>{await apiSubmit("/api/v1/assets","POST",{asset_tag:v.asset_tag,name:v.name,type:v.type,status:v.status,location:v.location||""});});
return;}
if(a==="new-service"){
openRecordForm("New service",[{name:"name",label:"Service name",required:true},{name:"description",label:"Description",type:"textarea"},{name:"criticality",label:"Criticality",type:"select",options:["low","medium","high","critical"]}],async v=>{await apiSubmit("/api/v1/services","POST",{name:v.name,description:v.description||"",criticality:v.criticality});});
return;}
if(a==="new"){openCreateForm();return;}
if(a==="details"){toast("Detailed record view is not available for this row.");return;}
if(a==="view-all"){toast("You are viewing the available records on this page.");return;}
if(a==="date"||a==="customize"){toast("This preference control is not connected yet.");return;}
toast("This control is not available until its required integration is configured.");
}
function openCreateForm(){
const forms={
"My Requests":{title:"New access request",fields:[{name:"category",label:"Category (exact live category name)",required:true},{name:"reason",label:"Reason",type:"textarea",required:true},{name:"site",label:"Site (optional)"},{name:"duration",label:"Duration",type:"select",options:["7d","3m","1y","permanent"]}],submit:async v=>{
let path=v.category;
try{const r=await eoFetch("/api/v1/categories");const d=await r.json();const cats=d.categories||[];
const hit=cats.find(c=>c.name===v.category);if(!hit)throw new Error("Unknown category: use an exact live category name.");
const byId={};cats.forEach(c=>byId[c.id]=c);const parts=[];let cur=hit;while(cur){parts.unshift(cur.name);cur=cur.parent_id?byId[cur.parent_id]:null;}path=parts.join(" > ");}
catch(e){if(String(e.message).startsWith("Unknown category"))throw e;}
return apiSubmit("/api/v1/access-requests","POST",{category:v.category,reason:v.reason,site:v.site||"",duration:v.duration||"7d",category_path:path});}},
"Applications":{title:"Add application",fields:[{name:"name",label:"Application name",required:true},{name:"description",label:"Description",type:"textarea"},{name:"launch_url",label:"Launch URL"},{name:"sso_type",label:"SSO type",placeholder:"oidc"},{name:"logo_url",label:"Logo URL (e.g. /logos/hrms.svg)",placeholder:"/logos/hrms.svg"}],submit:async v=>apiSubmit("/api/v1/apps","POST",{name:v.name,description:v.description||"",launch_url:v.launch_url||"",sso_type:v.sso_type||"oidc",logo_url:v.logo_url||""})},
"Departments":{title:"Add department",fields:[{name:"name",label:"Department name",required:true},{name:"head_name",label:"Department head"},{name:"cost_center",label:"Cost centre"}],submit:async v=>apiSubmit("/api/v1/departments","POST",v)},
"Security Policies":{title:"Create security policy",fields:[{name:"category",label:"Category",required:true},{name:"action",label:"Policy action",type:"select",options:["allow","block","warn"]},{name:"priority",label:"Priority",type:"number",placeholder:"50"},{name:"scope",label:"Scope",placeholder:"all"},{name:"note",label:"Note",type:"textarea"}],submit:async v=>apiSubmit("/api/v1/policies","POST",{category:v.category,action:v.action,priority:Number(v.priority)||50,scope:v.scope||"all",note:v.note||""})},
"Incident Management":{title:"Log incident",fields:[{name:"title",label:"Incident title",required:true},{name:"service",label:"Affected service",required:true},{name:"priority",label:"Priority",type:"select",options:["low","medium","high","critical"]},{name:"queue",label:"Queue (optional — queue name)",placeholder:"e.g. IT Support"},{name:"description",label:"Description",type:"textarea"}],submit:async v=>apiSubmit("/api/v1/incidents","POST",v)},
"Problem Management":{title:"New problem",fields:[{name:"title",label:"Problem title",required:true},{name:"priority",label:"Priority",type:"select",options:["low","medium","high","critical"]},{name:"description",label:"Description",type:"textarea"},{name:"root_cause",label:"Root cause (if known)",type:"textarea"}],submit:async v=>apiSubmit("/api/v1/problems","POST",v)},
"Change Management":{title:"New change",fields:[{name:"title",label:"Change title",required:true},{name:"type",label:"Change type",type:"select",options:["standard","normal","emergency"]},{name:"risk",label:"Risk",type:"select",options:["low","medium","high","critical"]},{name:"description",label:"Description",type:"textarea"},{name:"implementation_plan",label:"Implementation plan",type:"textarea"},{name:"backout_plan",label:"Backout plan",type:"textarea"},{name:"scheduled_start",label:"Scheduled start (optional)"},{name:"scheduled_end",label:"Scheduled end (optional)"}],submit:async v=>apiSubmit("/api/v1/changes","POST",v)},
"User Management":{title:"Create user",fields:[{name:"email",label:"Work email",required:true,type:"email"},{name:"password",label:"Password (8+ characters)",required:true,type:"password"},{name:"display_name",label:"Employee name",required:true},{name:"department",label:"Department"},{name:"role",label:"Role",type:"select",options:["employee","manager","it_support","approver","auditor","platform_admin"]}],submit:async v=>apiSubmit("/api/v1/users","POST",{email:v.email,password:v.password,display_name:v.display_name,department:v.department||"",role:v.role})},
"Device Management":{title:"Register managed device",fields:[{name:"asset_tag",label:"Asset tag",required:true},{name:"os",label:"Operating system",required:true,placeholder:"Windows 11"},{name:"assigned_to",label:"Assigned employee email"},{name:"online_status",label:"Online status",type:"select",options:["offline","online"]},{name:"agent_version",label:"Agent version"},{name:"mesh_node_id",label:"MeshCentral node id (optional — enables the MeshCentral launch)"},{name:"remote_eligible",label:"Remote eligible",type:"select",options:["false","true"]}],submit:async v=>{
let assigned_user_id="";if(v.assigned_to){const r=await eoFetch("/api/v1/users");const d=await r.json();const hit=(d.users||[]).find(u=>u.email.toLowerCase()===v.assigned_to.trim().toLowerCase());if(!hit)throw new Error("Unknown user email for assignment.");assigned_user_id=hit.id;}
return apiSubmit("/api/v1/devices","POST",{asset_tag:v.asset_tag,os:v.os,assigned_user_id:assigned_user_id||undefined,online_status:v.online_status||"offline",agent_version:v.agent_version||"",mesh_node_id:v.mesh_node_id||undefined,remote_eligible:v.remote_eligible==="true"});}},
"IT Support":{title:"Create support ticket",fields:[{name:"subject",label:"Subject (4+ characters)",required:true,minlength:4},{name:"category",label:"Category",required:true},{name:"priority",label:"Priority",type:"select",options:["low","medium","high","critical"]},{name:"queue",label:"Queue (optional — queue name)",placeholder:"e.g. IT Support"},{name:"description",label:"Description (10+ characters)",type:"textarea",required:true,minlength:10}],submit:async v=>apiSubmit("/api/v1/helpdesk","POST",v)},
"IT Helpdesk":{title:"Create support ticket",fields:[{name:"subject",label:"Subject (4+ characters)",required:true,minlength:4},{name:"category",label:"Category",required:true},{name:"priority",label:"Priority",type:"select",options:["low","medium","high","critical"]},{name:"queue",label:"Queue (optional — queue name)",placeholder:"e.g. IT Support"},{name:"description",label:"Description (10+ characters)",type:"textarea",required:true,minlength:10}],submit:async v=>apiSubmit("/api/v1/helpdesk","POST",v)},
"Queues":{title:"Create queue",fields:[{name:"name",label:"Queue name",required:true},{name:"description",label:"Description",type:"textarea"},{name:"default_assignee_group",label:"Default assignee group (optional)"}],submit:async v=>apiSubmit("/api/v1/queues","POST",v)},
"SLA Policies":{title:"Create SLA policy",fields:[{name:"name",label:"Policy name",required:true},{name:"record_type",label:"Applies to",type:"select",options:["helpdesk_ticket","incident"]},{name:"priority",label:"Priority (blank = any priority)",type:"select",options:["","low","medium","high","critical"]},{name:"category",label:"Category (blank = any; incidents match on service)"},{name:"response_mins",label:"Response target (minutes)",type:"number",required:true,placeholder:"60"},{name:"resolution_mins",label:"Resolution target (minutes)",type:"number",required:true,placeholder:"480"},{name:"active",label:"Active",type:"select",options:["true","false"]}],submit:async v=>apiSubmit("/api/v1/sla/policies","POST",{name:v.name,record_type:v.record_type,priority:v.priority||null,category:v.category||null,response_mins:Number(v.response_mins),resolution_mins:Number(v.resolution_mins),active:v.active==="true"})},
"Knowledge Base":{title:"Create knowledge article",fields:[{name:"title",label:"Article title",required:true},{name:"slug",label:"URL slug",required:true},{name:"category",label:"Category"},{name:"visibility",label:"Visibility",type:"select",options:["draft","published"]},{name:"body",label:"Article body",type:"textarea",required:true}],submit:async v=>apiSubmit("/api/v1/knowledge","POST",v)},
"Web Access":{title:"Add website category",fields:[{name:"name",label:"Category name",required:true},{name:"parent_name",label:"Parent category name (optional)"},{name:"action",label:"Policy action",type:"select",options:["allow","block","warn"]},{name:"note",label:"Note",type:"textarea"}],submit:async v=>{
let parent_id="";if(v.parent_name){const r=await eoFetch("/api/v1/categories");const d=await r.json();const hit=(d.categories||[]).find(c=>c.name===v.parent_name.trim());if(!hit)throw new Error("Unknown parent category.");parent_id=hit.id;}
const c=await apiSubmit("/api/v1/categories","POST",{name:v.name,parent_id:parent_id||undefined,note:v.note||""});
await apiSubmit("/api/v1/policies","POST",{category:v.name,action:v.action,priority:50,scope:"all",note:""});return c;}},
"Backup & Recovery":{title:"Record backup job",fields:[{name:"workload",label:"Workload",required:true},{name:"policy_name",label:"Backup policy",required:true}],submit:async v=>apiSubmit("/api/v1/backups","POST",v)},
"Approval Workflows":{title:"Create approval workflow",fields:[{name:"name",label:"Workflow name",required:true},{name:"resource_type",label:"Resource type",required:true},{name:"stages",label:"Stages (one per line)",type:"textarea",required:true}],submit:async v=>apiSubmit("/api/v1/workflows","POST",{...v,stages:v.stages.split("\n").map(x=>x.trim()).filter(Boolean)})},
"Service Catalog":{title:"Add catalog item",fields:[{name:"name",label:"Item name",required:true},{name:"description",label:"Description",type:"textarea"},{name:"category",label:"Category",placeholder:"General"},{name:"fields",label:"Fields (one per line: key|label|type|required yes/no|options for select, comma-separated)",type:"textarea",required:true},{name:"approval_workflow_id",label:"Approval workflow id (optional, blank = none)"}],submit:async v=>apiSubmit("/api/v1/catalog","POST",{name:v.name,description:v.description||"",category:v.category||"General",form_fields:eoParseCatalogFields(v.fields),approval_workflow_id:v.approval_workflow_id||""})}
};
const key=current==="Website Activity & Category Analytics"?"Web Access":current==="Application Details"?"Applications":current==="Helpdesk Ticket Details"?"IT Support":current;
const spec=forms[key];if(!spec){toast("Nothing to create on this page.");return;}
openRecordForm(spec.title,spec.fields,spec.submit);
}
function openRecordForm(title,fields,submit){
 const d=document.createElement("div");d.className="modal-backdrop";
 const controls=fields.map(f=>{const req=f.required?"required":"";const ml=f.minlength?' minlength="'+f.minlength+'"':"";const val=f.value==null?"":String(f.value);if(f.type==="select")return '<label class="form-field"><span>'+eoEsc(f.label)+'</span><select name="'+f.name+'" '+req+'>'+f.options.map(x=>{const ov=(x&&typeof x==="object")?x.value:x,ol=(x&&typeof x==="object")?x.label:x;return '<option value="'+eoEsc(ov)+'"'+(String(ov)===val?' selected':'')+'>'+eoEsc(ol)+'</option>'}).join("")+'</select></label>';if(f.type==="textarea")return '<label class="form-field"><span>'+eoEsc(f.label)+'</span><textarea name="'+f.name+'" rows="3" '+req+ml+' placeholder="'+eoEsc(f.placeholder||"")+'">'+eoEsc(val)+'</textarea></label>';return '<label class="form-field"><span>'+eoEsc(f.label)+'</span><input name="'+f.name+'" type="'+(f.type||"text")+'" '+req+ml+' placeholder="'+eoEsc(f.placeholder||"")+'" value="'+eoEsc(val)+'"></label>'}).join("");
 d.innerHTML='<form class="modal eo-form"><h2>'+eoEsc(title)+'</h2><div class="eo-form-fields">'+controls+'</div><div class="modal-actions"><button type="button" class="btn" data-cancel>Cancel</button><button type="submit" class="btn btn-primary">Save</button></div><p class="form-error" role="alert" hidden></p></form>';
 d.addEventListener("click",e=>{if(e.target===d||e.target.closest("[data-cancel]"))d.remove()});
 const form=d.querySelector("form");form.addEventListener("submit",async e=>{e.preventDefault();const btn=form.querySelector('[type="submit"]'),error=form.querySelector(".form-error");
/* CB-019 refix (sweep v2): native minlength only constrains values the
 * user typed (dirty-value flag) — a value set programmatically (probe,
 * autofill, paste via script) passes it and the POST fires. Enforce the
 * field spec explicitly, with a field-specific message (not the generic
 * server line), before any submit. */
for(var _fi=0;_fi<fields.length;_fi++){var _f=fields[_fi];var _el=form.querySelector('[name="'+_f.name+'"]');if(!_el)continue;var _v=(_el.value||"");var _lbl=String(_f.label||_f.name).replace(/\s*\(.*?\)\s*$/,"");if(_f.required&&!_v.trim()){error.textContent=_lbl+" is required.";error.hidden=false;_el.focus();return;}if(_f.minlength&&_v.length&&_v.length<_f.minlength){error.textContent=_lbl+" must be at least "+_f.minlength+" characters.";error.hidden=false;_el.focus();return;}}
btn.disabled=true;btn.textContent="Saving…";error.hidden=true;const values=Object.fromEntries(new FormData(form).entries());try{await submit(values);d.remove();toast("Saved successfully.");render()}catch(err){error.textContent=err.message||"Could not save this record.";error.hidden=false;btn.disabled=false;btn.textContent="Save"}});
 document.body.append(d);const first=form.querySelector("input,select,textarea");if(first)first.focus()
}
async function apiSubmit(url,method,body){
const r=await eoFetch(url,{method,headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
let data={};try{data=await r.json();}catch(e){}
if(!r.ok)throw new Error(data.error||"Request failed ("+r.status+").");
return data;
}
function modal(t,m,ok){const d=document.createElement("div");d.className="modal-backdrop";d.innerHTML='<div class="modal"><h2>'+eoEsc(t)+'</h2><p>'+eoEsc(m)+'</p><div class="modal-actions"><button class="btn" data-close>Close</button></div></div>';d.addEventListener("click",e=>{if(e.target===d||e.target.closest("[data-close]"))d.remove()});document.body.append(d)}
/* T3-001 (sweep v2, HB-010 pattern): styled in-app confirm for deletes —
 * Esc / backdrop / Cancel cancel; resolves true only on the confirm
 * button. Replaces native window.confirm() for ITSM record deletes. */
function eoConfirm(title,msg,okLabel){return new Promise(function(resolve){var d=document.createElement("div");d.className="modal-backdrop";d.innerHTML='<div class="modal" role="dialog" aria-modal="true"><h2>'+eoEsc(title)+'</h2><p>'+eoEsc(msg)+'</p><div class="modal-actions"><button type="button" class="btn" data-cancel>Cancel</button><button type="button" class="btn btn-primary" data-ok>'+eoEsc(okLabel||"Delete")+'</button></div></div>';var done=function(v){try{document.removeEventListener("keydown",onKey,true);}catch(e){}d.remove();resolve(v);};var onKey=function(e){if(e.key==="Escape"){e.stopPropagation();done(false);}};document.addEventListener("keydown",onKey,true);d.addEventListener("click",function(e){if(e.target===d)done(false);else if(e.target.closest("[data-cancel]"))done(false);else if(e.target.closest("[data-ok]"))done(true);});document.body.append(d);var ok=d.querySelector("[data-ok]");if(ok)ok.focus();});}
/* THEME-UNI (2026-11-17): theme preference is versioned under
 * "eo-theme-v2". Browsers holding the pre-deploy "eo-theme"=dark would
 * otherwise land on dark forever; only an explicit toggle after this
 * deploy (which writes v2, mirrored to the old key for HRMS) makes dark
 * stick. A fresh sign-in lands on light, the server default. */
/* T1-003 (sweep v2, regression of HB-017): the ?theme= URL parameter is
 * the authority on load — the old init read only localStorage, so a
 * ?theme=dark deep-link rendered light. The toggle also syncs the param
 * into the URL (preserving ?page= etc.) so a reload keeps the theme. */
function eoThemeFromUrl(){try{var t=new URLSearchParams(location.search).get("theme");return t==="dark"||t==="light"?t:null;}catch(e){return null;}}
function eoApplyTheme(dark){document.documentElement.dataset.theme=dark?"dark":"light";document.body.dataset.theme=dark?"dark":"light";try{localStorage.setItem("eo-theme-v2",dark?"dark":"light");localStorage.setItem("eo-theme",dark?"dark":"light");}catch(e){}const _t=$("#theme-toggle");if(_t)_t.textContent=dark?"☀":"☾";try{var u=new URLSearchParams(location.search);var want=dark?"dark":"light";if(u.get("theme")!==want){u.set("theme",want);var q=u.toString();history.replaceState(null,"",location.pathname+(q?"?"+q:"")+location.hash);}}catch(e){}}
$("#theme-toggle").onclick=()=>eoApplyTheme(document.documentElement.dataset.theme!=="dark");
(function(){var t=eoThemeFromUrl();eoApplyTheme(t?t==="dark":localStorage.getItem("eo-theme-v2")==="dark");})();
const _ah=$("#apps-home");if(_ah)_ah.onclick=()=>go("My Apps");
const _hc=$("#help-centre");if(_hc)_hc.onclick=()=>go("Knowledge Base");
const _bh=$("#brand-home");if(_bh)_bh.onclick=()=>go("My Apps");
$("#notifications").onclick=()=>go("Notifications");
$("#global-search").addEventListener("keydown",e=>{if(e.key==="Enter"&&e.target.value.trim()){const q=e.target.value.trim();go("Global Search");requestAnimationFrame(()=>{const field=$("#eo-global-query");if(field){field.value=q;runGlobalSearch()}})}});
document.addEventListener("keydown",e=>{if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==="k"){e.preventDefault();$("#global-search").focus()}});
/* T1-004: profile-chip clicks, delegated on document at boot so the chip
 * works from the first click — before /api/v1/me resolves and even if the
 * header DOM is rebuilt. Chevron / sidebar icon open the account menu;
 * anywhere else on the chip opens Employee Profile. */
function eoWireProfileChip(){
  document.addEventListener("click",function(e){
    try{
      var t=e.target;if(!t||!t.closest)return;
      var ch=t.closest(".top-user .chevron,.user-mini .icon-btn");
      if(ch){e.stopPropagation();eoToggleUserMenu(ch);return;}
      var chip=t.closest(".top-user,.user-mini");
      if(chip)go("Employee Profile");
    }catch(_){}
  });
  try{
    var tu=document.querySelector(".top-user");if(tu){tu.style.cursor="pointer";tu.title="Open your profile";}
    var um=document.querySelector(".user-mini");if(um){um.style.cursor="pointer";um.title="Open your profile";}
  }catch(_){}
}
eoWireProfileChip();
nav();render();loadShellProfile();