import {node, session, form, field, command, group, styled, workspace, button} from "./main.js";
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

function nextCheck() {
  const label = field("Next check · local time", "next", "", "datetime-local");
  const input = label.querySelector("input");
  const notice = node("small");
  notice.setAttribute("role", "alert");
  // Keep the instant behind the displayed wall time through a repeated DST hour.
  let target;
  function renew() {
    target = new Date(Date.now() + 45 * 60000);
    input.value = new Date(target.getTime() - target.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  }
  renew();
  input.oninput = () => {
    target = null;
    notice.textContent = "";
  };
  function read() {
    if (!target) return new Date(input.value).toISOString();
    if (target.getTime() > Date.now()) return target.toISOString();
    renew();
    notice.textContent = "Next check expired. Review the new time 45 minutes from now, then submit again.";
    input.focus();
  }
  return {label, notice, read};
}

function eventForm(row, task, attempt, event, reference = "") {
  const checks = row.brief.required_checks;
  const next = nextCheck();
  const fields = [next.label, next.notice,
    optional("Observed · local time, defaults to now", "observed", "datetime-local")];
  const stem = task + "-" + event;
  const filename = node("span", stem + ".md");
  if (event === "intent") fields.unshift(field("Session reference", "session", reference), optional("Shared editor key", "editor"));
  else {
    if (event === "dispatch") fields.unshift(field("Actual worker path under /root/", "path"));
    if (event === "return") fields.unshift(handoffFields(checks));
    if (event === "review") fields.unshift(field(task === "chief" ? "Technical review" : "Lead review", "review", "", "area"));
    const paste = optional(node("span", "Paste Markdown evidence · ", filename), "markdown", "area");
    const text = paste.querySelector("textarea");
    text.spellcheck = false;
    text.setAttribute("autocorrect", "off");
    text.setAttribute("autocapitalize", "off");
    const upload = optional("Receipt and evidence files", "files", "file");
    const picker = upload.querySelector("input");
    picker.multiple = true;
    text.oninput = () => text.setCustomValidity("");
    picker.onchange = () => {
      text.setCustomValidity("");
      picker.setCustomValidity("");
      const taken = new Set();
      for (const file of picker.files) {
        if (taken.has(file.name)) picker.setCustomValidity("Choose files with distinct names. Duplicate file " + file.name);
        taken.add(file.name);
      }
      let name = stem + ".md";
      for (let i = 2; taken.has(name); i++) name = stem + "-" + i + ".md";
      filename.textContent = name;
    };
    fields.push(node("small", "Paste the original evidence or attach files, or do both."), paste, upload);
  }
  return form(labels[event], (data, element) => {
    const next_check = next.read();
    if (!next_check) return;
    const files = data.getAll("files").filter(file => file.name);
    if (attempt) {
      const text = element.elements.markdown;
      if (text.value.trim()) files.push(new File([text.value], filename.textContent, {type: "text/markdown;charset=utf-8"}));
      if (!files.length) {
        text.setCustomValidity("Paste Markdown evidence or attach a file.");
        text.reportValidity();
        return;
      }
    }
    const payload = {task, next_check};
    if (attempt) Object.assign(payload, {attempt: attempt.id, evidence: []});
    if (data.get("observed")) payload.observed_at = new Date(data.get("observed")).toISOString();
    for (const key of ["session", "editor", "path", "review"]) if (data.get(key)) payload[key] = data.get(key);
    if (event === "return") payload.handoff = handoff(data, checks);
    command(row, "attempt." + event, payload, files);
  }, ...fields);
}

export function exchange(row, closed) {
  const held = closed || row.stop || row.attempts.some(a => a.needs_interruption);
  const canUpload = session.allowed_actions.includes("evidence.upload");
  const missing = ["attempt.dispatch", "evidence.upload"].filter(action => !session.allowed_actions.includes(action));
  const heading = node("h2", "Operator log");
  heading.tabIndex = -1;
  workspace.querySelector("nav.destinations")?.append(button("Operator log", () => {
    heading.focus();
    heading.scrollIntoView();
  }));
  const instructions = node("p", "Record intent before dispatch in Codex. Check for a stop before launching. Attach separate evidence for each event.");
  if (held) instructions.textContent = "Do not launch. Interrupt workers and editors manually. Record confirmed terminations below.";
  else if (missing.length) {
    instructions.className = "warning";
    instructions.textContent = "Do not launch. This device cannot record dispatch. Ask the Owner for " + missing.join(" and ") + " permission.";
  }
  const panel = node("section", heading, instructions);
  const current = new Map(row.attempts.filter(a => a.current).map(a => [a.task, a]));
  const lead = current.get("chief");
  const fresh = a => a && a.device === session.device && !a.interrupted && a.status !== "unknown" && !a.freshness;
  const remaining = row.tasks.filter(t => t.id !== "chief" && current.get(t.id)?.state !== "reviewed");
  const steps = new Map();
  const inherited = new Set();
  for (const task of row.tasks) {
    const attempt = current.get(task.id);
    const name = names[task.resident];
    const summary = name + " · " + (attempt ? attempt.status + " / " + attempt.number : "Unassigned");
    const entry = group(summary, node("p", task.deliverable));
    panel.append(entry);
    if (attempt) {
      entry.append(node("small", attempt.id + " · " + attempt.session + " · " + (attempt.path || "No path")));
      const events = attempt.interrupted ? ["reconcile"] : transitions[attempt.state];
      if (attempt.device === session.device || attempt.interrupted) {
        for (const event of events) {
          if (!canUpload || !session.allowed_actions.includes("attempt." + event)) continue;
          if (event === "return" && task.id === "chief" && remaining.length) {
            entry.append(node("p", "Review all specialist contributions before recording the lead return."));
            continue;
          }
          const detail = group(labels[event], eventForm(row, task.id, attempt, event));
          entry.append(detail);
          if (fresh(attempt) && event === events[0] && !["reconcile", "block"].includes(event)) {
            steps.set(task.id, {entry, detail, attempt, label: name + " · " + labels[event]});
          }
        }
      } else entry.append(node("p", "Reserved on another device."));
    } else if (session.allowed_actions.includes("attempt.intent") && !held && (task.id === "chief" || (lead?.state === "working" && !lead.interrupted))) {
      const intent = eventForm(row, task.id, null, "intent", fresh(lead) ? lead.session : "");
      const reference = intent.elements.session;
      if (reference.value) {
        inherited.add(reference);
        reference.oninput = () => inherited.delete(reference);
      }
      entry.append(intent);
      if (!missing.length) steps.set(task.id, {entry, label: name + " · " + labels.intent});
    } else entry.append(node("p", "Dispatch unavailable. Specialists require a working lead."));
  }
  const late = row.attempts.filter(a => a.device === session.device &&
    (!a.current || a.interrupted || ["returned", "received", "reviewed", "blocked"].includes(a.state)));
  if (late.length && canUpload && session.allowed_actions.includes("attempt.return")) panel.append(group("Late returns · Excluded from review",
    ...late.map(a => group(names[a.resident] + " / " + a.number + " · " + a.id, eventForm(row, a.task, a, "return")))));

  let guidance;
  function followReceipt(receipt, text, refresh) {
    if (held || !fresh(lead) || receipt.target !== row.id || receipt.version !== row.version) return;
    const attempt = [...current.values()].find(a => a.events.at(-1)?.request_id === receipt.request_id);
    if (!fresh(attempt) || attempt.events.at(-1).late) return;
    const choose = (attempt === lead && receipt.action === "attempt.ack") ||
      (attempt !== lead && receipt.action === "attempt.review");
    const tasks = choose ? (remaining.length ? remaining.map(t => t.id) : ["chief"]) : [attempt.task];
    // A dispatch check must use that worker's own confirmed intent.
    const choices = tasks.map(id => steps.get(id)).filter(step => step &&
      (step.attempt?.state !== "dispatch pending" || step.attempt === attempt));
    if (!choices.length) return;

    const title = node("h3", "Next · Choose a specialist");
    title.tabIndex = -1;
    const prompt = styled("div", "operator-next", title, node("small", text));
    const controls = styled("div", "controls");
    prompt.append(controls);
    panel.querySelector("p").after(prompt);
    guidance = {prompt, attempt, choices};
    function show(choice) {
      guidance.choices = [choice];
      const {entry, detail, label} = choice;
      controls.replaceChildren();
      title.textContent = "Next · " + label;
      prompt.after(entry);
      entry.open = true;
      if (detail) detail.open = true;
      title.focus();
    }
    if (tasks.length === 1) show(choices[0]);
    else {
      for (const choice of choices) controls.append(button(choice.label, () => show(choice)));
      title.focus();
    }
    if (receipt.action === "attempt.intent") {
      if (refresh) controls.append(node("strong", "Verify this receipt and refresh immediately before launching in Codex."),
        button("Refresh before launch", refresh));
      else controls.append(node("strong", "No stop at last refresh. Launch manually in Codex and record the actual worker path."));
    }
    heading.scrollIntoView();
  }
  // Time can invalidate an otherwise unchanged receipt. Keep other workers'
  // controls and any unsent evidence available while retiring this suggestion.
  function checkGuidance(attempts) {
    if (inherited.size && !fresh(attempts.find(a => a.current && a.id === lead.id && a.state === "working"))) {
      for (const reference of inherited) if (reference.value === lead.session) reference.value = "";
      inherited.clear();
    }
    if (!guidance?.prompt.isConnected) return;
    const {prompt, attempt, choices} = guidance;
    const watched = [lead, attempt, ...choices.map(c => c.attempt).filter(Boolean)];
    const expired = watched.find(a => !fresh(attempts.find(b => b.current && b.id === a.id)));
    if (!expired) return;
    if (choices.length === 1 && (expired === lead || expired === choices[0].attempt)) {
      const choice = choices[0];
      const submit = (choice.detail || choice.entry).querySelector("button[type=submit]");
      submit.dataset.expired = "";
      submit.disabled = true;
    }
    const warning = styled("p", "warning", "Do not launch. Check-in or evidence out of date for " +
      names[expired.resident] + ". Save unsent notes before Refresh.");
    warning.setAttribute("role", "alert");
    prompt.replaceWith(warning);
  }
  return {panel, followReceipt, checkGuidance};
}
