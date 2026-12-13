import {api, command, node, group, field, form, button, link, session, workspace} from "./main.js";
import {files, names, timestamp} from "./agents.js";

const money = value => value == null ? "unknown" : "$" + (value / 100).toFixed(2);
const option = (label, value) => Object.assign(node("option", label), {value});
const choice = (label, name, items, value) => {
  const select = Object.assign(node("select", ...items), {name, required: true});
  if (value != null) select.value = value;
  return node("label", label, select);
};
function cents(label, key, initial, required = true) {
  const input = field(label, key, initial ?? "", "number", required);
  Object.assign(input.querySelector("input"), {min: 0, step: 1, max: Number.MAX_SAFE_INTEGER});
  return input;
}

function review(row, action, payload, effect, sensitive = true) {
  const dialog = node("dialog", node("h2", action + " · v" + row.version),
    node("p", row.label || row.name || row.id), node("p", effect),
    node("pre", JSON.stringify({target: row.id, ...payload}, null, 2)));
  dialog.append(form("Confirm change", (data, element) => {
    const passphrase = data.get("proof");
    element.reset();
    dialog.close();
    command(row, action, payload, [], {passphrase, stay: action !== "commission.create"});
  }, sensitive ? field("Fresh Owner passphrase", "proof", "", "password") : "",
  button("Go back", () => dialog.close())));
  dialog.onclose = () => dialog.remove();
  workspace.append(dialog);
  dialog.showModal();
}

export async function renderManagement(root, session) {
  if (!session.allowed_actions.includes("management")) return;
  const panel = node("section", node("h1", "Management"));
  root.append(panel);
  const info = await api("/api/management");
  panel.append(node("h2", "Inspector General · Direct to Owner"),
    node("p", "No solid-line manager. Findings stay on record independently of division decisions."));
  for (const r of info.reports) panel.append(group(r.target + " · " + timestamp(r.at) + " · " + r.actor,
    node("p", r.payload.finding), node("p", "Evidence · " + r.payload.evidence), node("small", r.request_id)));
  if (!info.reports.length) panel.append(node("p", "No findings recorded."));
  panel.append(node("h2", "Budgets"), node("p", "Ceilings only. A change creates no commitment or charge."));
  for (const row of info.budgets) {
    panel.append(node("h3", link(row.id, row.id + " · " + row.name)),
      node("p", "Ceiling " + money(row.ceiling) + " · Estimate " + money(row.estimate) +
        " · Committed " + money(row.committed) + " · Actual " + money(row.actual) + " · Remaining " + money(row.remaining)),
      form("Review budget", data => review(row, "budget.set", {
        ceiling: Number(data.get("limit")), estimate: data.get("estimate") ? Number(data.get("estimate")) : null,
      }, "Set the ceiling and estimate in cents. No spending."),
      cents("Ceiling in cents", "limit", row.ceiling), cents("Estimated cents · blank if unknown", "estimate", row.estimate, false)));
  }
  panel.append(node("h2", "Appointments"),
    node("p", "Changes affect future briefs. Historical credits and current assignments stay intact. No access is granted."));
  for (const row of info.appointments) panel.append(group(row.name + " · " + (row.division || "Unassigned"),
    form("Review appointment", data => review(row, "appointment.set", {division: data.get("division") === "none" ? null : data.get("division")},
      "Previous appointment · " + (row.division || "Unassigned")),
    choice("Division or service", "division", [option("Unassigned", "none"),
      ...info.divisions.map(d => option(d, d))], row.division || "none"))));
  panel.append(node("h2", "Management history"), ...info.history.map(r =>
    group(r.action + " · " + r.target + " · v" + r.version, node("p", timestamp(r.at) + " · " + r.actor + " · " + r.device),
      node("pre", JSON.stringify(r.payload, null, 2)), node("small", r.request_id))),
    group("Recent denials", ...info.denials.map(r => node("p", timestamp(r.at) + " · " + r.action + " · " + r.target,
      node("small", (r.actor || "Unknown") + " · " + (r.device || "Unpaired") + " · " + r.request_id)))));
}

