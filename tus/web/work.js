import {servicePanel, serviceStatus} from "./impact.js";
import {api, watchDispatch, post, command, link, node, styled, group, session, workspace, field, form, button} from "./main.js";
import {showAgents, agentsButton, names, files, describe, timestamp} from "./agents.js";
import {exchange} from "./operator.js";

import {renderManagement, devices, proposals, staffed, opportunities, release} from "./management.js";

const can = action => session.allowed_actions.includes(action);
const trial = {
  discovery: "Report KDSPY marketplace, query or category, date, source and sales estimates, or identify gaps.",
  "book-development": "Test one premise.",
  marketing: "Identify the audience.",
  finance: "State what the evidence supports and what remains uncertain.",
};
const projectLink = row => link(row.id, row.id + " · " + row.title);
const owner = () => session.role === "owner";
const closed = row => ["accepted", "cancelled", "canceled"].includes(row.status);
const eyebrow = text => styled("p", "eyebrow", text);
const title = candidate => "Revision " + candidate.revision + " · " + candidate.variant;
const limits = "Chief of Staff leads and reviews specialist work. Owner decides. Internal recommendation only · $0 ceiling.";
const next = {
  queued: "Waiting for operator dispatch", reviewed: "Owner decision due", deferred: "Owner to reconsider",
  accepted: "Recommendation accepted", cancelled: "Commission closed", blocked: "Operator follow-up needed",
};

function desk(rows) {
  const list = node("section", styled("div", "bar", node("h2", owner() ? "Commissions" : "Assigned commissions"),
    agentsButton(null)));
  if (!rows.length) list.append(node("p", can("commission.create") ? "Issue a brief to queue a recommendation." : "No assignments in scope."));
  for (const row of [...rows].sort((a,b) => Number(b.status === "reviewed") - Number(a.status === "reviewed"))) {
    list.append(styled("div", "project", projectLink(row), node("span", next[row.status] || "Operator follow-up"),
      styled("strong", "state", row.status + " · v" + row.version)));
    if (row.impact) list.append(serviceStatus(row.impact));
  }
  return list;
}

let draft;
function intake(row) {
  const b = row.brief;
  const fields = Object.entries(b?.contributions || trial).map(([id, task]) => field(names[id], id, task, "area"));
  const submit = data => {
    const source_ids = ["owner-brief"];
    if (data.has("inventory")) source_ids.push("discovery-inventory");
    const payload = {
      project: data.get("project"), purpose: data.get("purpose"), lead: "chief", reviewer: "owner",
      source_ids, deliverable: "recommendation", cost_ceiling: 0,
      contributions: Object.fromEntries(Object.keys(trial).map(id => [id, data.get(id)])),
      required_checks: b?.required_checks || ["sources", "forecast"],
    };
    if (b) confirm(row, "commission.revise", payload, "Confirm replacement",
      "Retire existing reviews and interrupt unfinished attempts. Queue a new brief for all five roles.");
    else command(row, "commission.create", payload);
  };
  const editor = form(b ? "Replace brief" : "Issue brief", submit, eyebrow(row.id + " · Existing sources only"),
    node("p", limits), field("Project name", "project", b?.project), field("Owner brief", "purpose", b?.purpose, "area"),
    agentsButton(b ? row.id : null),
    field("Include Discovery inventory with the brief", "inventory",
      b ? b.source_ids.includes("discovery-inventory") : true, "checkbox", false),
    node("h3", "Specialist assignments"), styled("div", "grid", ...fields),
    node("p", "Required checks · " + (b?.required_checks || ["sources", "forecast"]).join(", ") +
      ". The operator dispatches each worker manually."));
  if (!b) {
    if (draft?.device === session.device) {
      if (draft.id !== row.id) {
        editor.prepend(styled("p", "warning", draft.id + " was taken. Review this draft and issue it again under " + row.id + "."));
        draft.id = row.id;
      }
      for (const [name, value] of draft.values) editor.elements[name].value = value;
      editor.elements.inventory.checked = draft.values.has("inventory");
    }
    editor.oninput = () => { draft = {device: session.device, id: row.id, values: new FormData(editor)}; };
  }
  return editor;
}

