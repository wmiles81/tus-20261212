const $ = selector => document.querySelector(selector);
const workspace = $("#workspace");
const pair = $("#pair");
const error = $("#error");
let session;
let generation = 0;
const proofKey = "tus-proof";
const previews = new Set();
const privateDesk = location.protocol === "https:";
if (privateDesk) {
  pair.querySelector(".eyebrow").textContent = "Private access · " + location.host;
  pair.querySelector("h1 + p").textContent =
    "Use a code from Access on an enrolled management device within five minutes. Keep terminal and recovery codes on Coltrane.";
  pair.querySelector(".muted").textContent = "Pair this app and each browser profile separately.";
}

function clearPreviews() {
  for (const url of previews) URL.revokeObjectURL(url);
  previews.clear();
}

async function request(path, options = {}) {
  const url = new URL(path, location.href);
  if (url.origin !== location.origin) throw new Error("Local requests only");
  const headers = new Headers(options.headers);
  const proof = localStorage.getItem(proofKey);
  if (proof && url.pathname !== "/api/pair") headers.set("X-TUS-Proof", proof);
  const method = (options.method || "GET").toUpperCase();
  if (session && !["GET", "HEAD", "OPTIONS"].includes(method)) {
    headers.set("X-TUS-CSRF", session.csrf);
  }
  const response = await fetch(url, {
    ...options, headers, credentials: "same-origin", mode: "same-origin", redirect: "error", cache: "no-store",
    signal: options.signal || AbortSignal.timeout(10000),
  });
  if (response.status === 401 || (response.status === 403 && url.pathname === "/api/session")) {
    if (proof === localStorage.getItem(proofKey)) showPair();
  }
  if (!response.ok) {
    const problem = await response.json().catch(() => ({}));
    throw Object.assign(new Error(problem.detail || "Request failed"), {status: response.status});
  }
  return response;
}

export async function api(path, options = {}) {
  return (await request(path, options)).json();
}

function clearPrivateView() {
  clearPreviews();
  workspace.replaceChildren();
  message = "";
  created = null;
  notice.replaceChildren();
  $("#limits").textContent = $("#verified").textContent = $("#connection").textContent = "";
  $("#session").hidden = notice.hidden = true;
}

function showPair() {
  generation++;
  permission = null;
  session = null;
  clearPrivateView();
  error.hidden = true;
  pair.hidden = false;
  document.title = "Pair browser · TUS";
  $("#code").focus();
}

$("form").addEventListener("submit", async event => {
  event.preventDefault();
  const button = $("form button");
  button.disabled = true;
  $("#pair-error").textContent = "";
  const code = $("#code").value.trim();
  $("#code").value = "";
  try {
    const paired = await api("/api/pair", {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({code}),
    });
    localStorage.setItem(proofKey, paired.proof);
    await load();
  } catch (failure) {
    if (failure.status) {
      $("#pair-error").textContent = "Invalid or expired code. Check the code or issue a new one.";
      $("#code").focus();
    } else disconnected();
  } finally {
    button.disabled = false;
  }
});

function node(tag, ...children) {
  const element = document.createElement(tag);
  element.append(...children);
  return element;
}

function link(target, label, className = "") {
  const a = node("a", label);
  a.href = "#" + target;
  a.className = className;
  return a;
}

function preview(asset, label) {
  const figure = node("figure", node("figcaption", label));
  if (!asset?.url) {
    figure.append(node("p", asset?.status || "Unavailable"));
    return figure;
  }
  const media = node(asset.kind);
  media.controls = true;
  media.preload = asset.id.startsWith("07") ? "auto" : "none";
  media.setAttribute("aria-label", label);
  media.setAttribute("playsinline", "");
  media.addEventListener("error", () => {
    media.replaceWith(node("p", "Playback unavailable. Check the original on this Mac."));
  });
  async function attach() {
    try {
      const blob = await (await request(asset.url)).blob();
      if (!media.isConnected) return;
      const url = URL.createObjectURL(blob);
      previews.add(url);
      media.src = url;
    } catch {
      media.replaceWith(node("p", "Preview unavailable. Refresh to check the source."));
    }
  }
  attach();
  figure.prepend(media);
  return figure;
}