const checks = (label, options, selected) => node("fieldset", node("legend", label), ...options.map(id =>
  field(id, id, selected.includes(id), "checkbox", false)));

export async function devices(panel, rows) {
  const data = await api("/api/devices");
  const own = data.devices.find(d => d.id === session.device);
  const ids = rows.map(r => r.id);
  panel.append(node("h2", "Enrolled clients"));
  for (const d of data.devices) {
    const actions = data.roles[d.role] || [];
    const enabled = d.ceiling.includes("*") ? actions : d.ceiling;
    const entry = group(d.label + " · " + d.role + (d.revoked_at ? " · Revoked" : d.id === own.id ? " · This device" : ""),
      node("p", d.machine + " · Expires " + timestamp(d.expires_at * 1000)),
      node("p", "Scope · " + (d.scope.join(", ") || "All") + " · Ceiling · " + enabled.join(", ")));
    panel.append(entry);
    if (d.id === own.id || d.revoked_at || !actions.length) continue;
    const operator = d.role === "operator";
    const controls = operator ? actions.filter(a => a !== "read") :
      actions.filter(a => a.startsWith("decision.") || a === "dispatch.stop");
    const scope = checks("Assignments · Empty means all for Owner. Stop requires all.", ids, d.scope);
    const full = !operator && actions.every(a => enabled.includes(a));
    const edit = form("Review device", data => review(d, "device.set", {
      scope: ids.filter(id => data.has(id)),
      ceiling: data.has("full") ? ["*"] : ["read", ...controls.filter(a => data.has(a))],
    }, operator ? "Interrupt unfinished attempts. Delegations cannot exceed this ceiling." :
      "Inspection stays enabled. Full management includes all controls and requires all commissions."),
    scope, operator ? "" : field("Full management", "full", full, "checkbox", false),
    checks("Individual controls", controls, full ? [] : enabled));
    if (!operator) {
      const toggle = () => {
        scope.disabled = edit.elements.full.checked;
        edit.querySelector("fieldset:last-of-type").disabled = edit.elements.full.checked;
      };
      edit.elements.full.onchange = toggle;
      toggle();
    }
    entry.append(edit);
    if (operator) {
      const grant = d.grant;
      if (grant) entry.append(node("p", "Delegated · " + grant.scope.join(", ") + " · " +
        grant.actions.join(", ") + " · Expires " + timestamp(grant.expires_at * 1000)));
      entry.append(group("Limit delegation", node("p", "An expired grant blocks this session. Inspector reports require explicit delegation."),
        form("Review delegation", data => review(d, "delegation.set", {
          scope: d.scope.filter(id => data.has(id)), expires_at: Math.floor(new Date(data.get("expires")).getTime()/1000),
          actions: ["read", ...controls.filter(a => data.has(a))],
        }, "Replace the delegation and interrupt unfinished attempts."),
        checks("Commission scope", d.scope, grant?.scope || d.scope),
        checks("Delegated controls", controls.filter(a => enabled.includes(a)), grant?.actions || []),
        field("Expires · local time", "expires", "", "datetime-local"))));
    }
    entry.append(button("Revoke device", () => review(d, "device.revoke", {}, "Block this session immediately."), true));
  }
  panel.append(node("h2", "Machines"));
  for (const m of data.machines) panel.append(node("p", m.id, " · ", m.lost_at ? "Lost" :
    m.id === own.machine ? "This machine" :
      button("Mark lost", () => review(m, "machine.lost", {}, "Revoke every client on this machine."), true)));
}

export function proposals(panel, row) {
  if (session.allowed_actions.includes("oversight.report")) panel.append(group("Inspector General report",
    form("Report directly to Owner", data => review(row, "oversight.report", Object.fromEntries(data),
      "Append an independent finding with your reporting identity.", false),
    field("Finding", "finding", "", "area"), field("Evidence reference", "evidence"))));
  if (!session.allowed_actions.includes("pitch.submit")) return;
  const links = row.attempts.flatMap(a => a.events.filter(e => !e.late && e.acting === a.resident).flatMap(e =>
    e.manifest.map(f => option(names[a.resident] + " · " + e.action + " · " + f.name, a.resident + ":" + f.id))));
  if (links.length) panel.append(group("Propose an opportunity", form("Submit proposal", data => {
    const [resident, evidence] = data.get("source").split(":");
    command(row, "pitch.submit", {resident, evidence, origin: data.get("origin"),
      counterargument: data.get("counter"), test: data.get("test"), estimate: Number(data.get("estimate"))});
  }, choice("Resident evidence", "source", links), field("Origin", "origin"), field("Counterargument", "counter"),
  field("Smallest useful test", "test"), cents("Estimated cents", "estimate"))));
}