function confirm(row, action, payload, label, effect) {
  const dialog = node("dialog", eyebrow(row.id + " / v" + row.version + " · " + row.title),
    node("h2", payload.revision ? title(payload) : label), node("p", payload.purpose || row.brief.purpose),
    node("p", effect), node("p", payload.change || ""),
    styled("div", "controls", button("Go back", () => dialog.close()),
      button(label, () => { dialog.close(); command(row, action, payload); }, true)));
  dialog.setAttribute("aria-label", label);
  // Start at the revision and effect even when the buttons are below the fold.
  const heading = dialog.querySelector("h2");
  heading.tabIndex = -1;
  heading.autofocus = true;
  dialog.onclose = () => dialog.remove();
  workspace.append(dialog);
  dialog.showModal();
  dialog.scrollTop = 0;
}

function submission(id, candidate, attempts) {
  const panel = node("div", node("h2", title(candidate)), node("p", candidate.purpose));
  const residents = new Map();
  for (const [task, item] of Object.entries({chief: candidate, ...candidate.contributions})) {
    const h = item.handoff || {};
    const attempt = attempts.find(a => a.id === item.attempt);
    residents.set(task, names[attempt?.resident] || "Unknown resident");
    const returned = attempt?.events.find(e => !e.late && e.action === "attempt.return");
    const outputs = new Set(returned?.manifest.map(file => file.id));
    const content = node("div", node("h3", "Returned files"),
      files(id, item.manifest.filter(file => outputs.has(file.id))),
      node("p", "Review · " + (item.review || "Missing")),
      node("p", "Alternatives · " + describe(h.alternatives)), node("p", "Risks · " + describe(h.risks)),
      node("small", "Usage · " + describe(h.usage) + " / Forecast · " + (h.forecast ? "Yes" : "No") +
        " / Supporting tasks · " + describe(h.dependencies)),
      node("small", "Checks · " + Object.entries(h.checks || {}).map(([key, pass]) =>
        key + (pass === true ? " passed" : " failed")).join(", ") +
        (h.expires_at ? " · Expires " + h.expires_at : "")),
      group("Other evidence and receipts", files(id, item.manifest.filter(file => !outputs.has(file.id)))));
    if (task === "chief") panel.append(content);
    else panel.append(group(names[task] + " · Revision " + item.revision + " · " + item.variant, content));
  }
  for (const blocker of candidate.blockers) panel.append(styled("p", "warning", blocker));
  for (const note of candidate.advisories) panel.append(node("p", node("strong", residents.get(note.task) + " · " + note.kind), " · " + note.text));
  return panel;
}

function decisions(row) {
  const c = row.candidate;
  const target = c ? {revision: c.revision, variant: c.variant, purpose: c.purpose} : {};
  const section = node("section", eyebrow("Owner decision"));
  if (c) {
    const checks = c.advisories.map(n => {
      const label = field("Acknowledge " + n.text, "note", false, "checkbox");
      label.querySelector("input").value = n.id;
      return label;
    });
    if (can("decision.accept") && !c.blockers.length) section.append(form("Approve", data =>
      confirm(row, "decision.accept", {...target, impact_digest: c.impact_digest, acknowledged: data.getAll("note")}, "Confirm approval",
        "Close this recommendation. Approval launches no work, publication, spending or messages."),
    node("p", "Approval closes the recommendation only. Acknowledge each gap and objection."), ...checks));
    if (can("decision.return")) section.append(group("Send back", form("Request revision", data =>
      confirm(row, "decision.return", {...target, change: data.get("change")}, "Confirm revision",
        names[row.brief.lead] + " will need a new attempt. Keep the specialist reviews and wait for operator dispatch."),
    field("One change for " + names[row.brief.lead], "change", "", "area"))));
    if (can("decision.defer")) section.append(button("Defer", () => confirm(row, "decision.defer", target, "Confirm deferral",
      "Leave this choice open. Evidence may expire while you wait."), true));
  }
  if (can("decision.cancel")) section.append(" ", button("Cancel commission", () => confirm(row, "decision.cancel", target,
    "Confirm cancellation", "Close this commission. The operator must interrupt and reconcile unfinished attempts."), true));
  return section;
}

