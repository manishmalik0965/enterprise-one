function eoEsc(v){return String(v==null?'':v).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function eoAction(label,action,id,decision){return '<button class="btn btn-small" data-action="'+action+'" data-id="'+eoEsc(id)+'" data-decision="'+(decision||'')+'">'+label+'</button>'}
// I1 (2026-11-15): ticketing core — the lifecycle state machine shared by
// incidents + helpdesk tickets (mirrors the server-side map in app.py),
// the change transitions, and the problem statuses. Row buttons only ever
// offer the transitions that are legal from the record's current status.
const EO_I1_TRANSITIONS={"new":["open","in_progress"],"open":["in_progress","on_hold"],"in_progress":["on_hold","resolved"],"on_hold":["in_progress","resolved"],"resolved":["closed","open"],"closed":["open"]};
const EO_I1_CHANGE_TRANSITIONS={"draft":["pending_approval"],"pending_approval":["draft"],"approved":["scheduled","implementing"],"scheduled":["implementing","approved"],"implementing":["implemented","failed"],"implemented":["closed","failed"],"failed":["draft","closed"],"closed":[]};
const EO_I1_PROBLEM_STATUSES=["new","investigating","known_error","resolved","closed"];
function eoI1StatusLabel(from,to){if(to==="open")return from==="new"?"Open":"Reopen";if(to==="in_progress")return from==="on_hold"?"Resume":"Start";if(to==="on_hold")return "Hold";if(to==="resolved")return "Resolve";if(to==="closed")return "Close";return to;}
function eoI1DetailsButton(rtype,id){return '<button class="btn btn-small" data-action="details" data-id="'+eoEsc(id)+'" data-rtype="'+rtype+'">Details</button>';}
function eoI1TransitionButtons(kind,x){
if(!eoIsIT())return eoI1DetailsButton(kind==='incident'?'incident':'helpdesk_ticket',x.id)+' Read only';
const actionName=kind==='incident'?'incident-status':'ticket-status';
const rtype=kind==='incident'?'incident':'helpdesk_ticket';
const nexts=(EO_I1_TRANSITIONS[x.status]||[]).map(s=>eoAction(eoI1StatusLabel(x.status,s),actionName,x.id,s)).join(' ');
return eoI1DetailsButton(rtype,x.id)+(nexts?' '+nexts:'');
}

/* Task A (2026-11-17): Device Management rows are AD computers. Start-remote
   needs an enrolled E1 device row; anything else says "Agent not installed".
   MeshCentral links are shown only when the device carries a node id. */
function eoRemoteComputerActions(x){
if(!x||!x.enrolled)return 'Agent not installed';
const acts=[];
if(eoIsIT())acts.push(eoAction('Start remote','launch-remote',x.device_id,''));
if(x.mesh_launch_url)acts.push('<a class="btn btn-small" href="'+eoEsc(x.mesh_launch_url)+'" target="_blank" rel="noopener noreferrer">MeshCentral ↗</a>');
return acts.length?'<span>'+acts.join(' ')+'</span>':'—';
}
async function hydrateEnterprisePage(){
const target=document.querySelector('#data-table tbody');if(!target)return;
if(current==='Web Access'||current==='Website Activity & Category Analytics'){
target.innerHTML='<tr><td colspan="5">Loading categories…</td></tr>';
try{
const rc=await eoFetch('/api/v1/categories');const dc=await rc.json();if(!rc.ok)throw new Error(dc.error||'Unable to load categories');
const rp=await eoFetch('/api/v1/policies');const dp=await rp.json();if(!rp.ok)throw new Error(dp.error||'Unable to load policies');
const cats=dc.categories||[],pols=dp.policies||[];
const byId={};cats.forEach(c=>byId[c.id]=c);
const rows=[];
const pushCat=(c,indent)=>{const pol=pols.find(p=>p.category===c.name);
rows.push([indent+eoEsc(c.name),eoEsc(c.parent_name||'—'),eoEsc(pol?pol.action:'—'),eoEsc(c.note||'—'),(eoIsPA()&&!pol)?'<button class="btn btn-small" data-action="web-policy" data-category="'+eoEsc(c.name)+'">Add policy</button>':'—']);};
cats.filter(c=>!c.parent_id).forEach(c=>{pushCat(c,'');cats.filter(k=>k.parent_id===c.id).forEach(k=>pushCat(k,'↳ '));});
cats.filter(c=>c.parent_id&&!byId[c.parent_id]).forEach(c=>pushCat(c,''));
if(!rows.length){target.innerHTML='<tr><td colspan="5">No live records yet.</td></tr>';return;}
target.innerHTML=rows.map(row=>'<tr>'+row.map(v=>'<td>'+((String(v).startsWith('<button')||String(v).startsWith('<span'))?v:eoEsc(v))+'</td>').join('')+'</tr>').join('');
target.querySelectorAll('[data-action="web-policy"]').forEach(b=>b.addEventListener('click',()=>{
openRecordForm('Add policy for '+b.dataset.category,[{name:'action',label:'Policy action',type:'select',options:['allow','block','warn']}],async values=>{await apiSubmit('/api/v1/policies','POST',{category:b.dataset.category,action:values.action,priority:50,scope:'all',note:''});render();});}));
}catch(e){target.innerHTML='<tr><td colspan="5">'+eoEsc(e.message||'Live data could not be loaded. Refresh and try again.')+'</td></tr>';}
return;}
if(current==='Integrations'){
target.innerHTML='<tr><td colspan="5">Loading integrations…</td></tr>';
try{
const r=await eoFetch('/api/v1/integrations/health');const d=await r.json();if(!r.ok)throw new Error(d.error||'Unable to load integrations');
const rows=(d.integrations||[]).map(x=>[x.name||x.id,x.id,x.status,x.detail||'','—']);
if(!rows.length){target.innerHTML='<tr><td colspan="5">No live records yet.</td></tr>';return;}
target.innerHTML=rows.map(row=>'<tr>'+row.map(v=>'<td>'+eoEsc(v)+'</td>').join('')+'</tr>').join('');
}catch(e){target.innerHTML='<tr><td colspan="5">'+eoEsc(e.message||'Live data could not be loaded. Refresh and try again.')+'</td></tr>';}
return;}
const endpoints={'My Requests':'/api/v1/access-requests','Access Requests':'/api/v1/access-requests','Applications':'/api/v1/apps','Application Details':'/api/v1/apps','Departments':'/api/v1/departments','Security Policies':'/api/v1/policies','Incident Management':'/api/v1/incidents','Queues':'/api/v1/queues','Problem Management':'/api/v1/problems','Change Management':'/api/v1/changes','Audit Logs & Activity':'/api/v1/audit-events','User Management':'/api/v1/users','Device Management':'/api/v1/ad/computers','IT Support':'/api/v1/helpdesk','Helpdesk Ticket Details':'/api/v1/helpdesk','IT Helpdesk':'/api/v1/helpdesk','Notifications':'/api/v1/notifications','Knowledge Base':'/api/v1/knowledge','Backup & Recovery':'/api/v1/backups','Approval Workflows':'/api/v1/workflows'};
const endpoint=endpoints[current];if(!endpoint)return;
const _cs=current==='IT Helpdesk'?10:9;
target.innerHTML='<tr><td colspan="'+_cs+'">Loading live records…</td></tr>';
try{
const response=await eoFetch(endpoint);const data=await response.json();
if(!response.ok){target.innerHTML='<tr><td colspan="'+_cs+'">'+eoEsc(data.error||'You do not have permission to view this data.')+'</td></tr>';return;}
if((current==='IT Support'||current==='Helpdesk Ticket Details'||current==='IT Helpdesk'||current==='Incident Management')&&eoIsIT()){await eoLoadQueueLookups();}
let rows=[];
let userMap={};
if(current==='Access Requests'&&eoIsPA()){
try{const ur=await eoFetch('/api/v1/users');const ud=await ur.json();if(ur.ok)(ud.users||[]).forEach(u=>userMap[u.id]=u.email);}catch(e){}}
let appCounts={};
if((current==='Applications'||current==='Application Details')&&eoIsIT()){
try{const apps=data.apps||[];const det=await Promise.all(apps.map(async a=>{try{const rr=await eoFetch('/api/v1/apps/'+encodeURIComponent(a.id));const dd=await rr.json();return [a.id,rr.ok&&dd.app?(dd.app.assigned_user_ids||[]).length:null];}catch(e){return [a.id,null];}}));det.forEach(([id,n])=>appCounts[id]=n);}catch(e){}}
if(current==='My Requests')rows=(data.requests||[]).map(x=>[eoShortId(x.id),x.category_path||x.category,'Web category',(x.created_at||'').slice(0,10),x.state,x.decision_reason||'Awaiting review']);
if(current==='Access Requests')rows=(data.requests||[]).map(x=>{
let acts='—';
if(eoCanApprove()){
if(x.state==='pending_approval'||x.state==='submitted')acts=eoAction('Approve','review',x.id,'approved')+' '+eoAction('Reject','review',x.id,'rejected');
else if(x.state==='active')acts=eoAction('Revoke','revoke',x.id,'');}
return [eoShortId(x.id),userMap[x.requester_id]||x.requester_id,x.category_path||x.category,'Web category',(x.created_at||'').slice(0,10),x.state,acts];});
if(current==='Applications'||current==='Application Details')rows=(data.apps||[]).map(x=>[x.name,x.sso_type,x.description||'',x.status,(appCounts[x.id]==null?'—':appCounts[x.id]+' assigned'),eoIsPA()?(eoAction('Edit','edit-app',x.id,'')+' '+eoAction(x.status==='active'?'Disable':'Enable','application-status',x.id,x.status==='active'?'suspended':'active')+' '+eoAction('Assign','assign-app',x.id,'')):'—']);
if(current==='Departments')rows=(data.departments||[]).map(x=>[x.name,x.head_name,x.employee_count,'—',x.cost_center,x.status,eoIsPA()?eoAction(x.status==='active'?'Disable':'Enable','department-status',x.id,x.status==='active'?'disabled':'active'):'—']);
if(current==='Security Policies')rows=(data.policies||[]).map(x=>[eoShortId(x.id),x.category,x.action,x.priority,x.status,eoDate(x.created_at),'—']);
if(current==='Incident Management'||current==='Problem Management'){await eoLoadOwnerNames();}
if(current==='Incident Management')rows=(data.incidents||[]).map(x=>[x.incident_key,x.title,x.service,eoOwnerName(x.owner),x.priority,x.status,eoSlaBadge(x),eoI1TransitionButtons('incident',x)+(eoIsIT()?' '+eoAssignSelect('incidents',x.id,x.assigned_to||'')+' '+eoAction('Escalate','incident-escalate',x.id,''):'')+' '+eoAction('Details','record-details',x.id,'incident')]);
if(current==='Problem Management')rows=(data.problems||[]).map(x=>[x.problem_key,x.title,x.priority,x.status,eoOwnerName(x.owner),eoDate(x.updated_at),eoI1DetailsButton('problem',x.id)]);
if(current==='Change Management')rows=(data.changes||[]).map(x=>{let acts=eoI1DetailsButton('change',x.id);if(x.status==='pending_approval'&&eoIsIT())acts+=' '+eoAction('Approve','change-decision',x.id,'approved')+' '+eoAction('Reject','change-decision',x.id,'rejected');return [x.change_key,x.title,x.type,x.risk,x.status,eoDate(x.updated_at),acts];});
if(current==='Queues')rows=(data.queues||[]).map(x=>[x.name,x.description||'—',x.member_count,x.open_tickets,x.open_incidents,eoIsIT()?eoAction(eoIsPA()?'Manage':'View','queue-manage',x.id,''):'Read only']);
if(current==='Audit Logs & Activity')rows=(data.events||[]).map(x=>[eoDateTime(x.event_time),x.actor_id,x.action,x.target_type,x.target_id,x.result]);
if(current==='User Management')rows=(data.users||[]).filter(x=>x.email).map(x=>[x.display_name,x.email,x.department,x.role,x.status,x.directory_id||'—',eoIsPA()?eoAction('Edit','edit-user',x.id,'')+' '+eoAction('Delete','delete-user',x.id,''):'—']);
if(current==='Device Management')rows=(data.computers||[]).map(x=>[x.name,x.ou||'—',x.last_sync?eoDateTime(x.last_sync):'—',x.agent_status+(x.agent_version?' ('+x.agent_version+')':''),x.mesh_node_id?'Linked':'—',eoRemoteComputerActions(x)]);
if(current==='IT Support'||current==='Helpdesk Ticket Details'||current==='IT Helpdesk')rows=(data.tickets||[]).map(x=>{const _r=[x.ticket_key,x.subject,x.requester_email,x.category,x.priority,x.status,x.assigned_name||x.assigned_to||'—',eoSlaBadge(x)];if(current==='IT Helpdesk')_r.push(eoHdAge(x));_r.push(eoI1TransitionButtons('ticket',x)+(eoIsIT()?' '+eoAssignSelect('helpdesk',x.id,x.assigned_to||'')+' '+eoAction('Escalate','ticket-escalate',x.id,''):'')+' '+eoAction('Details','record-details',x.id,'helpdesk_ticket'));return _r;});
if(current==='Notifications')rows=(data.notifications||[]).map(x=>[eoDateTime(x.created_at),x.title,x.body,x.category,x.read_at?'Read':'Unread',(eoIsAuditor()||x.read_at)?'—':eoAction('Mark read','notification-read',x.id,'read')]);
if(current==='Knowledge Base')rows=(data.articles||[]).map(x=>[x.title,x.slug,x.category,x.visibility,eoDate(x.updated_at),(eoIsPA()?eoAction(x.visibility==='published'?'Unpublish':'Publish','article-visibility',x.id,x.visibility==='published'?'draft':'published')+' ':'')+eoAction('Details','record-details',x.id,'knowledge_article')]);
if(current==='Backup & Recovery')rows=(data.jobs||[]).map(x=>[x.workload,x.policy_name,x.status,x.started_at?eoDateTime(x.started_at):'—',x.completed_at?eoDateTime(x.completed_at):'—',x.recovery_point||'—',eoIsPA()?eoAction('Set scheduled','backup-status',x.id,'scheduled')+' '+eoAction('Set failed','backup-status',x.id,'failed'):'—']);
if(current==='Approval Workflows')rows=(data.workflows||[]).map(x=>{let stages='';try{stages=(JSON.parse(x.stages_json||'[]')||[]).join(' → ');}catch(e){stages='';}return [x.name,x.resource_type,stages,x.enabled?'Enabled':'Disabled',eoDate(x.updated_at),eoIsPA()?eoAction(x.enabled?'Disable':'Enable','workflow-enabled',x.id,String(!x.enabled)):'Read only'];});
if(!rows.length){target.innerHTML='<tr><td colspan="'+_cs+'">No live records yet. Use the available create action to add the first record.</td></tr>';return;}
target.innerHTML=rows.map(row=>'<tr>'+row.map(v=>'<td>'+((String(v).startsWith('<button')||String(v).startsWith('<span'))?v:eoEsc(v))+'</td>').join('')+'</tr>').join('');
target.querySelectorAll('[data-action]').forEach(b=>b.addEventListener('click',async()=>{
const a=b.dataset.action,id=b.dataset.id,value=b.dataset.decision;if(!id)return;
if(a==='review'){openRecordForm('Review access request '+id,[{name:'note',label:'Reviewer note',type:'textarea'}],async values=>{await apiSubmit('/api/v1/access-requests/'+encodeURIComponent(id)+'/decision','POST',{decision:value,reason:values.note||''});});return;}
if(a==='revoke'){openRecordForm('Revoke access '+id,[],async ()=>{await apiSubmit('/api/v1/access-requests/'+encodeURIComponent(id)+'/revoke','POST',{});});return;}
if(a==='assign-app'){eoAssignModal(id,id);return;}
if(a==='edit-app'){eoEditApp(id);return;}
if(a==='edit-user'){eoEditUser(id);return;}
if(a==='details'){eoOpenDetail(b.dataset.rtype||'incident',id);return;}
if(a==='change-decision'){openRecordForm((value==='approved'?'Approve change ':'Reject change ')+id,[{name:'note',label:'Decision reason',type:'textarea',required:true}],async values=>{await apiSubmit('/api/v1/changes/'+encodeURIComponent(id)+'/decision','POST',{decision:value,reason:values.note||''});});return;}
if(a==='queue-manage'){eoQueueDetailId=id;eoQueueDetail(id);return;}
if(a==='ticket-escalate'||a==='incident-escalate'){eoEscalateModal(a==='ticket-escalate'?'helpdesk':'incidents',id);return;}
if(a==='record-details'){eoRecordDetail(value,id);return;}
if(a==='launch-remote'){openRecordForm('Start remote session '+id,[{name:'confirm_password',label:'Confirm your password (step-up)',type:'password',required:true},{name:'mode',label:'Mode',type:'select',options:['view','control']}],async values=>{try{const d=await apiSubmit('/api/v1/devices/'+encodeURIComponent(id)+'/remote-sessions','POST',{confirm_password:values.confirm_password,mode:values.mode||'view'});const s=(d&&d.session)||{};if(s.launch_url){window.open(s.launch_url,'_blank','noopener,noreferrer');toast('Remote session started — MeshCentral launch opened in a new tab. Ticket expires '+s.expires_at+'.');}else{toast('Remote session started (agent relay). Ticket expires '+s.expires_at+'.');}}catch(e){toast(e.message||'Remote session failed.');}});return;}
if(a==='delete-user'){eoDeleteUser(id);return;}
let url=null,payload=null;
if(a==='application-status'){url='/api/v1/apps/'+encodeURIComponent(id);payload={status:value};}
else if(a==='department-status'){url='/api/v1/departments/'+encodeURIComponent(id);payload={status:value};}
else if(a==='incident-status'){url='/api/v1/incidents/'+encodeURIComponent(id);payload={status:value};}
else if(a==='ticket-status'){url='/api/v1/helpdesk/'+encodeURIComponent(id);payload={status:value};}
else if(a==='notification-read'){url='/api/v1/notifications/'+encodeURIComponent(id);payload={};}
else if(a==='article-visibility'){url='/api/v1/knowledge/'+encodeURIComponent(id);payload={visibility:value};}
else if(a==='backup-status'){url='/api/v1/backups/'+encodeURIComponent(id);payload={status:value};}
else if(a==='workflow-enabled'){url='/api/v1/workflows/'+encodeURIComponent(id);payload={enabled:value==='true'};}
else return;
b.disabled=true;
try{await apiSubmit(url,'PUT',payload);toast('Record updated.');hydrateEnterprisePage();}
catch(e){toast(e.message||'Update failed.');b.disabled=false;}
}));
// I2 (2026-11-15): assignee pickers on ticket/incident rows (the audit
// §7 finding: row buttons used to send {status} only).
target.querySelectorAll('select[data-assign-id]').forEach(s=>s.addEventListener('change',async()=>{
const kind=s.dataset.assignKind,id=s.dataset.assignId,val=s.value;s.disabled=true;
try{if(val)await apiSubmit('/api/v1/'+kind+'/'+encodeURIComponent(id)+'/assign','POST',{user_id:val});else await apiSubmit('/api/v1/'+kind+'/'+encodeURIComponent(id)+'/unassign','POST',{});toast('Assignment updated.');hydrateEnterprisePage();}
catch(e){toast(e.message||'Assignment failed.');s.disabled=false;}
}));
if(current==='IT Helpdesk'&&(eoHdTickets.length||eoHdFilter!=='all'))await eoHdLoadTickets();
}catch(e){target.innerHTML='<tr><td colspan="'+_cs+'">Live data could not be loaded. Refresh and try again.</td></tr>';}
}
function lifecyclePage(){return head("Onboarding & offboarding","Employee lifecycle automation requires an HR source and connected identity/device provisioning providers.")+'<div class="notice"><strong>Not connected:</strong> No joiner, mover or leaver records are being loaded. This screen will become operational when an approved HR system is connected and lifecycle tasks are configured.</div><div class="grid section-grid"><div class="card"><h3>Joiner workflow</h3><p class="muted">Create an employee profile, assign a manager, provision approved applications and enroll a managed device.</p><span class="pill info">Workflow design only</span></div><div class="card"><h3>Leaver workflow</h3><p class="muted">Disable identity, revoke sessions, remove assignments, recover assets and preserve required audit evidence.</p><span class="pill info">Workflow design only</span></div></div>'}
function workflowPage(){const admin=eoIsPA();return head("Approval workflows","Maintain approval workflow definitions and enablement metadata. This does not automatically provision external access.",(admin?'<button class="btn btn-primary" data-action="new">＋ Create workflow</button>':"")+'<button class="btn" data-action="export">↓ Export</button>')+'<div class="notice" style="margin-bottom:14px">Workflow definitions are stored in the portal. Automatic manager routing, external provisioning and notifications are not active until those services are integrated.</div><div class="card"><div class="table-wrap"><table id="data-table"><thead><tr><th>WORKFLOW</th><th>RESOURCE TYPE</th><th>STAGES</th><th>STATE</th><th>UPDATED</th><th>ACTION</th></tr></thead><tbody><tr><td colspan="6">Loading workflows…</td></tr></tbody></table></div></div>'}
function auditPage(){return head("Audit logs & activity","Review actual administrative and workflow audit events. Events are written by portal API actions.",'<button class="btn" data-action="export">↓ Export logs</button>')+'<div class="card"><div class="filters"><input class="field search-field" id="table-filter" placeholder="Search actor, event or target"></div><div class="table-wrap"><table id="data-table"><thead><tr><th>TIMESTAMP</th><th>ACTOR</th><th>EVENT</th><th>TARGET</th><th>TARGET ID</th><th>RESULT</th></tr></thead><tbody><tr><td colspan="6">Loading audit events…</td></tr></tbody></table></div></div>'}
function incidentPage(){return head("Incident management","Record and track IT incidents. Status changes are audited; external alerting and monitoring feeds are not connected.",(!eoIsAuditor()?'<button class="btn btn-primary" data-action="new">＋ Log incident</button>':"")+'<button class="btn" data-action="export">↓ Export</button>')+'<div class="card"><div class="filters"><input class="field search-field" id="table-filter" placeholder="Search incident or service"></div><div class="table-wrap"><table id="data-table"><thead><tr><th>INCIDENT</th><th>SUMMARY</th><th>SERVICE</th><th>OWNER</th><th>PRIORITY</th><th>STATUS</th><th>SLA</th><th>ACTION</th></tr></thead><tbody><tr><td colspan="8">Loading incidents…</td></tr></tbody></table></div></div>'}
function problemPage(){return head("Problem management","Investigate the root cause of recurring incidents. A problem links to the incidents it explains; record the root cause and the workaround.",(!eoIsAuditor()?'<button class="btn btn-primary" data-action="new">＋ New problem</button>':"")+'<button class="btn" data-action="export">↓ Export</button>')+'<div class="card"><div class="filters"><input class="field search-field" id="table-filter" placeholder="Search problem or title"></div><div class="table-wrap"><table id="data-table"><thead><tr><th>PROBLEM</th><th>TITLE</th><th>PRIORITY</th><th>STATUS</th><th>OWNER</th><th>UPDATED</th><th>ACTION</th></tr></thead><tbody><tr><td colspan="7">Loading problems…</td></tr></tbody></table></div></div>'}
function changePage(){return head("Change management","Plan and approve changes with risk, implementation and backout plans. Standard, normal and emergency types; a normal change needs approval before it can be scheduled.",(!eoIsAuditor()?'<button class="btn btn-primary" data-action="new">＋ New change</button>':"")+'<button class="btn" data-action="export">↓ Export</button>')+'<div class="card"><div class="filters"><input class="field search-field" id="table-filter" placeholder="Search change or title"></div><div class="table-wrap"><table id="data-table"><thead><tr><th>CHANGE</th><th>TITLE</th><th>TYPE</th><th>RISK</th><th>STATUS</th><th>UPDATED</th><th>ACTION</th></tr></thead><tbody><tr><td colspan="7">Loading changes…</td></tr></tbody></table></div></div>'}
// I2 (2026-11-15): queues. Queues are the assignment groups: a ticket
// or incident belongs to one queue + one assignee. The detail view
// below (members, assign rules, escalation rules, tickets in the queue)
// renders into #eo-queue-detail; eoQueueDetailId survives render() so
// the detail restores after a modal save re-renders the page.
var eoQueueDetailId="";
var eoQueueUsers=[];
var eoQueueList=[];
/* T3-004 (sweep v2): incident/problem owner is stored as a user id
 * (the convert flow stamps the requester id) but the list rendered it
 * verbatim — a bare UUID. Resolve id -> display name via the same
 * /api/v1/assignable-users lookup the assign/set-owner flows already
 * use. Free-text owners (v1 CB-019) pass through unchanged; an
 * unresolvable id falls back to the raw value, never blank. */
let eoOwnerNames={};
async function eoLoadOwnerNames(){try{if(Object.keys(eoOwnerNames).length)return;const r=await eoFetch('/api/v1/assignable-users');const d=await r.json();if(r.ok)(d.users||[]).forEach(u=>{if(u.id)eoOwnerNames[u.id]=u.display_name||u.email||u.id;});}catch(e){}}
function eoOwnerName(v){if(!v)return '—';return eoOwnerNames[v]||v;}
async function eoLoadQueueLookups(){
try{const r=await eoFetch('/api/v1/assignable-users');const d=await r.json();if(r.ok)eoQueueUsers=d.users||[];}catch(e){}
try{const r=await eoFetch('/api/v1/queues');const d=await r.json();if(r.ok)eoQueueList=d.queues||[];}catch(e){}
}
function eoQueueOptions(){return eoQueueList.map(q=>({value:q.id,label:q.name}));}
function eoUserOptions(){return eoQueueUsers.map(u=>({value:u.id,label:(u.display_name||u.email)+' ('+u.email+')'}));}
function eoAssignSelect(kind,id,current){
return '<select data-assign-kind="'+kind+'" data-assign-id="'+eoEsc(id)+'">'+'<option value="">Unassigned</option>'+eoQueueUsers.map(u=>'<option value="'+eoEsc(u.id)+'"'+(u.id===current?' selected':'')+'>'+eoEsc(u.display_name||u.email)+'</option>').join('')+'</select>';
}
function queuesPage(){return head("Queues","Team queues for tickets and incidents. Work sits in a queue, not only on a named person; auto-assignment rules route new work to queue members.",(eoIsPA()?'<button class="btn btn-primary" data-action="new">＋ New queue</button>':"")+'<button class="btn" data-action="export">↓ Export</button>')+'<div class="card"><div class="table-wrap"><table id="data-table"><thead><tr><th>QUEUE</th><th>DESCRIPTION</th><th>MEMBERS</th><th>OPEN TICKETS</th><th>OPEN INCIDENTS</th><th>ACTION</th></tr></thead><tbody><tr><td colspan="6">Loading queues…</td></tr></tbody></table></div></div><div id="eo-queue-detail"></div>';}
async function eoEscalateModal(kind,id){
if(!eoQueueList.length&&!eoQueueUsers.length)await eoLoadQueueLookups();
openRecordForm('Escalate '+(kind==='helpdesk'?'ticket':'incident')+' '+id,[
{name:'queue_id',label:'Escalate to queue',type:'select',options:[{value:'',label:'— keep current queue —'}].concat(eoQueueOptions())},
{name:'to_user_id',label:'Escalate to user',type:'select',options:[{value:'',label:'— keep current assignee —'}].concat(eoUserOptions())},
{name:'to_priority',label:'Raise priority to',type:'select',options:['','low','medium','high','critical']},
{name:'reason',label:'Reason',type:'textarea'}
],async v=>{
const body={};
if(v.queue_id)body.queue_id=v.queue_id;
if(v.to_user_id)body.to_user_id=v.to_user_id;
if(v.to_priority)body.to_priority=v.to_priority;
if(v.reason)body.reason=v.reason;
await apiSubmit('/api/v1/'+kind+'/'+encodeURIComponent(id)+'/escalate','POST',body);
});
}
async function eoQueueDetail(queueId){
const box=document.querySelector('#eo-queue-detail');if(!box)return;
eoQueueDetailId=queueId;
box.innerHTML='<div class="card"><p class="muted">Loading queue…</p></div>';
try{
const qr=await eoFetch('/api/v1/queues/'+encodeURIComponent(queueId));const qd=await qr.json();if(!qr.ok)throw new Error(qd.error||'Queue could not be loaded');
const tr=await eoFetch('/api/v1/queues/'+encodeURIComponent(queueId)+'/tickets');const td=await tr.json();if(!tr.ok)throw new Error(td.error||'Queue tickets could not be loaded');
const ar=await eoFetch('/api/v1/assign-rules?queue_id='+encodeURIComponent(queueId));const ad=await ar.json();
const er=await eoFetch('/api/v1/escalation-rules?queue_id='+encodeURIComponent(queueId));const ed=await er.json();
await eoLoadQueueLookups();
const qv=qd.queue,members=qv.members||[],rules=ad.rules||[],erules=ed.rules||[],tickets=td.tickets||[],incidents=td.incidents||[];
const memberRows=members.map(m=>'<tr><td>'+eoEsc(m.display_name||m.email||m.user_id)+'</td><td>'+eoEsc(m.email||'—')+'</td><td>'+eoEsc(m.role||'—')+'</td><td>'+eoEsc(m.member_role||'member')+'</td><td>'+(eoIsPA()?'<button class="btn btn-small" data-qaction="remove-member" data-user="'+eoEsc(m.user_id)+'">Remove</button>':'—')+'</td></tr>').join('')||'<tr><td colspan="5">No members yet. Add IT support or platform admin users.</td></tr>';
const ruleRows=rules.map(r=>'<tr><td>'+eoEsc(r.match_category||'any')+'</td><td>'+eoEsc(r.match_priority||'any')+'</td><td>'+eoEsc(r.strategy)+'</td><td>'+eoEsc((eoQueueUsers.find(u=>u.id===r.target_user_id)||{}).display_name||r.target_user_id||'—')+'</td><td>'+(r.active?'Active':'Disabled')+'</td><td>'+(eoIsPA()?'<button class="btn btn-small" data-qaction="delete-assign-rule" data-id="'+eoEsc(r.id)+'">Delete</button>':'—')+'</td></tr>').join('')||'<tr><td colspan="6">No auto-assignment rules. New work in this queue stays unassigned until a rule is added.</td></tr>';
const eruleRows=erules.map(r=>'<tr><td>'+eoEsc(r.trigger)+'</td><td>'+(r.age_mins==null?'—':r.age_mins)+'</td><td>'+eoEsc((r.from_priority||'—')+' → '+(r.to_priority||'—'))+'</td><td>'+eoEsc(((eoQueueList.find(q=>q.id===r.escalate_to_queue_id)||{}).name||'')+(r.escalate_to_user_id?' / '+((eoQueueUsers.find(u=>u.id===r.escalate_to_user_id)||{}).display_name||r.escalate_to_user_id):''))+'</td><td>'+(r.active?'Active':'Disabled')+'</td><td>'+(eoIsPA()?'<button class="btn btn-small" data-qaction="delete-escalation-rule" data-id="'+eoEsc(r.id)+'">Delete</button>':'—')+'</td></tr>').join('')||'<tr><td colspan="6">No escalation rules. The sweep has nothing to apply for this queue.</td></tr>';
const ticketRows=tickets.map(x=>'<tr><td>'+eoEsc(x.ticket_key)+'</td><td>'+eoEsc(x.subject)+'</td><td>'+eoEsc(x.status)+'</td><td>'+eoEsc(x.assigned_name||x.assigned_to||'—')+'</td><td>'+(eoIsIT()?eoAssignSelect('helpdesk',x.id,x.assigned_to||''):'—')+'</td></tr>').join('')||'<tr><td colspan="5">No tickets in this queue.</td></tr>';
const incidentRows=incidents.map(x=>'<tr><td>'+eoEsc(x.incident_key)+'</td><td>'+eoEsc(x.title)+'</td><td>'+eoEsc(x.status)+'</td><td>'+eoEsc(x.assigned_name||x.assigned_to||'—')+'</td><td>'+(eoIsIT()?eoAssignSelect('incidents',x.id,x.assigned_to||''):'—')+'</td></tr>').join('')||'<tr><td colspan="5">No incidents in this queue.</td></tr>';
box.innerHTML='<div class="card"><div class="card-head"><h3>'+eoEsc(qv.name)+'</h3><span>'+eoEsc(qv.description||'')+'</span></div>'
+'<div class="head-actions"><button class="btn btn-small" data-qaction="close">Close detail</button>'+(eoIsIT()?'<button class="btn btn-small" data-qaction="run-sweep">Run escalation sweep now</button>':'')+(eoIsPA()?'<button class="btn btn-small" data-qaction="delete-queue">Delete queue</button>':'')+'</div>'
+'<h3 style="font-size:12px;margin:14px 0 6px">Members '+(eoIsPA()?'<button class="btn btn-small" data-qaction="add-member">＋ Add member</button>':'')+'</h3><div class="table-wrap"><table><thead><tr><th>NAME</th><th>EMAIL</th><th>ROLE</th><th>MEMBER ROLE</th><th>ACTION</th></tr></thead><tbody>'+memberRows+'</tbody></table></div>'
+'<h3 style="font-size:12px;margin:14px 0 6px">Auto-assignment rules '+(eoIsPA()?'<button class="btn btn-small" data-qaction="add-assign-rule">＋ Add rule</button>':'')+'</h3><div class="table-wrap"><table><thead><tr><th>CATEGORY</th><th>PRIORITY</th><th>STRATEGY</th><th>TARGET USER</th><th>STATE</th><th>ACTION</th></tr></thead><tbody>'+ruleRows+'</tbody></table></div>'
+'<h3 style="font-size:12px;margin:14px 0 6px">Escalation rules '+(eoIsPA()?'<button class="btn btn-small" data-qaction="add-escalation-rule">＋ Add rule</button>':'')+'</h3><div class="table-wrap"><table><thead><tr><th>TRIGGER</th><th>AGE (MIN)</th><th>PRIORITY</th><th>ESCALATE TO</th><th>STATE</th><th>ACTION</th></tr></thead><tbody>'+eruleRows+'</tbody></table></div>'
+'<h3 style="font-size:12px;margin:14px 0 6px">Tickets in this queue</h3><div class="table-wrap"><table><thead><tr><th>TICKET</th><th>SUBJECT</th><th>STATUS</th><th>ASSIGNED TO</th><th>ASSIGN</th></tr></thead><tbody>'+ticketRows+'</tbody></table></div>'
+'<h3 style="font-size:12px;margin:14px 0 6px">Incidents in this queue</h3><div class="table-wrap"><table><thead><tr><th>INCIDENT</th><th>TITLE</th><th>STATUS</th><th>ASSIGNED TO</th><th>ASSIGN</th></tr></thead><tbody>'+incidentRows+'</tbody></table></div>'
+'<p class="muted" style="font-size:11px">Escalation runs on demand (the sweep button above) — there is no background timer. A later cron can call POST /api/v1/escalations/run.</p></div>';
box.querySelectorAll('[data-qaction]').forEach(b=>b.addEventListener('click',async()=>{
const a=b.dataset.qaction;
if(a==='close'){eoQueueDetailId="";box.innerHTML='';return;}
if(a==='run-sweep'){b.disabled=true;try{const d=await apiSubmit('/api/v1/escalations/run','POST',{});toast('Escalation sweep: '+(d.applied||[]).length+' applied, '+(d.skipped||0)+' skipped.');eoQueueDetail(queueId);}catch(e){toast(e.message||'Sweep failed.');b.disabled=false;}return;}
if(a==='delete-queue'){openRecordForm('Delete queue '+qv.name,[],async()=>{eoQueueDetailId="";await apiSubmit('/api/v1/queues/'+encodeURIComponent(queueId),'DELETE',{});});return;}
if(a==='add-member'){openRecordForm('Add member to '+qv.name,[{name:'user_id',label:'User',type:'select',options:eoUserOptions()},{name:'member_role',label:'Member role',type:'select',options:['member','lead']}],async v=>{await apiSubmit('/api/v1/queues/'+encodeURIComponent(queueId)+'/members','POST',{user_id:v.user_id,member_role:v.member_role});});return;}
if(a==='remove-member'){b.disabled=true;try{await apiSubmit('/api/v1/queues/'+encodeURIComponent(queueId)+'/members/'+encodeURIComponent(b.dataset.user),'DELETE',{});toast('Member removed.');eoQueueDetail(queueId);}catch(e){toast(e.message||'Remove failed.');b.disabled=false;}return;}
if(a==='add-assign-rule'){openRecordForm('Add auto-assignment rule',[{name:'match_category',label:'Match category (blank = any)'},{name:'match_priority',label:'Match priority',type:'select',options:['','low','medium','high','critical']},{name:'strategy',label:'Strategy',type:'select',options:['round_robin','least_loaded','named_user']},{name:'target_user_id',label:'Target user (named_user only)',type:'select',options:[{value:'',label:'— none —'}].concat(eoUserOptions())}],async v=>{const body={queue_id:queueId,strategy:v.strategy};if(v.match_category)body.match_category=v.match_category;if(v.match_priority)body.match_priority=v.match_priority;if(v.target_user_id)body.target_user_id=v.target_user_id;await apiSubmit('/api/v1/assign-rules','POST',body);});return;}
if(a==='delete-assign-rule'){b.disabled=true;try{await apiSubmit('/api/v1/assign-rules/'+encodeURIComponent(b.dataset.id),'DELETE',{});toast('Rule deleted.');eoQueueDetail(queueId);}catch(e){toast(e.message||'Delete failed.');b.disabled=false;}return;}
if(a==='add-escalation-rule'){openRecordForm('Add escalation rule',[{name:'trigger',label:'Trigger',type:'select',options:['age_breach','priority_raise','manual']},{name:'age_mins',label:'Age in minutes (age_breach only)',type:'number'},{name:'from_priority',label:'From priority (priority_raise only)',type:'select',options:['','low','medium','high','critical']},{name:'to_priority',label:'To priority',type:'select',options:['','low','medium','high','critical']},{name:'escalate_to_queue_id',label:'Escalate to queue',type:'select',options:[{value:'',label:'— none —'}].concat(eoQueueOptions())},{name:'escalate_to_user_id',label:'Escalate to user',type:'select',options:[{value:'',label:'— none —'}].concat(eoUserOptions())}],async v=>{const body={queue_id:queueId,trigger:v.trigger};if(v.age_mins)body.age_mins=Number(v.age_mins);if(v.from_priority)body.from_priority=v.from_priority;if(v.to_priority)body.to_priority=v.to_priority;if(v.escalate_to_queue_id)body.escalate_to_queue_id=v.escalate_to_queue_id;if(v.escalate_to_user_id)body.escalate_to_user_id=v.escalate_to_user_id;await apiSubmit('/api/v1/escalation-rules','POST',body);});return;}
if(a==='delete-escalation-rule'){b.disabled=true;try{await apiSubmit('/api/v1/escalation-rules/'+encodeURIComponent(b.dataset.id),'DELETE',{});toast('Rule deleted.');eoQueueDetail(queueId);}catch(e){toast(e.message||'Delete failed.');b.disabled=false;}return;}
}));
box.querySelectorAll('select[data-assign-id]').forEach(s=>s.addEventListener('change',async()=>{
const kind=s.dataset.assignKind,id=s.dataset.assignId,val=s.value;s.disabled=true;
try{if(val)await apiSubmit('/api/v1/'+kind+'/'+encodeURIComponent(id)+'/assign','POST',{user_id:val});else await apiSubmit('/api/v1/'+kind+'/'+encodeURIComponent(id)+'/unassign','POST',{});toast('Assignment updated.');eoQueueDetail(queueId);}catch(e){toast(e.message||'Assignment failed.');s.disabled=false;}
}));
}catch(e){box.innerHTML='<div class="card"><p>'+eoEsc(e.message||'Queue could not be loaded.')+'</p></div>';}
}
function backupPage(){return head("Backup & recovery","Run and track backup jobs. Creating a job runs a real backup and records its status and recovery point.",(eoIsPA()?'<button class="btn btn-primary" data-action="new">＋ Record backup job</button>':"")+'<button class="btn" data-action="export">↓ Export</button>')+'<div class="notice" style="margin-bottom:14px">Backup jobs run the server backup script; automated backups also run daily at 03:30 CET. Validate restore procedures before relying on backup status.</div><div class="card"><div class="table-wrap"><table id="data-table"><thead><tr><th>WORKLOAD</th><th>POLICY</th><th>STATUS</th><th>STARTED</th><th>COMPLETED</th><th>RECOVERY POINT</th><th>ACTION</th></tr></thead><tbody><tr><td colspan="7">Loading backup records…</td></tr></tbody></table></div></div>'}
function sessionsPage(){return head("Session management","Live sessions and revocation require a connected identity provider. No session telemetry is currently available.")+'<div class="notice"><strong>Not connected:</strong> Enterprise One does not currently receive sign-in/session records from Entra ID or another identity provider. Session revocation controls are intentionally unavailable.</div><div class="card"><h3>Required integration controls</h3><div class="list-row"><span>Identity session feed</span><b>Not connected</b></div><div class="list-row"><span>Risk and sign-in context</span><b>Not connected</b></div><div class="list-row"><span>Provider-side revoke API</span><b>Not connected</b></div><div class="list-row"><span>Revocation audit events</span><b>Ready in portal audit API</b></div></div>'}
function tokensPage(){return head("Token management","Secret values are never stored or displayed in this portal. Credential lifecycle management requires an approved secrets vault.")+'<div class="notice"><strong>Security boundary:</strong> No API tokens or service credentials are stored in the Enterprise One database. Do not paste secrets into connector metadata or ordinary settings.</div><div class="card"><h3>Required vault integration</h3><div class="list-row"><span>Secret storage</span><b>Not connected</b></div><div class="list-row"><span>Rotation automation</span><b>Not connected</b></div><div class="list-row"><span>Expiry notifications</span><b>Not connected</b></div><div class="list-row"><span>Secret redaction</span><b>Never render secret values</b></div></div>'}
function configPage(){return head("System configuration","Edit the portal's stored organization defaults and operating controls. These settings do not configure external identity or endpoint providers.",'<button class="btn btn-primary" data-action="save-settings">Save settings</button>')+'<div class="card"><div class="eo-form-fields"><label class="form-field"><span>Organization name</span><input id="setting-organization_name" maxlength="160"></label><label class="form-field"><span>Timezone</span><input id="setting-timezone" placeholder="Asia/Kolkata"></label><label class="form-field"><span>Locale</span><input id="setting-locale" placeholder="en-IN"></label><label class="form-field"><span>Support contact</span><input id="setting-support_contact"></label><label class="form-field"><span>Session timeout target (minutes)</span><input id="setting-session_timeout_minutes" type="number" min="1" max="3650"></label><label class="form-field"><span>Audit retention target (days)</span><input id="setting-audit_retention_days" type="number" min="1" max="3650"></label><label class="form-field"><span>MeshCentral base URL (optional — enables remote launch URLs)</span><input id="setting-meshcentral_base_url" placeholder="https://mesh.example.com"></label><label class="form-field"><span>MeshCentral device group (mesh name)</span><input id="setting-meshcentral_device_group" placeholder="KNKP-Office"></label><label class="form-field"><span>MeshCentral sync enabled</span><input id="setting-meshcentral_sync_enabled" type="checkbox"></label><div class="notice" id="eo-mesh-note">MeshCentral settings take effect when a MeshCentral server exists at the base URL above; until then launch URLs stay empty and the sync job reports not configured. Session recording stays off.</div><div class="notice">Session timeout and audit retention are stored as policy targets only. They do not change identity-provider sessions or automatically delete audit records.</div></div><div id="settings-status" class="notice">Loading saved settings…</div></div>'}
async function hydrateSettings(){const box=$("#settings-status");try{const r=await eoFetch("/api/v1/settings"),d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load settings");const map={};Object.entries(d.settings||{}).forEach(([k,v])=>map[k]=v);const defaults={organization_name:"Enterprise One",timezone:"Asia/Kolkata",locale:"en-IN",support_contact:"IT Service Desk",session_timeout_minutes:30,audit_retention_days:365,meshcentral_base_url:"",meshcentral_device_group:"",meshcentral_sync_enabled:0};Object.entries(defaults).forEach(([k,v])=>{const el=$("#setting-"+k);if(!el)return;const value=map[k]??v;if(el.type==="checkbox")el.checked=Boolean(value);else el.value=value});const _mn=document.querySelector("#eo-mesh-note");if(_mn){const _bu=String(map.meshcentral_base_url||"").trim();if(_bu)_mn.textContent="MeshCentral base URL is set ("+_bu+") — launch URLs are issued for devices with a MeshCentral node id, and the sync job checks the live server.";}if(box)box.textContent="Settings loaded. Values shown are saved values, or portal defaults where nothing is stored yet. These values change no live behaviour."}catch(e){if(box)box.textContent=e.message}}
// Legacy static configuration screen removed.
// --- I3 SLA engine (2026-11-15, ITSM parity track J3) --------------------
// SLA badge for ticket/incident rows (red OVERDUE, amber due-soon within
// 60 minutes of either due time, neutral Paused while on hold), the SLA
// Policies admin screen (policy CRUD + breached list + compliance
// summary), and its hydrate. Policy create uses the standard "new"
// action (openCreateForm "SLA Policies" entry in app.js); edit/delete
// use data-sla-action buttons bound here, so bindActions() ignores them.
function eoSlaBadge(x){
if(!x)return '—';
if(x.sla_breached)return '<span class="pill bad">OVERDUE</span>';
if(x.sla_paused)return '<span class="pill neutral">Paused</span>';
var now=Date.now(),soon=60*60*1000,times=[];
if(x.sla_resolution_due)times.push(new Date(x.sla_resolution_due).getTime());
if(!x.sla_first_response_at&&x.sla_response_due)times.push(new Date(x.sla_response_due).getTime());
times=times.filter(function(t){return !isNaN(t);});
if(!times.length)return '—';
var due=Math.min.apply(null,times);
if(due-now<=soon)return '<span class="pill warn">Due soon</span>';
return eoDate(x.sla_resolution_due||x.sla_response_due);
}
function slaPage(){return head("SLA policies","Response and resolution targets per queue, priority and category. The most specific active policy wins; tickets and incidents stamp their due times from it at creation. Breaches are found by the evaluation sweep below — no background timer runs.",(eoIsPA()?'<button class="btn btn-primary" data-action="new">＋ New policy</button>':"")+'<button class="btn" data-sla-action="sla-evaluate">▶ Run SLA evaluation</button>')+'<div class="card"><h3>Compliance</h3><div id="sla-compliance" class="empty-note">Loading compliance…</div></div><div class="card"><h3>Currently breached (open records)</h3><div class="table-wrap"><table><thead><tr><th>RECORD</th><th>TITLE</th><th>PRIORITY</th><th>STATUS</th><th>RESPONSE DUE</th><th>RESOLUTION DUE</th></tr></thead><tbody id="sla-breached-body"><tr><td colspan="6">Loading breached records…</td></tr></tbody></table></div></div><div class="card"><h3>Policies</h3><div class="table-wrap"><table><thead><tr><th>NAME</th><th>APPLIES TO</th><th>PRIORITY</th><th>CATEGORY</th><th>RESPONSE</th><th>RESOLUTION</th><th>ACTIVE</th><th>ACTION</th></tr></thead><tbody id="sla-policy-body"><tr><td colspan="8">Loading policies…</td></tr></tbody></table></div><div class="notice" style="margin-top:12px">Matching rule: record + priority + category beats record + category beats record + priority beats record only (blank priority/category = any). Deleting a policy does not restamp existing records. On hold pauses the breach sweep; due times are not shifted (v1).</div></div>';}
async function hydrateSLAPage(){
var comp=$("#sla-compliance"),br=$("#sla-breached-body"),pb=$("#sla-policy-body");
try{const r=await eoFetch("/api/v1/sla/compliance"),d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load compliance");const o=d.compliance.overall||{};if(comp)comp.innerHTML='<div class="grid kpi-grid"><div class="card kpi"><div><div class="kpi-label">Total records</div><div class="kpi-value">'+eoEsc(o.total==null?"—":String(o.total))+'</div></div></div><div class="card kpi"><div><div class="kpi-label">Breached</div><div class="kpi-value">'+eoEsc(o.breached==null?"—":String(o.breached))+'</div></div></div><div class="card kpi"><div><div class="kpi-label">SLA met</div><div class="kpi-value">'+eoEsc(o.pct_met==null?"—":o.pct_met+"%")+'</div></div></div><div class="card kpi"><div><div class="kpi-label">Avg first response</div><div class="kpi-value">'+eoEsc(o.avg_response_mins==null?"—":o.avg_response_mins+" min")+'</div></div></div><div class="card kpi"><div><div class="kpi-label">Avg resolution</div><div class="kpi-value">'+eoEsc(o.avg_resolution_mins==null?"—":o.avg_resolution_mins+" min")+'</div></div></div></div>';}catch(e){if(comp)comp.textContent=e.message||"Compliance could not be loaded.";}
try{const r=await eoFetch("/api/v1/sla/breached"),d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load breached records");const rows=d.breached||[];if(br)br.innerHTML=rows.length?rows.map(function(x){return '<tr><td>'+eoEsc(x.key||"")+'</td><td>'+eoEsc(x.title||"")+'</td><td>'+eoEsc(x.priority||"")+'</td><td>'+eoEsc(x.status||"")+'</td><td>'+eoEsc(eoDateTime(x.sla_response_due))+'</td><td>'+eoEsc(eoDateTime(x.sla_resolution_due))+'</td></tr>';}).join(""):'<tr><td colspan="6">No open records are breached.</td></tr>';}catch(e){if(br)br.innerHTML='<tr><td colspan="6">'+eoEsc(e.message||"Breached records could not be loaded.")+'</td></tr>';}
try{const r=await eoFetch("/api/v1/sla/policies"),d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load policies");const rows=d.policies||[];if(pb)pb.innerHTML=rows.length?rows.map(function(x){return '<tr><td>'+eoEsc(x.name||"")+'</td><td>'+eoEsc(x.record_type||"")+'</td><td>'+eoEsc(x.priority||"any")+'</td><td>'+eoEsc(x.category||"any")+'</td><td>'+eoEsc(x.response_mins==null?"—":x.response_mins+" min")+'</td><td>'+eoEsc(x.resolution_mins==null?"—":x.resolution_mins+" min")+'</td><td>'+(x.active?"Yes":"No")+'</td><td>'+(eoIsPA()?'<button class="btn btn-small" data-sla-action="sla-policy-edit" data-id="'+eoEsc(x.id)+'">Edit</button> <button class="btn btn-small" data-sla-action="sla-policy-delete" data-id="'+eoEsc(x.id)+'">Delete</button>':"—")+'</td></tr>';}).join(""):'<tr><td colspan="8">No SLA policies yet. Create the first policy to start stamping due times.</td></tr>';}catch(e){if(pb)pb.innerHTML='<tr><td colspan="8">'+eoEsc(e.message||"Policies could not be loaded.")+'</td></tr>';}
document.querySelectorAll("[data-sla-action]").forEach(function(b){b.addEventListener("click",async function(){
const a=b.dataset.slaAction,id=b.dataset.id;
if(a==="sla-evaluate"){b.disabled=true;try{const d=await apiSubmit("/api/v1/sla/evaluate","POST",{});toast("SLA evaluation done: "+d.newly_breached+" newly breached of "+d.evaluated+" open records.");render();}catch(e){toast(e.message||"Evaluation failed.");b.disabled=false;}return;}
if(a==="sla-policy-delete"){if(!window.confirm("Delete this SLA policy? Existing records keep their stamped due times."))return;try{await apiSubmit("/api/v1/sla/policies/"+encodeURIComponent(id),"DELETE",{});toast("Policy deleted.");render();}catch(e){toast(e.message||"Delete failed.");}return;}
if(a==="sla-policy-edit"){try{const r=await eoFetch("/api/v1/sla/policies/"+encodeURIComponent(id)),d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load policy");const p=d.policy||{};openRecordForm("Edit SLA policy "+(p.name||""),[{name:"name",label:"Policy name",required:true,value:p.name||""},{name:"record_type",label:"Applies to",type:"select",options:["helpdesk_ticket","incident"],value:p.record_type||"helpdesk_ticket"},{name:"priority",label:"Priority (blank = any priority)",type:"select",options:["","low","medium","high","critical"],value:p.priority||""},{name:"category",label:"Category (blank = any; incidents match on service)",value:p.category||""},{name:"response_mins",label:"Response target (minutes)",type:"number",required:true,value:p.response_mins},{name:"resolution_mins",label:"Resolution target (minutes)",type:"number",required:true,value:p.resolution_mins},{name:"active",label:"Active",type:"select",options:["true","false"],value:String(!!p.active)}],async function(v){await apiSubmit("/api/v1/sla/policies/"+encodeURIComponent(id),"PUT",{name:v.name,record_type:v.record_type,priority:v.priority||null,category:v.category||null,response_mins:Number(v.response_mins),resolution_mins:Number(v.resolution_mins),active:v.active==="true"});});}catch(e){toast(e.message||"Unable to load policy.");}return;}
});});
}
// --- IT Helpdesk app (2026-11-17) ---------------------------------------
// Employee-facing front door on the ITSM ticket engine: the same
// /api/v1/helpdesk tickets, queues and SLA — no separate store, no demo
// data. Employees see only their own tickets (the API scopes the list);
// agents (it_support / platform_admin) see the whole queue with triage
// filters, breach counts and aging. Where no SLA policy exists the page
// says so honestly instead of inventing due times.
var eoHdTickets=[];
var eoHdFilter='all';
function eoHdAge(x){
var t=new Date(x.created_at||'').getTime();if(isNaN(t))return '—';
var d=Math.floor((Date.now()-t)/86400000);return d<=0?'0d':d+'d';
}
function eoHdDueSoon(x){
if(x.sla_breached)return false;
var now=Date.now(),soon=60*60*1000,times=[];
if(x.sla_resolution_due)times.push(new Date(x.sla_resolution_due).getTime());
if(!x.sla_first_response_at&&x.sla_response_due)times.push(new Date(x.sla_response_due).getTime());
times=times.filter(function(t){return !isNaN(t);});
if(!times.length)return false;
return Math.min.apply(null,times)-now<=soon;
}
function eoHdSlaState(x){
if(!x)return '—';
if(x.sla_breached)return 'Breached';
if(x.sla_paused)return 'Paused (on hold)';
if(!x.sla_response_due&&!x.sla_resolution_due)return 'No SLA policy';
if(eoHdDueSoon(x))return 'Due soon';
return 'On track';
}
function eoHdIsOpen(x){return x.status==='new'||x.status==='open';}
function eoHdIsProgress(x){return x.status==='in_progress'||x.status==='on_hold';}
function eoHdIsResolved(x){return x.status==='resolved'||x.status==='closed';}
function eoHdMatch(x,f){
if(f==='all')return true;
if(f==='open')return eoHdIsOpen(x);
if(f==='progress')return eoHdIsProgress(x);
if(f==='resolved')return eoHdIsResolved(x);
if(f==='unassigned')return !x.assigned_to;
if(f==='mine')return !!(currentProfile&&x.assigned_to===currentProfile.id);
if(f==='breached')return !!x.sla_breached&&!eoHdIsResolved(x);
if(f==='due-soon')return eoHdDueSoon(x);
return true;
}
function eoHdApplyFilter(){
if(current!=='IT Helpdesk')return;
var rows=document.querySelectorAll('#data-table tbody tr');if(!rows.length)return;
rows.forEach(function(tr,i){
var t=eoHdTickets[i];
if(!t||eoHdFilter==='all'){tr.style.display='';return;}
tr.style.display=eoHdMatch(t,eoHdFilter)?'':'none';
});
}
function eoHdRenderChips(){
var box=document.querySelector('#eo-hd-filters');if(!box)return;
var defs=[['all','All'],['open','Open'],['progress','In progress'],['resolved','Resolved']];
if(eoIsIT())defs.push(['unassigned','Unassigned'],['mine','Assigned to me'],['breached','Breached'],['due-soon','Due soon']);
box.innerHTML=defs.map(function(f){
var n=eoHdTickets.filter(function(x){return eoHdMatch(x,f[0]);}).length;
return '<button class="btn btn-small'+(eoHdFilter===f[0]?' btn-primary':'')+'" data-hd-filter="'+f[0]+'">'+eoEsc(f[1])+' ('+n+')</button>';
}).join('');
box.querySelectorAll('[data-hd-filter]').forEach(function(b){
b.addEventListener('click',function(){eoHdFilter=b.dataset.hdFilter;eoHdRenderChips();eoHdApplyFilter();});
});
}
async function eoHdLoadTickets(){
var openEl=document.querySelector('#eo-hd-kpi-open');if(!openEl)return;
var tickets=[];
try{
const r=await eoFetch('/api/v1/helpdesk');const d=await r.json();
if(!r.ok)throw new Error(d.error||'Unable to load tickets');
tickets=d.tickets||[];
}catch(e){
['#eo-hd-kpi-open','#eo-hd-kpi-progress','#eo-hd-kpi-resolved'].forEach(function(s){var el=document.querySelector(s);if(el)el.textContent='—';});
var be=document.querySelector('#eo-hd-kpi-breached');if(be)be.textContent='—';
return;
}
eoHdTickets=tickets;
var scope=eoIsIT()?'All tickets':'Your tickets';
var open=tickets.filter(eoHdIsOpen).length,prog=tickets.filter(eoHdIsProgress).length,res=tickets.filter(eoHdIsResolved).length;
var br=tickets.filter(function(x){return !!x.sla_breached&&!eoHdIsResolved(x);}).length;
var put=function(s,v){var el=document.querySelector(s);if(el)el.textContent=v;};
put('#eo-hd-kpi-open',open);put('#eo-hd-kpi-progress',prog);put('#eo-hd-kpi-resolved',res);
put('#eo-hd-kpi-breached',br);
put('#eo-hd-kpi-open-sub',scope);put('#eo-hd-kpi-progress-sub',scope);put('#eo-hd-kpi-resolved-sub',scope);
eoHdRenderChips();
eoHdApplyFilter();
}
async function eoHdLoadSla(){
var box=document.querySelector('#eo-hd-sla');if(!box)return;
if(!eoIsIT()){
var withDue=eoHdTickets.filter(function(x){return x.sla_response_due||x.sla_resolution_due;}).length;
box.innerHTML=withDue
?'<div class="list-row"><span><b>'+eoEsc(withDue)+' of your '+eoHdTickets.length+' ticket(s) have an SLA due time</b><small class="muted" style="display:block">Response and resolution targets come from the active SLA policy.</small></span></div>'
:'<div class="list-row"><span><b>No SLA policy applies to your tickets yet</b><small class="muted" style="display:block">New tickets are created without a response or resolution due time until a platform admin sets an SLA policy.</small></span></div>';
return;
}
var npol=0,nbr=0,err='';
try{const r=await eoFetch('/api/v1/sla/policies');const d=await r.json();if(!r.ok)throw new Error(d.error||'Unable to load policies');npol=(d.policies||[]).filter(function(p){return p.active;}).length;}catch(e){err=e.message||'Policies could not be loaded.';}
try{const r=await eoFetch('/api/v1/sla/breached');const d=await r.json();if(!r.ok)throw new Error(d.error||'Unable to load breached records');nbr=(d.breached||[]).filter(function(x){return x.record_type==='helpdesk_ticket';}).length;}catch(e){err=e.message||'Breached records could not be loaded.';}
if(err){box.textContent=err;return;}
box.innerHTML=npol
?'<div class="list-row"><span><b>'+npol+' active SLA polic'+(npol===1?'y':'ies')+'</b><small class="muted" style="display:block">Tickets stamp their due times from the most specific matching policy at creation.</small></span><span>'+pill(nbr?nbr+' breached':'0 breached')+'</span></div>'
:'<div class="list-row"><span><b>No SLA policy</b><small class="muted" style="display:block">Tickets are created without response or resolution due times. Seeding a policy is Manish\u2019s call — a platform admin can add the first one on SLA Policies.</small></span><button class="btn btn-small" data-page="SLA Policies">SLA Policies →</button></div>';
box.querySelectorAll('[data-page]').forEach(function(b){b.addEventListener('click',function(){go(b.dataset.page);});});
}
function eoHdLoadSelfHelp(){
var q=document.querySelector('#eo-hd-kb-q');
if(q)q.addEventListener('input',function(){
clearTimeout(window._eoHdKbT);
window._eoHdKbT=setTimeout(eoHdKbSearch,300);
});
var cat=document.querySelector('#eo-hd-catalog');if(!cat)return;
eoFetch('/api/v1/catalog').then(async function(r){const d=await r.json();if(!r.ok)throw new Error(d.error||'Unable to load catalog');return d.items||[];}).then(function(items){
var act=(items||[]).filter(function(x){return x.active;}).slice(0,6);
if(!act.length){cat.innerHTML='<div class="empty-note">No catalog items yet. A platform administrator can add the first one.</div>';return;}
cat.innerHTML='<h3 style="font-size:12px;margin:4px 0 6px">Request a service</h3>'+act.map(function(x){
return '<div class="list-row"><span><b>'+eoEsc(x.name)+'</b><small class="muted" style="display:block">'+eoEsc(x.category||'General')+(x.description?' · '+eoEsc(x.description):'')+'</small></span><button class="btn btn-small" data-hd-catalog>Request →</button></div>';
}).join('');
cat.querySelectorAll('[data-hd-catalog]').forEach(function(b){b.addEventListener('click',function(){go('Service Catalog');});});
}).catch(function(e){cat.innerHTML='<div class="empty-note">'+eoEsc(e.message||'Catalog could not be loaded.')+'</div>';});
}
async function eoHdKbSearch(){
var q=document.querySelector('#eo-hd-kb-q');var box=document.querySelector('#eo-hd-kb-results');
if(!q||!box)return;
var query=q.value.trim();
if(!query){box.innerHTML='<div class="empty-note">Type to search published articles, or open the Knowledge Base page.</div>';return;}
box.innerHTML='<div class="empty-note">Searching…</div>';
try{
const r=await eoFetch('/api/v1/knowledge/search?q='+encodeURIComponent(query));const d=await r.json();
if(!r.ok)throw new Error(d.error||'Search failed');
var arts=d.articles||[];
if(!arts.length){box.innerHTML='<div class="empty-note">No articles match \u201c'+eoEsc(query)+'\u201d.</div>';return;}
box.innerHTML=arts.slice(0,5).map(function(a){
return '<div class="list-row"><span><b>'+eoEsc(a.title)+'</b><small class="muted" style="display:block">'+eoEsc(a.category||'')+'</small></span><button class="btn btn-small" data-hd-kb="'+eoEsc(a.id)+'">Details</button></div>';
}).join('');
box.querySelectorAll('[data-hd-kb]').forEach(function(b){b.addEventListener('click',function(){eoRecordDetail('knowledge_article',b.dataset.hdKb);});});
}catch(e){box.innerHTML='<div class="empty-note">'+eoEsc(e.message||'Search failed.')+'</div>';}
}
function helpdeskAppPage(){
return head("IT Helpdesk","Raise a support ticket, track its status, and find self-service help. Tickets, queues and SLA all run on the ITSM engine — this is the employee front door, not a second ticket store.",(!eoIsAuditor()?'<button class="btn btn-primary" data-action="new">＋ New ticket</button>':"")+'<button class="btn" data-action="export">↓ Export</button>')
+'<div class="grid kpi-grid">'
+'<div class="card kpi"><div><div class="kpi-label">Open tickets</div><div class="kpi-value" id="eo-hd-kpi-open">—</div><div class="kpi-trend" id="eo-hd-kpi-open-sub">Loading…</div></div></div>'
+'<div class="card kpi"><div><div class="kpi-label">In progress</div><div class="kpi-value" id="eo-hd-kpi-progress">—</div><div class="kpi-trend" id="eo-hd-kpi-progress-sub">Loading…</div></div></div>'
+'<div class="card kpi"><div><div class="kpi-label">Resolved</div><div class="kpi-value" id="eo-hd-kpi-resolved">—</div><div class="kpi-trend" id="eo-hd-kpi-resolved-sub">Loading…</div></div></div>'
+(eoIsIT()?'<div class="card kpi"><div><div class="kpi-label">Breached</div><div class="kpi-value" id="eo-hd-kpi-breached">—</div><div class="kpi-trend">Open tickets past their SLA target</div></div></div>':'')
+'</div>'
+'<div class="card"><div class="card-head"><h3>Service level</h3></div><div id="eo-hd-sla" class="empty-note">Loading SLA state…</div></div>'
+'<div class="card" style="margin-top:14px"><div class="card-head"><h3>'+(eoIsIT()?'Agent queue — triage':'My tickets')+'</h3></div><div id="eo-hd-filters" style="display:flex;gap:6px;flex-wrap:wrap"></div></div>'
+'<div class="card" style="margin-top:14px"><div class="table-wrap"><table id="data-table"><thead><tr><th>TICKET</th><th>SUBJECT</th><th>REQUESTER</th><th>CATEGORY</th><th>PRIORITY</th><th>STATUS</th><th>ASSIGNED TO</th><th>SLA</th><th>AGE</th><th>ACTION</th></tr></thead><tbody><tr><td colspan="10">Loading tickets…</td></tr></tbody></table></div></div>'
+'<div class="card" style="margin-top:14px"><div class="card-head"><h3>Self-help</h3><span>Knowledge base + service catalog</span></div>'
+'<div class="filters"><input class="field search-field" id="eo-hd-kb-q" placeholder="Search knowledge articles…"></div>'
+'<div id="eo-hd-kb-results"><div class="empty-note">Type to search published articles, or open the Knowledge Base page.</div></div>'
+'<div id="eo-hd-catalog" style="margin-top:12px"><div class="empty-note">Loading catalog…</div></div>'
+'<div class="head-actions" style="margin-top:12px"><button class="btn" data-page="Knowledge Base">Knowledge Base →</button><button class="btn" data-page="Service Catalog">Service Catalog →</button></div></div>';
}
async function hydrateHelpdeskApp(){
await eoHdLoadTickets();
await eoHdLoadSla();
eoHdLoadSelfHelp();
}