export async function opportunities(root, trial) {
  const panel = node("section", node("h1", "Opportunities"));
  root.append(panel);
  const {pitches, budgets} = await api("/api/management");
  const archive = group("Archived opportunities");
  if (!pitches.length) panel.append(node("p", "No proposals yet."));
  for (const p of pitches) {
    const d = p.payload, row = budgets.find(b => b.id === p.source);
    const card = node("div", node("h2", d.test), node("p", names[d.resident] + " · " + d.origin + " · " + p.actor),
      node("p", "Counterargument · " + d.counterargument), node("p", "Estimate · " + money(d.estimate)),
      link(p.source, "Source " + p.source), p.evidence ? files(p.source, [p.evidence]) : node("p", "Missing evidence"));
    if (p.state !== "proposed") {
      archive.append(card, node("p", p.state, " ", p.commission_id ? link(p.commission_id, p.commission_id) : ""));
      continue;
    }
    let n = 1;
    while (budgets.some(b => b.id === "C" + n)) n++;
    panel.append(card, button("Pass", () => review(row, "pitch.pass", {pitch_id: p.id}, "Archive this proposal.", false), true),
      button("Commission test", () => review({id: "C" + n, version: 0}, "commission.create", {
        project: row.name, purpose: d.test, pitch_id: p.id, lead: "chief", reviewer: "owner", cost_ceiling: 0,
        deliverable: "recommendation", contributions: trial, required_checks: ["sources", "forecast"], source_ids: ["owner-brief"],
      }, "Queue a zero-paid recommendation for manual dispatch.", false), true));
  }
  panel.append(archive);
}

export function staffed(row, appointments) {
  const b = row.brief;
  const staff = appointments?.filter(a => a.division);
  if (!b && !staff.length) return node("p", "Appoint a resident in Management first.");
  return form("Review assessment", data => {
    const {division, resident} = b || staff.find(a => a.resident === data.get("resident"));
    const route = b?.route || data.get("route");
    review(row, b ? "commission.revise" : "commission.create", {
      project: data.get("project"), purpose: data.get("purpose"), division, resident, route,
      lead: route === "lead" ? "chief" : resident, reviewer: "owner", cost_ceiling: 0,
      deliverable: data.get("kind"), required_checks: data.get("checks").split(",").map(s => s.trim()),
      source_ids: ["owner-brief"],
    }, b ? "Retire prior reviews and interrupt unfinished attempts." : "Queue an assessment only. No production or spending.", false);
  }, field("Assessment project", "project", b?.project), field("Requested result", "purpose", b?.purpose, "area"),
  b ? "" : choice("Resident", "resident", staff.map(a => option(a.name + " · " + a.division, a.resident))),
  b ? "" : choice("Route", "route", [option("Direct", "direct"), option("Through Chief of Staff", "lead")]),
  choice("Assessment type", "kind", [option("General", "assessment"), option("Trailer · Last Light Studios", "trailer"),
    option("Adaptation · Major Studio", "adaptation")], b?.deliverable),
  field("Required checks · comma separated", "checks", b?.required_checks.join(", ") || "sources"));
}

export async function release(panel, row) {
  const {history} = await api("/api/management");
  if (history.some(h => h.action === "release.authorize" && h.target === row.id)) {
    panel.append(node("p", "Release authorization recorded. No publication or spending."));
  } else if (row.candidate && !row.candidate.blockers.length) {
    const {revision, variant} = row.candidate;
    panel.append(button("Review release authorization", () => review(row, "release.authorize", {revision, variant},
      "Record authorization for this exact accepted candidate. Nothing is published or spent."), true));
  }
}