export async function openCommission(id, rows) {
  const panel = node("div");
  workspace.append(panel);
  const row = await api("/api/commissions/" + id);
  const b = row.brief;
  document.title = row.title + " · TUS";
  const waiting = row.attempts.filter(a => a.needs_interruption);
  const control = styled("div", "controls", agentsButton(id));
  if (can(row.stop ? "dispatch.resume" : "dispatch.stop")) control.append(row.stop
    ? button("Resume dispatch", () => confirm(row, "dispatch.resume", {stop_id: row.stop_id}, "Confirm resume",
      "Allow new attempts company-wide. Stopped attempts remain interrupted."), true)
    : button("Stop dispatch", () => confirm(row, "dispatch.stop", {}, "Confirm stop",
      "Stop new dispatch company-wide. The operator must interrupt workers and editors and record acknowledgments."), true));
  const brief = group("Brief, inputs and limits", node("p", b.route ? names[b.lead] + " leads · " + b.division + " · " + b.deliverable + " assessment only · $0 paid" : limits), node("p", b.source_ids.join(" · ")),
    node("p", "Checks · " + b.required_checks.join(", ")),
    ...row.tasks.map(t => node("p", node("strong", names[t.resident]), " · " + t.deliverable)));
  if (can("commission.revise") && !closed(row)) brief.append(group("Revise entire brief",
    b.route ? staffed(row) : intake(row)));
  const latest = row.history.at(-1);
  const dispatch = node("p", node("strong", next[row.status] || "Operator follow-up"), " · " +
    (row.stop || (closed(row) || waiting.length ? "Dispatch unavailable" : "Dispatch enabled")) +
    " · " + waiting.length + " outstanding stop acknowledgments here");
  panel.append(node("section", eyebrow(id + " / v" + row.version + " · " + row.status),
    node("h1", row.title), node("p", b.purpose), control, node("small", "Latest · " + latest.action + " · " + timestamp(latest.at)),
    dispatch,
    ...waiting.map(a => node("strong", names[a.resident] + " / " + a.number + " ")), brief));
  servicePanel(panel, row, rows, closed(row));
  const decision = row.decisions.at(-1);
  const latestBrief = row.history.findLast(event => event.action.startsWith("commission."));
  if (decision?.action === "decision.return" && decision.version > latestBrief.version) {
    panel.append(node("p", node("strong", "Requested change · "), decision.payload.change));
  }
  if (row.candidate) panel.append(node("section", eyebrow("Reviewed recommendation"), submission(id, row.candidate, row.attempts)));
  proposals(panel, row);
  if (session.role === "operator" && session.allowed_actions.some(a => a.startsWith("attempt."))) {
    const log = exchange(row, closed(row));
    panel.append(log);
    watchDispatch(panel, async () => {
      const fresh = await api("/api/commissions/" + id);
      if (fresh.version !== row.version || fresh.stop_id !== row.stop_id ||
          fresh.attempts.some(a => a.needs_interruption && !waiting.some(w => w.id === a.id))) {
        const stops = fresh.attempts.filter(a => a.needs_interruption).map(a => names[a.resident]);
        return (fresh.stop || fresh.status) + (stops.length ? " · Interrupt manually · " + stops.join(", ") : "");
      }
    }, reason => {
      dispatch.className = "warning";
      dispatch.setAttribute("role", "alert");
      dispatch.textContent = "Do not launch. " + reason + ". Save unsent notes before Refresh. This log is out of date.";
      log.querySelector("p").textContent = dispatch.textContent;
    });
  } else if (!closed(row) && session.allowed_actions.some(a => a.startsWith("decision."))) panel.append(decisions(row));
  if (can("management") && can("release.authorize") && row.status === "accepted") await release(panel, row);
  const history = node("section", node("h2", "Decision history"));
  if (!row.decisions.length) history.append(node("p", "No decisions yet."));
  for (const item of row.decisions.slice().reverse()) {
    const entry = group(item.action + " / v" + item.version + (item.candidate ? " · " + title(item.candidate) : ""),
      node("p", item.payload.change || item.status), node("small", item.actor + " / " + item.device + " · " + timestamp(item.at) + " · " + item.request_id));
    if (item.candidate) entry.append(submission(id, item.candidate, row.attempts));
    history.append(entry);
  }
  history.append(group("All receipts", ...row.history.slice().reverse().map(e =>
    node("p", "v" + e.version + " · " + e.action + " · " + e.status + " · " + timestamp(e.at),
      node("small", e.device + " · " + e.request_id), e.payload.purpose || ""))));
  panel.append(history);
}

