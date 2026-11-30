const byId = (id) => document.getElementById(id);
const form = byId("filters");
const syncButton = byId("sync");
const number = new Intl.NumberFormat("en-GB");
const labels = { sport: "Sport climbing", trad: "Trad", boulder: "Bouldering", other: "Other" };
const gradeMin = byId("grade-min");
const gradeMax = byId("grade-max");
const gradeOrder = new Intl.Collator("en-GB", {numeric: true});
let grades = [];

function updateChoices(name, options) {
  const choices = byId(`${name}-choices`);
  const previous = new Set([...choices.querySelectorAll(":checked")].map(input => input.value));
  choices.replaceChildren();
  for (const entry of options) {
    const input = document.createElement("input");
    input.type = "checkbox";
    input.name = name;
    input.value = entry.value;
    input.checked = previous.has(entry.value);
    const label = document.createElement("label");
    label.append(input, name === "discipline" ? labels[entry.value] : entry.label);
    choices.append(label);
  }
  if (!options.length) choices.textContent = "No options available.";
}

function updateChoiceSummaries() {
  for (const name of ["discipline", "tick"]) {
    const selected = byId(`${name}-choices`).querySelectorAll(":checked").length;
    byId(`${name}-summary`).textContent = selected ? `${selected} selected` : "All";
  }
}

function showGradeBounds() {
  const low = Number(gradeMin.value);
  const high = Number(gradeMax.value);
  for (const [input, index] of [[gradeMin, low], [gradeMax, high]]) {
    const label = grades[index]?.label ?? "–";
    byId(`${input.id}-label`).textContent = label;
    input.setAttribute("aria-valuetext", label);
  }
  const width = Math.max(1, grades.length - 1);
  const track = byId("grade-track");
  track.style.setProperty("--low", `${100 * low / width}%`);
  track.style.setProperty("--high", `${100 * high / width}%`);
  gradeMin.classList.toggle("on-top", low === high && high === grades.length - 1);
}

function updateGrades(options) {
  const oldMin = Number(gradeMin.value) > 0 ? grades[gradeMin.value]?.value : undefined;
  const oldMax = Number(gradeMax.value) < grades.length - 1 ? grades[gradeMax.value]?.value : undefined;
  grades = options.sort((a, b) =>
    (a.band ?? Infinity) - (b.band ?? Infinity) || gradeOrder.compare(a.label, b.label)
  );
  const last = Math.max(0, grades.length - 1);
  for (const input of [gradeMin, gradeMax]) {
    input.max = last;
    input.disabled = grades.length < 2;
  }
  gradeMin.defaultValue = "0";
  gradeMax.defaultValue = String(last);
  gradeMin.value = Math.max(0, grades.findIndex(grade => grade.value === oldMin));
  const upper = grades.findIndex(grade => grade.value === oldMax);
  gradeMax.value = upper < Number(gradeMin.value) ? last : upper;
  showGradeBounds();
}

for (const input of [gradeMin, gradeMax]) {
  input.addEventListener("input", () => {
    if (Number(gradeMin.value) > Number(gradeMax.value)) {
      input.value = input === gradeMin ? gradeMax.value : gradeMin.value;
    }
    showGradeBounds();
  });
}

const map = L.map("map").setView([47.4, 13.2], 5);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
}).addTo(map);
const heat = L.heatLayer([], {
  maxZoom: 0, minOpacity: 0.1,
  gradient: {0.17: "#1760a5", 0.42: "#00a98f", 0.7: "#f5cf54", 1: "#da493d"},
}).addTo(map);

function appearance() {
  byId("map").style.setProperty("--heat-opacity", Number(byId("opacity").value) / 100);
  heat.setOptions({radius: Number(byId("radius").value), blur: Number(byId("blur").value)});
}
byId("appearance").addEventListener("input", appearance);
appearance();

async function api(path, options) {
  const response = await fetch(path, options);
  if (response.ok) return response.json();
  const body = await response.json().catch(() => ({}));
  throw new Error(typeof body.detail === "string" ? body.detail : `Request failed (HTTP ${response.status}).`);
}

function message(id, value, error = false) {
  const node = byId(id);
  node.textContent = value;
  node.classList.toggle("error", error);
}

