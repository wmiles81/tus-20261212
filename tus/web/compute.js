import {files} from "./agents.js";
import {api, command, field, form, group, node} from "./main.js";

function confirmation(row, action, label, payload, ...fields) {
  return form(label, (data, element) => {
    element.elements.phrase.value = "";
    command(row, action, payload(data), [], {stay: true, passphrase: data.get("phrase")});
  }, ...fields, field("Owner confirmation passphrase", "phrase", "", "password"));
}

const details = value => node("pre", JSON.stringify(value, null, 2));

export async function compute(panel, row) {
  const {profile, hosts, grants, attempts, manifest, registered} = await api("/api/compute/" + row.id);
  if (!panel.isConnected) return;
  document.title = "Compute · " + row.id + " · TUS";
  row = {...row, version: manifest.version};
  panel.append(node("p", "Supervised local test only. A grant permits twelve synthetic clips. It does not launch a worker."),
    node("h2", "Worker capacity"));
  for (const h of hosts) {
    panel.append(node("p", h.machine + " · " + (h.reason || h.available + " of 1 slots free") +
      " · Last contact " + (h.last_contact || "unknown") +
      (h.task_id ? " · Task " + h.task_id + " · " + h.state + " · Lease ends " + h.lease_expiry : "")));
  }
  if (registered.length) {
    const machines = Object.assign(node("select"), {name: "machine", required: true});
    machines.add(new Option("Choose this Mac", ""));
    for (const {id, labels} of registered) machines.add(new Option(labels + " · " + id, id));
    panel.append(group("Enroll a local worker", node("p", "Select this Mac’s existing registration and review its limits."),
      details(profile), confirmation(row, "worker.enroll", "Issue worker code",
        data => ({profile, machine: data.get("machine")}), node("label", "Registered machine", machines))));
  } else {
    panel.append(node("p", "No additional registered machines are available for pairing."));
  }
  if (grants.length) panel.append(node("h2", "Grant history"));
  for (const grant of grants) {
    panel.append(group(grant.id + " · " + (grant.revoked ? "revoked" : "deadline " + grant.manifest.deadline),
      node("p", "Commission revision " + grant.manifest.version),
      ...attempts.filter(a => a.grant_id === grant.id).map(a => node("div",
        "Task " + a.task_id + " · " + a.host + " · " + a.state + " · Attempt " + a.id +
        (a.reason ? " · " + a.reason : ""),
        a.file_id ? files(row.id, [{...a, id: a.file_id}], true) : "")),
      details(grant.manifest)));
  }
  if (!manifest.hosts.length) {
    panel.append(node("p", "Pair and verify a local worker to review a new grant."));
    return;
  }
  panel.append(node("h2", "Review the proposed grant"),
    node("p", "12 clips · 24 frames each · Maximum cost $0 · No paid calls or retries · UTC deadline " + manifest.deadline),
    details(manifest), confirmation(row, "batch.authorize", "Authorize 12 clips", () => manifest));
}
