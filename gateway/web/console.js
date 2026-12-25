"use strict";

const $ = (id) => document.getElementById(id);
const names = {overview:"Overview", decisions:"Decision log", approvals:"Approvals",
  policies:"Policy editor", settings:"Enforcement"};
let csrf = "", page = "overview", stream, testId = "", testedSource = "", versions = [];

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = String(text);
  if (className) node.className = className;
  return node;
}
function replace(id, ...nodes) { $(id).replaceChildren(...nodes); }
function empty(text) { return element("p", text, "empty"); }
function notice(text) {
  $("notice").textContent = text;
  $("notice").hidden = !text;
}
function showLogin() {
  if (stream) stream.close();
  $("shell").hidden = true;
  $("login").hidden = false;
}
async function api(path, body, method) {
  const options = {credentials:"same-origin", headers:{"X-CSRF-Token":csrf}};
  if (body !== undefined) {
    options.method = method || "POST";
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) {
    if (response.status === 401 && path !== "/console/login") showLogin();
    throw new Error(typeof data.detail === "string" ? data.detail : "Request failed.");
  }
  return data;
}
function guard(fn) {
  return async (...args) => {
    try { await fn(...args); } catch (error) { notice(error.message); }
  };
}
function table(rows) {
  if (!rows.length) return empty("No decisions match this view.");
  const table = element("table"), head = element("thead"), tr = element("tr");
  for (const label of ["Time", "Agent / tool", "Outcome", "Rule", "Status", "Policy"]) {
    tr.append(element("th", label));
  }
  head.append(tr); table.append(head);
  const body = element("tbody");
  for (const row of rows) {
    const line = element("tr");
    const time = new Date(row.created_at).toLocaleString();
    line.title = row.id + " · " + row.task_id;
    line.append(element("td", time), element("td", row.agent_id + " / " + row.tool),
      element("td", row.outcome + (row.mode === "dry-run" ? " · dry-run" : ""), row.outcome),
      element("td", row.rule_id), element("td", row.execution_status),
      element("td", "v" + row.policy_version));
    body.append(line);
  }
  table.append(body); return table;
}
async function overview() {
  const [stats, log] = await Promise.all([api("/console/overview"), api("/console/decisions?limit=8")]);
  const counts = stats.counts;
  $("total").textContent = Object.values(counts).reduce((a,b) => a+b, 0);
  $("allowed").textContent = counts.allow || 0;
  $("denied").textContent = counts.deny || 0;
  $("pending").textContent = $("pending-badge").textContent = stats.pending;
  $("opa-status").textContent = stats.opa;
  $("mode-status").textContent = $("current-mode").textContent = stats.mode;
  $("version-status").textContent = "v" + stats.active_version;
  const max = Math.max(1, ...stats.hits.map(x => x.count));
  replace("hits", ...stats.hits.slice(0, 12).map(hit => {
    const row = element("div", undefined, "hit"), track = element("div", undefined, "track");
    const fill = element("div", undefined, "fill");
    fill.style.width = (100 * hit.count / max) + "%";
    track.append(fill); row.append(element("span", hit.rule_id), track, element("span", hit.count));
    return row;
  }));
  if (!stats.hits.length) replace("hits", empty("No policy decisions recorded yet."));
  replace("recent", table(log.decisions));
  return stats.cursor;
}
let logRows = [], logQuery = "";
async function logs(older = false) {
  if (!older) {
    logQuery = new URLSearchParams(new FormData($("filters"))).toString();
    logRows = [];
  }
  const params = new URLSearchParams(logQuery);
  params.set("limit", "50");
  if (older && logRows.length) params.set("before", logRows.at(-1).cursor);
  const data = await api("/console/decisions?" + params);
  logRows.push(...data.decisions);
  replace("log-table", table(logRows));
  $("more").hidden = data.decisions.length < 50;
}
async function approvals() {
  const data = await api("/admin/approvals");
  $("pending-badge").textContent = data.approvals.length;
  if (!data.approvals.length) { replace("approval-list", empty("No requests are waiting for review.")); return; }
  replace("approval-list", ...data.approvals.map(row => {
    const card = element("article", undefined, "approval-card");
    card.append(element("h2", row.tool), element("p",
      row.agent_id + " · " + row.user_id + " · " + row.task_id + " · " + row.rule_id),
      element("p", "Expires " + new Date(row.expires_at * 1000).toLocaleString()),
      element("pre", JSON.stringify(row.arguments, null, 2)));
    const reason = element("input"); reason.placeholder = "Review reason"; reason.maxLength = 500;
    reason.setAttribute("aria-label", "Review reason");
    const actions = element("div", undefined, "actions");
    for (const approved of [true, false]) {
      const button = element("button", approved ? "Approve" : "Reject", approved ? "primary" : "");
      button.onclick = guard(async () => {
        if (!reason.value.trim()) { reason.focus(); throw new Error("Enter a review reason."); }
        await api("/admin/approvals/" + encodeURIComponent(row.request_id),
          {approved, reason:reason.value.trim()});
        notice(approved ? "Request approved. The agent can now execute it." : "Request rejected.");
        await approvals();
      });
      actions.append(button);
    }
    card.append(reason, actions); return card;
  }));
}
async function policies() {
  const data = await api("/console/policies");
  versions = data.versions;
  $("source").value = data.active.source;
  $("editor-version").textContent = "Active v" + data.active.version;
  invalidate();
  replace("history", ...versions.map(version => {
    const line = element("div", undefined, "actions");
    line.append(element("span", "v" + version.version + " · " + version.note + " · " +
      new Date(version.created * 1000).toLocaleString()));
    const view = element("button", "View");
    view.onclick = () => { $("source").value = version.source; invalidate(); };
    line.append(view);
    if (version.version !== data.active.version) {
      const rollback = element("button", "Rollback");
      rollback.onclick = guard(async () => {
        if (!confirm("Activate this previous policy as a new version?")) return;
        const result = await api("/console/policies/rollback", {version:version.version});
        notice("Rollback activated as v" + result.version); await policies();
      });
      line.append(rollback);
    }
    return line;
  }));
}
function invalidate() {
  testId = ""; testedSource = ""; $("publish").disabled = true; replace("comparison");
}
async function navigate(target) {
  page = target; notice("");
  for (const id of Object.keys(names)) $(id).hidden = id !== target;
  document.querySelectorAll("[data-page]").forEach(b => b.classList.toggle("selected", b.dataset.page === target));
  $("crumb").textContent = names[target];
  if (target === "overview" || target === "settings") await overview();
  if (target === "decisions") await logs();
  if (target === "approvals") await approvals();
  if (target === "policies") await policies();
}
async function start() {
  $("login").hidden = true; $("shell").hidden = false;
  const cursor = await overview();
  await navigate("overview");
  if (stream) stream.close();
  stream = new EventSource("/console/events?after=" + cursor);
  stream.onopen = () => { $("connection").textContent = "Live stream connected"; };
  stream.onerror = () => { $("connection").textContent = "Stream reconnecting"; };
  stream.onmessage = guard(async () => {
    if (page === "overview") await overview();
    if (page === "approvals") await approvals();
  });
}
$("login-form").onsubmit = async (event) => {
  event.preventDefault(); $("login-error").textContent = "";
  try {
    const data = await api("/console/login", {token:$("token").value});
    csrf = data.csrf; $("token").value = ""; await start();
  } catch (error) { $("login-error").textContent = error.message; }
};
$("logout").onclick = guard(async () => { await api("/console/logout", {}); csrf = ""; showLogin(); });
document.querySelectorAll("[data-page]").forEach(button => {
  button.onclick = guard(() => navigate(button.dataset.page));
});
$("filters").onsubmit = guard(async e => { e.preventDefault(); await logs(); });
$("more").onclick = guard(() => logs(true));
$("refresh-approvals").onclick = guard(approvals);
$("source").oninput = invalidate;
$("test-draft").onclick = guard(async () => {
  invalidate(); const source = $("source").value;
  const result = await api("/console/policies/test", {source});
  if ($("source").value !== source) return;
  testId = result.test_id; testedSource = source; $("publish").disabled = false;
  const summary = element("p", result.tested + " recorded calls tested. " +
    result.changes.length + " changed outcomes or rules.");
  const changes = result.changes.map(c => element("p", c.id + " · " +
    c.current.outcome + " (" + c.current.rule_id + ") → " + c.proposed.outcome + " (" + c.proposed.rule_id + ")"));
  replace("comparison", summary, ...changes);
});
$("publish").onclick = guard(async () => {
  if (!testId || testedSource !== $("source").value) throw new Error("Test the current draft first.");
  const note = $("note").value.trim();
  if (!note) throw new Error("Enter a change summary.");
  if (!confirm("Publish this tested policy?")) return;
  const result = await api("/console/policies/publish", {source:testedSource, test_id:testId, note});
  $("note").value = ""; notice("Published policy v" + result.version); await policies();
});
for (const mode of ["enforce", "dry-run"]) {
  $(mode).onclick = guard(async () => {
    if (mode === "dry-run" && !confirm("Dry-run executes policy-denied calls. Enable for safe tools only?")) return;
    await api("/console/mode", {mode}); notice("Enforcement mode updated."); await overview();
  });
}
(async () => {
  try { const session = await api("/console/session"); csrf = session.csrf; await start(); }
  catch { showLogin(); }
})();
