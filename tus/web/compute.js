import {files} from "./agents.js";
import {api, button, command, field, form, group, node} from "./main.js";

function confirmation(row, action, label, payload, ...fields) {
  return form(label, (data, element) => {
    element.elements.phrase.value = "";
    command(row, action, payload(data), [], {stay: true, passphrase: data.get("phrase")});
  }, ...fields, field("Owner confirmation passphrase", "phrase", "", "password"));
}

const details = value => node("pre", JSON.stringify(value, null, 2));

function accounting(row, a) {
  if (!a.reserved) return "";
  const attempt = a.id;
  const usage = a.usage ? JSON.parse(a.usage) : {};
  return group("Interruption and accounting",
    ...(!["held", "stop requested"].includes(a.state) ? [
      confirmation(row, "job.cancel", "Request cancellation", () => ({attempt}))] : []),
    node("p", "Cancel active or unknown work first. Check process.json, all saved files and usage on the worker. " +
      "Deliver any recorded return first. If evidence is uncertain, leave capacity reserved."),
    node("p", a.sha256 ? "Stored SHA-256 · " + a.sha256 : "No file received"),
    confirmation(row, "job.reconcile", "Release reservation", data => ({attempt, evidence: {
      terminated: data.has("terminated"), process: data.get("process"), files: a.sha256 ? [a.sha256] : [],
      local_files: data.get("local")?.trim() ? [data.get("local").trim().toLowerCase()] : [],
      usage: {cpu_ns: Number(data.get("cpu")), memory_bytes: Number(data.get("memory")), cost: 0, paid_calls: 0}
    }}), field("Process receipt reference and file checks", "process"),
    a.sha256 ? "" : field("Local partial SHA-256 if delivery is impossible (leave blank only if no output)",
      "local", "", "text", false),
    field("Measured CPU nanoseconds", "cpu", usage.cpu_ns ?? "", "number"),
    field("Peak memory in bytes", "memory", usage.memory_bytes ?? "", "number"),
    field("I verified termination or no launch, all files, zero cost and zero paid calls", "terminated", false, "checkbox")));
}

export async function compute(panel, row) {
  const {stop_id, private_origin, profile, hosts, grants, attempts, queued, manifest, registered} = await api("/api/compute/" + row.id);
  if (!panel.isConnected) return;
  document.title = "Compute · " + row.id + " · TUS";
  row = {...row, version: manifest.version};
  panel.append(node("p", "Supervised Mac test only. A grant permits twelve synthetic clips. It does not launch a worker."),
    stop_id ? group("Dispatch stopped", node("p", "Resume requires fresh grants for further work."),
      button("Resume dispatch", () => command(row, "dispatch.resume", {stop_id}, [], {stay: true}), true))
      : button("Emergency stop all dispatch", () => command(row, "dispatch.stop", {}, [], {stay: true}), true),
    node("h2", "Worker capacity"), node("p", "Refresh to check contact. Expand a Mac’s controls for its terminal pause command."));
  for (const h of hosts) {
    panel.append(node("p", h.machine + " · " + (h.origin || "Coltrane loopback") +
      " · " + h.available + " of 1 slots free" + (h.reason ? " · " + h.reason : "") +
      " · Last contact " + (h.last_contact || "unknown") +
      (h.task_id ? " · Task " + h.task_id + " · " + h.state + " · Lease ends " + h.lease_expiry : "")));
  }
  if (queued.length) {
    panel.append(node("h2", "Queued work"),
      node("p", "No slots reserved. Submit a new claim manually when capacity is available."),
      ...queued.map(q => node("p", "Task " + q.task_id + " · Queued · " + q.host +
        " was at capacity at " + q.at + " · Grant " + q.grant)));
  }
  if (registered.length) {
    const machines = Object.assign(node("select"), {name: "machine", required: true});
    machines.add(new Option("Choose a Mac", ""));
    for (const {id, labels} of registered) machines.add(new Option(labels + " · " + id, id));
    const route = Object.assign(node("select"), {name: "route", required: true});
    route.add(new Option("Choose a connection", ""));
    route.add(new Option("Coltrane loopback", "local"));
    if (private_origin) route.add(new Option(private_origin, private_origin));
    panel.append(group(private_origin ? "Enroll a worker" : "Enroll a local worker",
      node("p", "Verify the Mac’s registration and limits. Enter the worker code only on that Mac."),
      details(profile), confirmation(row, "worker.enroll", "Issue worker code",
        data => ({profile, machine: data.get("machine"),
          ...(private_origin && data.get("route") === private_origin ? {origin: private_origin} : {})}),
        node("label", "Registered machine", machines), private_origin ? node("label", "Worker connection", route) : "")));
  } else {
    panel.append(node("p", "No additional registered machines are available for pairing."));
  }
  for (const h of hosts) {
    if (h.reason === "lost") continue;
    const machine = h.machine;
    const paused = h.reason === "paused";
    panel.append(group("Controls for " + machine,
      node("p", "A pause affects all commissions. On " + machine + ", open a second terminal in the checkout. " +
        "Set trial to this worker’s original home and verify the path before running this command."),
      node("code", '~/.venvs/tus/bin/python -m tus --home "${trial:?}" worker ' +
        (h.origin ? "--private " : "") + "pause " + row.id),
      node("p", "To restart after a terminal pause, replace pause " + row.id +
        " with resume-local in the same command and resume the worker in Compute."),
      confirmation(row, paused ? "worker.resume" : "worker.pause", paused ? "Resume worker" : "Pause worker", () => ({machine})),
      confirmation(row, "worker.revoke", "Revoke worker enrollment", () => ({machine}))));
  }
  if (grants.length) panel.append(node("h2", "Grant history"));
  for (const grant of grants) {
    panel.append(group(grant.id + " · " + (grant.revoked ? "revoked" : "deadline " + grant.manifest.deadline),
      node("p", "Commission revision " + grant.manifest.version),
      grant.revoked ? "" : confirmation(row, "batch.revoke", "Revoke grant", () => ({grant: grant.id})),
      ...attempts.filter(a => a.grant_id === grant.id).map(a => node("div",
        "Task " + a.task_id + " · " + a.host + " · " + a.state + " · Attempt " + a.id +
        (a.reason ? " · " + a.reason : ""),
        a.state === "held" ? node("p", "Worker reported termination. Verify before releasing capacity.") :
          a.state === "reconciled" ? node("p", "Owner verified termination or no launch.") :
          ["stop requested", "unknown"].includes(a.state) ? node("p", "No confirmed stop.") : "",
        a.file_id ? files(row.id, [{...a, id: a.file_id}], true) : "", accounting(row, a))),
      details(grant.manifest)));
  }
  if (stop_id) return;
  if (!manifest.hosts.length) {
    panel.append(node("p", "Pair and verify a worker to review a new grant."));
    return;
  }
  panel.append(node("h2", "Review the proposed grant"),
    node("p", "12 clips · 24 frames each · Maximum cost $0 · No paid calls or retries · UTC deadline " + manifest.deadline),
    details(manifest), confirmation(row, "batch.authorize", "Authorize 12 clips", () => manifest));
}