async function county(rows) {
  const search = field("Search County", "search", "", "search", false);
  const list = node("div");
  workspace.append(node("section", node("h1", "County"), search, list));
  const directory = await api("/api/directory");
  const places = Object.fromEntries(directory.places.map(p => [p.id, p.name]));
  function filter(query) {
    list.replaceChildren();
    for (const resident of directory.residents) {
      const place = places[resident.workplace_id];
      if (![resident.appointment, place, resident.name].join(" ").toLowerCase().includes(query)) continue;
      const entry = group(resident.name, node("p", resident.appointment + " · " + place), node("h3", "Work record"));
      for (const id of resident.commission_ids) {
        const project = rows.find(r => r.id === id);
        entry.append(node("p", project ? projectLink(project) : link("CL01", "CL01 · Historical review")));
      }
      if (!resident.commission_ids.length) entry.append(node("p", "No recorded assignments."));
      if (can("commission.create") && resident.id === "chief") entry.append(link("new", "Issue a brief"));
      list.append(entry);
    }
    for (const item of [...directory.divisions, ...directory.services]) {
      if ((item.name + " " + item.remit).toLowerCase().includes(query)) {
        list.append(node("p", item.name + " · " + item.remit + (item.available ? "" : " · Outside trial")));
      }
    }
    if (!list.childElementCount) list.append(node("p", "No matches."));
  }
  search.oninput = event => filter(event.target.value.trim().toLowerCase());
  filter("");
}