function feature(record, assets, review) {
  const section = $("#feature").content.firstElementChild.cloneNode(true);
  const select = name => section.querySelector(name);
  select("h1").textContent = record.title;
  select(".edition").textContent = record.id + "  /  Performance " + record.revision + "  /  " + record.status;
  const recommendation = record.recommendations[0];
  select(".recommendation").textContent = recommendation
    ? recommendation.name + " recommends " + recommendation.variant
    : "Producer recommendation unavailable";
  if (recommendation && recommendation.status !== "verified") {
    select(".recommendation").append(node("small", "Historical recommendation · " + recommendation.status));
  }
  select(".guidance").textContent = recommendation
    ? "Compare Cast 1 A with Cast 1 B for Claire’s reaction, then with Cast 2 A for the voices."
    : "Verify the v4 project and producer’s review on the original Mac.";
  if (!review) select(".primary").append(link("CL01", "Open review  →", "action"));
  else if (record.evidence.length) select(".primary").append(link("evidence", "Inspect evidence  ↓", "action"));
  if (assets["07A"]?.url || assets["07B"]?.url) {
    select(".pictures").append(preview(assets["07A"], "07A · Reaction A"), preview(assets["07B"], "07B · Reaction B"));
  } else {
    select(".plates").replaceChildren(node("h2", "Reaction clips unavailable"),
      node("p", "07A · " + (assets["07A"]?.status || "unverified") +
        "   /   07B · " + (assets["07B"]?.status || "unverified")));
  }
  return section;
}

function gaps(record) {
  const section = node("section", node("h2", "Evidence to check"));
  section.className = "gaps";
  for (const id of record.import_changed) {
    const pin = record.evidence.find(item => item.id === id);
    section.append(node("p", "Import mismatch · " + id + " · Current original " + pin.status));
  }
  for (const status of ["changed", "missing", "unverified"]) {
    if (record[status].length) section.append(node("p", node("strong", status + " · "), record[status].join(", ")));
  }
  section.append(node("p", "Only v4 is in scope. Restore the originals on this Mac and repeat the offline import."));
  return section;
}

function group(title, ...items) {
  return node("details", node("summary", title), node("div", ...items));
}

function mediaGroup(title, assets) {
  const grid = node("div");
  grid.className = "grid";
  const detail = group(title, grid);
  detail.addEventListener("toggle", () => {
    if (detail.open && !grid.childElementCount) {
      grid.append(...assets.map(item => preview(item, item.id)));
    }
  });
  return detail;
}

function report(credit, asset) {
  const title = credit.name + " · " + credit.role + " · " + credit.status;
  const text = node("pre");
  const detail = group(title, text);
  detail.dataset.credit = credit.evidence_id;
  detail.addEventListener("toggle", async () => {
    if (!detail.open) {
      text.textContent = "";
      return;
    }
    if (!asset?.url) {
      text.textContent = "Report unavailable.";
      return;
    }
    text.textContent = "Checking report…";
    try {
      const contents = await (await request(asset.url)).text();
      if (detail.open) text.textContent = contents;
    } catch {
      text.textContent = "Report unavailable. Refresh the review to check the source.";
    }
  });
  return detail;
}

