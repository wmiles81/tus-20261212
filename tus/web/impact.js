import {node, styled, field, form, command, group, session, link} from "./main.js";
import {files, names, timestamp} from "./agents.js";

export function serviceStatus(state) {
  return styled("strong", state.blocked ? "warning" : "",
    "Evidence " + state.evidence + " · Monitor " + state.monitor);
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
        node("p", "Evidence " + s.evidence + " · Expires " + timestamp(s.expires_at) +
          " · Monitor " + s.monitor + " · Owner observation " + timestamp(s.observed_at) +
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
    if (options.length) section.append(group("Require service evidence", form("Link required source", data => {
      const {source, revision} = options[data.get("pin")];
      command(row, "service.link", {source, revision});
    }, node("p", "Approval requires this source to stay current. Linking it again replaces the previous revision."),
    choice("Required source", "pin", options.map((s,i) => [i, s.source + " v" + s.revision + " · " + s.marketplace + " · " + s.query])))));
  }
  if (section.childElementCount > 1) panel.append(section);
}