function timestamp(value) {
  return value ? new Date(value).toLocaleString("en-GB", {dateStyle: "medium", timeStyle: "short"}) : "Never";
}

async function updateDashboard() {
  const [stats, options] = await Promise.all([api("/api/stats"), api("/api/filters")]);
  byId("total").textContent = number.format(stats.total_ascents);
  byId("areas").textContent = number.format(stats.areas);
  byId("routes").textContent = number.format(stats.routes);
  byId("last").textContent = timestamp(stats.last_sync_at);
  for (const select of form.querySelectorAll("select")) {
    const previous = select.value;
    select.replaceChildren(new Option("All", ""));
    for (const entry of options[select.name]) {
      select.add(new Option(entry.label, entry.value));
    }
    if ([...select.options].some((option) => option.value === previous)) select.value = previous;
  }
  updateChoices("discipline", options.discipline);
  updateChoices("tick", options.tick);
  updateChoiceSummaries();
  updateGrades(options.grade);
}

let mapRequest;
async function updateMap() {
  mapRequest?.abort();
  mapRequest = new AbortController();
  const {signal} = mapRequest;
  const params = new URLSearchParams();
  for (const [key, value] of new FormData(form)) if (value) params.append(key, value);
  const low = Number(gradeMin.value);
  const high = Number(gradeMax.value);
  if (low > 0 || high < grades.length - 1) {
    for (const grade of grades.slice(low, high + 1)) params.append("grade", grade.value);
  }
  try {
    const points = await api(`/api/heatmap?${params}`, {signal});
    if (signal.aborted) return;
    const peak = points.reduce((max, point) => Math.max(max, point[2]), 1);
    const total = points.reduce((sum, point) => sum + point[2], 0);
    heat.setOptions({max: Math.log1p(peak)});
    heat.setLatLngs(points.map(([lat, lon, count]) => [lat, lon, Math.log1p(count)]));
    byId("mapped").textContent = number.format(total);
    message("map-status", points.length
      ? `${number.format(total)} ${total === 1 ? "ascent" : "ascents"} at ${number.format(points.length)} map ${points.length === 1 ? "location" : "locations"}`
      : "No mapped ascents match these filters.");
    if (points.length) map.fitBounds(points.map(([lat, lon]) => [lat, lon]), {padding: [32, 32], maxZoom: 13});
    else map.setView([47.4, 13.2], 5);
  } catch (error) {
    if (!signal.aborted) message("map-status", error.message, true);
  }
}

form.addEventListener("change", () => {
  updateChoiceSummaries();
  updateMap();
});
form.addEventListener("reset", () => setTimeout(() => {
  updateChoiceSummaries();
  showGradeBounds();
  updateMap();
}, 0));

let sending = false;
let observedRunning = false;
async function refreshStatus(initial = false) {
  if (sending) return;
  try {
    const status = await api("/api/sync/status");
    if (sending) return;
    syncButton.disabled = status.running;
    if (status.running) {
      observedRunning = true;
      message("sync-status", "Syncing …");
    } else if (initial || observedRunning) {
      observedRunning = false;
      message("sync-status", status.last_error ?? (
        status.last_sync_at ? "Logbook synced." : "The logbook has never been synced."
      ), Boolean(status.last_error));
      if (!initial) {
        await updateDashboard();
        await updateMap();
      }
    }
  } catch (error) {
    if (initial) message("sync-status", error.message, true);
  }
}

syncButton.addEventListener("click", async () => {
  sending = true;
  syncButton.disabled = true;
  message("sync-status", "Syncing …");
  try {
    const result = await api("/api/sync", {method: "POST", headers: {"X-theCrag-Sync": "1"}});
    message("sync-status", `Sync complete · ${result.inserted} new · ${result.updated} updated`);
    await updateDashboard();
    await updateMap();
  } catch (error) {
    message("sync-status", error.message, true);
  } finally {
    sending = false;
    syncButton.disabled = false;
  }
});

updateDashboard().catch((error) => message("map-status", error.message, true));
updateMap();
refreshStatus(true);
setInterval(refreshStatus, 2500);
