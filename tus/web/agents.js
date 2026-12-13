import {previewURL, api, watchDispatch, request, link, node, styled, group, workspace, button} from "./main.js";

export const names = {
  "perry-nance": "Perry Nance", "roz-fine": "Roz Fine", "kit-varela": "Kit Varela",
  "sol-baca": "Sol Baca", "inez-bell": "Inez Bell", "della-roy": "Della Roy",
  chief: "Chief of Staff", discovery: "Discovery", "book-development": "Book Development",
  marketing: "Marketing", finance: "Finance", owner: "Owner", operator: "Operator",
};

export function agentsButton(id) {
  return button("Agents", () => { location.hash = "agents" + (id ? "/" + id : ""); });
}

export function files(id, manifest) {
  const list = node("div");
  for (const file of manifest) {
    const result = node("small");
    result.setAttribute("role", "status");
    const open = button(file.name, async () => {
      result.textContent = "Verifying…";
      try {
        const response = await request("/api/commissions/" + id + "/evidence/" + file.id);
        const blob = await response.blob();
        result.replaceChildren("Verified · " + file.sha256);
        if (/\.(txt|md|csv|json|log)$/i.test(file.name)) {
          result.append(node("pre", await blob.text()));
        }
        const save = node("a", "Save file");
        if (!result.isConnected) return;
        save.href = previewURL(blob);
        save.download = file.name;
        result.append(save);
        setTimeout(() => { URL.revokeObjectURL(save.href); save.remove(); }, 60000);
      } catch {
        result.textContent = "Verification failed. Refresh and check the original.";
      }
    });
    list.append(styled("div", "file", open, " · " + file.size + " bytes", result));
  }
  return list;
}

export function timestamp(value) {
  return new Date(value).toLocaleString(undefined, {dateStyle: "medium", timeStyle: "medium"});
}

function worker(a, children, lookup) {
  const summary = node("summary", node("span", names[a.resident]), " · " + a.commission_id +
    " / Attempt " + a.number + " · ", node("strong", a.status));
  if (a.status === "unknown") summary.append(" · Missed check-in");
  if (a.freshness) summary.append(" · ", styled("span", "warning", a.freshness));
  if (!a.current) summary.append(" · Archived");
  if (a.needs_interruption) summary.append(" · Awaiting stop acknowledgment");
  const assignment = node("p", "Loading original assignment…");
  const details = styled("div", "branch", assignment,
    node("p", node("strong", a.path || "Awaiting dispatch"), " · Session " + a.session,
      node("small", "Attempt " + a.id + " · Recipient " + names[a.recipient] +
        (a.editor ? " · Editor " + a.editor : ""))),
    node("p", node("span", a.source), " · " + timestamp(a.observed_at),
      node("small", "Last recorded state · " + a.state + " · Next check recorded for " + timestamp(a.next_check))),
    link(a.commission_id, "View brief · " + a.commission_id));
  if (a.revision) details.append(node("h3", "Revision " + a.revision));
  for (const e of a.events) {
    const handoff = e.payload.handoff;
    const event = group(e.action.slice(8) + (e.late ? " · Late · Excluded" : "") + " · " + timestamp(e.observed_at),
      node("p", "Credit · " + names[e.acting], node("small", "Reported by " + e.actor + " / " + e.device +
        " · Recorded " + timestamp(e.at) + " · Receipt " + e.request_id)), files(a.commission_id, e.manifest));
    if (handoff) event.append(node("p", "Variant " + handoff.variant +
      " · Usage " + describe(handoff.usage) + " · Expiry " + (handoff.expires_at || "unspecified")));
    if (e.payload.review) event.append(node("p", e.payload.review));
    details.append(event);
  }
  if (children.length) details.append(node("h3", "Specialists"), ...children.map(child => worker(child, [], lookup)));
  const entry = node("details", summary, details);
  entry.addEventListener("toggle", async () => {
    if (!entry.open) return;
    try {
      const brief = (await lookup(a.commission_id)).get(a.id);
      assignment.textContent = a.task === "chief" || brief.route ? brief.purpose : brief.contributions[a.task];
    } catch {
      assignment.textContent = "Assignment unavailable. Refresh to retry.";
    }
  });
  return entry;
}

export function describe(value) {
  if (Array.isArray(value)) return value.map(describe).join(" · ") || "None reported";
  if (value && typeof value === "object") return JSON.stringify(value);
  return String(value ?? "None reported");
}

export async function showAgents(commission) {
  const panel = node("section");
  workspace.append(panel);
  const path = "/api/agents" + (commission ? "?commission=" + commission : "");
  const info = await api(path);
  const capacity = info.capacity;
  const pending = info.attempts.filter(a => a.needs_interruption);
  const dispatch = node("p", node("strong", info.stop || "Check the commission before launch"),
    " · " + pending.length + " outstanding stop acknowledgments");
  watchDispatch(panel, async () => {
    const fresh = await api(path);
    const ids = new Set(fresh.attempts.filter(a => a.needs_interruption).map(a => a.id));
    const count = ids.size;
    if (fresh.stop_id !== info.stop_id || count !== pending.length || pending.some(a => !ids.has(a.id))) {
      return (fresh.stop || "Interruptions changed") + " · " + count + " outstanding stop acknowledgments";
    }
  }, reason => {
    dispatch.className = "warning";
    dispatch.setAttribute("role", "alert");
    dispatch.textContent = "Do not launch. " + reason + ". Refresh for current assignments.";
  });
  panel.append(styled("p", "eyebrow", commission || "All commissions in scope"), node("h1", "Agents"),
    styled("div", "metrics", node("strong", info.count + " deployed"), node("strong", info.queued.length + " queued"),
      node("strong", "Capacity · " + (capacity.available ?? "unknown"))),
    node("p", capacity.source + " · Editors held · " + (capacity.editors.join(", ") || "None")),
    dispatch);
  for (const a of pending) panel.append(link(a.commission_id, a.commission_id + " · " + names[a.resident] + " / " + a.number + " "));
  panel.append(node("h2", "Assignments"), node("p", "Expand a lead for specialists and receipts. Missed checks leave status unknown."));
  // Bind each attempt to the brief in force at intent, even after a rebrief.
  const assignments = new Map();
  function lookup(id) {
    if (!assignments.has(id)) assignments.set(id, api("/api/commissions/" + id).then(row => {
      const briefs = new Map();
      let brief;
      for (const e of row.history) {
        if (e.action.startsWith("commission.")) brief = e.payload;
        if (e.action === "attempt.intent") briefs.set(e.request_id, brief);
      }
      return briefs;
    }));
    return assignments.get(id);
  }
  for (const lead of info.attempts.filter(a => !a.parent_attempt).reverse()) {
    panel.append(worker(lead, info.attempts.filter(a => a.parent_attempt === lead.id), lookup));
  }
  if (!info.attempts.length) panel.append(node("p", "No reported attempts."));
  panel.append(node("h2", "Queue"));
  for (const task of info.queued) panel.append(node("p", link(task.commission_id, task.commission_id),
    " · " + names[task.resident] + " · " + task.deliverable));
  if (!info.queued.length) panel.append(node("p", "No queued tasks."));
}