async function continuity(asset, text) {
  try {
    const contents = await (await request(asset.url)).text();
    const finding = contents.split(/\r?\n/).map(line => line.trim()).find(line =>
      !/^[#|[>]/.test(line) && !line.includes("/root/") && /\b(cups?|mugs?)\b/i.test(line));
    text.textContent = finding ? finding.replaceAll("**", "")
      : "Della’s report is verified. Open Della Roy under Resident reports for the full finding.";
  } catch {
    // Leave the unverified label if the original changed after the page loaded.
  }
}

function evidence(record, assets) {
  const section = node("section", node("h2", "Review evidence"));
  section.id = "evidence";
  section.tabIndex = -1;
  const film = record.filmcraft;
  section.append(node("h3", "FilmCraft · Original " + film.status + " · Import " + film.import_status), node("p", film.instructions));
  if (record.active_sequence != null) {
    section.append(node("p", "Saved sequence " + record.active_sequence + " · " + record.variants[record.active_sequence]));
  }
  for (const id of ["38", "13", "138"]) {
    if (record.variants[id]) {
      section.append(node("p", node("strong", record.variants[id]), " · Sequence " + id + " · " + record.variant_status[id]));
    }
  }
  section.append(node("p", "For full dialogue playback, use » beside the sequence name in FilmCraft. Press Home, then Space. The saved sequence leaves the Owner choice open."));
  const della = assets["Della-Continuity"];
  const finding = node("p", "Continuity finding unverified. Check Della’s report below.");
  section.append(node("h3", "Della Roy · Second-cup review"), finding);
  if (della?.url && record.credits.some(c => c.evidence_id === della.id && c.status === "verified")) {
    continuity(della, finding);
  }
  const media = record.evidence;
  section.append(
    mediaGroup("Opening shots · 01–06", media.filter(item => /^0[1-6]$/.test(item.id))),
    mediaGroup("Voice auditions · Cast 1 and Cast 2", media.filter(item => item.kind === "audio")),
    mediaGroup("LTX camera takes · Source footage only", media.filter(item => item.provenance === "LTX camera take")),
    node("h2", "Resident reports"),
    node("p", "Historical credits · Live activity unknown"),
  );
  for (const credit of record.credits) section.append(report(credit, assets[credit.evidence_id]));
  section.append(node("h3", "Operator work"));
  for (const operator of record.operator_work) {
    section.append(node("p", operator.name + " · " + operator.work + " (" + operator.status + ")"));
  }
  if (!record.operator_work.length) section.append(node("p", "Operator credit unavailable."));
  return section;
}

const route = [
  ["desk", "Executive Desk", ""],
  ["last-light", "Last Light", "Trailer studio"],
  ["lamp-house", "Lamp House", "Last Light’s trailer production workplace"],
  ["perry-nance", "Perry Nance", "Producer · Claire and Lucy"],
  ["CL01", "CL01", "Historical review"],
];

function render(record, discovery) {
  const target = location.hash === "#evidence" ? "#CL01" : location.hash;
  const index = Math.max(0, route.findIndex(([id]) => "#" + id === target));
  const nav = node("nav");
  nav.setAttribute("aria-label", "Workplace");
  for (const [id, label] of route.slice(0, index + 1)) {
    const a = link(id, label);
    if (id === route[index][0]) a.setAttribute("aria-current", "page");
    nav.append(a);
  }
  document.title = route[index][1] + " · TUS";
  clearPreviews();
  workspace.replaceChildren(nav);
  const review = index === route.length - 1;
  if (!index) nav.append(link("last-light", "Last Light"));
  if (!index || review) {
    const assets = Object.fromEntries(record.evidence.map(item => [item.id, item]));
    workspace.append(feature(record, assets, review));
    if (record.import_changed.length || record.missing.length || record.changed.length || record.unverified.length) workspace.append(gaps(record));
    if (review && record.evidence.length) workspace.append(evidence(record, assets));
    else if (!review) {
      workspace.append(node("section", node("h2", "Workplace"), "Last Light · Lamp House · Live activity unknown"),
        node("section", node("h2", "Discovery"), node("p", "KDSPY " +
          (discovery.kdspy === "observed" ? "listed in Chrome" : "unverified") + " · Live Amazon query " + discovery.query)));
    }
  } else {
    const [id, label] = route[index + 1];
    workspace.append(node("section", node("h1", route[index][1]), node("p", route[index][2]),
      link(id, label, "action"), "  " + (label === "CL01" ? record.title : "")));
  }
  if (location.hash === "#evidence" && $("#evidence")) {
    $("#evidence").focus();
    $("#evidence").scrollIntoView();
  } else {
    $("#content").focus();
    window.scrollTo(0, 0);
  }
}

export {request, node, group, link, workspace, session};
const notice = $("#notice");
let sending = false;
let message = "";

export function announce(...items) {
  notice.replaceChildren(...items);
  notice.hidden = false;
  notice.focus();
}

let permission;
export function watchDispatch(panel, check, warn) {
  if (session?.role === "operator" && panel.isConnected) permission = {check, warn, stale: false};
}

function holdDispatch(reason) {
  if (!permission) return;
  permission.stale = true;
  permission.warn(reason);
  lockCommands();
}

function lockCommands() {
  for (const button of workspace.querySelectorAll("button[data-command]")) {
    button.disabled = sending || !error.hidden || !navigator.onLine || Boolean(permission?.stale);
  }
}

function disconnected() {
  holdDispatch("Connection lost.");
  $("#connection").textContent = "Disconnected";
  error.hidden = false;
  workspace.querySelector("dialog[open]")?.close();
  lockCommands();
}

export function post(path, body) {
  return api(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
}

// Keep only the lookup key across reloads. A reconnect never sends a command.
const pendingKey = () => "tus-receipt-" + session.device;
let created;
function recorded(row) {
  if (row.action === "commission.create") created = row.target;
  return [row.target, row.action, row.status, "v" + row.version, "Receipt " + row.request_id].join(" · ");
}

function unresolvedReceipt(key) {
  const id = sessionStorage.getItem(key);
  const result = node("span", "Access changed. Outcome unknown. Check with the Owner before retrying.");
  const check = button("Check receipt", async () => {
    check.disabled = true;
    try {
      const row = await api("/api/receipts/" + encodeURIComponent(id));
      if (!check.isConnected) return;
      sessionStorage.removeItem(key);
      result.textContent = [row.target, row.action, row.status, "v" + row.version].join(" · ");
      check.remove();
    } catch (failure) {
      result.textContent = failure.status === 403 ? "Access still restricted. Check with the Owner." :
        "Unable to verify. Check with the Owner before retrying.";
      check.disabled = false;
    }
  });
  return node("p", result, " · Receipt " + id + " ", check);
}

async function reconcile() {
  const key = pendingKey();
  const id = sessionStorage.getItem(key);
  if (!id || sending) return;
  announce(node("strong", "Outcome unknown"), " · Checking receipt " + id);
  try {
    message = recorded(await api("/api/receipts/" + encodeURIComponent(id)));
  } catch (failure) {
    if (failure.status === 403) {
      // Keep each denied lookup separate from the next command, even after a reload.
      sessionStorage.setItem(key + "-unresolved-" + id, id);
      sessionStorage.removeItem(key);
      return;
    }
    if (failure.status !== 404) throw failure;
    message = "No receipt found for " + id + ". Check the latest history before making a fresh choice.";
  }
  sessionStorage.removeItem(key);
}

export async function command(row, action, payload, files = [], options = {}) {
  if (sending || !session || !error.hidden || !navigator.onLine || permission?.stale) return;
  const key = pendingKey();
  const request_id = crypto.randomUUID();
  sending = true;
  notice.hidden = true;
  lockCommands();
  try {
    for (const file of files) {
      const query = new URLSearchParams({name: file.name, attempt: payload.attempt});
      const stored = await api("/api/commissions/" + row.id + "/evidence?" + query,
        {method: "POST", body: file});
      payload.evidence.push(stored.id);
    }
    if (!navigator.onLine || !error.hidden) return disconnected();
    if (permission?.stale) return;
    const body = {request_id, action, payload, target: row.id, version: row.version};
    if (options.passphrase) {
      await post("/api/confirm", {command: body, passphrase: options.passphrase});
      if (!session || key !== pendingKey() || !navigator.onLine || !error.hidden) return;
    }
    sessionStorage.setItem(key, request_id);
    const result = await post("/api/commands", body);
    message = recorded(result);
  } catch (failure) {
    if (!failure.status || failure.status >= 500) {
      disconnected();
      if (sessionStorage.getItem(key)) {
        announce(node("strong", "Outcome unknown"), " · Receipt " + request_id);
        sending = false;
        return load();
      }
      return announce("Unable to prepare the command. Check storage and connectivity.");
    }
    if (failure.status !== 409) {
      sessionStorage.removeItem(key);
      if (session) announce(failure.message);
      return;
    }
    message = failure.message + " Review the latest record and choose again.";
  } finally {
    sending = false;
    if (!message) lockCommands();
  }
  sessionStorage.removeItem(key);
  if (options.stay) return load();
  if (action === "commission.create" && !created) return load();
  if (location.hash === "#" + row.id) await load();
  else location.hash = row.id;
}

async function load() {
  const current = ++generation;
  permission = null;
  try {
    const principal = await api("/api/session");
    if (current !== generation) return;
    if (session && (principal.device !== session.device || principal.version !== session.version)) clearPrivateView();
    session = principal;
    pair.hidden = true;
    await reconcile();
    const desk = await api("/api/desk");
    const work = await import("./work.js");
    if (current !== generation) return;
    const target = location.hash.slice(1) || "desk";
    const owner = session.role === "owner";
    const historical = owner && !session.scope && (target === "evidence" || route.some(([id]) => id === target));
    if (historical) {
      const record = await api("/api/commissions/CL01");
      if (current !== generation) return;
      render(record, desk.discovery);
    } else {
      clearPreviews();
      workspace.replaceChildren();
    }
    await work.routeWork(target, desk.commissions.filter(row => row.id !== "CL01"), historical, created);
    created = null;
    if (current !== generation) return;
    $("#limits").textContent = session.role + " · Device " + session.device.slice(0, 6) +
      (session.allowed_actions.includes("management") ? " · Management · CL01 read-only" :
        " · " + (session.scope?.join(", ") || "All commissions") + " · " + session.allowed_actions.join(", "));
    const affected = desk.commissions.filter(row => row.impact?.blocked).length;
    if (affected) $("#limits").textContent += " · Service review needed on " + affected + " commission(s)";
    if (owner && !session.scope) {
      const backup = desk.last_verified_backup;
      $("#limits").textContent += " · Last verified backup " +
        (backup ? new Date(backup).toLocaleString() : "unavailable");
    }
    $("#verified").textContent = "Last verified " + new Date().toLocaleString();
    $("#connection").textContent = privateDesk ? "Connected · " + location.origin : "Connected";
    $("#session").hidden = false;
    error.hidden = notice.hidden = true;
    if (!historical) {
      $("#content").focus();
      window.scrollTo(0, 0);
    }
    const prefix = pendingKey() + "-unresolved-";
    const unresolved = Object.keys(sessionStorage).filter(k => k.startsWith(prefix));
    if (message || unresolved.length) announce(message, ...unresolved.map(unresolvedReceipt));
    message = "";
    lockCommands();
  } catch (failure) {
    if (current === generation) disconnected();
  }
}

$("#error button").onclick = load;
$(".skip").onclick = event => {
  event.preventDefault();
  $("#content").focus();
};
window.addEventListener("hashchange", () => {
  if (location.hash === "#evidence" && $("#evidence")) $("#evidence").focus();
  else load();
});
window.addEventListener("offline", disconnected);
window.addEventListener("online", () => {
  if (session && sessionStorage.getItem(pendingKey()) && !sending) load();
});
let beat = 0;
async function heartbeat() {
  if (!session || !error.hidden || document.hidden) return;
  const current = generation, token = ++beat;
  const watching = permission;
  try {
    const fresh = await api("/api/session");
    if (current !== generation || token !== beat) return;
    if (fresh.device !== session.device || fresh.version !== session.version) return load();
    if (watching) {
      const reason = await watching.check();
      if (current === generation && token === beat && reason) holdDispatch(reason);
    }
  } catch (failure) {
    if (current === generation && token === beat && failure.status !== 401) disconnected();
  }
}
setInterval(heartbeat, 15000);
window.addEventListener("focus", heartbeat);
document.addEventListener("visibilitychange", heartbeat);
load();

export function styled(tag, className, ...children) {
  return Object.assign(node(tag, ...children), {className});
}

export function button(label, onclick, writes = false) {
  const control = Object.assign(node("button", label), {type: "button", onclick});
  if (writes) control.dataset.command = "";
  else control.className = "secondary";
  return control;
}

export function form(label, submit, ...fields) {
  const save = button(label, null, true);
  save.type = "submit";
  const element = node("form", ...fields, save);
  element.onsubmit = event => {
    event.preventDefault();
    if (!save.disabled) submit(new FormData(element), element);
  };
  return element;
}

export function field(label, name, value = "", type = "text", required = true) {
  const input = type === "area" ? node("textarea") : Object.assign(node("input"), {type});
  Object.assign(input, {name, required});
  if (type === "checkbox") {
    input.checked = Boolean(value);
    return styled("label", "check", input, label);
  }
  if (type !== "file") input.value = value;
  return node("label", label, input);
}
