import {previewURL, releasePreview, api, watchDispatch, request, link, node, styled, group, workspace, button} from "./main.js";

export const names = {
  "perry-nance": "Perry Nance", "roz-fine": "Roz Fine", "kit-varela": "Kit Varela",
  "sol-baca": "Sol Baca", "inez-bell": "Inez Bell", "della-roy": "Della Roy",
  chief: "Chief of Staff", discovery: "Discovery", "book-development": "Book Development",
  marketing: "Marketing", finance: "Finance", owner: "Owner", operator: "Operator",
};

export function agentsButton(id) {
  return button("Agents", () => { location.hash = "agents" + (id ? "/" + id : ""); });
}

const playback = new Map([
  ["wav", "audio/wav"], ["mp3", "audio/mpeg"], ["m4a", "audio/mp4"], ["ogg", "audio/ogg"],
  ["mp4", "video/mp4"], ["mov", "video/quicktime"], ["webm", "video/webm"],
]);
const unavailable = "Inline preview unavailable. On a trusted desktop, open this file in Agents, " +
  "save it and inspect it with an appropriate viewer.";

async function inlineFile(panel, name, blob) {
  const extension = name.split(".").pop().toLowerCase();
  if (/^(txt|md|csv|json|log)$/.test(extension)) {
    panel.append(node("pre", await blob.text()));
  } else if (/^(png|jpe?g|webp)$/.test(extension)) {
    // Decode raster data without opening a document or extending the image CSP.
    const bytes = new Uint8Array(await blob.slice(0, 12).arrayBuffer());
    const header = String.fromCharCode(...bytes);
    const type = header.startsWith("\x89PNG\r\n\x1a\n") ? "image/png" :
      header.startsWith("\xff\xd8\xff") ? "image/jpeg" :
      header.startsWith("RIFF") && header.slice(8) === "WEBP" ? "image/webp" : null;
    if (!type) return panel.append(node("p", unavailable));
    const bitmap = await createImageBitmap(blob.slice(0, blob.size, type));
    try {
      if (!panel.isConnected) return;
      const canvas = node("canvas");
      canvas.width = bitmap.width;
      canvas.height = bitmap.height;
      canvas.setAttribute("role", "img");
      canvas.setAttribute("aria-label", name);
      canvas.getContext("2d").drawImage(bitmap, 0, 0);
      panel.append(canvas);
    } finally {
      bitmap.close();
    }
  } else if (playback.has(extension)) {
    const type = playback.get(extension);
    const media = node(type.split("/")[0]);
    media.controls = true;
    media.preload = "metadata";
    media.setAttribute("playsinline", "");
    media.setAttribute("aria-label", name);
    media.onerror = () => {
      releasePreview(media.src);
      media.replaceWith(node("p", unavailable));
    };
    media.src = previewURL(blob.slice(0, blob.size, type));
    panel.append(media);
  } else {
    panel.append(node("p", unavailable));
  }
}

export function files(id, manifest, compute = false) {
  const list = node("div");
  for (const file of manifest) {
    const result = node("div");
    result.setAttribute("role", "status");
    const open = button(file.name, async () => {
      for (const old of result.querySelectorAll("audio, video, a")) releasePreview(old.src || old.href);
      // Detach earlier requests on reopen, navigation and suspension.
      const panel = node("div", "Verifying…");
      result.replaceChildren(panel);
      try {
        const response = await request(compute ? "/api/compute/" + id + "/files/" + file.id
          : "/api/commissions/" + id + "/evidence/" + file.id);
        const blob = await response.blob();
        if (!panel.isConnected) return;
        panel.replaceChildren(node("small", (compute ? "Verified file hash · " : "Verified · ") + file.sha256));
        try {
          await inlineFile(panel, file.name, blob);
        } catch {
          panel.append(node("p", unavailable));
        }
        // The mobile shells prohibit downloads. Leave the attachment link for desktop browsers.
        if (!panel.isConnected || matchMedia("(pointer: coarse)").matches ||
            /Android|iPhone|iPad/.test(navigator.userAgent) ||
            (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 0)) return;
        const save = node("a", "Save file");
        save.href = previewURL(blob);
        save.download = file.name;
        panel.append(save);
        setTimeout(() => { releasePreview(save.href); save.remove(); }, 60000);
      } catch {
        panel.textContent = "Verification failed. Refresh and check the original.";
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
