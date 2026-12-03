function myRequestsPage(){return head("My requests","Submit access requests and track decisions from your approvers.",'<button class="btn btn-primary" data-action="new">＋ New access request</button><button class="btn" data-action="export">↓ Export</button>')+'<div class="card"><div class="table-wrap"><table id="data-table"><thead><tr><th>REQUEST ID</th><th>RESOURCE</th><th>TYPE</th><th>SUBMITTED</th><th>STATUS</th><th>REVIEWER NOTE</th></tr></thead><tbody><tr><td colspan="6">Loading your requests…</td></tr></tbody></table></div></div><div class="notice" style="margin-top:14px">Approval records are stored in the portal. Approved requests enter provisioning for the allowlisted group of the chosen category; the request becomes active once provisioning succeeds.</div>'}
function departmentsPage(){return head("Departments & teams","Manage the organization units used by employee profiles and access governance.",(eoIsPA()?'<button class="btn btn-primary" data-action="new">＋ Add department</button>':"")+'<button class="btn" data-action="export">↓ Export</button>')+'<div class="card"><div class="filters"><input class="field search-field" id="table-filter" placeholder="Search departments or owners"></div><div class="table-wrap"><table id="data-table"><thead><tr><th>DEPARTMENT</th><th>DEPARTMENT HEAD</th><th>EMPLOYEES</th><th>TEAMS</th><th>COST CENTRE</th><th>STATUS</th><th>ACTION</th></tr></thead><tbody><tr><td colspan="7">Loading departments…</td></tr></tbody></table></div></div>'}
function rolesPage(){
return head("Roles & permissions","The portal enforces live roles in its APIs. Fine-grained per-module permission editing is not available yet.")+'<div class="notice" style="margin-bottom:14px">Least-privilege access is enforced by server-side role checks. This page is a read-only description of the implemented role model.</div><div class="card"><div class="table-wrap"><table><thead><tr><th>ROLE</th><th>CAPABILITY</th><th>PRIVILEGE</th></tr></thead><tbody>'+[["platform_admin","All portal administration, approvals, remote sessions, HRMS administration","Privileged"],["it_support","Access approvals, remote sessions, ITSM triage, full application catalogue","Operator"],["approver","All access-request rows readable; decisions only for the Sagar-marked account","Reviewer (conditional)"],["auditor","Read-only everywhere, including HRMS; no writes","Read-only"],["manager","HRMS team scope; in this portal, the same access as employee","Standard"],["employee","Self-service profile, assigned apps, own requests, support tickets","Standard"]].map(r=>'<tr>'+r.map(v=>'<td>'+v+'</td>').join("")).join("")+'</tbody></table></div></div>';
}
function policiesPage(){return head("Security policies","Review and manage policy records. Changes here update the policy catalogue only; enforcement requires connected identity and endpoint providers.",(eoIsPA()?'<button class="btn btn-primary" data-action="new">＋ Create policy</button>':"")+'<button class="btn" data-action="export">↓ Export</button>')+'<div class="card"><div class="table-wrap"><table id="data-table"><thead><tr><th>POLICY</th><th>CATEGORY</th><th>ACTION</th><th>PRIORITY</th><th>STATUS</th><th>CREATED</th><th>ACTION</th></tr></thead><tbody><tr><td colspan="7">Loading policies…</td></tr></tbody></table></div></div>'}
function integrationsPage(){
return head("Integrations & directory services","Live integration status reported by the portal. Connector registration does not establish a connection.",'<button class="btn" data-action="export">↓ Export</button>')+'<div class="notice" style="margin-bottom:14px">Status below comes from the live integration health check. IdP is a mock entry and the web filter is not configured. Directory (AD) administration lives on the Directory screen: Test, Sync, mapping, and VPN actions are available there.</div>'+((eoIsPA()||eoIsIT()||eoIsAuditor())?'<div style="margin-bottom:14px"><button class="btn btn-small" data-page="Directory">Open Directory →</button></div>':'')+'<div class="card"><div class="table-wrap"><table id="data-table"><thead><tr><th>CONNECTOR</th><th>ID</th><th>STATUS</th><th>DETAIL</th><th>ACTION</th></tr></thead><tbody><tr><td colspan="5">Loading integrations…</td></tr></tbody></table></div></div>';
}
function performancePage(){
return head("Performance monitoring","Live ITSM performance from portal data: backlog, volumes, resolution times and SLA compliance. Latency percentiles still have no data source — the app keeps no request-timing log.",'<button class="btn" data-action="export">↓ Export</button>')
+'<div class="grid kpi-grid">'
+kpi("Open tickets + incidents",'<span id="eo-perf-open">—</span>',"From the live analytics summary","◷")
+kpi("Mean time to resolve",'<span id="eo-perf-mttr">—</span>',"Resolved tickets + incidents, hours","◷","green")
+kpi("SLA compliance",'<span id="eo-perf-sla">—</span>',"No SLA engine installed yet — shows 0/0","◷")
+kpi("Assets / services",'<span id="eo-perf-cmdb">—</span>',"From the live CMDB inventory","▣","green")
+'</div><div class="grid section-grid">'
+'<div class="card"><div class="card-head"><h3>Ticket volumes — last 30 days</h3><span>GET /api/v1/analytics/volumes</span></div><div id="eo-perf-volumes"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>Backlog by status</h3><span>GET /api/v1/analytics/summary</span></div><div id="eo-perf-backlog"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>Mean time to first response / resolve</h3><span>GET /api/v1/analytics/mttr</span></div><div id="eo-perf-mttr-detail"><div class="empty-note">Loading…</div></div></div>'
+'<div class="card"><div class="card-head"><h3>Unavailable metrics</h3><span>Honest gaps</span></div><div class="list-row"><span>API latency percentiles (p50/p95/p99)</span><b>Not available</b></div><div class="list-row"><span>Portal availability / public-site latency</span><b>Not available</b></div><div class="list-row"><span>App-launch latency</span><b>Not available</b></div><p class="muted" style="font-size:11px">The app keeps no per-request timing log and cannot observe nginx / Cloudflare from inside the process, so no latency percentiles or availability figures are shown. ITSM figures above are live.</p></div>'
+'</div>';
}
/* I5 (2026-11-15): live performance dashboard. Simple bar/list rendering, */
/* no chart library. A role the server refuses sees the server's refusal,  */
/* never invented numbers.                                                  */
async function hydratePerformance(){
const put=(sel,html)=>{const el=document.querySelector(sel);if(el)el.innerHTML=html;};
const putKpi=(sel,v)=>{const el=document.querySelector(sel);if(el)el.textContent=v;};
const bars=pairs=>{
const max=Math.max(1,...pairs.map(p=>p[1]));
return pairs.map(p=>'<div class="list-row"><span>'+eoEsc(p[0])+'</span><span style="display:flex;align-items:center;gap:8px"><span style="display:inline-block;height:10px;background:#2f6fed;border-radius:2px;width:'+Math.max(2,Math.round(p[1]/max*120))+'px"></span><b>'+eoEsc(String(p[1]))+'</b></span></div>').join("");};
const rows=pairs=>pairs.map(p=>'<div class="list-row"><span>'+eoEsc(p[0])+'</span><b>'+eoEsc(String(p[1]))+'</b></div>').join("");
const settled=await Promise.allSettled([
eoFetch("/api/v1/analytics/summary").then(async r=>{const d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load analytics summary");return d;}),
eoFetch("/api/v1/analytics/mttr").then(async r=>{const d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load MTTR");return d;}),
eoFetch("/api/v1/analytics/volumes").then(async r=>{const d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load volumes");return d;}),
eoFetch("/api/v1/analytics/sla").then(async r=>{const d=await r.json();if(!r.ok)throw new Error(d.error||"Unable to load SLA");return d;})]);
const val=i=>settled[i].status==="fulfilled"?settled[i].value:null;
const err=i=>settled[i].status==="rejected"?(settled[i].reason.message||"Unavailable"):"";
const sum=val(0);
if(sum){
putKpi("#eo-perf-open",sum.open_total);
putKpi("#eo-perf-cmdb",sum.assets+" / "+sum.services);
put("#eo-perf-backlog",rows(Object.entries(sum.open_by_status||{}).sort((a,b)=>b[1]-a[1]))
+'<h3 style="font-size:12px;margin:14px 0 6px">By priority</h3>'+rows(Object.entries(sum.open_by_priority||{}).sort((a,b)=>b[1]-a[1])));
}else{
put("#eo-perf-backlog",'<div class="empty-note">Not available to your role: '+eoEsc(err(0))+'</div>');
putKpi("#eo-perf-open","—");putKpi("#eo-perf-cmdb","—");
}
const mttr=val(1);
if(mttr){
putKpi("#eo-perf-mttr",mttr.mean_time_to_resolve_hours??"—");
put("#eo-perf-mttr-detail",rows([["Mean time to first response (hours)",mttr.mean_time_to_first_response_hours??"—"],["Mean time to resolve (hours)",mttr.mean_time_to_resolve_hours??"—"],["Resolved records in scope",mttr.resolved_count]]));
}else{
put("#eo-perf-mttr-detail",'<div class="empty-note">Not available to your role: '+eoEsc(err(1))+'</div>');
putKpi("#eo-perf-mttr","—");
}
const vols=val(2);
if(vols){
const days=vols.volumes||[];
const last14=days.slice(-14).map(x=>[x.date,x.tickets_created+x.incidents_created]);
put("#eo-perf-volumes",'<p class="muted" style="font-size:11px">Tickets + incidents created per day (bars are relative to the busiest day).</p>'+bars(last14));
}else{
put("#eo-perf-volumes",'<div class="empty-note">Not available to your role: '+eoEsc(err(2))+'</div>');
}
const sla=val(3);
if(sla){
const ov=sla.overall||{};
putKpi("#eo-perf-sla",sla.sla_engine==="installed"?((ov.compliance_pct??"—")+"%"):"not installed");
}else{
putKpi("#eo-perf-sla","—");
}
}