function access(rows) {
  const output = node("p");
  output.setAttribute("role", "status");
  const role = node("select", node("option", "operator"), node("option", "companion"), node("option", "owner"));
  const machine = () => "machine-" + crypto.randomUUID().replaceAll("-", "");
  const permissions = node("p");
  const scope = node("fieldset", node("legend", "Operator needs an assignment. Empty companion scope includes all commissions."),
    ...rows.map(row => field(row.id + " · " + row.title, row.id, false, "checkbox", false)));
  role.onchange = () => {
    scope.hidden = role.value === "owner";
    permissions.textContent = {operator: "Manual attempt recording, evidence and proposals within scope. No Owner powers.",
      companion: "Inspection only. Enable individual controls after pairing.",
      owner: "Full management, decisions, access changes, budgets and emergency stop across all commissions."}[role.value];
    output.replaceChildren();
  };
  role.onchange();
  const enroll = form("Create pairing code", async (data, element) => {
    const body = {role: role.value, device: data.get("device"), machine: data.get("machine"), passphrase: data.get("phrase"),
      scope: scope.hidden ? [] : rows.filter(row => data.has(row.id)).map(row => row.id)};
    element.elements.phrase.value = "";
    output.replaceChildren();
    if (body.role === "operator" && !body.scope.length) {
      output.textContent = "Choose a commission for this operator first.";
      return;
    }
    const save = element.querySelector("button");
    save.disabled = true;
    try {
      const result = await post("/api/enroll", body);
      element.elements.machine.value = machine();
      const secret = node("code", result.code);
      output.replaceChildren(body.role + " · " + body.device + " · Use once within five minutes ", secret);
      setTimeout(() => secret.remove(), 300000);
    } catch {
      output.textContent = "Code unavailable. Check your terminal passphrase setup and connection, then try again.";
    } finally {
      save.disabled = !navigator.onLine || !document.querySelector("#error").hidden;
    }
  }, node("p", "Pair in another browser profile or the Mac app. Owner grants management across all commissions."),
  field("Device name", "device"), field("Machine ID · Reuse the registered ID on the same physical machine", "machine", machine()),
  node("label", "Role", role), permissions, scope,
  field("Owner confirmation passphrase", "phrase", "", "password"));
  return node("section", node("h1", "Access"), enroll, output);
}

export async function routeWork(target, rows, historical, created) {
  if (draft && (draft.device !== session.device || created === draft.id)) draft = null;
  const nav = historical ? workspace.querySelector("nav") : node("nav", link("desk", "Executive Desk"));
  if (historical && target !== "desk") return;
  if (!historical) {
    workspace.append(nav);
    const titles = {management: "Management", opportunities: "Opportunities", new: "New commission", county: "County", access: "Access"};
    document.title = (titles[target] || "Executive Desk") + " · TUS";
  }
  nav.classList.add("destinations");
  if (!historical) nav.setAttribute("aria-label", "Desk destinations");
  if (owner() && !session.scope) nav.append(link("county", "County"));
  if (can("commission.create")) nav.append(link("new", "New commission"));
  if (can("management")) nav.append(link("opportunities", "Opportunities"), link("management", "Management"));
  if (can("enroll")) nav.append(link("access", "Access"));
  nav.append(button("Refresh", () => location.reload()));
  const project = rows.find(r => r.id === target);
  const scope = rows.find(r => "agents/" + r.id === target);
  if (can("batch.authorize")) {
    if (project) nav.append(link("compute/" + project.id, "Compute"));
    const trialRow = rows.find(row => "compute/" + row.id === target);
    if (trialRow) {
      nav.append(projectLink(trialRow));
      const panel = node("section", node("h1", "Compute · " + trialRow.id + " · " + trialRow.title));
      workspace.append(panel);
      const {compute} = await import("./compute.js");
      return compute(panel, trialRow);
    }
  }
  if (project) return openCommission(target, rows);
  if (scope || target === "agents") {
    document.title = "Agents · TUS";
    if (scope) nav.append(projectLink(scope), link("agents", "All commissions"));
    else for (const row of rows) nav.append(link("agents/" + row.id, "Only " + row.id));
    return showAgents(scope?.id || null);
  }
  if (owner() && !session.scope && target === "county") return county(rows);
  if (can("commission.create") && target === "new") {
    let n = 1;
    while (rows.some(r => r.id === "C" + n)) n++;
    const row = {id: "C" + n, version: 0};
    workspace.append(node("section", node("h1", "New commission"), intake(row)));
    if (can("management")) {
      const panel = node("section", node("h2", "Resident assessment"));
      workspace.append(panel);
      panel.append(staffed(row, (await api("/api/management")).appointments));
    }
    return;
  }
  if (can("enroll") && target === "access") {
    const panel = access(rows);
    workspace.append(panel);
    return devices(panel, rows);
  }
  if (can("management") && target === "management") return renderManagement(workspace, session);
  if (can("management") && target === "opportunities") return opportunities(workspace, trial);
  nav.after(desk(rows));
}
