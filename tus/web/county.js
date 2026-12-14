import {button, field, group, link, node, request, session, styled} from "./main.js";

// Label centers and widths, in percent of the verified 1536 × 1024 illustration.
const signs = {
  "university-town": [15.5, 27.7, 22],
  "technology-district": [49.3, 29.3, 25],
  "studio-city": [82.4, 29.6, 18],
  "publishing-village": [15.4, 55.1, 23],
  "county-seat": [48.3, 59.5, 22],
  "commercial-district": [86, 51.6, 26],
  "music-community": [11.3, 78.5, 21],
  "last-light": [87.4, 85, 18],
};

async function illustrate(container) {
  try {
    const response = await request("/api/county/map");
    const bitmap = await createImageBitmap(await response.blob());
    try {
      if (!container.isConnected) return;
      const canvas = node("canvas");
      canvas.setAttribute("aria-hidden", "true");
      canvas.width = 1536;
      canvas.height = 1024;
      canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
      container.prepend(canvas);
      container.classList.add("illustrated");
    } finally {
      bitmap.close();
    }
  } catch {
    // Optional illustration. The same buttons already work without it.
  }
}

export function renderCounty(root, directory, openCommission) {
  const places = new Map(directory.places.map(p => [p.id, p.name]));
  const assignments = new Map(directory.commissions.map(c => [c.id, c.title]));
  assignments.set("CL01", "Historical review");
  const search = field("Search County", "search", "", "search", false);
  const input = search.querySelector("input");
  const workplaces = styled("div", "workplaces");
  workplaces.setAttribute("role", "group");
  workplaces.setAttribute("aria-label", "Workplaces");
  const list = node("div");
  const status = node("p");
  status.setAttribute("role", "status");
  status.tabIndex = -1;

  function show(workplace) {
    const query = input.value.trim().toLowerCase();
    const matches = text => text.toLowerCase().includes(query);
    for (const control of workplaces.querySelectorAll("button")) {
      control.setAttribute("aria-pressed", String(control.value === workplace));
    }
    list.replaceChildren();
    for (const resident of directory.residents) {
      const {name, appointment, workplace_id, home_id, commission_ids} = resident;
      if (workplace && workplace_id !== workplace) continue;
      const place = places.get(workplace_id) || "Unassigned";
      const alias = workplace_id === "county-seat" ? "The Commons" : "";
      if (!matches([name, appointment, place, alias].join(" "))) continue;
      const entry = group(name, node("p", appointment), node("p", "Workplace · " + place));
      if (places.has(home_id)) entry.append(node("p", "Home · " + places.get(home_id)));
      entry.append(node("h3", "Work record"));
      const permitted = commission_ids.filter(id => assignments.has(id));
      for (const id of permitted) {
        const project = link(id, id + " · " + assignments.get(id));
        project.onclick = event => {
          if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
          event.preventDefault();
          openCommission(id);
        };
        entry.append(node("p", project));
      }
      if (!permitted.length) entry.append(node("p", "No visible assignments."));
      if (resident.id === "chief" && session.allowed_actions.includes("commission.create")) {
        entry.append(link("new", "Issue a brief"));
      }
      list.append(entry);
    }
    const count = list.childElementCount;
    if (!workplace) {
      for (const item of [...directory.divisions, ...directory.services]) {
        if (matches(item.name + " " + item.remit)) {
          list.append(node("p", item.name + " · " + item.remit + (item.available ? "" : " · Outside trial")));
        }
      }
    }
    status.textContent = (places.get(workplace) || "County") + " · " + count +
      (count === 1 ? " resident" : " residents");
    if (!list.childElementCount) list.append(node("p", workplace ? "No residents assigned here." : "No matches."));
  }

  for (const [id, [x, y, width]] of Object.entries(signs)) {
    if (!places.has(id)) continue;
    const control = button(places.get(id), () => {
      input.value = "";
      show(id);
      status.focus();
      status.scrollIntoView({block: "start"});
    });
    control.value = id;
    control.style.left = x + "%";
    control.style.top = y + "%";
    control.style.setProperty("--width", width + "%");
    workplaces.append(control);
  }
  input.oninput = () => show();
  const reset = button("All workplaces", () => {
    input.value = "";
    show();
    input.focus();
  });
  root.classList.add("county");
  root.append(node("h1", "County"),
    node("p", "Choose a workplace or search across the County. The Commons is County Seat. " +
      "Studio City houses the major studio. Last Light makes trailers only."),
    search, workplaces, reset, status, list);
  show();
  illustrate(workplaces);
}
