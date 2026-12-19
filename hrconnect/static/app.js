"use strict";
const $ = (s, r = document) => r.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const ICON = {dashboard: "▦", candidates: "👤", approvals: "✔", assets: "💻", it_email: "✉", onboarding: "☰", bgv: "🛡", reports: "📊", users: "👥", settings: "⚙", form_builder: "🧩"};
const STATUS = {pending_approval: "Pending HR Approval", approved: "HR Approved", rejected: "Rejected", sent_back: "Sent Back", dropped: "Dropped"};
const ASSET = {requested: "Requested", arranged: "Arranged", provided: "Provided", pending: "Pending", not_available: "Not Available", not_applicable: "Not Applicable"};
const EXTRA = {under_process: "Under Process", complete: "Complete Onboarding", blocked: "Blocked", completed: "Completed", dropped: "Dropped", positive: "Positive", negative: "Negative"};
const ROLE = {super_admin: "Super Admin", hr_head: "HR Head", hr_admin: "HR Admin", hr_recruiter: "HR Recruiter", it_admin: "IT Admin", it_associate: "IT Associate"};
const stLabel = s => STATUS[s] || ASSET[s] || EXTRA[s] || s || "—";
const fmtVal = v => v === null || v === undefined ? "—" : Array.isArray(v) ? v.join(", ") : typeof v === "object" ? JSON.stringify(v) : String(v);
const S = {as: {q: "", status: "", assignee: "", open: "", page: 1}, me: null, route: "dashboard", cl: {q: "", status: "", joining: "", page: 1, sort: "created_at", dir: "desc"}, collapsed: false, notif: null, notifOpen: false};
const actions = {};

