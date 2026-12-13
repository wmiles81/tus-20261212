import {node, session, form, field, command, group, styled} from "./main.js";
import {names} from "./agents.js";

const labels = {
  intent: "Record intent", dispatch: "Record dispatch", ack: "Record acknowledgment",
  return: "Record return", receipt: "Record receipt", review: "Record review", decline: "Record decline",
  block: "Record block", reconcile: "Confirm termination",
};
const transitions = {
  "dispatch pending": ["dispatch", "block", "reconcile"],
  dispatched: ["ack", "decline", "block", "reconcile"],
  working: ["return", "decline", "block", "reconcile"],
  returned: ["receipt"], received: ["review"], blocked: ["reconcile"], reviewed: [],
};
const notes = {
  alternatives: "Alternatives", risks: "Risks", gaps: "Evidence gaps", dissent: "Dissent",
  linked_media: "Linked media filenames",
};
const optional = (label, name, type = "text") => field(label, name, "", type, false);

function handoffFields(checks) {
  return node("div", field("Variant", "variant", "main"), field("Usage and charges", "usage"),
    optional("Evidence expiry · local time", "expires", "datetime-local"),
    node("fieldset", node("legend", "Checks passed"),
      ...checks.map((check, i) => optional(check, "check" + i, "checkbox"))),
    optional("Makes a forecast", "forecast", "checkbox"),
    node("fieldset", node("legend", "Supporting tasks · required for a forecast"),
      ...["discovery", "book-development", "marketing", "finance"].map(id => optional(names[id], id, "checkbox"))),
    node("p", "List one item per line. Attach every linked file."),
    styled("div", "grid", ...Object.entries(notes).map(([key, label]) => optional(label, key, "area"))));
}

function handoff(data, checks) {
  const result = {
    variant: data.get("variant"), usage: data.get("usage"), forecast: data.has("forecast"),
    checks: Object.fromEntries(checks.map((key, i) => [key, data.has("check" + i)])),
    dependencies: ["discovery", "book-development", "marketing", "finance"].filter(id => data.has(id)),
  };
  if (data.get("expires")) result.expires_at = new Date(data.get("expires")).toISOString();
  for (const key of Object.keys(notes)) result[key] = data.get(key).split("\n").map(s => s.trim()).filter(Boolean);
  return result;
}

function eventForm(row, task, attempt, event) {
  const checks = row.brief.required_checks;
  const fields = [field("Next check · local time", "next", "", "datetime-local"),
    optional("Observed · local time, defaults to now", "observed", "datetime-local")];
  if (event === "intent") fields.unshift(field("Session reference", "session"), optional("Shared editor key", "editor"));
  else {
    if (event === "dispatch") fields.unshift(field("Actual worker path under /root/", "path"));
    if (event === "return") fields.unshift(handoffFields(checks));
    if (event === "review") fields.unshift(field(task === "chief" ? "Technical review" : "Lead review", "review", "", "area"));
    const upload = field("Receipt and evidence files", "files", "", "file");
    upload.querySelector("input").multiple = true;
    fields.push(upload);
  }
  return form(labels[event], data => {
    const payload = {task, next_check: new Date(data.get("next")).toISOString()};
    if (attempt) Object.assign(payload, {attempt: attempt.id, evidence: []});
    if (data.get("observed")) payload.observed_at = new Date(data.get("observed")).toISOString();
    for (const key of ["session", "editor", "path", "review"]) if (data.get(key)) payload[key] = data.get(key);
    if (event === "return") payload.handoff = handoff(data, checks);
    command(row, "attempt." + event, payload, data.getAll("files"));
  }, ...fields);
}

export function exchange(row, closed) {
  const held = closed || row.stop || row.attempts.some(a => a.needs_interruption);
  const panel = node("section", node("h2", "Operator log"),
    node("p", held ? "Do not launch. Interrupt workers and editors manually. Record confirmed terminations below." : "Record intent before dispatch in Codex. Check for a stop before launching. Attach separate evidence for each event."));
  const lead = row.attempts.find(a => a.current && a.task === "chief");
  for (const task of row.tasks) {
    const attempt = row.attempts.find(a => a.current && a.task === task.id);
    const summary = names[task.resident] + " · " + (attempt ? attempt.status + " / " + attempt.number : "Unassigned");
    const entry = group(summary, node("p", task.deliverable));
    panel.append(entry);
    if (attempt) {
      entry.append(node("small", attempt.id + " · " + attempt.session + " · " + (attempt.path || "No path")));
      const events = attempt.interrupted ? ["reconcile"] : transitions[attempt.state];
      if (attempt.device === session.device || attempt.interrupted) {
        for (const event of events) if (session.allowed_actions.includes("attempt." + event)) entry.append(group(labels[event], eventForm(row, task.id, attempt, event)));
      } else entry.append(node("p", "Reserved on another device."));
    } else if (session.allowed_actions.includes("attempt.intent") && !held && (task.id === "chief" || (lead?.state === "working" && !lead.interrupted))) {
      entry.append(eventForm(row, task.id, null, "intent"));
    } else entry.append(node("p", "Dispatch unavailable. Specialists require a working lead."));
  }
  const late = row.attempts.filter(a => a.device === session.device &&
    (!a.current || a.interrupted || ["returned", "received", "reviewed", "blocked"].includes(a.state)));
  if (late.length && session.allowed_actions.includes("attempt.return")) panel.append(group("Late returns · Excluded from review",
    ...late.map(a => group(names[a.resident] + " / " + a.number + " · " + a.id, eventForm(row, a.task, a, "return")))));
  return panel;
}
