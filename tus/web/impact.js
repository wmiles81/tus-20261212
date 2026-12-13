import {node, styled, field, form, command, group, session, link} from "./main.js";
import {files, names, timestamp} from "./agents.js";

export function serviceStatus(state) {
  const label = styled("strong", state.blocked ? "warning" : "");
  label.setAttribute("aria-live", "polite");
  const sources = state.sources || [state];
  const expiry = Math.min(...sources.map(s => Date.parse(s.expires_at)));
  const check = Math.min(...sources.map(s => Date.parse(s.next_check)));
  function update() {
    const now = Date.now();
    const evidence = state.evidence === "current" && now >= expiry ? "stale" : state.evidence;
    const monitor = state.monitor === "current" && now >= check ? "unknown" : state.monitor;
    label.textContent = (state.sources ? "" : state.source + " · ") + "Evidence " + evidence + " · Monitor " + monitor;
    if (evidence === "stale" || monitor === "unknown") label.className = "warning";
    const next = Math.min(evidence === "current" ? expiry : Infinity, monitor === "current" ? check : Infinity);
    if (Number.isFinite(next)) setTimeout(() => {
      if (label.isConnected) update();
    }, Math.min(next - now, 60000));
  }
  update();
  return label;
}

function choice(label, name, entries) {
  const select = Object.assign(node("select"), {name, required: true});
  for (const [id, text] of entries) select.append(new Option(text, id));
  return node("label", label, select);
}

function schedule() {
  return field("Next monitor check (UTC)", "next_check", "", "datetime-local");
}

export function servicePanel(panel, row, rows, closed) {
  const state = row.impact;
  const can = action => session.allowed_actions.includes(action);
  const section = node("section", node("h2", "Service evidence"));
  if (state.digest) {
    section.append(serviceStatus(state));
    if (state.changed) section.append(node("p", "Source changed. Review and link the new revision."));
    if (state.restricted) section.append(node("p", "Additional evidence outside this device’s scope."));
    for (const s of state.sources) {
      section.append(node("h3", link(s.source, s.source + " · " + s.provider + " · v" + s.revision)),
        node("p", "KDSPY · " + s.marketplace + " · " + s.query + " · Collected " + s.collected +
          " · Sales estimate · " + s.estimate),
        node("p", serviceStatus(s), " · Expires " + timestamp(s.expires_at) +
          " · Owner observation " + timestamp(s.observed_at) +
          " · Next check " + timestamp(s.next_check)),
        node("p", "Fallback · " + s.fallback));
      if (s.file) section.append(files(s.source, [s.file]));
      if (s.source === row.id && can("service.check")) {
        section.append(group("Update monitor only", form("Record observation", data =>
          command(row, "service.check", {next_check: data.get("next_check") + "Z"}),
        node("p", "Record a manual check now. This leaves evidence expiry unchanged."), schedule())));
      }
    }
  }
  if (!closed && can("service.record")) {
    const outputs = row.attempts.filter(a => a.current && a.state === "reviewed").flatMap(a =>
      a.events.filter(e => !e.late && e.action === "attempt.return").flatMap(e =>
        e.manifest.map(f => [f.id, names[a.resident] + " · " + f.name])));
    if (outputs.length) section.append(group("Record KDSPY evidence", form("Save sample", data => {
      const sample = Object.fromEntries(data);
      sample.next_check += "Z";
      sample.expires_at += "Z";
      command(row, "service.record", sample);
    }, node("p", "Use an existing reviewed return. A new sample requires dependent recommendations to be checked again."),
    choice("Reviewed file", "artifact", outputs), field("Provider", "provider", "Discovery"),
    field("Marketplace", "marketplace"), field("Query or category", "query"),
    field("Collection date", "collected", "", "date"), field("Sales estimate", "estimate"),
    field("Evidence expires (UTC)", "expires_at", "", "datetime-local"), schedule(), field("Fallback", "fallback"))));
  }
  if (!closed && can("service.link")) {
    const options = rows.filter(r => r.id !== row.id).flatMap(r =>
      (r.impact?.sources || []).filter(s => s.source === r.id));
    const pins = state.sources.filter(s => s.pinned_revision);
    const successors = options.filter(s => !rows.find(r => r.id === s.source).impact.blocked);
    if (pins.length && successors.length) {
      const pairs = pins.flatMap(old => successors.filter(s => s.source !== old.source).map(next => ({old, next})));
      if (pairs.length) section.append(group("Replace required source", form("Confirm source replacement", data => {
        const {old, next} = pairs[data.get("replacement")];
        command(row, "service.link", {
          source: next.source, revision: next.revision,
          replaces: {source: old.source, revision: old.pinned_revision},
          impact_digest: state.digest, successor_digest: rows.find(r => r.id === next.source).impact.digest,
        });
      }, node("p", "Review the successor’s sample before replacing this requirement for " + row.id +
          ". Other commissions keep their existing sources."),
      ...successors.map(s => node("p", link(s.source, s.source + " · " + s.provider + " · " + s.collected),
        " · " + s.marketplace + " · " + s.query + " · Sales estimate · " + s.estimate)),
      choice("Source change", "replacement", pairs.map(({old, next}, i) =>
        [i, old.source + " v" + old.pinned_revision + " → " + next.source + " v" + next.revision])))));
    }
    if (options.length) section.append(group("Require service evidence", form("Link required source", data => {
      const {source, revision} = options[data.get("pin")];
      command(row, "service.link", {source, revision});
    }, node("p", "Approval requires this source to stay current. Linking it again replaces the previous revision."),
    choice("Required source", "pin", options.map((s,i) => [i, s.source + " v" + s.revision + " · " + s.marketplace + " · " + s.query])))));
  }
  if (section.childElementCount > 1) panel.append(section);
}