async function api(method, url, body) {
  const opt = {method, headers: {"X-Requested-With": "HRConnect"}, credentials: "same-origin"};
  if (body !== undefined) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
  const r = await fetch(url, opt);
  const data = await r.json().catch(() => ({error: "Unexpected server response."}));
  if (r.status === 401 && S.me && url !== "/api/login") { S.me = null; render(); }
  if (r.status === 403 && data.code === "password_change_required" && S.me && !S.me.user.must_change_password) { S.me.user.must_change_password = true; render(); }
  return {ok: r.ok, status: r.status, data};
}
function toast(msg, bad) {
  const el = document.createElement("div");
  el.className = "toast" + (bad ? " bad" : ""); el.textContent = msg;
  $("#toast").appendChild(el); setTimeout(() => el.remove(), 3500);
}
const can = (m, a) => (S.me.permissions[m] || []).includes(a);
const fmtDT = s => s ? new Date(s).toLocaleString([], {day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit"}) : "—";
const fmtD = s => s ? new Date(s + "T00:00:00").toLocaleDateString([], {day: "2-digit", month: "short", year: "numeric"}) : "—";
const pill = s => `<span class="pill ${esc(s)}">${esc(stLabel(s))}</span>`;
const closeOverlay = () => { $("#overlay").innerHTML = ""; };
function showOverlay(html, cls) {
  $("#overlay").innerHTML = `<div class="${cls}" data-stop="1">${html}</div>`;
}

/* ---------------- boot / render ---------------- */
async function boot() {
  const r = await api("GET", "/api/me");
  S.me = r.data.loggedIn ? r.data : null;
  render();
}
function render() {
  const root = $("#root");
  if (!S.me) { root.innerHTML = loginView(); return; }
  const nav = S.me.nav;
  if (!nav.find(n => n.key === S.route)) S.route = nav[0]?.key || "dashboard";
  root.innerHTML = `<div class="shell ${S.collapsed ? "collapsed" : ""}" id="shell">
    <aside class="sidebar"><div class="brand">🧭 <span class="lbl">HR Connect</span></div>
      <nav class="nav">${nav.map(n => `<a data-act="go" data-r="${n.key}" class="${S.route === n.key ? "active" : ""}" title="${esc(n.name)}"><span class="ic">${ICON[n.key] || "•"}</span><span class="lbl">${esc(n.name)}</span></a>`).join("")}</nav></aside>
    <div class="main"><div class="topbar">
      <button class="btn sm" data-act="toggleNav" title="Collapse menu">☰</button><div class="sp"></div>
      <div class="bell" style="position:relative"><button class="btn sm" data-act="bell">🔔</button><span class="dot ${S.notif && S.notif.unread ? "" : "hidden"}" id="dot">${S.notif ? S.notif.unread : ""}</span><div id="notifPanel" class="notif-panel hidden"></div></div>
      <div class="menu"><button class="btn sm profile" data-act="profileMenu" title="My profile">👤 <span class="pname">${esc(S.me.user.name)}</span> ▾</button>
        <div class="menu-list hidden" id="profileMenu" style="min-width:240px"><div class="pm-head"><b>${esc(S.me.user.name)}</b><br><small style="color:var(--muted)">${esc(S.me.user.username)} · ${esc(S.me.user.role_name)}</small></div>
          <button data-act="pwDialog">🔑 Change password</button><button data-act="logout">⎋ Sign out</button></div></div></div>
      <div class="page" id="page"><div class="skeleton">Loading…</div></div></div></div>`;
  if (S.me.user.must_change_password) {
    $("#page").innerHTML = `<div class="empty">Choose your own password to continue.</div>`;
    actions.pwDialog(null, null, true);
    return;
  }
  loadNotif(false);
  ({dashboard: viewDashboard, candidates: viewCandidates, approvals: viewApprovals, assets: viewAssets, onboarding: viewOnboarding, it_email: viewEmails, bgv: viewBgv, form_builder: viewFormBuilder, reports: viewReports, users: viewUsers, settings: viewSettings}[S.route] || viewDashboard)();
}
function loginView() {
  return `<div class="login-wrap"><form class="login-card" data-form="login"><h1>🧭 HR Connect</h1><p>Sign in to continue</p>
    <label class="fl">Username</label><input type="text" name="username" autocomplete="username" required autofocus/>
    <label class="fl">Password</label><input type="password" name="password" autocomplete="current-password" required/>
    <div class="err" id="loginErr"></div><button class="btn primary" style="width:100%;margin-top:16px">Sign in</button></form></div>`;
}

/* ---------------- notifications ---------------- */
async function loadNotif(openPanel) {
  const r = await api("GET", "/api/notifications"); if (!r.ok) return;
  S.notif = r.data;
  const dot = $("#dot"); if (dot) { dot.textContent = r.data.unread; dot.classList.toggle("hidden", !r.data.unread); }
  const p = $("#notifPanel");
  if (p && (openPanel || S.notifOpen)) {
    p.classList.remove("hidden");
    p.innerHTML = `<div class="notif"><button class="btn sm" data-act="readAll">Mark all read</button></div>` +
      `<div class="notif"><button class="btn sm primary" data-act="notifAll">View all history</button></div>` +
      (r.data.items.length ? r.data.items.map(n => `<div class="notif ${n.is_read ? "" : "unread"}" data-act="openNotif" data-id="${n.id}" data-c="${n.candidate_id || ""}"><b>${esc(n.title)}</b>${esc(n.message)}<br><small>${fmtDT(n.created_at)}</small></div>`).join("") : `<div class="empty">No notifications yet.</div>`);
  }
}
actions.bell = () => { S.notifOpen = !S.notifOpen; if (S.notifOpen) loadNotif(true); else $("#notifPanel").classList.add("hidden"); };
actions.readAll = async () => { await api("POST", "/api/notifications/read-all"); loadNotif(true); };
actions.openNotif = async t => { await api("POST", `/api/notifications/${t.dataset.id}/read`); S.notifOpen = false; $("#notifPanel").classList.add("hidden"); loadNotif(false); if (t.dataset.c) openDetail(+t.dataset.c); };

/* ---------------- navigation ---------------- */
actions.go = t => { S.route = t.dataset.r; if (S.route === "candidates" || S.route === "approvals") S.cl = {q: "", status: S.route === "approvals" ? "pending_approval" : "", joining: "", page: 1, sort: "created_at", dir: "desc"}; $("#shell")?.classList.remove("open"); render(); };
actions.toggleNav = () => { if (innerWidth < 760) $("#shell").classList.toggle("open"); else { S.collapsed = !S.collapsed; $("#shell").classList.toggle("collapsed", S.collapsed); } };
actions.logout = async () => { await api("POST", "/api/logout"); S.forcePw = false; closeOverlay(); S.me = null; S.notif = null; render(); };

/* ---------------- dashboard ---------------- */
actions.dashFilter = t => {
  const f = JSON.parse(t.dataset.f);
  if (t.dataset.t === "onboarding") { S.ob = {q: "", code: f.code || "", state: f.state || "", pending: f.pending || "", joining: f.joining || "", page: 1}; S.route = "onboarding"; render(); return; }
  if (t.dataset.t === "bgv") { S.bg = {q: "", status: f.status || "", page: 1}; S.route = "bgv"; render(); return; }
  if (t.dataset.t === "it_email") { S.em = {q: "", status: f.status || "", open: f.open || "", assignee: "", page: 1}; S.route = "it_email"; render(); return; }
  if (t.dataset.t === "assets") { S.as = {q: "", status: f.status || "", assignee: f.assignee || "", open: f.open || "", page: 1}; S.route = "assets"; render(); return; }
  S.cl = {q: "", status: f.status || "", joining: f.joining || "", page: 1, sort: "created_at", dir: "desc"};
  S.route = can("candidates", "view") ? "candidates" : "approvals"; render();
};

/* ---------------- candidates list ---------------- */
async function viewCandidates() { return listView(false); }
async function viewApprovals() { return listView(true); }
async function listView(approvals) {
  const c = S.cl, qs = new URLSearchParams({q: c.q, status: c.status, joining: c.joining, page: c.page, sort: c.sort, dir: c.dir, per_page: 12});
  for (const [k, v] of [...qs]) if (!v) qs.delete(k);
  const r = await api("GET", (approvals ? "/api/approvals?" : "/api/candidates?") + qs);
  if (!r.ok) { $("#page").innerHTML = `<div class="empty">${esc(r.data.error)}</div>`; return; }
  const {items, total, page, per_page} = r.data, pages = Math.max(1, Math.ceil(total / per_page));
  const th = (k, l) => `<th class="sortable" data-act="sort" data-k="${k}">${l}${c.sort === k ? (c.dir === "asc" ? " ▲" : " ▼") : ""}</th>`;
  $("#page").innerHTML = `<div class="toolbar"><h2 style="margin:0;flex:1">${approvals ? "HR Approvals" : "Candidate Management"}</h2>
    ${!approvals && can("candidates", "create") ? `<button class="btn primary" data-act="addCand">+ Add New Candidate</button>` : ""}</div>
    <div class="toolbar"><input type="text" id="q" placeholder="Search name, email, mobile, ID" value="${esc(c.q)}"/>
    <select id="fstatus"><option value="">All statuses</option>${Object.entries(STATUS).map(([k, v]) => `<option value="${k}" ${c.status === k ? "selected" : ""}>${v}</option>`).join("")}</select>
    <select id="fjoin"><option value="">Any joining date</option><option value="today" ${c.joining === "today" ? "selected" : ""}>Joining today</option><option value="upcoming" ${c.joining === "upcoming" ? "selected" : ""}>Joining in next 7 days</option></select>
    <button class="btn" data-act="applyFilter">Search</button><button class="btn" data-act="clearFilter">Clear</button>${approvals ? "" : `<button class="btn ${c.status === "dropped" ? "primary" : ""}" data-act="showDropped">Dropped candidates</button>`}</div>
    <div class="tablewrap"><table><thead><tr>${th("code", "ID")}${th("name", "Candidate")}<th>Designation</th><th>Department</th>${th("doj", "Joining")}${th("status", "Status")}<th>Recruiter</th><th></th></tr></thead><tbody>
    ${items.length ? items.map(i => `<tr><td>${esc(i.code)}</td><td><a href="#" data-act="view" data-id="${i.id}"><b>${esc(i.name)}</b></a><br><small style="color:var(--muted)">${esc(i.email)}</small></td><td>${esc(i.designation || "—")}</td><td>${esc(i.department || "—")}</td><td>${fmtD(i.doj)}</td><td>${pill(i.status)}${i.drop ? `<br><small style="color:var(--muted)">${fmtD(i.drop.date)}${i.drop.reason ? " · " + esc(i.drop.reason) : ""}</small>` : ""}</td><td>${esc(i.recruiter)}</td><td>${rowMenu(i, approvals)}</td></tr>`).join("") : `<tr><td colspan="8" class="empty">No candidates found.</td></tr>`}
    </tbody></table><div class="pager"><span>${total} record${total === 1 ? "" : "s"}</span><button class="btn sm" data-act="pg" data-d="-1" ${page <= 1 ? "disabled" : ""}>‹ Prev</button><span>Page ${page} / ${pages}</span><button class="btn sm" data-act="pg" data-d="1" ${page >= pages ? "disabled" : ""}>Next ›</button></div></div>`;
  $("#q").addEventListener("keydown", e => { if (e.key === "Enter") actions.applyFilter(); });
}
function rowMenu(i, approvals) {
  const dis = t => `<button disabled title="${t}">`;
  return `<span class="menu"><button class="btn sm" data-act="menu" data-id="${i.id}">⋮</button><div class="menu-list hidden" id="m${i.id}">
    <button data-act="view" data-id="${i.id}">View Details</button>
    ${i.can_edit ? `<button data-act="edit" data-id="${i.id}">Edit Candidate</button>` : ""}
    <button data-act="view" data-id="${i.id}" data-tab="activity">View Activity</button>
    ${i.can_resubmit ? `<button data-act="resubmit" data-id="${i.id}">Resubmit for Approval</button>` : ""}
    ${i.status === "pending_approval" && can("approvals", "approve") ? `<button data-act="decide" data-id="${i.id}">Approve / Reject…</button>` : ""}
    ${can("assets", "view") && i.status !== "pending_approval" && i.status !== "rejected" && i.status !== "sent_back" ? `<button data-act="view" data-id="${i.id}" data-tab="assets">View Assets</button>` : dis("Not available for this candidate") + "View Assets</button>"}
    ${i.status === "approved" && can("assets", "create") ? `<button data-act="raiseAssets" data-id="${i.id}">Raise Asset Request</button>` : ""}
    ${i.status === "approved" && (can("onboarding", "view") || can("it_email", "view")) ? `<button data-act="view" data-id="${i.id}" data-tab="onboarding">View Onboarding</button>` : dis("Available after approval") + "View Onboarding</button>"}
    ${i.status === "approved" && can("onboarding", "edit") ? `<button data-act="codeDialog" data-id="${i.id}">Enter Employee Code</button>` : ""}
    ${i.status === "approved" && can("bgv", "view") ? `<button data-act="view" data-id="${i.id}" data-tab="onboarding">View BGV</button>` : dis("Available after approval") + "View BGV</button>"}
    ${i.status !== "dropped" && (can("candidates", "edit_all") || can("onboarding", "edit") || can("candidates", "edit")) ? `<button data-act="dojDialog" data-id="${i.id}" data-doj="${esc(i.doj)}" data-name="${esc(i.name)}">Change DOJ</button>` : ""}
    ${i.status !== "dropped" && can("candidates", "delete") ? `<button data-act="dropDialog" data-id="${i.id}" data-name="${esc(i.name)}">Mark as Dropped</button>` : ""}</div></span>`;
}
actions.menu = (t, e) => { document.querySelectorAll(".menu-list").forEach(m => m.id !== "m" + t.dataset.id && m.classList.add("hidden")); $("#m" + t.dataset.id).classList.toggle("hidden"); e.stopPropagation(); };
actions.sort = t => { const k = t.dataset.k; S.cl.dir = S.cl.sort === k && S.cl.dir === "asc" ? "desc" : "asc"; S.cl.sort = k; S.cl.page = 1; render(); };
actions.pg = t => { S.cl.page += +t.dataset.d; render(); };
actions.applyFilter = () => { S.cl.q = $("#q").value; S.cl.status = $("#fstatus").value; S.cl.joining = $("#fjoin").value; S.cl.page = 1; render(); };
actions.showDropped = () => { S.cl = {q: "", status: "dropped", joining: "", page: 1, sort: "created_at", dir: "desc"}; render(); };
actions.clearFilter = () => { S.cl = {q: "", status: "", joining: "", page: 1, sort: "created_at", dir: "desc"}; render(); };
actions.view = (t, e) => { e.preventDefault(); openDetail(+t.dataset.id, t.dataset.tab); };

/* ---------------- candidate detail ---------------- */
const fieldVal = (f, v) => v === undefined || v === null || v === "" ? "—" :
  Array.isArray(v) ? v.join(", ") : f.field_type === "date" ? fmtD(v) : ["currency"].includes(f.field_type) ? "₹ " + Number(v).toLocaleString("en-IN") :
  f.field_type === "calculated" ? "₹ " + Number(v).toLocaleString("en-IN") : f.field_type === "percentage" ? v + " %" : v;
async function openDetail(id, tab) {
  closeOverlay();
  showOverlay(`<div class="skeleton">Loading…</div>`, "drawer");
  const [d, a, as] = await Promise.all([api("GET", `/api/candidates/${id}`), api("GET", `/api/candidates/${id}/activity`),
    can("assets", "view") ? api("GET", `/api/candidates/${id}/assets`) : Promise.resolve({ok: false, data: {}})]);
  const emp = can("onboarding", "view") || can("it_email", "view") ? await api("GET", `/api/candidates/${id}/employee`) : {ok: false};
  const obd = can("onboarding", "view") ? await api("GET", `/api/candidates/${id}/onboarding`) : {ok: false};
  const bgh = can("bgv", "view") && obd.ok && obd.data.applicable ? await api("GET", `/api/candidates/${id}/bgv`) : {ok: false};
  if (!d.ok) { showOverlay(`<div class="empty">${esc(d.data.error)}</div><button class="btn" data-act="close">Close</button>`, "drawer"); return; }
  S.detail = {id, d: d.data, a: a.data.items || [], as: as.ok ? as.data : null, emp: emp.ok ? emp.data : null, ob: obd.ok && obd.data.applicable ? obd.data : null, bgv: bgh.ok ? bgh.data : null, tab: tab || "details"}; drawDetail();
}
function drawDetail() {
  const {d, a, tab, id} = S.detail, c = d.candidate;
  const secs = {}; d.fields.forEach(f => (secs[f.section] = secs[f.section] || []).push(f));
  const det = Object.entries(secs).map(([s, fl]) => `<div class="sec">${esc(s)}</div><div class="grid2">${fl.filter(f => d.values[f.field_key] !== undefined).map(f => `<div class="kv"><div class="k">${esc(f.label)}</div><div class="v">${esc(fieldVal(f, d.values[f.field_key]))}</div></div>`).join("")}</div>`).join("") +
    (d.legacy.length ? `<div class="sec">Earlier form fields (kept)</div><div class="grid2">${d.legacy.map(l => `<div class="kv"><div class="k">${esc(l.label)}</div><div class="v">${esc(Array.isArray(l.value) ? l.value.join(", ") : l.value)}</div></div>`).join("")}</div>` : "") +
    (d.approvals.length ? `<div class="sec">Approval decisions</div>` + d.approvals.map(p => `<div class="kv"><div class="k">${fmtDT(p.decided_at)} · ${esc(p.decided_by)}</div><div class="v">${pill(p.decision)} ${esc(p.remarks || "")}</div></div>`).join("") : "");
  const tl = a.length ? `<div class="timeline">${a.map(x => `<div class="tl"><div class="t">${fmtDT(x.created_at)}</div><div class="a">${esc(x.activity)}${x.confidential ? " 🔒" : ""}</div><div class="d">By ${esc(x.user_name)} (${esc(x.user_role)})${x.previous_status || x.new_status ? `<br>Status: ${esc(stLabel(x.previous_status))} → ${esc(stLabel(x.new_status))}` : ""}${x.previous_value !== null || x.new_value !== null ? `<br>${esc(fmtVal(x.previous_value))} → ${esc(fmtVal(x.new_value))}` : ""}${x.remarks ? `<br>Remarks: ${esc(x.remarks)}` : ""}</div></div>`).join("")}</div>` : `<div class="empty">No activity yet.</div>`;
  showOverlay(`<div class="drawer-h"><div><h3>${esc(c.name)}</h3><small style="color:var(--muted)">${esc(c.code)} · Recruiter: ${esc(c.recruiter)}</small></div><div>${pill(c.status)} <button class="btn sm" data-act="close">✕</button></div></div>
    <div class="toolbar">${d.can.edit ? `<button class="btn sm" data-act="edit" data-id="${id}">Edit</button>` : ""}${d.can.resubmit ? `<button class="btn sm primary" data-act="resubmit" data-id="${id}">Resubmit for Approval</button>` : ""}${d.can.decide ? `<button class="btn sm good" data-act="decide" data-id="${id}">Approve / Reject / Send back</button>` : ""}</div>
    ${c.status === "dropped" && d.drop ? `<div class="warn-box" style="background:#fef2f2;border-color:#fca5a5"><b>Dropped on ${fmtD(d.drop.date)}.</b> ${d.drop.reason ? esc(d.drop.reason) + ". " : ""}${esc(d.drop.remarks || "")}<br><small>All pending work is closed. The record and history are kept.</small></div>` : ""}
    ${c.status === "sent_back" && d.approvals.length ? `<div class="warn-box"><b>Correction requested:</b> ${esc(d.approvals[d.approvals.length - 1].remarks || "")}</div>` : ""}
    <div class="tabs"><button data-act="tab" data-t="details" class="${tab === "details" ? "on" : ""}">Details</button><button data-act="tab" data-t="activity" class="${tab === "activity" ? "on" : ""}">Activity</button>${S.detail.as ? `<button data-act="tab" data-t="assets" class="${tab === "assets" ? "on" : ""}">Assets</button>` : ""}${S.detail.emp ? `<button data-act="tab" data-t="employee" class="${tab === "employee" ? "on" : ""}">Employee &amp; Email</button>` : ""}${S.detail.ob ? `<button data-act="tab" data-t="onboarding" class="${tab === "onboarding" ? "on" : ""}">Onboarding</button>` : ""}</div>
    ${tab === "details" ? det : tab === "assets" ? assetsTab(S.detail.as, c) : tab === "employee" ? employeeTab(S.detail.emp, c) : tab === "onboarding" ? onboardingTab(S.detail.ob, S.detail.bgv, c) : tl}`, "drawer");
}
actions.tab = t => { S.detail.tab = t.dataset.t; drawDetail(); };
actions.close = () => closeOverlay();

/* ---------------- candidate form (dynamic) ---------------- */
function condMet(cond, vals) {
  if (!cond) return true;
  const v = vals[cond.field], t = cond.value, op = cond.op || "eq";
  const hit = Array.isArray(v) ? (op === "in" ? v.some(x => t.includes(x)) : v.includes(t)) : (op === "in" ? t.includes(v) : v === t);
  return op === "neq" ? !hit : hit;
}
function inputFor(f, v) {
  const n = `name="${esc(f.field_key)}"`, dis = f.editable === false ? "disabled" : "";
  switch (f.field_type) {
    case "textarea": return `<textarea ${n} rows="3" ${dis}>${esc(v ?? "")}</textarea>`;
    case "number": case "currency": case "percentage": return `<input type="number" step="any" ${n} value="${esc(v ?? "")}" ${dis}/>`;
    case "date": return `<input type="date" ${n} value="${esc(v ?? "")}" ${dis}/>`;
    case "email": return `<input type="email" ${n} value="${esc(v ?? "")}" ${dis}/>`;
    case "phone": return `<input type="text" inputmode="tel" ${n} value="${esc(v ?? "")}" ${dis}/>`;
    case "dropdown": return `<select ${n} ${dis}><option value="">Select…</option>${f.options.map(o => `<option ${o === v ? "selected" : ""}>${esc(o)}</option>`).join("")}</select>`;
    case "yesno": return `<select ${n} ${dis}><option value="">Select…</option>${["Yes", "No"].map(o => `<option ${o === v ? "selected" : ""}>${o}</option>`).join("")}</select>`;
    case "radio": return f.options.map(o => `<label><input type="radio" ${n} value="${esc(o)}" ${o === v ? "checked" : ""} ${dis}/> ${esc(o)}</label>`).join(" ");
    case "multiselect": return `<div class="checks">${f.options.map(o => `<label><input type="checkbox" data-multi="${esc(f.field_key)}" value="${esc(o)}" ${(v || []).includes(o) ? "checked" : ""} ${dis}/> ${esc(o)}</label>`).join("")}</div>`;
    case "checkbox": return `<label><input type="checkbox" ${n} ${v ? "checked" : ""} ${dis}/> Yes</label>`;
    case "calculated": return `<input type="text" ${n} value="${esc(v ?? "")}" readonly style="background:#f1f5f9"/>`;
    default: return `<input type="text" ${n} value="${esc(v ?? "")}" ${dis}/>`;
  }
}
async function openForm(id) {
  showOverlay(`<div class="skeleton">Loading form…</div>`, "drawer");
  const fr = await api("GET", "/api/form/candidate");
  let vals = {}, cand = null;
  if (id) { const d = await api("GET", `/api/candidates/${id}`); vals = d.data.values; cand = d.data.candidate; }
  S.form = {fields: fr.data.fields.filter(f => f.is_active !== 0), id, confirm: false};
  const secs = {}; S.form.fields.forEach(f => (secs[f.section] = secs[f.section] || []).push(f));
  showOverlay(`<form data-form="candidate"><div class="drawer-h"><h3>${id ? "Edit " + esc(cand.name) : "Add New Candidate"}</h3><button type="button" class="btn sm" data-act="close">✕</button></div>
    <div id="dupBox"></div>
    ${Object.entries(secs).map(([s, fl]) => `<div class="sec">${esc(s)}</div><div class="grid2">${fl.map(f => `<div class="fld" data-key="${esc(f.field_key)}"><label class="fl">${esc(f.label)}${f.is_required ? " *" : ""}</label>${inputFor(f, vals[f.field_key])}<div class="err"></div></div>`).join("")}</div>`).join("")}
    <div style="margin-top:18px;display:flex;gap:8px"><button class="btn primary" id="saveBtn">${id ? "Save changes" : "Submit for HR Head approval"}</button><button type="button" class="btn" data-act="close">Cancel</button></div></form>`, "drawer");
  refreshForm();
}
function readForm() {
  const form = $("form[data-form=candidate]"), vals = {};
  S.form.fields.forEach(f => {
    const k = f.field_key;
    if (f.field_type === "multiselect") vals[k] = [...form.querySelectorAll(`[data-multi="${k}"]:checked`)].map(x => x.value);
    else if (f.field_type === "checkbox") vals[k] = form.elements[k].checked;
    else if (f.field_type === "radio") vals[k] = (form.querySelector(`[name="${k}"]:checked`) || {}).value || "";
    else if (form.elements[k] && f.editable !== false) vals[k] = form.elements[k].value;
  });
  return vals;
}
function refreshForm() {   // conditional visibility + live calculations
  const form = $("form[data-form=candidate]"); if (!form) return;
  const vals = readForm(), num = x => (x === "" || x === undefined ? NaN : Number(x));
  S.form.fields.forEach(f => form.querySelector(`.fld[data-key="${f.field_key}"]`).classList.toggle("hidden", !condMet(f.condition, vals)));
  const a = num(vals.offered_annual_ctc), c = num(vals.current_annual_ctc);
  if (form.elements.offered_monthly_ctc) form.elements.offered_monthly_ctc.value = a >= 0 ? (a / 12).toFixed(2) : "";
  if (form.elements.hike_percentage && a > 0 && c > 0) form.elements.hike_percentage.value = ((a - c) / c * 100).toFixed(2);
}
actions.addCand = () => openForm(null);
actions.edit = t => openForm(+t.dataset.id);
async function submitCandidate() {
  const form = $("form[data-form=candidate]"), btn = $("#saveBtn");
  form.querySelectorAll(".fld").forEach(x => { x.classList.remove("invalid"); $(".err", x).textContent = ""; });
  btn.disabled = true;
  const body = {values: readForm(), confirm_duplicate: S.form.confirm};
  const r = S.form.id ? await api("PUT", `/api/candidates/${S.form.id}`, body) : await api("POST", "/api/candidates", body);
  btn.disabled = false;
  if (r.status === 409 && r.data.duplicates) {
    $("#dupBox").innerHTML = `<div class="warn-box"><b>Possible duplicate</b> – an existing record has the same email or mobile:<ul style="margin:6px 0 6px 18px">${r.data.duplicates.map(x => `<li>${esc(x.candidate_code)} · ${esc(x.name)} · ${esc(STATUS[x.status] || x.status)} · by ${esc(x.recruiter)}</li>`).join("")}</ul>
      <button type="button" class="btn sm warn" data-act="dupConfirm">Submit anyway</button></div>`;
    $("#dupBox").scrollIntoView({block: "center"}); return;
  }
  if (!r.ok) {
    if (r.data.fields) { let first; for (const [k, m] of Object.entries(r.data.fields)) { const el = form.querySelector(`.fld[data-key="${k}"]`); if (el) { el.classList.add("invalid"); $(".err", el).textContent = m; first = first || el; } } first?.scrollIntoView({block: "center"}); }
    toast(r.data.error || "Could not save.", true); return;
  }
  closeOverlay(); toast(S.form.id ? "Candidate updated." : `Candidate ${r.data.code} submitted for HR Head approval.`); render();
}
actions.dupConfirm = () => { S.form.confirm = true; submitCandidate(); };

/* ---------------- approvals ---------------- */
actions.decide = (t, e) => { e.stopPropagation(); decideDialog(+t.dataset.id); };
function decideDialog(id) {
  closeOverlay();
  showOverlay(`<form data-form="decision" data-id="${id}"><h3>HR Head decision</h3><label class="fl">Remarks (required to reject or send back)</label><textarea name="remarks" rows="3"></textarea><div class="err" id="decErr"></div>
    <div style="display:flex;gap:8px;margin-top:14px;flex-wrap:wrap"><button class="btn good" data-d="approve">Approve</button><button class="btn warn" data-d="send_back">Send back</button><button class="btn bad" data-d="reject">Reject</button><button type="button" class="btn" data-act="close">Cancel</button></div></form>`, "modal");
}
async function submitDecision(form, decision) {
  const r = await api("POST", `/api/candidates/${form.dataset.id}/decision`, {decision, remarks: form.elements.remarks.value});
  if (!r.ok) { $("#decErr").textContent = r.data.error; return; }
  closeOverlay(); toast("Decision recorded."); render();
}
actions.resubmit = async t => {
  const r = await api("POST", `/api/candidates/${t.dataset.id}/resubmit`);
  if (!r.ok) { toast(r.data.error + (r.data.fields ? " Open Edit and fix the marked fields." : ""), true); return; }
  closeOverlay(); toast("Resubmitted for approval."); render();
};

/* ---------------- users ---------------- */
async function viewUsers() {
  const r = await api("GET", "/api/users");
  if (!r.ok) { $("#page").innerHTML = `<div class="empty">${esc(r.data.error)}</div>`; return; }
  S.users = r.data.users;
  $("#page").innerHTML = `<div class="toolbar"><h2 style="margin:0;flex:1">User Management</h2>${can("users", "create") ? `<button class="btn primary" data-act="addUser">+ Add User</button>` : ""}</div>
    <div class="tablewrap"><table><thead><tr><th>Name</th><th>Username</th><th>Email</th><th>Role</th><th>Status</th><th>Last login</th><th></th></tr></thead><tbody>
    ${S.users.map(u => `<tr><td><b>${esc(u.full_name)}</b></td><td>${esc(u.username)}</td><td>${esc(u.email)}</td><td><span class="pill role">${esc(u.role_name)}</span></td><td>${u.locked ? `<span class="pill rejected">Locked</span>` : u.is_active ? `<span class="pill approved">Active</span>` : `<span class="pill off">Inactive</span>`}</td><td>${fmtDT(u.last_login)}</td>
    <td>${can("users", "edit") ? `<button class="btn sm" data-act="editUser" data-id="${u.id}">Edit</button> ` : ""}${S.me.user.role === "super_admin" && u.role_key !== "super_admin" ? `<button class="btn sm" data-act="userPerms" data-id="${u.id}">Permissions</button>` : ""}</td></tr>`).join("")}</tbody></table></div>`;
}
async function roleOptions() { const m = await api("GET", "/api/meta/permissions"); S.meta = m.data; return m.data.roles; }
async function userDialog(u) {
  const roles = await roleOptions();
  showOverlay(`<form data-form="user" data-id="${u ? u.id : ""}"><h3>${u ? "Edit user" : "Add user"}</h3>
    <label class="fl">Full name</label><input type="text" name="full_name" value="${esc(u?.full_name)}" required/>
    <label class="fl">Username</label><input type="text" name="username" value="${esc(u?.username)}" ${u ? "disabled" : ""} required/>
    <label class="fl">Email</label><input type="email" name="email" value="${esc(u?.email)}" required/>
    <label class="fl">Role</label><select name="role_key">${roles.map(r => `<option value="${r.key}" ${u?.role_key === r.key ? "selected" : ""}>${esc(r.name)}</option>`).join("")}</select>
    <label class="fl">${u ? "New password (leave blank to keep)" : "Password"}</label><input type="password" name="password" autocomplete="new-password" ${u ? "" : "required"}/>
    <small style="color:var(--muted)">At least 10 characters with upper case, lower case and a digit.</small>
    ${u ? `<label class="fl"><input type="checkbox" name="is_active" ${u.is_active ? "checked" : ""}/> Active</label><label class="fl"><input type="checkbox" name="unlock"/> Unlock account</label>` : ""}
    <div class="err" id="userErr"></div><div style="display:flex;gap:8px;margin-top:14px"><button class="btn primary">Save</button><button type="button" class="btn" data-act="close">Cancel</button></div></form>`, "modal");
}
actions.addUser = () => userDialog(null);
actions.editUser = t => userDialog(S.users.find(u => u.id === +t.dataset.id));
async function saveUser(form) {
  const f = form.elements, id = form.dataset.id;
  const body = {full_name: f.full_name.value, email: f.email.value, role_key: f.role_key.value};
  if (f.password.value) body.password = f.password.value;
  if (id) { body.is_active = f.is_active.checked; body.unlock = f.unlock.checked; } else body.username = f.username.value;
  const r = id ? await api("PUT", `/api/users/${id}`, body) : await api("POST", "/api/users", body);
  if (!r.ok) { $("#userErr").textContent = r.data.error; return; }
  closeOverlay(); toast("User saved."); render();
}
function matrix(meta, state, extraCls) {
  const mods = meta.modules;
  return `<div class="tablewrap"><table class="matrix"><thead><tr><th>Module</th>${meta.actions.map(a => `<th>${a.replace("_", " ")}</th>`).join("")}</tr></thead><tbody>
    ${mods.map(m => `<tr><td>${esc(m.name)}${m.implemented ? "" : ` <small style="color:var(--muted)">(later phase)</small>`}</td>${meta.actions.map(a => `<td><input type="checkbox" class="${extraCls}" data-m="${m.key}" data-a="${a}" ${state(m.key, a) ? "checked" : ""}/></td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}
actions.userPerms = async t => {
  const id = +t.dataset.id; const [meta, p] = await Promise.all([api("GET", "/api/meta/permissions"), api("GET", `/api/users/${id}/permissions`)]);
  const u = S.users.find(x => x.id === id); S.meta = meta.data;
  showOverlay(`<div class="drawer-h"><h3>Permissions: ${esc(u.full_name)}</h3><button class="btn sm" data-act="close">✕</button></div>
    <p style="color:var(--muted);margin-bottom:10px">Ticks start from the ${esc(u.role_name)} role. Changes you save here apply to this user only.</p>
    ${matrix(meta.data, (m, a) => (p.data.effective[m] || []).includes(a), "upm")}
    <div style="margin-top:14px"><button class="btn primary" data-act="saveUserPerms" data-id="${id}">Save permissions</button></div>`, "drawer");
  S.rolePerm = p.data.role_permissions;
};
actions.saveUserPerms = async t => {
  const ov = [];
  document.querySelectorAll(".upm").forEach(cb => { const was = (S.rolePerm[cb.dataset.m] || []).includes(cb.dataset.a); if (cb.checked !== was) ov.push({module: cb.dataset.m, action: cb.dataset.a, allowed: cb.checked}); });
  const r = await api("PUT", `/api/users/${t.dataset.id}/permissions`, {overrides: ov});
  if (!r.ok) { toast(r.data.error, true); return; }
  closeOverlay(); toast("Permissions saved.");
};

/* ---------------- settings ---------------- */
async function viewSettings() {
  const [meta, cfg] = await Promise.all([api("GET", "/api/meta/permissions"), api("GET", "/api/config")]);
  if (!cfg.ok) { $("#page").innerHTML = `<div class="empty">${esc(cfg.data.error)}</div>`; return; }
  S.meta = meta.data; const dup = cfg.data.config.duplicate_check, isSuper = S.me.user.role === "super_admin";
  S.roleSel = S.roleSel || "hr_head";
  $("#page").innerHTML = `<h2>Settings</h2><div class="card"><b>Duplicate candidate check</b><div style="margin:8px 0">
    <label><input type="checkbox" id="dupOn" ${dup.enabled ? "checked" : ""}/> Warn on possible duplicates</label>
    <label style="margin-left:14px"><input type="checkbox" id="dupEmail" ${dup.fields.includes("email") ? "checked" : ""}/> Email</label>
    <label style="margin-left:10px"><input type="checkbox" id="dupMobile" ${dup.fields.includes("mobile") ? "checked" : ""}/> Mobile</label></div>
    ${can("settings", "edit") ? `<button class="btn primary sm" data-act="saveDup">Save</button>` : ""}</div>
    ${can("settings", "edit") ? `<div class="card" id="dropCard"></div>` : ""}
    ${isSuper ? `<div class="card"><b>Role permissions</b><div class="toolbar" style="margin-top:8px"><select id="roleSel">${meta.data.roles.filter(r => r.key !== "super_admin").map(r => `<option value="${r.key}" ${r.key === S.roleSel ? "selected" : ""}>${esc(r.name)}</option>`).join("")}</select></div><div id="roleMatrix"></div></div>` : ""}`;
  if (can("settings", "edit")) loadDrops();
  if (isSuper) { $("#page").insertAdjacentHTML("beforeend", `<div class="card" id="catCard"></div><div class="card" id="actCard"></div><div class="card" id="ruleCard"></div>`); loadRoleMatrix(); loadCats(); loadActs(); loadRules(); }
}
async function loadRoleMatrix() {
  const r = await api("GET", `/api/roles/${S.roleSel}/permissions`);
  $("#roleMatrix").innerHTML = matrix(S.meta, (m, a) => (r.data.permissions[m] || []).includes(a), "rpm") + `<div style="margin-top:12px"><button class="btn primary" data-act="saveRole">Save role permissions</button></div>`;
}
actions.saveRole = async () => {
  const perms = {}; document.querySelectorAll(".rpm:checked").forEach(cb => (perms[cb.dataset.m] = perms[cb.dataset.m] || []).push(cb.dataset.a));
  const r = await api("PUT", `/api/roles/${S.roleSel}/permissions`, {permissions: perms});
  toast(r.ok ? "Role permissions saved. Users get them on their next request." : r.data.error, !r.ok);
};
actions.saveDup = async () => {
  const fields = [$("#dupEmail").checked && "email", $("#dupMobile").checked && "mobile"].filter(Boolean);
  const r = await api("PUT", "/api/config/duplicate_check", {value: {enabled: $("#dupOn").checked, fields}});
  toast(r.ok ? "Saved." : r.data.error, !r.ok);
};

/* ---------------- global events ---------------- */
document.addEventListener("click", e => {
  if (!e.target.closest(".menu")) document.querySelectorAll(".menu-list").forEach(m => m.classList.add("hidden"));
  if (e.target.id === "overlay") { if (!S.forcePw) closeOverlay(); return; }
  const t = e.target.closest("[data-act]");
  if (t && actions[t.dataset.act]) { if (t.tagName === "A") e.preventDefault(); actions[t.dataset.act](t, e); }
});
document.addEventListener("submit", async e => {
  const f = e.target.closest("form[data-form]"); if (!f) return; e.preventDefault();
  const kind = f.dataset.form;
  if (kind === "login") {
    const r = await api("POST", "/api/login", {username: f.elements.username.value, password: f.elements.password.value});
    if (!r.ok) { $("#loginErr").textContent = r.data.error; return; }
    S.me = r.data; S.route = "dashboard"; render();
  } else if (kind === "candidate") submitCandidate();
  else if (kind === "decision") submitDecision(f, e.submitter?.dataset.d);
  else if (kind === "user") saveUser(f);
  else if (kind === "assetsave") saveAssetsDialog(f);
  else if (kind === "task") saveTask(f);
  else if (kind === "bgvform") saveBgv(f);
  else if (kind === "drop") saveDrop(f);
  else if (kind === "activity") addActivity(f);
  else if (kind === "field") saveField(f);
  else if (kind === "reportfilter") applyReportFilter(f);
  else if (kind === "assetreq") submitAssetReq(f);
  else if (kind === "category") addCategory(f);
  else if (kind === "code") saveCode(f);
  else if (kind === "doj") saveDoj(f);
  else if (kind === "emailedit") saveEmail(f);
  else if (kind === "password") savePassword(f);
});
document.addEventListener("input", e => { if (e.target.closest("form[data-form=candidate]")) refreshForm(); });
document.addEventListener("change", e => {
  if (e.target.id === "roleSel") { S.roleSel = e.target.value; loadRoleMatrix(); }
  else if (e.target.closest("form[data-form=candidate]")) refreshForm();
});
boot();

/* ================= Phase 3: assets ================= */
const dash = v => (v === null || v === undefined || v === "" ? "—" : esc(v));
function summaryChips(s, clickable) {
  return Object.keys(ASSET).map(k => `<${clickable ? "button" : "span"} class="pill ${k} chip" ${clickable ? `data-act="asFilter" data-s="${k}"` : ""}>${ASSET[k]}: ${s[k] || 0}</${clickable ? "button" : "span"}>`).join(" ");
}
function assetsTab(as, c) {
  const raise = c.status === "approved" && can("assets", "create") ? `<button class="btn sm primary" data-act="raiseAssets" data-id="${c.id}">+ Raise asset request</button>` : "";
  if (!as.items.length) return `<div class="empty">No assets requested yet.<br><br>${c.status === "approved" ? raise : "Asset requests open after HR Head approval."}</div>`;
  return `<div class="toolbar">${summaryChips(as.summary)} ${raise} ${as.items.some(i => i.can_edit) ? `<button class="btn sm primary" data-act="assetUpdateDrawer">Update assets</button>` : ""}</div>
    ${as.ready ? `<div class="warn-box" style="background:#f0fdf4;border-color:#86efac">All assets are provided or not applicable. Asset readiness: complete.</div>` : ""}
    <div class="tablewrap"><table><thead><tr><th>Asset</th><th>Status</th><th>Assigned to</th><th>Serial / IMEI</th><th>Arranged</th><th>Provided</th><th>Remarks</th></tr></thead><tbody>
    ${as.items.map(i => `<tr><td><b>${esc(i.asset_name)}</b><br><small style="color:var(--muted)">${esc(i.request_code)}</small></td><td>${pill(i.status)}</td><td>${dash(i.assignee)}</td><td>${dash(i.serial_number)}</td><td>${i.arranged_date ? fmtD(i.arranged_date) : "—"}</td><td>${i.provided_date ? fmtD(i.provided_date) : "—"}${i.provided_by ? `<br><small>${esc(i.provided_by)}</small>` : ""}</td><td>${dash(i.remarks)}</td></tr>`).join("")}</tbody></table></div>`;
}
actions.asFilter = t => { S.as.status = S.as.status === t.dataset.s ? "" : t.dataset.s; S.as.open = ""; S.as.page = 1; render(); };
actions.asClear = () => { S.as = {q: "", status: "", assignee: "", open: "", page: 1}; render(); };
actions.asApply = () => { S.as.q = $("#asq").value; S.as.status = $("#asStatus").value; S.as.assignee = $("#asAssignee")?.value || ""; S.as.open = ""; S.as.page = 1; render(); };
actions.asPg = t => { S.as.page += +t.dataset.d; render(); };
actions.bulkAssign = async () => {
  const ids = [...document.querySelectorAll(".asel:checked")].map(c => +c.value), v = $("#bulkAssignee").value;
  if (!ids.length) { toast("Tick at least one asset row.", true); return; }
  if (!v) { toast("Choose who to assign to.", true); return; }
  const r = await api("POST", "/api/assets/assign", {item_ids: ids, assignee_id: v === "none" ? null : +v});
  toast(r.ok ? `${r.data.updated} asset(s) updated.` : r.data.error, !r.ok); if (r.ok) render();
};
actions.raiseAssets = async t => {
  const id = +t.dataset.id; closeOverlay();
  showOverlay(`<div class="skeleton">Loading…</div>`, "modal");
  const [cat, have] = await Promise.all([api("GET", "/api/asset-categories"), api("GET", `/api/candidates/${id}/assets`)]);
  const taken = new Set((have.data.items || []).map(i => i.asset_name));
  showOverlay(`<form data-form="assetreq" data-id="${id}"><h3>Raise asset request</h3><p style="color:var(--muted);margin:4px 0 8px">Choose Yes for each asset the candidate needs.</p>
    ${cat.data.items.filter(c => c.is_active).map(c => `<div style="display:flex;justify-content:space-between;align-items:center;padding:6px 0;border-bottom:1px solid #eef2f7"><span>${esc(c.name)}</span>${taken.has(c.name) ? `<small style="color:var(--muted)">Already requested</small>` : `<select name="c${c.id}" style="width:90px"><option value="no">No</option><option value="yes">Yes</option></select>`}</div>`).join("")}
    <label class="fl">Notes for IT (optional)</label><textarea name="notes" rows="2"></textarea><div class="err" id="reqErr"></div>
    <div style="display:flex;gap:8px;margin-top:14px"><button class="btn primary">Send to IT</button><button type="button" class="btn" data-act="close">Cancel</button></div></form>`, "modal");
};
async function submitAssetReq(f) {
  const items = [...f.querySelectorAll("select[name^=c]")].map(s => ({category_id: +s.name.slice(1), required: s.value === "yes"}));
  const r = await api("POST", `/api/candidates/${f.dataset.id}/asset-requests`, {items, notes: f.elements.notes.value});
  if (!r.ok) { $("#reqErr").textContent = r.data.error; return; }
  closeOverlay(); toast(`Request ${r.data.code} sent to IT.`); render();
}

/* asset categories (Super Admin, inside Settings) */
async function loadCats() {
  const r = await api("GET", "/api/asset-categories"); if (!r.ok) return;
  $("#catCard").innerHTML = `<b>Asset categories</b><p style="color:var(--muted);margin:4px 0 8px">Items HR can request from IT. Inactive items stay on old requests but cannot be requested again.</p>
    <table><tbody>${r.data.items.map(c => `<tr><td>${esc(c.name)}</td><td>${c.needs_serial ? "serial required" : ""}</td><td>${c.is_active ? `<span class="pill approved">Active</span>` : `<span class="pill off">Inactive</span>`}</td><td><button class="btn sm" data-act="toggleCat" data-id="${c.id}" data-on="${c.is_active ? 0 : 1}">${c.is_active ? "Deactivate" : "Activate"}</button></td></tr>`).join("")}</tbody></table>
    <form data-form="category" class="toolbar" style="margin-top:10px"><input type="text" name="name" placeholder="New asset name, e.g. Monitor" required/><label><input type="checkbox" name="needs_serial"/> Needs serial / IMEI</label><button class="btn primary sm">Add asset</button></form>`;
}
actions.toggleCat = async t => { await api("PUT", `/api/asset-categories/${t.dataset.id}`, {is_active: t.dataset.on === "1"}); loadCats(); };
async function addCategory(f) {
  const r = await api("POST", "/api/asset-categories", {name: f.elements.name.value, needs_serial: f.elements.needs_serial.checked});
  toast(r.ok ? "Asset added." : r.data.error, !r.ok); if (r.ok) loadCats();
}

/* ================= Phase 4: employee code, email creation, DOJ ================= */
S.ob = {q: "", code: "", joining: "", page: 1};
S.em = {q: "", status: "", open: "", assignee: "", page: 1};
const EMAIL = {pending: "Pending", in_progress: "In Progress", created: "Created"};
const emailPill = s => s ? `<span class="pill ${s === "created" ? "provided" : s === "in_progress" ? "arranged" : "pending"}">${EMAIL[s]}</span>` : `<span class="pill off">No code yet</span>`;
const dayNote = n => n < 0 ? `<small style="color:var(--muted)">${-n} day${n === -1 ? "" : "s"} ago</small>` : n === 0 ? `<small style="color:var(--amber)"><b>Today</b></small>` : `<small style="color:var(--muted)">in ${n} day${n === 1 ? "" : "s"}</small>`;

actions.obApply = () => { S.ob = {q: $("#obq").value, code: $("#obcode").value, joining: $("#objoin").value, page: 1}; render(); };
actions.obClear = () => { S.ob = {q: "", code: "", joining: "", page: 1}; render(); };
actions.obPg = t => { S.ob.page += +t.dataset.d; render(); };

actions.codeDialog = (t, e) => {
  e?.stopPropagation(); closeOverlay();
  showOverlay(`<form data-form="code" data-id="${t.dataset.id}"><h3>${t.dataset.code ? "Correct Employee Code" : "Enter Employee Code"}</h3>
    <p style="color:var(--muted);margin:4px 0">Saving creates the email task for IT.${t.dataset.code ? " The old code is kept in history." : ""}</p>
    <label class="fl">Employee Code</label><input type="text" name="employee_code" value="${esc(t.dataset.code || "")}" required placeholder="e.g. EMP-1042"/><div class="err" data-e="employee_code"></div>
    <label class="fl">Actual date of joining (optional)</label><input type="date" name="actual_doj" value="${esc(t.dataset.adoj || "")}"/><div class="err" data-e="actual_doj"></div>
    <div class="err" id="codeErr"></div><div style="display:flex;gap:8px;margin-top:14px"><button class="btn primary">Save</button><button type="button" class="btn" data-act="close">Cancel</button></div></form>`, "modal");
};
async function saveCode(f) {
  f.querySelectorAll("[data-e]").forEach(x => (x.textContent = ""));
  const r = await api("POST", `/api/candidates/${f.dataset.id}/employee-code`, {employee_code: f.elements.employee_code.value, actual_doj: f.elements.actual_doj.value || null});
  if (!r.ok) { for (const [k, m] of Object.entries(r.data.fields || {})) { const el = f.querySelector(`[data-e="${k}"]`); if (el) el.textContent = m; } $("#codeErr").textContent = r.data.error; return; }
  closeOverlay(); toast("Employee Code saved. IT has an email task."); render();
}
actions.dojDialog = (t, e) => {
  e?.stopPropagation(); closeOverlay();
  showOverlay(`<form data-form="doj" data-id="${t.dataset.id}"><h3>Change Date of Joining</h3><p style="color:var(--muted);margin:4px 0">${esc(t.dataset.name)} · current: <b>${fmtD(t.dataset.doj)}</b></p>
    <label class="fl">New date of joining</label><input type="date" name="new_doj" required/><div class="err" data-e="new_doj"></div>
    <label class="fl">Reason</label><textarea name="reason" rows="3" required></textarea><div class="err" data-e="reason"></div>
    <small style="color:var(--muted)">HR Head, HR Admin, the recruiter and IT are notified. The old date stays in history.</small>
    <div class="err" id="dojErr"></div><div style="display:flex;gap:8px;margin-top:14px"><button class="btn primary">Change date</button><button type="button" class="btn" data-act="close">Cancel</button></div></form>`, "modal");
};
async function saveDoj(f) {
  f.querySelectorAll("[data-e]").forEach(x => (x.textContent = ""));
  const r = await api("POST", `/api/candidates/${f.dataset.id}/doj`, {new_doj: f.elements.new_doj.value, reason: f.elements.reason.value});
  if (!r.ok) { for (const [k, m] of Object.entries(r.data.fields || {})) { const el = f.querySelector(`[data-e="${k}"]`); if (el) el.textContent = m; } $("#dojErr").textContent = r.data.error; return; }
  closeOverlay(); toast("Date of joining updated. Everyone concerned was notified."); render();
}

function employeeTab(e, c) {
  const code = e.employee ? `<div class="grid2"><div class="kv"><div class="k">Employee Code</div><div class="v">${esc(e.employee.employee_code)}</div></div><div class="kv"><div class="k">Actual date of joining</div><div class="v">${e.employee.actual_doj ? fmtD(e.employee.actual_doj) : "—"}</div></div></div>` : `<div class="warn-box">Employee Code not entered yet.</div>`;
  const em = e.email ? `<div class="grid2"><div class="kv"><div class="k">Email status</div><div class="v">${emailPill(e.email.status)}</div></div><div class="kv"><div class="k">Official email ID</div><div class="v">${dash(e.email.official_email)}</div></div>
    <div class="kv"><div class="k">Assigned to</div><div class="v">${dash(e.email.assignee)}</div></div><div class="kv"><div class="k">Created</div><div class="v">${e.email.created_date ? fmtD(e.email.created_date) + " by " + esc(e.email.created_by) : "—"}</div></div></div>${e.email.remarks ? `<div class="kv"><div class="k">IT remarks</div><div class="v">${esc(e.email.remarks)}</div></div>` : ""}` : (e.employee ? `<div class="empty">No email task visible to you.</div>` : "");
  const hist = e.doj_history.length ? e.doj_history.map(h => `<div class="kv"><div class="k">${fmtDT(h.changed_at)} · ${esc(h.changed_by)}</div><div class="v">${fmtD(h.previous_doj)} → ${fmtD(h.new_doj)}${h.reason ? `<br><small style="font-weight:400">Reason: ${esc(h.reason)}</small>` : ""}</div></div>`).join("") : `<small style="color:var(--muted)">No changes. Original date kept.</small>`;
  return `<div class="toolbar">${e.can.enter_code ? `<button class="btn sm primary" data-act="codeDialog" data-id="${c.id}" data-code="${esc(e.employee?.employee_code || "")}" data-adoj="${esc(e.employee?.actual_doj || "")}">${e.employee ? "Correct Employee Code" : "Enter Employee Code"}</button>` : ""}${e.can.change_doj ? `<button class="btn sm" data-act="dojDialog" data-id="${c.id}" data-doj="${esc(e.doj)}" data-name="${esc(c.name)}">Change DOJ</button>` : ""}</div>
    <div class="sec">Joining</div><div class="kv"><div class="k">Date of joining</div><div class="v">${fmtD(e.doj)}</div></div><div class="sec">Employee record</div>${code}<div class="sec">Official email</div>${em}<div class="sec">Date of joining history</div>${hist}`;
}

async function viewEmails() {
  const m = S.em, qs = new URLSearchParams({q: m.q, status: m.status, open: m.open, assignee: m.assignee, page: m.page});
  for (const [k, v] of [...qs]) if (!v) qs.delete(k);
  const r = await api("GET", "/api/email-tasks?" + qs);
  if (!r.ok) { $("#page").innerHTML = `<div class="empty">${esc(r.data.error)}</div>`; return; }
  const {items, total, page, per_page, summary} = r.data, pages = Math.max(1, Math.ceil(total / per_page));
  const assign = can("it_email", "assign"); S.emItems = items;
  if (assign) { const ar = await api("GET", "/api/email-tasks/assignees"); S.emAssignees = ar.data.items || []; }
  $("#page").innerHTML = `<h2>IT &amp; Email Management</h2>
    <div class="toolbar">${Object.entries(EMAIL).map(([k, v]) => `<button class="pill chip ${k === "created" ? "provided" : k === "in_progress" ? "arranged" : "pending"}" data-act="emFilter" data-s="${k}">${v}: ${summary[k] || 0}</button>`).join(" ")}${m.status || m.open || m.q || m.assignee ? ` <button class="btn sm" data-act="emClear">Clear filters</button>` : ""}${assign ? ` &nbsp; Unassigned open: <b>${r.data.unassigned}</b>` : ""}</div>
    <div class="toolbar"><input type="text" id="emq" placeholder="Search name, ID, Employee Code or email" value="${esc(m.q)}"/>${assign ? `<select id="emAssignee"><option value="">Anyone</option><option value="unassigned" ${m.assignee === "unassigned" ? "selected" : ""}>Unassigned</option>${S.emAssignees.map(u => `<option value="${u.id}" ${String(u.id) === m.assignee ? "selected" : ""}>${esc(u.full_name)}</option>`).join("")}</select>` : ""}<button class="btn" data-act="emApply">Search</button></div>
    ${assign && items.length ? `<div class="toolbar"><select id="emBulk"><option value="">Assign selected to…</option>${S.emAssignees.map(u => `<option value="${u.id}">${esc(u.full_name)}</option>`).join("")}<option value="none">— Unassign —</option></select><button class="btn primary" data-act="emBulkAssign">Assign selected</button></div>` : ""}
    <div class="tablewrap"><table><thead><tr>${assign ? `<th></th>` : ""}<th>Candidate</th><th>Employee Code</th><th>Joining</th><th>Status</th><th>Official email</th><th>Assigned to</th><th></th></tr></thead><tbody>
    ${items.length ? items.map(i => `<tr>${assign ? `<td><input type="checkbox" class="emsel" value="${i.id}"/></td>` : ""}<td><a href="#" data-act="view" data-id="${i.candidate_id}" data-tab="employee"><b>${esc(i.candidate_name)}</b></a><br><small style="color:var(--muted)">${esc(i.candidate_code)}</small></td><td>${esc(i.employee_code)}</td><td>${fmtD(i.doj)}<br>${dayNote(i.days_to_join)}</td><td>${emailPill(i.status)}</td><td>${dash(i.official_email)}</td><td>${dash(i.assignee)}</td><td>${i.can_edit ? `<button class="btn sm" data-act="emEdit" data-id="${i.id}">Update</button>` : ""}</td></tr>`).join("") : `<tr><td colspan="8" class="empty">No email tasks yet. They appear when HR Admin enters an Employee Code.</td></tr>`}
    </tbody></table><div class="pager"><span>${total} task${total === 1 ? "" : "s"}</span><button class="btn sm" data-act="emPg" data-d="-1" ${page <= 1 ? "disabled" : ""}>‹ Prev</button><span>Page ${page} / ${pages}</span><button class="btn sm" data-act="emPg" data-d="1" ${page >= pages ? "disabled" : ""}>Next ›</button></div></div>`;
  $("#emq").addEventListener("keydown", e => { if (e.key === "Enter") actions.emApply(); });
}
actions.emFilter = t => { S.em.status = S.em.status === t.dataset.s ? "" : t.dataset.s; S.em.open = ""; S.em.page = 1; render(); };
actions.emClear = () => { S.em = {q: "", status: "", open: "", assignee: "", page: 1}; render(); };
actions.emApply = () => { S.em.q = $("#emq").value; S.em.assignee = $("#emAssignee")?.value || ""; S.em.open = ""; S.em.page = 1; render(); };
actions.emPg = t => { S.em.page += +t.dataset.d; render(); };
actions.emBulkAssign = async () => {
  const ids = [...document.querySelectorAll(".emsel:checked")].map(c => +c.value), v = $("#emBulk").value;
  if (!ids.length) { toast("Tick at least one task.", true); return; }
  if (!v) { toast("Choose who to assign to.", true); return; }
  const r = await api("POST", "/api/email-tasks/assign", {task_ids: ids, assignee_id: v === "none" ? null : +v});
  toast(r.ok ? `${r.data.updated} task(s) updated.` : r.data.error, !r.ok); if (r.ok) render();
};
actions.emEdit = t => {
  const i = S.emItems.find(x => x.id === +t.dataset.id);
  showOverlay(`<form data-form="emailedit" data-id="${i.id}"><h3>Email for ${esc(i.candidate_name)}</h3><small style="color:var(--muted)">Employee Code ${esc(i.employee_code)} · joining ${fmtD(i.doj)}</small>
    <label class="fl">Official email ID</label><input type="email" name="official_email" value="${esc(i.official_email || "")}" placeholder="name@company.com"/><div class="err" data-e="official_email"></div>
    <label class="fl">Status</label><select name="status" ${i.status === "created" ? "disabled" : ""}>${Object.entries(EMAIL).map(([k, v]) => `<option value="${k}" ${i.status === k ? "selected" : ""}>${v}</option>`).join("")}</select><div class="err" data-e="status"></div>
    <small style="color:var(--muted)">Saving an email ID marks it Created. You can edit the ID later; each change is recorded.</small>
    <label class="fl">Remarks</label><textarea name="remarks" rows="2">${esc(i.remarks || "")}</textarea>
    <div class="err" id="emailErr"></div><div style="display:flex;gap:8px;margin-top:14px"><button class="btn primary">Save</button><button type="button" class="btn" data-act="close">Cancel</button></div></form>`, "modal");
};
async function saveEmail(f) {
  f.querySelectorAll("[data-e]").forEach(x => (x.textContent = ""));
  const e = f.elements, body = {official_email: e.official_email.value, remarks: e.remarks.value};
  if (!e.status.disabled) body.status = e.status.value;
  if (!e.official_email.value && body.status !== "created") delete body.official_email;   // untouched blank = leave as is
  const r = await api("PUT", `/api/email-tasks/${f.dataset.id}`, body);
  if (!r.ok) { for (const [k, m] of Object.entries(r.data.fields || {})) { const el = f.querySelector(`[data-e="${k}"]`); if (el) el.textContent = m; } $("#emailErr").textContent = r.data.error; return; }
  closeOverlay(); toast("Saved. HR can see the update."); render();
}

/* ================= Asset Management: one row per candidate ================= */
async function viewAssets() {
  const a = S.as, qs = new URLSearchParams({q: a.q, status: a.status, assignee: a.assignee, open: a.open, page: a.page, per_page: 10});
  for (const [k, v] of [...qs]) if (!v) qs.delete(k);
  const r = await api("GET", "/api/assets/candidates?" + qs);
  if (!r.ok) { $("#page").innerHTML = `<div class="empty">${esc(r.data.error)}</div>`; return; }
  const {candidates, total, page, per_page, summary} = r.data, pages = Math.max(1, Math.ceil(total / per_page));
  const assign = can("assets", "assign");
  S.asCands = candidates;
  if (assign) { const ar = await api("GET", "/api/assets/assignees"); S.assignees = ar.data.items || []; }
  const opts = sel => `<option value="">Anyone</option>` + (assign ? `<option value="unassigned" ${sel === "unassigned" ? "selected" : ""}>Unassigned</option>` + S.assignees.map(u => `<option value="${u.id}" ${String(u.id) === sel ? "selected" : ""}>${esc(u.full_name)}</option>`).join("") : "");
  $("#page").innerHTML = `<h2>Asset Management</h2>
    <div class="toolbar">${summaryChips(summary, true)}${a.status || a.open || a.assignee || a.q ? ` <button class="btn sm" data-act="asClear">Clear filters</button>` : ""}</div>
    ${assign && r.data.pending_by_assignee ? `<div class="card" style="padding:10px 14px"><b>IT workload</b> &nbsp; Unassigned open: <b>${r.data.unassigned}</b>${r.data.pending_by_assignee.map(p => ` &nbsp;·&nbsp; ${esc(p.name)}: <b>${p.pending}</b> pending`).join("")}</div>` : ""}
    <div class="toolbar"><input type="text" id="asq" placeholder="Search candidate, ID or asset" value="${esc(a.q)}"/>
      <select id="asStatus"><option value="">All statuses</option>${Object.entries(ASSET).map(([k, v]) => `<option value="${k}" ${a.status === k ? "selected" : ""}>${v}</option>`).join("")}</select>
      ${assign ? `<select id="asAssignee">${opts(a.assignee)}</select>` : ""}<button class="btn" data-act="asApply">Search</button></div>
    ${assign && candidates.length ? `<div class="toolbar"><select id="bulkAssignee"><option value="">Assign open assets of ticked candidates to…</option>${S.assignees.map(u => `<option value="${u.id}">${esc(u.full_name)}</option>`).join("")}<option value="none">— Unassign —</option></select><button class="btn primary" data-act="bulkAssign">Assign</button></div>` : ""}
    <div class="tablewrap"><table><thead><tr>${assign ? `<th></th>` : ""}<th>Candidate</th><th>Joining</th><th>Raised assets and status</th><th>Ready</th><th>Assigned to</th><th></th></tr></thead><tbody>
    ${candidates.length ? candidates.map(c => { const done = c.items.filter(i => ["provided", "not_applicable"].includes(i.status)).length;
      return `<tr>${assign ? `<td><input type="checkbox" class="asel" value="${c.candidate_id}"/></td>` : ""}<td><a href="#" data-act="view" data-id="${c.candidate_id}" data-tab="assets"><b>${esc(c.candidate_name)}</b></a><br><small style="color:var(--muted)">${esc(c.candidate_code)} · ${esc(c.request_codes.join(", "))}</small></td>
      <td>${fmtD(c.doj)}<br>${dayNote(c.days_to_join)}</td>
      <td>${c.items.map(i => `<span class="pill ${i.status}" style="margin:2px 2px 2px 0">${esc(i.asset_name)} · ${esc(i.status_label)}</span>`).join("")}</td>
      <td>${c.ready ? `<span class="pill provided">✔ All ready</span>` : `${done}/${c.items.length}`}</td><td>${c.assignees.length ? esc(c.assignees.join(", ")) : "—"}</td>
      <td>${c.can_edit ? `<button class="btn sm primary" data-act="assetUpdate" data-id="${c.candidate_id}">Update assets</button>` : ""}</td></tr>`; }).join("") : `<tr><td colspan="7" class="empty">No asset requests found.</td></tr>`}
    </tbody></table><div class="pager"><span>${total} candidate${total === 1 ? "" : "s"}</span><button class="btn sm" data-act="asPg" data-d="-1" ${page <= 1 ? "disabled" : ""}>‹ Prev</button><span>Page ${page} / ${pages}</span><button class="btn sm" data-act="asPg" data-d="1" ${page >= pages ? "disabled" : ""}>Next ›</button></div></div>`;
  $("#asq").addEventListener("keydown", e => { if (e.key === "Enter") actions.asApply(); });
}
actions.bulkAssign = async () => {
  const ticked = [...document.querySelectorAll(".asel:checked")].map(c => +c.value), v = $("#bulkAssignee").value;
  const ids = S.asCands.filter(c => ticked.includes(c.candidate_id)).flatMap(c => c.items.filter(i => !["provided", "not_applicable"].includes(i.status)).map(i => i.id));
  if (!ticked.length) { toast("Tick at least one candidate.", true); return; }
  if (!ids.length) { toast("Those candidates have no open assets.", true); return; }
  if (!v) { toast("Choose who to assign to.", true); return; }
  const r = await api("POST", "/api/assets/assign", {item_ids: ids, assignee_id: v === "none" ? null : +v});
  toast(r.ok ? `${r.data.updated} asset(s) updated.` : r.data.error, !r.ok); if (r.ok) render();
};
actions.assetUpdate = t => assetDialog(S.asCands.find(c => c.candidate_id === +t.dataset.id));
actions.assetUpdateDrawer = () => { const d = S.detail; assetDialog({candidate_id: d.id, candidate_name: d.d.candidate.name, candidate_code: d.d.candidate.code, doj: d.d.candidate.doj, items: d.as.items, notes: null}); };
function assetDialog(c) {
  closeOverlay();
  const row = i => `<div class="astrow" data-iid="${i.id}" data-orig="${esc(i.status)}">
    <input type="checkbox" class="ast-tick" title="Tick = Provided" ${i.status === "provided" ? "checked" : ""} ${i.can_edit ? "" : "disabled"}/>
    <div><b>${esc(i.asset_name)}</b><br><small style="color:var(--muted)">${i.assignee ? "Assigned: " + esc(i.assignee) : "Unassigned"}${i.provided_date ? " · provided " + fmtD(i.provided_date) : ""}</small></div>
    <select class="ast-status" ${i.can_edit ? "" : "disabled"}>${Object.entries(ASSET).map(([k, v]) => `<option value="${k}" ${i.status === k ? "selected" : ""}>${v}</option>`).join("")}</select>
    ${i.needs_serial ? `<input type="text" class="ast-serial" placeholder="Serial / IMEI" value="${esc(i.serial_number || "")}" ${i.can_edit ? "" : "disabled"}/>` : `<span></span>`}
    <input type="text" class="ast-remarks" placeholder="Remarks" value="${esc(i.remarks || "")}" ${i.can_edit ? "" : "disabled"}/><div class="err" data-ie="${i.id}" style="grid-column:2/-1"></div></div>`;
  showOverlay(`<form data-form="assetsave" data-id="${c.candidate_id}"><div class="drawer-h"><div><h3>${esc(c.candidate_name)}</h3><small style="color:var(--muted)">${esc(c.candidate_code)} · joining ${fmtD(c.doj)}${c.notes ? " · Note: " + esc(c.notes) : ""}</small></div><button type="button" class="btn sm" data-act="close">✕</button></div>
    <div class="warn-box" style="background:#eff6ff;border-color:#93c5fd">Tick an asset to mark it <b>Provided</b>, or pick a status. No dates to type: today's date is recorded automatically for reports.</div>
    ${c.items.map(row).join("")}<div class="err" id="assetsErr"></div>
    <div style="display:flex;gap:8px;margin-top:14px;flex-wrap:wrap"><button class="btn primary">Save all</button><button type="button" class="btn" data-act="allProvided">Mark all provided</button><button type="button" class="btn" data-act="close">Cancel</button></div></form>`, "modal wide");
}
actions.allProvided = () => document.querySelectorAll(".astrow").forEach(r => { const s = r.querySelector(".ast-status"); if (!s.disabled) { s.value = "provided"; r.querySelector(".ast-tick").checked = true; } });
document.addEventListener("change", e => {
  const row = e.target.closest(".astrow"); if (!row) return;
  const sel = row.querySelector(".ast-status"), tick = row.querySelector(".ast-tick");
  if (e.target === tick) sel.value = tick.checked ? "provided" : (row.dataset.orig !== "provided" ? row.dataset.orig : "arranged");
  else if (e.target === sel) tick.checked = sel.value === "provided";
});
async function saveAssetsDialog(f) {
  f.querySelectorAll("[data-ie]").forEach(x => (x.textContent = "")); $("#assetsErr").textContent = "";
  const items = [...f.querySelectorAll(".astrow")].filter(r => !r.querySelector(".ast-status").disabled).map(r => ({
    id: +r.dataset.iid, status: r.querySelector(".ast-status").value, remarks: r.querySelector(".ast-remarks").value,
    ...(r.querySelector(".ast-serial") ? {serial_number: r.querySelector(".ast-serial").value} : {})}));
  const r = await api("PUT", `/api/candidates/${f.dataset.id}/assets`, {items});
  if (!r.ok) {
    for (const [id, e] of Object.entries(r.data.items || {})) { const el = f.querySelector(`[data-ie="${id}"]`); if (el) el.textContent = e.error; }
    $("#assetsErr").textContent = r.data.items ? "Nothing was saved. Fix the marked assets and save again." : r.data.error; return;
  }
  closeOverlay(); toast(r.data.updated ? `Saved ${r.data.updated} change(s). HR can see them now.` : "No changes to save."); render();
}

/* ================= Phase 5: onboarding page, checklist, BGV, drop ================= */
S.ob = {q: "", code: "", state: "", joining: "", page: 1};
S.bg = {q: "", status: "", page: 1};
async function viewOnboarding() {
  const o = S.ob, qs = new URLSearchParams({q: o.q, code: o.code, state: o.state, pending: o.pending || "", joining: o.joining, page: o.page});
  for (const [k, v] of [...qs]) if (!v) qs.delete(k);
  const r = await api("GET", "/api/onboarding?" + qs);
  if (!r.ok) { $("#page").innerHTML = `<div class="empty">${esc(r.data.error)}</div>`; return; }
  const {items, total, page, per_page} = r.data, pages = Math.max(1, Math.ceil(total / per_page));
  const showBlocked = S.me.user.role === "super_admin" || can("bgv", "view");
  const tab = (k, l) => `<button class="tabbtn ${o.state === k ? "on" : ""}" data-act="obState" data-s="${k}">${l}</button>`;
  $("#page").innerHTML = `<h2>Employee Onboarding</h2>
    <div class="tabs">${tab("", "All")}${tab("under_process", "Under Process")}${tab("complete", "Complete Onboarding")}${showBlocked ? tab("blocked", "Blocked") : ""}</div>
    <div class="toolbar"><input type="text" id="obq" placeholder="Search name, ID or Employee Code" value="${esc(o.q)}"/>
    <select id="obcode"><option value="">Any code status</option><option value="pending" ${o.code === "pending" ? "selected" : ""}>Employee Code pending</option><option value="entered" ${o.code === "entered" ? "selected" : ""}>Employee Code entered</option></select>
    <select id="objoin"><option value="">Any joining date</option><option value="today" ${o.joining === "today" ? "selected" : ""}>Joining today</option><option value="upcoming" ${o.joining === "upcoming" ? "selected" : ""}>Next 7 days</option></select>
    <button class="btn" data-act="obApply">Search</button><button class="btn" data-act="obClear">Clear</button></div>
    <div class="tablewrap"><table><thead><tr><th>Candidate</th><th>Joining</th><th>Onboarding</th><th>Pending activities</th><th>Employee Code</th><th>Email</th><th></th></tr></thead><tbody>
    ${items.length ? items.map(i => `<tr><td><a href="#" data-act="view" data-id="${i.id}" data-tab="onboarding"><b>${esc(i.name)}</b></a><br><small style="color:var(--muted)">${esc(i.candidate_code)}</small></td>
      <td>${fmtD(i.doj)}<br>${dayNote(i.days_to_join)}</td>
      <td>${pill(i.state)}${i.state === "blocked" && i.blocked_reason ? `<br><small style="color:var(--red)">${esc(i.blocked_reason)}</small>` : ""}</td>
      <td>${i.pending.length ? i.pending.map(p => `<span class="pill pending" style="margin:1px 2px 1px 0">${esc(p)}</span>`).join("") : `<span style="color:var(--muted)">None</span>`}</td>
      <td>${i.employee_code ? `<b>${esc(i.employee_code)}</b>` : `<span class="pill pending">Pending</span>`}</td><td>${i.official_email ? esc(i.official_email) : emailPill(i.email_status)}</td>
      <td><button class="btn sm" data-act="view" data-id="${i.id}" data-tab="onboarding">Checklist</button> ${i.can_enter_code ? `<button class="btn sm ${i.employee_code ? "" : "primary"}" data-act="codeDialog" data-id="${i.id}" data-code="${esc(i.employee_code || "")}" data-adoj="${esc(i.actual_doj || "")}">${i.employee_code ? "Correct code" : "Enter code"}</button> ` : ""}</td></tr>`).join("") : `<tr><td colspan="7" class="empty">No candidates found.</td></tr>`}
    </tbody></table><div class="pager"><span>${total} record${total === 1 ? "" : "s"}</span><button class="btn sm" data-act="obPg" data-d="-1" ${page <= 1 ? "disabled" : ""}>‹ Prev</button><span>Page ${page} / ${pages}</span><button class="btn sm" data-act="obPg" data-d="1" ${page >= pages ? "disabled" : ""}>Next ›</button></div></div>`;
  $("#obq").addEventListener("keydown", e => { if (e.key === "Enter") actions.obApply(); });
}
actions.obState = t => { S.ob.state = t.dataset.s; S.ob.page = 1; render(); };
actions.obApply = () => { S.ob = {q: $("#obq").value, code: $("#obcode").value, state: S.ob.state, joining: $("#objoin").value, page: 1}; render(); };
actions.obClear = () => { S.ob = {q: "", code: "", state: "", joining: "", page: 1}; render(); };

function onboardingTab(o, bgv, c) {
  const banner = o.status === "blocked"
    ? `<div class="warn-box" style="background:#fef2f2;border-color:#f87171"><b style="color:var(--red)">⛔ Onboarding is BLOCKED: BGV result is Negative.</b><br>${esc(o.blocked_reason || "")}<br><small>Completion stays blocked until the BGV result is corrected. Earlier history is kept.</small></div>`
    : o.status === "complete" ? `<div class="warn-box" style="background:#f0fdf4;border-color:#86efac"><b>✔ Onboarding is complete.</b> All mandatory activities are done.</div>`
    : o.status === "dropped" ? `<div class="warn-box">This candidate has dropped. No further work is needed.</div>`
    : `<div class="warn-box"><b>Under process.</b> Still pending: ${o.pending.map(p => `<span class="pill pending">${esc(p)}</span>`).join(" ") || "—"}</div>`;
  const rows = o.tasks.map(t => `<tr><td><b>${esc(t.name)}</b>${t.mandatory ? "" : ` <small style="color:var(--muted)">(optional)</small>`}${t.note ? `<br><small style="color:var(--muted)">${esc(t.note)}</small>` : ""}</td>
    <td>${t.responsible_roles.map(r => esc(ROLE[r] || r)).join(", ")}</td><td>${pill(t.status === "completed" ? "completed" : t.status)}</td>
    <td>${t.completed_at ? fmtDT(t.completed_at) + (t.completed_by ? "<br><small>" + esc(t.completed_by) + "</small>" : "") : "—"}</td><td>${dash(t.remarks)}</td>
    <td>${t.can_update ? `<button class="btn sm" data-act="taskDialog" data-cid="${c.id}" data-aid="${t.activity_id}" data-name="${esc(t.name)}" data-src="${t.source}" data-s="${t.status}">Update</button>` : ""}${t.can_update_bgv ? `<button class="btn sm primary" data-act="bgvDialog" data-cid="${c.id}" data-s="${esc(bgv && bgv.items.length ? bgv.items[bgv.items.length - 1].status : "pending")}">Update BGV</button>` : ""}</td></tr>`).join("");
  const hist = bgv && bgv.items.length ? `<div class="sec">BGV history</div>${bgv.items.slice().reverse().map(b => `<div class="kv"><div class="k">${fmtDT(b.at)} · ${esc(b.updated_by)}${b.received_date ? " · received " + fmtD(b.received_date) : ""}</div><div class="v">${pill(b.status)} ${esc(b.remarks || "")}</div></div>`).join("")}` : "";
  return `${banner}<div class="tablewrap"><table><thead><tr><th>Activity</th><th>Team</th><th>Status</th><th>Done</th><th>Remarks</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>${hist}`;
}
actions.taskDialog = t => {
  const opts = t.dataset.src === "assets" ? [["not_applicable", "No assets needed (Not Applicable)"], ["pending", "Pending"]] : [["completed", "Completed"], ["pending", "Pending"], ["not_applicable", "Not Applicable"]];
  closeOverlay(); showOverlay(`<form data-form="task" data-cid="${t.dataset.cid}" data-aid="${t.dataset.aid}"><h3>${esc(t.dataset.name)}</h3>
    <label class="fl">Status</label><select name="status">${opts.map(([k, v]) => `<option value="${k}" ${t.dataset.s === k ? "selected" : ""}>${v}</option>`).join("")}</select>
    <label class="fl">Remarks (optional)</label><textarea name="remarks" rows="2"></textarea><small style="color:var(--muted)">The completion date and your name are recorded automatically.</small>
    <div class="err" id="taskErr"></div><div style="display:flex;gap:8px;margin-top:14px"><button class="btn primary">Save</button><button type="button" class="btn" data-act="close">Cancel</button></div></form>`, "modal");
};
async function saveTask(f) {
  const r = await api("PUT", `/api/candidates/${f.dataset.cid}/onboarding/${f.dataset.aid}`, {status: f.elements.status.value, remarks: f.elements.remarks.value});
  if (!r.ok) { $("#taskErr").textContent = r.data.error; return; }
  const cid = +f.dataset.cid; closeOverlay(); toast("Activity updated."); render(); openDetail(cid, "onboarding");
}
actions.bgvDialog = t => {
  closeOverlay(); showOverlay(`<form data-form="bgvform" data-cid="${t.dataset.cid}"><h3>Update BGV status</h3>
    <label class="fl">BGV result</label><select name="status">${["pending", "positive", "negative"].map(k => `<option value="${k}" ${t.dataset.s === k ? "selected" : ""}>${EXTRA[k] || "Pending"}</option>`).join("")}</select>
    <label class="fl">Remarks (required for Negative)</label><textarea name="remarks" rows="3"></textarea><div class="err" data-e="remarks"></div>
    <small style="color:var(--muted)">Received date and your name are recorded automatically. A Negative result blocks onboarding completion.</small>
    <div class="err" id="bgvErr"></div><div style="display:flex;gap:8px;margin-top:14px"><button class="btn primary">Save</button><button type="button" class="btn" data-act="close">Cancel</button></div></form>`, "modal");
};
async function saveBgv(f) {
  const r = await api("POST", `/api/candidates/${f.dataset.cid}/bgv`, {status: f.elements.status.value, remarks: f.elements.remarks.value});
  if (!r.ok) { const e = f.querySelector("[data-e=remarks]"); if (e) e.textContent = (r.data.fields || {}).remarks || ""; $("#bgvErr").textContent = r.data.error; return; }
  const cid = +f.dataset.cid; closeOverlay(); toast("BGV status saved."); render(); openDetail(cid, "onboarding");
}
async function viewBgv() {
  const b = S.bg, qs = new URLSearchParams({q: b.q, status: b.status, page: b.page});
  for (const [k, v] of [...qs]) if (!v) qs.delete(k);
  const r = await api("GET", "/api/bgv?" + qs);
  if (!r.ok) { $("#page").innerHTML = `<div class="empty">${esc(r.data.error)}</div>`; return; }
  const {items, total, page, per_page, summary} = r.data, pages = Math.max(1, Math.ceil(total / per_page));
  $("#page").innerHTML = `<h2>BGV Management</h2><p style="color:var(--muted);margin-bottom:10px">Candidates where BGV is required. Pending or Positive never stops onboarding. Negative blocks it.</p>
    <div class="toolbar">${["pending", "positive", "negative"].map(k => `<button class="pill chip ${k === "positive" ? "provided" : k === "negative" ? "not_available" : "pending"}" data-act="bgFilter" data-s="${k}">${EXTRA[k] || "Pending"}: ${summary[k] || 0}</button>`).join(" ")}${b.status || b.q ? ` <button class="btn sm" data-act="bgClear">Clear</button>` : ""}
    <input type="text" id="bgq" placeholder="Search name or ID" value="${esc(b.q)}"/><button class="btn" data-act="bgApply">Search</button></div>
    <div class="tablewrap"><table><thead><tr><th>Candidate</th><th>Joining</th><th>BGV</th><th>Received</th><th>Remarks</th><th>Updated by</th><th></th></tr></thead><tbody>
    ${items.length ? items.map(i => `<tr><td><a href="#" data-act="view" data-id="${i.id}" data-tab="onboarding"><b>${esc(i.name)}</b></a><br><small style="color:var(--muted)">${esc(i.code)}</small></td><td>${fmtD(i.doj)}</td><td>${pill(i.status)}</td><td>${i.received_date ? fmtD(i.received_date) : "—"}</td><td>${dash(i.remarks)}</td><td>${dash(i.updated_by)}</td>
      <td>${i.can_edit ? `<button class="btn sm primary" data-act="bgvDialog" data-cid="${i.id}" data-s="${i.status}">Update BGV</button>` : ""}</td></tr>`).join("") : `<tr><td colspan="7" class="empty">No candidates need BGV.</td></tr>`}
    </tbody></table><div class="pager"><span>${total} record${total === 1 ? "" : "s"}</span><button class="btn sm" data-act="bgPg" data-d="-1" ${page <= 1 ? "disabled" : ""}>‹ Prev</button><span>Page ${page} / ${pages}</span><button class="btn sm" data-act="bgPg" data-d="1" ${page >= pages ? "disabled" : ""}>Next ›</button></div></div>`;
  $("#bgq").addEventListener("keydown", e => { if (e.key === "Enter") actions.bgApply(); });
}
actions.bgFilter = t => { S.bg.status = S.bg.status === t.dataset.s ? "" : t.dataset.s; S.bg.page = 1; render(); };
actions.bgClear = () => { S.bg = {q: "", status: "", page: 1}; render(); };
actions.bgApply = () => { S.bg.q = $("#bgq").value; S.bg.page = 1; render(); };
actions.bgPg = t => { S.bg.page += +t.dataset.d; render(); };

actions.dropDialog = async (t, e) => {
  e?.stopPropagation(); closeOverlay();
  const rr = await api("GET", "/api/drop-reasons");
  showOverlay(`<form data-form="drop" data-id="${t.dataset.id}"><h3>Mark as Dropped</h3><p style="color:var(--muted);margin:4px 0">${esc(t.dataset.name)}. The record and history are kept. All pending work for this candidate is closed.</p>
    <label class="fl">Reason</label><select name="reason"><option value="">Select…</option>${(rr.data.items || []).map(x => `<option>${esc(x)}</option>`).join("")}</select><div class="err" data-e="reason"></div>
    <label class="fl">Remarks</label><textarea name="remarks" rows="3"></textarea><div class="err" data-e="remarks"></div>
    <label class="fl">Drop date (today if left as is)</label><input type="date" name="drop_date" value="${new Date().toISOString().slice(0, 10)}" max="${new Date().toISOString().slice(0, 10)}"/><div class="err" data-e="drop_date"></div>
    <div class="err" id="dropErr"></div><div style="display:flex;gap:8px;margin-top:14px"><button class="btn bad">Mark as Dropped</button><button type="button" class="btn" data-act="close">Cancel</button></div></form>`, "modal");
};
async function saveDrop(f) {
  f.querySelectorAll("[data-e]").forEach(x => (x.textContent = ""));
  const r = await api("POST", `/api/candidates/${f.dataset.id}/drop`, {reason: f.elements.reason.value, remarks: f.elements.remarks.value, drop_date: f.elements.drop_date.value});
  if (!r.ok) { for (const [k, m] of Object.entries(r.data.fields || {})) { const el = f.querySelector(`[data-e="${k}"]`); if (el) el.textContent = m; } $("#dropErr").textContent = r.data.error; return; }
  closeOverlay(); toast("Candidate marked as dropped. History is kept."); render();
}

/* onboarding activities (Super Admin, inside Settings) */
async function loadActs() {
  const [r, meta] = await Promise.all([api("GET", "/api/onboarding-activities"), api("GET", "/api/meta/permissions")]); if (!r.ok) return;
  $("#actCard").innerHTML = `<b>Onboarding activities</b><p style="color:var(--muted);margin:4px 0 8px">Each approved candidate gets this checklist. Automatic ones follow the real work. Manual ones are ticked by the responsible team. Changes apply to everyone already onboarding.</p>
    <table><thead><tr><th style="text-align:left">Activity</th><th style="text-align:left">Responsible</th><th>Type</th><th>Mandatory</th><th>Active</th></tr></thead><tbody>${r.data.items.map(a => `<tr><td>${esc(a.name)}</td><td>${a.responsible_roles.map(x => esc(ROLE[x] || x)).join(", ")}</td><td>${a.source === "manual" ? "Manual" : "Automatic"}</td>
      <td style="text-align:center"><input type="checkbox" data-act="actToggle" data-id="${a.id}" data-f="is_mandatory" ${a.is_mandatory ? "checked" : ""}/></td><td style="text-align:center"><input type="checkbox" data-act="actToggle" data-id="${a.id}" data-f="is_active" ${a.is_active ? "checked" : ""}/></td></tr>`).join("")}</tbody></table>
    <form data-form="activity" style="margin-top:10px"><div class="toolbar"><input type="text" name="name" placeholder="New activity, e.g. Laptop policy sign-off" required/></div>
    <div class="checks">${meta.data.roles.map(x => `<label><input type="checkbox" name="roles" value="${x.key}"/> ${esc(x.name)}</label>`).join("")}</div><button class="btn primary sm" style="margin-top:8px">Add activity</button></form>`;
}
document.addEventListener("change", async e => {
  const t = e.target.closest("[data-act=actToggle]"); if (!t) return;
  const r = await api("PUT", `/api/onboarding-activities/${t.dataset.id}`, {[t.dataset.f]: t.checked});
  toast(r.ok ? "Saved." : r.data.error, !r.ok); if (!r.ok) loadActs();
});
async function addActivity(f) {
  const roles = [...f.querySelectorAll("input[name=roles]:checked")].map(x => x.value);
  const r = await api("POST", "/api/onboarding-activities", {name: f.elements.name.value, responsible_roles: roles});
  toast(r.ok ? "Activity added." : r.data.error, !r.ok); if (r.ok) loadActs();
}

/* ================= Phase 6: Form Builder ================= */
S.fb = null;
const FIELD_TYPES = [["text", "Single-line text"], ["textarea", "Multi-line text"], ["number", "Number"], ["currency", "Currency"], ["percentage", "Percentage"],
  ["date", "Date"], ["email", "Email"], ["phone", "Phone"], ["dropdown", "Dropdown"], ["multiselect", "Multi-select"], ["yesno", "Yes / No"],
  ["checkbox", "Checkbox"], ["radio", "Radio buttons"]];
const TYPE_NAME = Object.fromEntries([...FIELD_TYPES, ["calculated", "Calculated (automatic)"], ["file", "File upload"]]);
const OPTION_TYPES = ["dropdown", "multiselect", "radio"];
const ROLE_KEYS = Object.keys(ROLE);

async function viewFormBuilder(keepDraft) {
  if (!keepDraft || !S.fb) {
    const [f, v] = await Promise.all([api("GET", "/api/form/candidate"), api("GET", "/api/form/candidate/versions")]);
    if (!f.ok) { $("#page").innerHTML = `<div class="empty">${esc(f.data.error)}</div>`; return; }
    S.fb = {fields: f.data.fields.map(x => ({...x})), dirty: false, versions: v.data.items || [], current: v.data.current};
  }
  const fb = S.fb, secs = [];
  fb.fields.forEach(x => { if (!secs.includes(x.section)) secs.push(x.section); });
  const who = (x, k) => (x[k] && x[k].length ? x[k].map(r => ROLE[r] || r).join(", ") : "Everyone");
  const cond = x => { if (!x.condition) return "Always"; const t = fb.fields.find(y => y.field_key === x.condition.field);
    return `${esc(t ? t.label : x.condition.field)} ${x.condition.op === "neq" ? "is not" : x.condition.op === "in" ? "is one of" : "is"} <b>${esc(Array.isArray(x.condition.value) ? x.condition.value.join(" / ") : x.condition.value)}</b>`; };
  $("#page").innerHTML = `<div class="toolbar"><h2 style="margin:0;flex:1">Custom Form Builder</h2>
      <button class="btn" data-act="fbAdd">+ Add field</button><button class="btn" data-act="fbDiscard" ${fb.dirty ? "" : "disabled"}>Discard changes</button>
      <button class="btn primary" data-act="fbPublish" ${fb.dirty ? "" : "disabled"}>Publish new version</button></div>
    <div class="warn-box" style="background:#eff6ff;border-color:#93c5fd">This is the <b>candidate form</b> recruiters fill in. Publishing creates a new version. Candidates already saved keep every value they have, even for fields you remove or switch off.
      ${fb.dirty ? `<br><b style="color:var(--amber)">You have unpublished changes.</b>` : ""}</div>
    ${secs.map(s => `<div class="sec">${esc(s)}</div><div class="tablewrap" style="margin-bottom:10px"><table><thead><tr><th style="width:70px"></th><th>Field</th><th>Type</th><th>Required</th><th>Shown when</th><th>Who sees</th><th>Who edits</th><th></th></tr></thead><tbody>
      ${fb.fields.map((x, i) => x.section !== s ? "" : `<tr style="${x.is_active === false || x.is_active === 0 ? "opacity:.5" : ""}"><td><button class="btn sm" data-act="fbMove" data-i="${i}" data-d="-1" title="Move up">↑</button><button class="btn sm" data-act="fbMove" data-i="${i}" data-d="1" title="Move down">↓</button></td>
        <td><b>${esc(x.label)}</b>${x.is_system ? ` <span class="pill role">system</span>` : ""}${x.is_active === false || x.is_active === 0 ? ` <span class="pill off">off</span>` : ""}<br><small style="color:var(--muted)">${esc(x.field_key)}</small></td>
        <td>${esc(TYPE_NAME[x.field_type] || x.field_type)}${x.options && x.options.length ? `<br><small style="color:var(--muted)">${x.options.length} options</small>` : ""}</td><td>${x.is_required ? "Yes" : "No"}</td><td>${cond(x)}</td><td>${esc(who(x, "view_roles"))}</td><td>${esc(who(x, "edit_roles"))}</td>
        <td><button class="btn sm" data-act="fbEdit" data-i="${i}">Edit</button></td></tr>`).join("")}</tbody></table></div>`).join("")}
    <div class="card"><b>Version history</b><table style="margin-top:8px"><thead><tr><th style="text-align:left">Version</th><th style="text-align:left">Published</th><th style="text-align:left">By</th><th>Fields</th><th>Candidates on it</th><th></th></tr></thead><tbody>
      ${fb.versions.map(v => `<tr><td>v${v.version_no}${v.id === fb.current ? ` <span class="pill approved">current</span>` : ""}</td><td>${fmtDT(v.created_at)}</td><td>${dash(v.by_name)}</td><td style="text-align:center">${v.fields}</td><td style="text-align:center">${v.candidates}</td><td><button class="btn sm" data-act="fbPreview" data-id="${v.id}" data-n="${v.version_no}">View</button></td></tr>`).join("")}</tbody></table></div>`;
}
actions.fbDiscard = () => { S.fb = null; viewFormBuilder(); };
actions.fbMove = t => {
  const i = +t.dataset.i, d = +t.dataset.d, f = S.fb.fields; let j = i + d;
  while (j >= 0 && j < f.length && f[j].section !== f[i].section) j += d;
  if (j < 0 || j >= f.length) return;
  [f[i], f[j]] = [f[j], f[i]]; S.fb.dirty = true; viewFormBuilder(true);
};
actions.fbPreview = async t => {
  const r = await api("GET", `/api/form/candidate/versions/${t.dataset.id}`);
  showOverlay(`<div class="drawer-h"><h3>Form version v${esc(t.dataset.n)}</h3><button class="btn sm" data-act="close">✕</button></div><p style="color:var(--muted);margin-bottom:8px">Read only. This is exactly what candidates saved on this version were asked.</p>
    <table><tbody>${r.data.fields.map(x => `<tr><td>${esc(x.label)}<br><small style="color:var(--muted)">${esc(x.field_key)}</small></td><td>${esc(TYPE_NAME[x.field_type] || x.field_type)}</td><td>${x.is_required ? "Required" : ""}</td><td>${x.is_active ? "" : "off"}</td></tr>`).join("")}</tbody></table>`, "drawer");
};
actions.fbAdd = () => fieldDialog(null);
actions.fbEdit = t => fieldDialog(+t.dataset.i);
function fieldDialog(i) {
  const fb = S.fb, x = i === null ? {field_type: "text", section: "Basic Details", is_required: 0, is_active: 1, options: [], validation: {}, view_roles: [], edit_roles: []} : fb.fields[i];
  const sections = [...new Set(fb.fields.map(f => f.section))], isNew = i === null, locked = !!x.is_system;
  const cond = x.condition || {}, others = fb.fields.filter((f, k) => k !== i && f.field_type !== "calculated");
  const roleBoxes = (name, sel) => ROLE_KEYS.filter(r => r !== "super_admin").map(r => `<label><input type="checkbox" name="${name}" value="${r}" ${(sel || []).includes(r) ? "checked" : ""}/> ${esc(ROLE[r])}</label>`).join("");
  closeOverlay();
  showOverlay(`<form data-form="field" data-i="${isNew ? "" : i}"><div class="drawer-h"><h3>${isNew ? "Add field" : "Edit field"}</h3><button type="button" class="btn sm" data-act="close">✕</button></div>
    <label class="fl">Label shown to users</label><input type="text" name="label" value="${esc(x.label || "")}" required/>
    <div class="grid2"><div><label class="fl">Field key (fixed once saved)</label><input type="text" name="field_key" value="${esc(x.field_key || "")}" ${isNew ? "" : "disabled"} placeholder="auto from label"/></div>
    <div><label class="fl">Type ${isNew ? "" : "(fixed once saved)"}</label><select name="field_type" ${isNew ? "" : "disabled"}>${(x.field_type === "calculated" || x.field_type === "file" ? [[x.field_type, TYPE_NAME[x.field_type]]] : FIELD_TYPES).map(([k, v]) => `<option value="${k}" ${x.field_type === k ? "selected" : ""}>${v}</option>`).join("")}</select></div></div>
    <label class="fl">Section</label><input type="text" name="section" list="fbSections" value="${esc(x.section || "")}" required/><datalist id="fbSections">${sections.map(s => `<option value="${esc(s)}">`).join("")}</datalist>
    <div style="display:flex;gap:18px;margin-top:10px"><label><input type="checkbox" name="is_required" ${x.is_required ? "checked" : ""}/> Required</label><label><input type="checkbox" name="is_active" ${x.is_active === false || x.is_active === 0 ? "" : "checked"} ${locked ? "disabled" : ""}/> Active${locked ? " (system field)" : ""}</label></div>
    <div id="fbOpts" class="${OPTION_TYPES.includes(x.field_type) ? "" : "hidden"}"><label class="fl">Options (one per line)</label><textarea name="options" rows="5">${esc((x.options || []).join("\n"))}</textarea></div>
    <div class="grid2" id="fbLen"><div><label class="fl">Max length (text)</label><input type="number" name="max_length" min="1" value="${esc(x.validation.max_length ?? "")}"/></div><div></div></div>
    <div class="grid2" id="fbNum"><div><label class="fl">Minimum (numbers)</label><input type="number" step="any" name="min" value="${esc(x.validation.min ?? "")}"/></div><div><label class="fl">Maximum (numbers)</label><input type="number" step="any" name="max" value="${esc(x.validation.max ?? "")}"/></div></div>
    <div class="sec">Show this field only when…</div>
    <div class="grid2"><div><select name="cond_field"><option value="">Always show</option>${others.map(f => `<option value="${esc(f.field_key)}" ${cond.field === f.field_key ? "selected" : ""}>${esc(f.label)}</option>`).join("")}</select></div>
    <div style="display:flex;gap:6px"><select name="cond_op" style="width:130px"><option value="eq" ${cond.op !== "neq" && cond.op !== "in" ? "selected" : ""}>is</option><option value="neq" ${cond.op === "neq" ? "selected" : ""}>is not</option><option value="in" ${cond.op === "in" ? "selected" : ""}>is one of</option></select>
    <input type="text" name="cond_value" placeholder="value (a, b for several)" value="${esc(Array.isArray(cond.value) ? cond.value.join(", ") : cond.value ?? "")}"/></div></div>
    <div class="sec">Who can see it (none ticked = everyone)</div><div class="checks">${roleBoxes("view_roles", x.view_roles)}</div>
    <div class="sec">Who can edit it (none ticked = everyone who can fill the form)</div><div class="checks">${roleBoxes("edit_roles", x.edit_roles)}</div>
    <small style="color:var(--muted)">Super Admin always sees and edits everything.</small>
    <div class="err" id="fieldErr"></div><div style="display:flex;gap:8px;margin-top:14px"><button class="btn primary">Apply to draft</button><button type="button" class="btn" data-act="close">Cancel</button></div></form>`, "drawer");
  const sync = () => { const t = $("select[name=field_type]").value; $("#fbOpts").classList.toggle("hidden", !OPTION_TYPES.includes(t));
    $("#fbLen").classList.toggle("hidden", !["text", "textarea"].includes(t)); $("#fbNum").classList.toggle("hidden", !["number", "currency", "percentage"].includes(t)); };
  sync(); $("select[name=field_type]").addEventListener("change", sync);
}
function saveField(f) {
  const e = f.elements, fb = S.fb, idx = f.dataset.i === "" ? null : +f.dataset.i, old = idx === null ? {} : fb.fields[idx];
  const label = e.label.value.trim(); if (!label) { $("#fieldErr").textContent = "A label is required."; return; }
  let key = idx === null ? (e.field_key.value.trim() || label).toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "") : old.field_key;
  if (idx === null && /^[0-9]/.test(key)) key = "f_" + key;
  if (idx === null && fb.fields.some(x => x.field_key === key)) { $("#fieldErr").textContent = "That field key already exists."; return; }
  const type = idx === null ? e.field_type.value : old.field_type;
  const options = e.options.value.split("\n").map(s => s.trim()).filter(Boolean);
  if (OPTION_TYPES.includes(type) && !options.length) { $("#fieldErr").textContent = "Add at least one option."; return; }
  const validation = {}; ["max_length", "min", "max"].forEach(k => { if (e[k] && e[k].value !== "" && !e[k].closest(".hidden")) validation[k] = Number(e[k].value); });
  let condition = null;
  if (e.cond_field.value) {
    const raw = e.cond_value.value.trim(), op = e.cond_op.value;
    if (!raw) { $("#fieldErr").textContent = "Enter the value that makes this field appear."; return; }
    condition = {field: e.cond_field.value, op, value: op === "in" ? raw.split(",").map(s => s.trim()).filter(Boolean) : raw};
  }
  const pick = n => [...f.querySelectorAll(`input[name=${n}]:checked`)].map(x => x.value);
  const field = {...old, field_key: key, label, field_type: type, section: e.section.value.trim() || "General", is_required: e.is_required.checked ? 1 : 0,
    is_active: old.is_system ? 1 : (e.is_active.checked ? 1 : 0), options: OPTION_TYPES.includes(type) ? options : [], validation, condition, view_roles: pick("view_roles"), edit_roles: pick("edit_roles")};
  if (idx === null) fb.fields.push(field); else fb.fields[idx] = field;
  fb.dirty = true; closeOverlay(); viewFormBuilder(true);
}
actions.fbPublish = async () => {
  const keep = ["field_key", "label", "field_type", "section", "is_required", "options", "condition", "validation", "view_roles", "edit_roles", "is_active"];
  const r = await api("PUT", "/api/form/candidate", {fields: S.fb.fields.map(x => Object.fromEntries(keep.map(k => [k, x[k]])))});
  if (!r.ok) { toast(r.data.error || "Could not publish.", true); return; }
  S.fb = null; toast("New form version published. New submissions use it now."); viewFormBuilder();
};

/* ================= Phase 6: notification rules + history ================= */
async function loadRules() {
  const r = await api("GET", "/api/notification-rules"); if (!r.ok || !$("#ruleCard")) return;
  const roles = r.data.roles.filter(x => x.key !== "super_admin"), blocked = new Set(r.data.blocked_roles);
  $("#ruleCard").innerHTML = `<b>Notification rules</b><p style="color:var(--muted);margin:4px 0 8px">Choose who is told about each event. Changes save as you tick. Events marked 🔒 hold confidential HR or BGV details, so IT roles can never receive them.</p>
    <div class="tablewrap"><table class="matrix"><thead><tr><th>Event</th><th>On</th>${roles.map(x => `<th>${esc(x.name)}</th>`).join("")}<th>Owner</th><th>Assignee</th></tr></thead><tbody>
    ${r.data.items.map(ev => `<tr data-ev="${ev.event}"><td>${ev.confidential ? "🔒 " : ""}${esc(ev.label)}</td><td><input type="checkbox" class="rl-on" ${ev.enabled ? "checked" : ""}/></td>
      ${roles.map(x => `<td><input type="checkbox" class="rl-role" value="${x.key}" ${ev.roles.includes(x.key) ? "checked" : ""} ${ev.confidential && blocked.has(x.key) ? "disabled title='Confidential'" : ""}/></td>`).join("")}
      <td><input type="checkbox" class="rl-owner" ${ev.notify_owner ? "checked" : ""}/></td><td><input type="checkbox" class="rl-assign" ${ev.notify_assignees ? "checked" : ""}/></td></tr>`).join("")}</tbody></table></div>
    <small style="color:var(--muted)">Owner = the recruiter or requester the work belongs to. Assignee = the IT user the task is assigned to. The person who did the action is never notified about their own action.</small>
    <div class="toolbar" style="margin-top:10px"><label>Send joining reminders <input type="number" id="remDays" min="1" max="14" value="${r.data.reminder_days}" style="width:70px"/> days ahead</label>
      <button class="btn sm" data-act="saveRemDays">Save</button><button class="btn sm" data-act="runReminders">Send reminders now</button></div>`;
}
document.addEventListener("change", async e => {
  const row = e.target.closest("tr[data-ev]"); if (!row || !e.target.matches(".rl-on,.rl-role,.rl-owner,.rl-assign")) return;
  const body = {enabled: row.querySelector(".rl-on").checked, roles: [...row.querySelectorAll(".rl-role:checked")].map(x => x.value),
    notify_owner: row.querySelector(".rl-owner").checked, notify_assignees: row.querySelector(".rl-assign").checked};
  const r = await api("PUT", `/api/notification-rules/${row.dataset.ev}`, body);
  toast(r.ok ? "Rule saved." : r.data.error, !r.ok); if (!r.ok) loadRules();
});
actions.saveRemDays = async () => { const r = await api("PUT", "/api/reminder-days", {days: +$("#remDays").value}); toast(r.ok ? "Saved." : r.data.error, !r.ok); };
actions.runReminders = async () => { const r = await api("POST", "/api/reminders/run"); toast(r.ok ? `${r.data.sent} reminder(s) sent.` : r.data.error, !r.ok); };

S.nh = {page: 1, unread: false};
actions.notifAll = () => { S.notifOpen = false; $("#notifPanel")?.classList.add("hidden"); S.nh = {page: 1, unread: false}; notifHistory(); };
async function notifHistory() {
  const h = S.nh, r = await api("GET", `/api/notifications?page=${h.page}&per_page=15${h.unread ? "&unread=1" : ""}`); if (!r.ok) return;
  const pages = Math.max(1, Math.ceil(r.data.total / r.data.per_page));
  showOverlay(`<div class="drawer-h"><h3>Notification history</h3><button class="btn sm" data-act="close">✕</button></div>
    <div class="toolbar"><label><input type="checkbox" id="nhUnread" ${h.unread ? "checked" : ""}/> Unread only</label><button class="btn sm" data-act="readAllHist">Mark all read</button><span style="color:var(--muted)">${r.data.total} notification${r.data.total === 1 ? "" : "s"}</span></div>
    ${r.data.items.length ? r.data.items.map(n => `<div class="notif ${n.is_read ? "" : "unread"}" data-act="openNotif" data-id="${n.id}" data-c="${n.candidate_id || ""}"><b>${esc(n.title)}</b>${esc(n.message)}<br><small>${fmtDT(n.created_at)}${n.is_read ? "" : " · unread"}</small></div>`).join("") : `<div class="empty">Nothing here.</div>`}
    <div class="pager"><button class="btn sm" data-act="nhPg" data-d="-1" ${h.page <= 1 ? "disabled" : ""}>‹ Newer</button><span>Page ${h.page} / ${pages}</span><button class="btn sm" data-act="nhPg" data-d="1" ${h.page >= pages ? "disabled" : ""}>Older ›</button></div>`, "drawer");
  $("#nhUnread").addEventListener("change", ev => { S.nh.unread = ev.target.checked; S.nh.page = 1; notifHistory(); });
}
actions.nhPg = t => { S.nh.page += +t.dataset.d; notifHistory(); };
actions.readAllHist = async () => { await api("POST", "/api/notifications/read-all"); notifHistory(); loadNotif(false); };

/* ================= Phase 7: charts, reports, Excel ================= */
S.rp = {key: "", filters: {}, page: 1};
const FILTER_PARAMS = ["date_from", "date_to", "created_from", "created_to", "recruiter", "department", "business_head", "reporting_manager", "status", "onboarding", "bgv", "asset_status"];
const rpQuery = (extra = {}) => { const q = new URLSearchParams(); for (const [k, v] of Object.entries(S.rp.filters)) if (v) q.set(k, v); for (const [k, v] of Object.entries(extra)) q.set(k, v); return q.toString(); };
async function viewReports() {
  const m = await api("GET", "/api/reports");
  if (!m.ok) { $("#page").innerHTML = `<div class="empty">${esc(m.data.error)}</div>`; return; }
  const {reports, options: o, can_export} = m.data;
  if (!reports.length) { $("#page").innerHTML = `<div class="empty">No reports are available for your role.</div>`; return; }
  if (!reports.find(r => r.key === S.rp.key)) { S.rp.key = reports[0].key; S.rp.filters = {}; S.rp.page = 1; }
  const r = await api("GET", `/api/reports/${S.rp.key}?${rpQuery({page: S.rp.page, per_page: 50})}`);
  if (!r.ok) { $("#page").innerHTML = `<div class="empty">${esc(r.data.error)}</div>`; return; }
  const d = r.data, f = S.rp.filters, groups = [...new Set(reports.map(x => x.group))];
  const sel = (name, label, list, val = x => x, txt = x => x) => list.length ? `<div><label class="fl">${label}</label><select name="${name}"><option value="">All</option>${list.map(x => `<option value="${esc(val(x))}" ${f[name] === String(val(x)) ? "selected" : ""}>${esc(txt(x))}</option>`).join("")}</select></div>` : "";
  const cell = (v, t) => v === null || v === undefined || v === "" ? "—" : t === "date" ? fmtD(String(v).slice(0, 10)) : t === "datetime" ? fmtDT(v) : t === "int" ? Number(v).toLocaleString("en-IN") : esc(v);
  const pages = Math.max(1, Math.ceil(d.total / d.per_page));
  $("#page").innerHTML = `<h2>Reports &amp; Analytics</h2><div class="rpwrap">
    <div class="rpnav">${groups.map(g => `<div class="sec" style="margin:10px 0 4px">${esc(g)}</div>${reports.filter(x => x.group === g).map(x => `<a href="#" data-act="rpPick" data-k="${x.key}" class="${x.key === S.rp.key ? "on" : ""}">${esc(x.title)}</a>`).join("")}`).join("")}</div>
    <div class="rpmain"><div class="card"><b style="font-size:16px">${esc(d.title)}</b><p style="color:var(--muted);margin:2px 0 10px">${esc(d.description)}</p>
      <form data-form="reportfilter"><div class="rpfilters">
        <div><label class="fl">Joining from</label><input type="date" name="date_from" value="${esc(f.date_from || "")}"/></div><div><label class="fl">Joining to</label><input type="date" name="date_to" value="${esc(f.date_to || "")}"/></div>
        <div><label class="fl">Submitted from</label><input type="date" name="created_from" value="${esc(f.created_from || "")}"/></div><div><label class="fl">Submitted to</label><input type="date" name="created_to" value="${esc(f.created_to || "")}"/></div>
        ${sel("recruiter", "Recruiter", o.recruiters, x => x.id, x => x.name)}${sel("department", "Department", o.departments)}${sel("business_head", "Business Head", o.business_heads)}${sel("reporting_manager", "Reporting Manager", o.managers)}
        ${sel("status", "Candidate status", o.statuses, x => x.key, x => x.label)}${sel("onboarding", "Onboarding", o.onboarding, x => x.key, x => x.label)}${sel("bgv", "BGV", o.bgv, x => x.key, x => x.label)}${sel("asset_status", "Asset status", o.asset_statuses, x => x.key, x => x.label)}
      </div><div class="toolbar" style="margin-top:10px"><button class="btn primary">Apply filters</button><button type="button" class="btn" data-act="rpClear">Clear</button>
      ${can_export ? `<button type="button" class="btn good" data-act="rpExport" style="margin-left:auto">⬇ Export to Excel</button>` : ""}</div></form></div>
      ${Object.keys(d.filters).length ? `<div class="toolbar">${Object.entries(d.filters).map(([k, v]) => `<span class="pill role">${esc(k)}: ${esc(v)}</span>`).join(" ")}</div>` : ""}
      <div class="tablewrap"><table><thead><tr>${d.columns.map(c => `<th ${c.type === "int" ? 'style="text-align:right"' : ""}>${esc(c.label)}</th>`).join("")}</tr></thead><tbody>
      ${d.rows.length ? d.rows.map(row => `<tr>${d.columns.map(c => `<td ${c.type === "int" ? 'style="text-align:right"' : ""}>${cell(row[c.key], c.type)}</td>`).join("")}</tr>`).join("") : `<tr><td colspan="${d.columns.length}" class="empty">No rows for these filters.</td></tr>`}
      </tbody></table><div class="pager"><span>${d.total} row${d.total === 1 ? "" : "s"}</span><button class="btn sm" data-act="rpPg" data-d="-1" ${d.page <= 1 ? "disabled" : ""}>‹ Prev</button><span>Page ${d.page} / ${pages}</span><button class="btn sm" data-act="rpPg" data-d="1" ${d.page >= pages ? "disabled" : ""}>Next ›</button></div></div></div></div>`;
}
actions.rpPick = (t, e) => { e.preventDefault(); S.rp = {key: t.dataset.k, filters: {}, page: 1}; render(); };
actions.rpClear = () => { S.rp.filters = {}; S.rp.page = 1; render(); };
actions.rpPg = t => { S.rp.page += +t.dataset.d; render(); };
function applyReportFilter(f) {
  const out = {}; FILTER_PARAMS.forEach(k => { if (f.elements[k] && f.elements[k].value) out[k] = f.elements[k].value; });
  S.rp.filters = out; S.rp.page = 1; render();
}
actions.rpExport = async () => {
  const r = await fetch(`/api/reports/${S.rp.key}/export?${rpQuery()}`, {credentials: "same-origin", headers: {"X-Requested-With": "HRConnect"}});
  if (!r.ok) { const j = await r.json().catch(() => ({})); toast(j.error || "Export failed.", true); return; }
  const name = (r.headers.get("Content-Disposition") || "").match(/filename="([^"]+)"/)?.[1] || "report.xlsx";
  const url = URL.createObjectURL(await r.blob()), a = document.createElement("a");
  a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 2000);
  toast("Excel file downloaded.");
};

/* ================= Change my password ================= */
const PW_RULES = [["At least 10 characters", p => p.length >= 10], ["An upper-case letter", p => /[A-Z]/.test(p)],
  ["A lower-case letter", p => /[a-z]/.test(p)], ["A digit", p => /\d/.test(p)]];
actions.profileMenu = (t, e) => { $("#profileMenu").classList.toggle("hidden"); e.stopPropagation(); };
actions.pwDialog = (t, e, forced) => {
  $("#profileMenu")?.classList.add("hidden");
  closeOverlay();
  S.forcePw = !!forced;
  showOverlay(`<form data-form="password"><div class="drawer-h"><h3>${forced ? "Choose your own password" : "Change my password"}</h3>${forced ? "" : `<button type="button" class="btn sm" data-act="close">✕</button>`}</div>
    ${forced ? `<div class="warn-box"><b>Welcome, ${esc(S.me.user.name)}.</b> An administrator set your first password. Choose one only you know. You can use the system after this step.</div>
    <p style="color:var(--muted);margin-bottom:6px">Type the password you were given as the current password.</p>` : `<p style="color:var(--muted);margin-bottom:6px">Signed in as <b>${esc(S.me.user.username)}</b>. You stay signed in here. Any other device or browser is signed out.</p>`}
    <label class="fl">Current password</label><input type="password" name="current" autocomplete="current-password" required/>
    <label class="fl">New password</label><input type="password" name="new" autocomplete="new-password" required/>
    <div id="pwRules" style="margin:6px 0">${PW_RULES.map(([t], i) => `<div data-r="${i}" style="font-size:12px;color:var(--muted)">○ ${t}</div>`).join("")}</div>
    <label class="fl">Type the new password again</label><input type="password" name="again" autocomplete="new-password" required/>
    <div id="pwMatch" style="font-size:12px;min-height:16px;margin-top:3px"></div>
    <label style="display:block;margin-top:8px;font-size:13px"><input type="checkbox" id="pwShow"/> Show what I type</label>
    <div class="err" id="pwErr"></div>
    <div style="display:flex;gap:8px;margin-top:14px"><button class="btn primary">Change password</button>${forced ? `<button type="button" class="btn" data-act="logout">Sign out</button>` : `<button type="button" class="btn" data-act="close">Cancel</button>`}</div></form>`, "modal");
  $("form[data-form=password] input[name=current]").focus();
};
function pwLive() {
  const f = $("form[data-form=password]"); if (!f) return;
  const p = f.elements.new.value, a = f.elements.again.value;
  PW_RULES.forEach(([t, ok], i) => { const el = $(`#pwRules [data-r="${i}"]`), good = ok(p); el.textContent = (good ? "✔ " : "○ ") + t; el.style.color = good ? "var(--green)" : "var(--muted)"; });
  const m = $("#pwMatch");
  m.textContent = !a ? "" : a === p ? "✔ Both entries match" : "The two entries are different";
  m.style.color = !a ? "" : a === p ? "var(--green)" : "var(--red)";
}
document.addEventListener("input", e => { if (e.target.closest("form[data-form=password]")) pwLive(); });
document.addEventListener("change", e => {
  if (e.target.id === "pwShow") document.querySelectorAll("form[data-form=password] input[type=password], form[data-form=password] input[data-was=password]").forEach(i => {
    i.type = e.target.checked ? "text" : "password"; i.dataset.was = "password"; });
});
async function savePassword(f) {
  const err = $("#pwErr"), e = f.elements; err.textContent = "";
  if (e.new.value !== e.again.value) { err.textContent = "The two new passwords are different."; return; }
  if (!PW_RULES.every(([, ok]) => ok(e.new.value))) { err.textContent = "The new password does not meet the rules above."; return; }
  if (e.new.value === e.current.value) { err.textContent = "Choose a password different from the current one."; return; }
  const btn = f.querySelector("button:not([type])"); btn.disabled = true;
  const r = await api("POST", "/api/change-password", {current: e.current.value, new: e.new.value});
  btn.disabled = false;
  if (!r.ok) { err.textContent = r.data.error || "Could not change the password."; if (r.status === 400 && /current/i.test(r.data.error || "")) e.current.select(); return; }
  const wasForced = S.forcePw;
  S.forcePw = false; closeOverlay();
  if (wasForced) { S.me.user.must_change_password = false; toast("Password set. Welcome!"); render(); return; }
  toast("Password changed. Other devices were signed out.");
}

/* ================= Dashboard: banner, attention row, grouped tiles, charts ================= */
const DASH_ICON = {total: "👥", pending_approval: "⏳", approved: "✅", sent_back: "↩️", rejected: "⛔", today: "📅", upcoming: "🗓️",
  new_requests: "📥", pending_arrangement: "🛠️", arranged: "📦", provided: "✔️", unavailable: "🚫", assets_ready: "🎯", assets_waiting: "⌛",
  under_process: "🔄", complete: "🏁", induction_pending: "🎓", hr_one_pending: "🪪", code_pending: "🔢", code_done: "✅", blocked: "🛑",
  email_pending: "✉️", email_created: "📧", bgv_pending: "🛡️", bgv_negative: "⚠️"};
const DASH_TONE = {total: "blue", pending_approval: "amber", approved: "green", sent_back: "orange", rejected: "red", today: "blue", upcoming: "blue",
  new_requests: "amber", pending_arrangement: "amber", arranged: "cyan", provided: "green", unavailable: "red", assets_ready: "green", assets_waiting: "amber",
  under_process: "amber", complete: "green", induction_pending: "amber", hr_one_pending: "amber", code_pending: "amber", code_done: "green", blocked: "red",
  email_pending: "amber", email_created: "green", bgv_pending: "amber", bgv_negative: "red"};
const DASH_GROUPS = [["👤", "Candidates", ["total", "pending_approval", "approved", "sent_back", "rejected", "today", "upcoming"]],
  ["💻", "Assets", ["new_requests", "pending_arrangement", "arranged", "provided", "unavailable", "assets_ready", "assets_waiting"]],
  ["🧭", "Onboarding", ["under_process", "complete", "blocked", "induction_pending", "hr_one_pending", "code_pending", "code_done"]],
  ["✉️", "Email and verification", ["email_pending", "email_created", "bgv_pending", "bgv_negative"]]];
// What needs a person's action today: key, phrase, and who it is for (so a recruiter is not told to approve).
const DASH_ATTN = [["pending_approval", "to approve", () => can("approvals", "approve")], ["sent_back", "sent back to fix", () => can("candidates", "create")],
  ["new_requests", "new asset requests", () => can("assets", "assign")], ["code_pending", "need an Employee Code", () => can("onboarding", "edit")],
  ["email_pending", "emails to create", () => can("it_email", "edit")], ["induction_pending", "inductions pending", () => can("onboarding", "edit")],
  ["hr_one_pending", "HR One pending", () => can("onboarding", "edit")], ["bgv_pending", "BGV pending", () => can("bgv", "edit")],
  ["blocked", "blocked by BGV", () => true], ["today", "joining today", () => true]];
function greeting() { const h = new Date().getHours(); return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening"; }
async function viewDashboard() {
  const [r, ar, er, ch] = await Promise.all([api("GET", "/api/dashboard"), can("assets", "view") ? api("GET", "/api/dashboard/assets") : null,
    api("GET", "/api/dashboard/employee"), can("reports", "view") ? api("GET", "/api/dashboard/charts") : null]);
  if (!r.ok) { $("#page").innerHTML = `<div class="empty">${esc(r.data.error)}</div>`; return; }
  const cards = {};
  [r, ar, er].forEach(x => x && x.ok && x.data.cards.forEach(c => { cards[c.key] = c; }));
  const attrs = c => `data-act="dashFilter" data-t="${c.target || ""}" data-f='${esc(JSON.stringify(c.filter))}'`;
  const tile = c => `<button class="stat tile t-${DASH_TONE[c.key] || "blue"}${c.count ? "" : " zero"}" ${attrs(c)} title="${esc(c.label)}"><span class="ti">${DASH_ICON[c.key] || "•"}</span><span class="tn">${c.count}</span><span class="tl">${esc(c.label)}</span></button>`;
  const used = new Set(DASH_GROUPS.flatMap(g => g[2]));
  const groups = DASH_GROUPS.map(([ic, title, keys]) => [ic, title, keys.map(k => cards[k]).filter(Boolean)]);
  const extra = Object.values(cards).filter(c => !used.has(c.key));
  if (extra.length) groups[groups.length - 1][2].push(...extra);          // a card added later is shown, never lost
  const todo = DASH_ATTN.filter(([k, , ok]) => cards[k] && cards[k].count > 0 && ok());
  const first = S.me.user.name.split(" ")[0];
  $("#page").innerHTML = `<div class="hero"><div><div class="hello">${greeting()}, ${esc(first)} 👋</div>
      <div class="hsub">${new Date().toLocaleDateString([], {weekday: "long", day: "numeric", month: "long"})} · ${esc(S.me.user.role_name)}</div></div>
      <div class="attn">${todo.length ? `<span class="attn-t">Needs your attention</span>${todo.map(([k, text]) => `<button class="attn-chip" ${attrs(cards[k])}><b>${cards[k].count}</b> ${esc(text)}</button>`).join("")}` : `<span class="attn-ok">✔ You are all caught up</span>`}</div></div>
    <div class="dgrid">${groups.filter(g => g[2].length).map(([ic, title, list]) => `<section class="dsec"><div class="dh"><span>${ic}</span> ${esc(title)}</div><div class="tiles">${list.map(tile).join("")}</div></section>`).join("")}</div>
    ${ch && ch.ok ? chartsHtml(ch.data) : ""}`;
}
function barChart(title, items, hint, limit) {
  const all = items, shown = limit ? items.slice(0, limit) : items, max = Math.max(1, ...all.map(i => i.count));
  return `<div class="card chart"><b>${esc(title)}</b>${hint ? `<small style="color:var(--muted)"> ${esc(hint)}</small>` : ""}
    ${shown.length ? shown.map(i => `<div class="bar"><span class="bl" title="${esc(i.label)}">${esc(i.label)}</span><span class="bt"><span class="bf" style="width:${Math.round(i.count / max * 100)}%"></span></span><span class="bn">${i.count}</span></div>`).join("") : `<div class="empty" style="padding:14px">No data yet.</div>`}
    ${limit && all.length > limit ? `<small style="color:var(--muted)">+ ${all.length - limit} more. See Reports for the full list.</small>` : ""}</div>`;
}
function columnChart(title, items, hint) {
  const max = Math.max(1, ...items.map(i => i.count)), now = new Date().toISOString().slice(0, 7);
  const mon = l => new Date(l + "-01T00:00:00").toLocaleString("en", {month: "short"});
  return `<div class="card chart"><b>${esc(title)}</b>${hint ? `<small style="color:var(--muted)"> ${esc(hint)}</small>` : ""}
    <div class="cols">${items.map(i => `<div class="col${i.label === now ? " now" : ""}" title="${esc(i.label)}: ${i.count}"><span class="cn">${i.count || ""}</span><span class="cb" style="height:${i.count ? Math.max(6, Math.round(i.count / max * 84)) : 3}px"></span><span class="cl">${mon(i.label)}</span></div>`).join("")}</div></div>`;
}
function chartsHtml(c) {
  return `<div class="charts">${barChart("Department-wise joining", c.departments, "(not dropped)", 8)}${columnChart("Monthly joining trend", c.monthly, "(by joining month)")}
    ${c.recruiters ? barChart("Recruiter-wise candidates", c.recruiters, "", 8) : ""}${c.associates && c.associates.length ? barChart("IT associate pending assets", c.associates, "", 8) : ""}</div>`;
}

/* ================= Settings: drop reasons ================= */
S.dr = {items: [], saved: [], dirty: false};
async function loadDrops() {
  const r = await api("GET", "/api/drop-reasons"); if (!r.ok || !$("#dropCard")) return;
  S.dr = {items: r.data.items.slice(), saved: r.data.items.slice(), dirty: false};
  drawDrops();
}
function drawDrops() {
  const d = S.dr, el = $("#dropCard"); if (!el) return;
  el.innerHTML = `<b>Drop reasons</b><p style="color:var(--muted);margin:4px 0 10px">The list HR picks from when marking a candidate as dropped. Candidates already dropped keep the reason they were saved with, even if you change it here.</p>
    ${d.items.map((x, i) => `<div class="dropr"><span class="dn">${i + 1}</span><input type="text" class="drin" data-i="${i}" value="${esc(x)}" maxlength="80" aria-label="Reason ${i + 1}"/>
      <button class="btn sm" data-act="drMove" data-i="${i}" data-d="-1" title="Move up" ${i === 0 ? "disabled" : ""}>↑</button>
      <button class="btn sm" data-act="drMove" data-i="${i}" data-d="1" title="Move down" ${i === d.items.length - 1 ? "disabled" : ""}>↓</button>
      <button class="btn sm" data-act="drDel" data-i="${i}" title="Remove" ${d.items.length === 1 ? "disabled" : ""}>✕</button></div>`).join("")}
    <div class="toolbar" style="margin-top:10px"><input type="text" id="drNew" placeholder="Add a reason, for example: Salary mismatch" maxlength="80" style="flex:1;min-width:220px"/><button class="btn" data-act="drAdd">+ Add</button></div>
    <div class="toolbar"><button class="btn primary" data-act="drSave" ${d.dirty ? "" : "disabled"}>Save reasons</button><button class="btn" data-act="drReset" ${d.dirty ? "" : "disabled"}>Discard changes</button>
      <span style="color:var(--amber)">${d.dirty ? "You have unsaved changes." : ""}</span></div>`;
}
function drCheck(list) {
  if (!list.length) return "Keep at least one reason.";
  const seen = new Set();
  for (const x of list) {
    if (x.length < 2 || x.length > 80) return "Each reason needs 2 to 80 characters.";
    if (seen.has(x.toLowerCase())) return `"${x}" is in the list twice.`;
    seen.add(x.toLowerCase());
  }
  return "";
}
document.addEventListener("input", e => {
  if (!e.target.matches || !e.target.matches(".drin")) return;
  S.dr.items[+e.target.dataset.i] = e.target.value; S.dr.dirty = true;
  $("[data-act=drSave]").disabled = false; $("[data-act=drReset]").disabled = false;
});
document.addEventListener("keydown", e => { if (e.key === "Enter" && e.target.id === "drNew") { e.preventDefault(); actions.drAdd(); } });
actions.drAdd = () => {
  const v = $("#drNew").value.trim();
  if (v.length < 2) { toast("Type the reason first (2 to 80 characters).", true); return; }
  if (S.dr.items.some(x => x.trim().toLowerCase() === v.toLowerCase())) { toast("That reason is already in the list.", true); return; }
  S.dr.items.push(v); S.dr.dirty = true; drawDrops(); $("#drNew").focus();
};
actions.drDel = t => { if (S.dr.items.length > 1) { S.dr.items.splice(+t.dataset.i, 1); S.dr.dirty = true; drawDrops(); } };
actions.drMove = t => {
  const i = +t.dataset.i, j = i + +t.dataset.d, a = S.dr.items; if (j < 0 || j >= a.length) return;
  [a[i], a[j]] = [a[j], a[i]]; S.dr.dirty = true; drawDrops();
};
actions.drReset = () => { S.dr.items = S.dr.saved.slice(); S.dr.dirty = false; drawDrops(); };
actions.drSave = async () => {
  const list = S.dr.items.map(x => x.trim()), problem = drCheck(list);
  if (problem) { toast(problem, true); return; }
  const r = await api("PUT", "/api/config/drop_reasons", {value: list});
  if (!r.ok) { toast(r.data.error || "Could not save.", true); return; }
  toast("Drop reasons saved. HR sees them on the next drop."); loadDrops();
};
