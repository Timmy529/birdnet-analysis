"use strict";
/* The frame around every page: talking to the server, filters, sync, dialogs, birds. */

// ------------------------------------------------------------------ small tools
function h(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "class") e.className = v;
    else if (k === "style") e.style.cssText = v;
    else if (k in e && typeof v !== "string") e[k] = v;
    else e.setAttribute(k, v);
  }
  e.append(...kids.flat(3).filter((k) => k !== null && k !== undefined && k !== false));
  return e;
}
const ICONS = {
  home: "M3 11l9-8 9 8M5 9.5V21h14V9.5M10 21v-6h4v6", bird: "M4 20c1-9 6-14 13-14l4 2-4 2c0 7-5 11-12 11M9 21l-1 2M13 20v3M17.5 8h.01", check: "M4 12l5 5L20 6",
  trend: "M3 17l6-6 4 4 8-9M15 6h6v6", search: "M11 4a7 7 0 100 14 7 7 0 000-14zM16 16l5 5", sun: "M12 7a5 5 0 100 10 5 5 0 000-10zM12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5L19 19M5 19l1.5-1.5M17.5 6.5L19 5",
  star: "M12 3l2.7 5.7 6.3.8-4.6 4.3 1.2 6.2L12 17l-5.6 3 1.2-6.2L3 9.5l6.3-.8z", clock: "M12 3a9 9 0 100 18 9 9 0 000-18zM12 7v5l3.5 2", node: "M12 14a2 2 0 100-4 2 2 0 000 4zM7.8 7.8a6 6 0 000 8.4M16.2 7.8a6 6 0 010 8.4M4.9 4.9a10 10 0 000 14.2M19.1 4.9a10 10 0 010 14.2",
  box: "M3 7h18v13H3zM3 7l3-4h12l3 4M9 12h6", gear: "M12 9a3 3 0 100 6 3 3 0 000-6zM19 12l2-1-2-4-2.2.8L15 6.5 14.5 4h-5L9 6.5 7.2 7.8 5 7l-2 4 2 1-2 1 2 4 2.2-.8L9 17.5l.5 2.5h5l.5-2.5 1.8-1.3L19 17l2-4z",
  sync: "M20 11a8 8 0 00-14-4L3 10M3 4v6h6M4 13a8 8 0 0014 4l3-3M21 20v-6h-6", down: "M6 9l6 6 6-6", play: "M7 4l13 8-13 8z", x: "M5 5l14 14M19 5L5 19", tag: "M3 12V3h9l9 9-9 9zM7.5 7.5h.01", undo: "M9 14L4 9l5-5M4 9h10a6 6 0 010 12h-3",
  table: "M3 5h18v14H3zM3 10h18M9 10v9", pen: "M4 20l1-5L16 4l4 4L9 19zM14 6l4 4", plus: "M12 5v14M5 12h14", menu: "M4 6h16M4 12h16M4 18h16", left: "M15 5l-7 7 7 7", right: "M9 5l7 7-7 7", save: "M12 3v12M7 10l5 5 5-5M4 20h16", sliders: "M4 7h10M18 7h2M4 17h2M10 17h10M16 5v4M8 15v4", stop: "M6 6h12v12H6z",
  compass: "M12 3a9 9 0 100 18 9 9 0 000-18zM15.5 8.5l-2 5-5 2 2-5z", hidden: "M3 12s3.5-6 9-6 9 6 9 6-3.5 6-9 6-9-6-9-6zM12 9.5a2.5 2.5 0 100 5 2.5 2.5 0 000-5zM4 4l16 16", grip: "M9 6h.01M15 6h.01M9 12h.01M15 12h.01M9 18h.01M15 18h.01",
};
function icon(name) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"), p = document.createElementNS("http://www.w3.org/2000/svg", "path");
  for (const [k, v] of Object.entries({ viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": 1.9, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" })) s.setAttribute(k, v);
  p.setAttribute("d", ICONS[name]);
  s.append(p);
  return s;
}
const btn = (text, onclick, cls = "", ic) => h("button", { type: "button", class: "btn " + cls, onclick }, ic && icon(ic), text);
const iconBtn = (ic, title, onclick, cls = "ghost sm") => h("button", { type: "button", class: "btn icon " + cls, title, "aria-label": title, onclick }, icon(ic));
const plural = (n, one, many) => `${(+n).toLocaleString()} ${+n === 1 ? one : many || one + "s"}`;
const dateOf = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d || 1); };
const fmtDate = (s, o = { day: "numeric", month: "short", year: "numeric" }) => (s ? dateOf(s.slice(0, 10)).toLocaleDateString(undefined, o) : "never");
const shortDate = (s) => fmtDate(s, dateOf(s).getFullYear() === new Date().getFullYear() ? { day: "numeric", month: "short" } : undefined);
function fmtTime(t) {
  if (!t) return "";
  if (App.boot.settings.clock24) return t.slice(0, 5);
  const hh = +t.slice(0, 2);
  return `${hh % 12 || 12}:${t.slice(3, 5)} ${hh < 12 ? "AM" : "PM"}`;
}
const fmtHour = (n) => (App.boot.settings.clock24 ? `${n}:00` : `${n % 12 || 12}${n < 12 ? "a" : "p"}`);
function ago(sec) {
  if (!sec) return "never";
  const s = Date.now() / 1000 - sec;
  return s < 90 ? "just now" : s < 5400 ? `${Math.round(s / 60)} min ago` : s < 129600 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} days ago`;
}
const bytes = (n) => (n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n >= 1e6 ? `${Math.round(n / 1e6)} MB` : `${Math.ceil((n || 0) / 1e3)} KB`);
const pct = (v) => `${Math.round(v * 100)}%`;
const MONTHS = Array.from({ length: 12 }, (_, i) => new Date(2023, i, 1).toLocaleDateString(undefined, { month: "short" }));
const PERIODS = [["day", "24 h", "Last 24 hours"], ["week", "Week", "Last 7 days"], ["month", "Month", "Last 30 days"], ["ytd", "YTD", "Year to date"], ["year", "Year", "Last 12 months"], ["all", "All time", "All time"], ["custom", "Custom", "Custom period"]];
/** Replace what is in an element; leaves out null and false, which the browser would print. */
const put = (e, ...kids) => { e.replaceChildren(...kids.flat(3).filter((k) => k !== null && k !== undefined && k !== false)); return e; };
/** Things can be switched off in Settings, or with the eye on a card: "page:rare", "bar:conf", "show:pics", "card:Forecast/How good is this?". */
const isHidden = (k) => App.boot.settings.hidden.includes(k);
async function setHidden(k, hide) {
  const now = App.boot.settings.hidden.filter((x) => x !== k);
  App.boot.settings.hidden = hide ? [...now, k] : now;       // at once, so that a quick second click builds on it
  await api("settings", { hidden: App.boot.settings.hidden });
  // a filter that can't be seen any more must not go on filtering
  if (hide && k === "bar:nodes") App.filter.nodes = [];
  if (hide && k === "bar:conf") App.filter.min_conf = "";
  localStorage.setItem("roost-filter", JSON.stringify(App.filter));
}
const inMiles = () => (App.boot.settings.units || (/^en-(US|GB|LR)$|^my/.test(navigator.language) ? "mi" : "km")) === "mi";
function dist(km) {
  const v = Math.abs(km) * (inMiles() ? 0.621371 : 1), u = inMiles() ? "miles" : "km";
  return v < 1.5 ? `about 1 ${inMiles() ? "mile" : "km"}` : `${(v >= 100 ? Math.round(v / 10) * 10 : Math.round(v)).toLocaleString()} ${u}`;
}
const PAGES = [["", "Dashboard", "home"], ["species", "Species", "bird"], ["review", "Review & fix", "check"], ["trends", "Trends", "trend"], ["explore", "Explore", "search"], ["forecast", "Forecast", "sun"], ["nearby", "Around you", "compass"], ["rare", "Rare birds", "star"], ["history", "History", "clock"], ["nodes", "Nodes", "node"], ["offload", "Archive", "box"], ["settings", "Settings", "gear"]];
const SYNCS = [["day", "Last 24 hours"], ["last", "Since the last sync"], ["week", "Last 7 days"], ["month", "Last 30 days"], ["ytd", "Year to date"], ["all", "All time"], ["custom", "Custom period"]];

// ------------------------------------------------------------------ the server
async function api(path, body, raw) {
  let r;
  const saving = path === "settings" && body !== undefined;
  if (saving) App.saves++;
  try {
    r = await fetch("/api/" + path, body === undefined ? {} : { method: "POST", headers: { "X-Roost": "1", ...(raw ? {} : { "Content-Type": "application/json" }) }, body: raw ? body : JSON.stringify(body) });
  } catch (e) { throw new Error("Roost isn't running any more. Start it again, then reload this page."); }
  const out = await r.json().catch(() => ({}));
  if (saving) App.saves++;
  if (!r.ok) throw new Error(out.error || `The program answered with an error (${r.status}).`);
  return out;
}
const params = (o) => new URLSearchParams(Object.entries(o).filter(([, v]) => v !== "" && v !== null && v !== undefined)).toString();
const ask = (name, extra = {}) => api(`q/${name}?` + params({ ...App.scope(), ...extra }));

// ------------------------------------------------------------------ messages and dialogs
function toast(text, bad, action) {
  const t = h("div", { class: "toast" + (bad ? " bad" : ""), role: bad ? "alert" : "status" }, h("div", { class: "grow" }, text),
    action && btn(action[0], () => { t.remove(); action[1](); }, "sm"), iconBtn("x", "Close", () => t.remove()));
  App.toasts.append(t);
  setTimeout(() => t.remove(), bad ? 14000 : action ? 11000 : 5000);
  return t;
}
const oops = (e) => { console.error(e); toast(e.message || String(e), true); };
const doing = (fn) => async (ev) => { const b = ev && ev.currentTarget; if (b) b.disabled = true; try { await fn(ev); } catch (e) { oops(e); } finally { if (b) b.disabled = false; } };
function dialog(title, body, buttons = []) {
  const d = h("dialog", { onclose: () => d.remove(), onclick: (e) => e.target === d && d.close() });
  d.append(h("div", { class: "box" }, h("div", { class: "row" }, h("h2", { class: "grow" }, title), iconBtn("x", "Close", () => d.close())), body, buttons.length ? h("div", { class: "foot" }, buttons.map((b) => (b instanceof Node ? b : btn(b[0], async (ev) => {
    const me = ev.currentTarget; me.disabled = true;
    try { if ((await b[1]()) !== false) d.close(); } catch (e) { oops(e); } finally { me.disabled = false; }
  }, b[2] || "")))) : null));
  document.body.append(d);
  d.showModal();
  return d;
}
const confirmBox = (title, text, yes, cls = "main") => new Promise((done) => {
  const d = dialog(title, typeof text === "string" ? h("p", { class: "muted" }, text) : text, [["Cancel", () => done(false)], [yes, () => done(true), cls]]);
  d.addEventListener("close", () => done(false));
});

/** Choose a species: this site's birds first, then everything BirdNET knows. */
function pickSpecies(title, { suggestions = [], extra } = {}) {
  return new Promise((done) => {
    const list = h("div", { class: "picker" }), input = h("input", { type: "search", placeholder: "Type a name", "aria-label": "Species", autocomplete: "off" });
    const row = (r, sub) => h("button", { type: "button", onclick: () => { done({ sci: r.sci, com: r.com, extra }); d.close(); } }, pic(r.sci, r.com, "s"), h("span", {}, h("b", {}, r.com), h("small", { class: "dim", style: "display:block" }, sub || r.sci)));
    let turn = 0;
    const fill = async () => {
      const me = ++turn, text = input.value.trim();
      const found = await api("labels?" + params({ text }));
      if (me !== turn) return;
      list.replaceChildren(...(text ? [] : suggestions.map((s) => row(s, s.why))), ...found.filter((f) => text || !suggestions.some((s) => s.sci === f.sci)).map((f) => row(f, f.n ? `${f.sci} · heard here ${f.n.toLocaleString()}×` : f.sci)));
      if (!list.children.length) list.append(h("p", { class: "empty" }, "No bird by that name in BirdNET's list."));
    };
    input.addEventListener("input", () => fill().catch(oops));
    input.addEventListener("keydown", (e) => { if (e.key === "Enter" && list.querySelector("button")) list.querySelector("button").click(); if (e.key === "ArrowDown") { e.preventDefault(); list.querySelector("button")?.focus(); } });
    const d = dialog(title, h("div", { class: "stack" }, input, list, extra && extra.node));
    d.addEventListener("close", () => done(null));
    fill().catch(oops);
    input.focus();
  });
}

// ------------------------------------------------------------------ birds
const wanted = new Set();
let wantTimer;
/** A bird's picture, or its initials until there is one. */
function pic(sci, com, cls = "s") {
  const p = App.boot.pictures[sci];
  if (p) return h("img", { class: "pic " + cls, src: `/api/photo/${encodeURIComponent(sci)}?v=${p.v}`, alt: "", loading: "lazy", title: p.credit });
  if (sci && !App.asked.has(sci) && !isHidden("show:pics")) {
    wanted.add(sci); App.asked.add(sci);
    clearTimeout(wantTimer);
    wantTimer = setTimeout(() => { api("pictures", { names: [...wanted] }).catch(() => {}); wanted.clear(); }, 400);
  }
  return h("span", { class: "pic " + cls, "data-sci": sci, "data-cls": cls, "aria-hidden": "true" }, (com || sci || "?").split(/[\s-]+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase());
}
const birdUrl = (sci) => "#/species/" + encodeURIComponent(sci);
const goBird = (sci) => () => { location.hash = birdUrl(sci); };
const birdLink = (sci, com) => h("a", { class: "bird-link", href: birdUrl(sci) }, com);
const node = (id) => App.boot.nodes.find((n) => n.id === id) || { name: "Removed node", slot: 7 };
const nodeColor = (id) => Charts.SERIES[node(id).slot % 8];
const nodeTag = (id) => h("span", { class: "row", style: "gap:6px;flex-wrap:nowrap" }, h("i", { class: "dot", style: `background:${nodeColor(id)}` }), h("span", { class: "small muted" }, node(id).name));
const player = new Audio();
let playing = null;
function playClip(id, button) {
  const stop = () => { if (playing) playing.replaceChildren(icon("play")); playing = null; };
  if (playing === button && !player.paused) { player.pause(); stop(); return; }
  stop();
  player.src = `/api/clip/${id}`;
  playing = button;
  button?.replaceChildren(icon("stop"));
  player.onended = stop;
  player.play().catch(async () => { stop(); const r = await fetch(`/api/clip/${id}`).catch(() => null); toast(r && !r.ok ? (await r.json()).error : "This clip can't be played in this browser.", true); });
}
const playBtn = (id) => { const b = iconBtn("play", "Play the recording", (e) => { e.stopPropagation(); playClip(id, b); }, "sm"); return b; };

// ------------------------------------------------------------------ sync
const jobRunning = (kind) => (App.status.jobs || []).some((j) => j.kind === kind && j.state === "running");
async function startSync(body) {
  await api("sync", body);
  App.poll(300);
}
function syncDialog(ids) {
  let period = App.boot.settings.sync_period || "day";
  const nodes = App.boot.nodes, chosen = new Set(ids || nodes.filter((n) => n.enabled).map((n) => n.id));
  const today = Charts.isoDay(new Date()), from = h("input", { type: "date", value: today, max: today }), to = h("input", { type: "date", value: today, max: today });
  const custom = h("div", { class: "fields hide" }, h("label", { class: "field" }, h("span", {}, "First day"), from), h("label", { class: "field" }, h("span", {}, "Last day"), to));
  const list = h("div", { class: "row" }, SYNCS.map(([k, name]) => h("button", { type: "button", class: "chip", "aria-pressed": String(k === period), onclick: (e) => {
    period = k;
    for (const b of list.children) b.setAttribute("aria-pressed", String(b === e.currentTarget));
    custom.classList.toggle("hide", k !== "custom");
  } }, name)));
  const keep = h("input", { type: "checkbox" });
  dialog(nodes.length > 1 ? "Sync nodes" : `Sync ${nodes[0]?.name || ""}`, h("div", { class: "stack" },
    h("p", { class: "muted" }, "Detections from this period are added to what is already on this computer. Nothing you already have here is lost."),
    list, custom,
    nodes.length > 1 && h("div", { class: "stack", style: "gap:7px" }, h("h3", {}, "Nodes"), nodes.map((n) => h("label", { class: "check" }, h("input", { type: "checkbox", checked: chosen.has(n.id), onchange: (e) => (e.target.checked ? chosen.add(n.id) : chosen.delete(n.id)) }), h("i", { class: "dot", style: `background:${nodeColor(n.id)}` }), n.name, h("span", { class: "dim small" }, `last synced ${ago(n.last_sync)}`)))),
    h("label", { class: "check small" }, keep, "Use this period for the Sync button from now on")),
  [["Cancel", () => {}], ["Sync now", async () => {
    if (!chosen.size) throw new Error("Choose at least one node.");
    if (keep.checked && period !== "custom") { await api("settings", { sync_period: period }); App.boot.settings.sync_period = period; App.frame(); }
    await startSync({ nodes: [...chosen], period, from: from.value, to: to.value });
  }, "main"]]);
}
async function pushAll(ids) {
  const n = App.boot.nodes.filter((x) => x.waiting && (!ids || ids.includes(x.id)));
  if (!n.length) return;
  const web = n.filter((x) => x.kind === "pi" && !x.can_ssh);
  const ok = await confirmBox("Write corrections to the nodes?", h("div", { class: "stack" },
    h("p", {}, n.map((x) => `${x.name}: ${plural(x.waiting, "change")}`).join(". ") + "."),
    h("p", { class: "muted" }, "Each node's database is backed up first."),
    web.length > 0 && h("div", { class: "notice warn" }, `${web.map((x) => x.name).join(" and ")} has no SSH login, so BirdNET-Pi's own web functions are used. Removed detections are then deleted for good, sound clip included, and renamed ones get a confidence of 0 on the Pi.`)), "Write them");
  if (ok) { await api("push", { nodes: ids || [] }); App.poll(300); }
}

// ------------------------------------------------------------------ correcting
async function correct(ids, action, more = {}) {
  const r = await api("correct", { ids, action, ...more });
  await App.refresh(false);
  const what = action === "retag" ? `Changed to ${more.com}` : action === "remove" ? "Declassified" : "Confirmed";
  toast(`${what}: ${plural(r.count, "detection")}`, false, r.count ? ["Undo", () => api("undo", { batch: r.batch }).then(() => App.refresh()).catch(oops)] : null);
  return r;
}
async function retagDialog(ids, { from, together, filter, count } = {}) {
  const got = ids && ids.length === 1 ? await ask("suggest", { id: ids[0] }).catch(() => []) : [];
  const n = count || ids.length, bird = await pickSpecies(n > 1 ? `What are these ${n.toLocaleString()} detections really?` : `What is this${from ? ` “${from}”` : ""} really?`, { suggestions: got });
  if (!bird) return null;
  return correct(ids, "retag", { sci: bird.sci, com: bird.com, together, filter });
}
async function removeDialog(ids, { together, filter, count } = {}) {
  let reason = "wrong";
  const R = App.boot.settings.removed_reasons, n = count || ids.length;
  const ok = await confirmBox(n > 1 ? `Declassify ${n.toLocaleString()} detections?` : "Declassify this detection?", h("div", { class: "stack" },
    h("p", { class: "muted" }, "It no longer counts as any bird, here and (once written) on the node. You can bring it back under Declassified."),
    Object.entries(R).map(([k, v], i) => h("label", { class: "check" }, h("input", { type: "radio", name: "why", checked: !i, onchange: () => { reason = k; } }), v))), "Declassify");
  return ok ? correct(ids, "remove", { reason, together, filter }) : null;
}

// ------------------------------------------------------------------ cards
/** A card with a title, a body drawn from data, and the same data as a table. */
function card({ title, sub, cls = "w6", tools = [], table, key, fixed }) {
  const body = h("div", { class: "body" }), bar = h("div", { class: "tools" }, tools), subline = h("p", {}, sub || "");
  const name = h("h2", {}, title), c = h("section", { class: "card " + cls }, h("header", {}, h("div", { class: "grow" }, name, subline), bar), body);
  let flipped = false, last = null;
  if (!fixed) hideable(c, bar, key || title);
  c.body = body;
  c.setSub = (t) => { subline.textContent = t; };
  c.setTitle = (t) => { name.textContent = t; };
  c.show = (draw, tab) => {
    last = [draw, tab];
    body.replaceChildren();
    if (flipped && tab) { const t = tab(); body.append(tableOf(t.cols, t.rows)); } else draw(body);
    if (tab && !bar.querySelector("[data-flip]")) { const b = iconBtn("table", "Show as a table", () => { flipped = !flipped; c.show(...last); }); b.dataset.flip = "1"; bar.append(b); }
  };
  if (table) bar.append(table);
  return c;
}
function tableOf(cols, rows) {
  const right = cols.map((_, i) => rows.length && rows.every((r) => typeof r[i] === "number" || r[i] === null));
  return h("div", { class: "scroll", style: "max-height:420px" }, h("table", {}, h("thead", {}, h("tr", {}, cols.map((c, i) => h("th", { class: right[i] ? "r" : "" }, c)))),
    h("tbody", {}, rows.map((r) => h("tr", {}, r.map((v, i) => h("td", { class: right[i] ? "r" : "" }, v instanceof Node ? v : typeof v === "number" ? v.toLocaleString(undefined, { maximumFractionDigits: 2 }) : v ?? "–")))))));
}
/** Any card on the pages can be put away with its eye button, and brought back in Settings. */
function hideable(c, bar, name) {
  const page = PAGES.find(([k]) => k === location.hash.slice(2).split("/")[0])?.[1] || "Species", k = `card:${page}/${name}`;
  c.classList.toggle("hide", isHidden(k));
  bar.append(iconBtn("hidden", "Hide this", doing(async () => {
    await setHidden(k, true);
    c.classList.add("hide");
    toast(`“${name}” is hidden. Settings brings it back.`, false, ["Undo", () => setHidden(k, false).then(() => c.classList.remove("hide")).catch(oops)]);
  })));
}
const empty = (text, ...more) => h("div", { class: "empty" }, h("p", {}, text), ...more);
/** Fill a card once its data is there; a failed question says so in the card. */
async function fill(c, promise, draw, tab) {
  const turn = (c.turn = (c.turn || 0) + 1);
  if (!c.body.children.length) c.body.append(h("p", { class: "dim small" }, "…"));
  try {
    const d = await promise;
    if (turn === c.turn) c.show((b) => draw(b, d), tab && (() => tab(d)));
  } catch (e) { console.error(e); if (turn === c.turn) c.show((b) => b.append(empty(e.message))); }
}

// ------------------------------------------------------------------ the app
const App = {
  boot: null, saves: 0, status: {}, asked: new Set(), page: null, filter: { period: "month", from: "", to: "", nodes: [], min_conf: "" },
  scope() {
    const f = this.filter;
    return { period: f.period, from: f.period === "custom" ? f.from : "", to: f.period === "custom" ? f.to : "", nodes: f.nodes.join(","), min_conf: f.min_conf };
  },
  async start() {
    try { Object.assign(this.filter, JSON.parse(localStorage.getItem("roost-filter") || "{}")); } catch { /* start fresh */ }
    this.boot = await api("boot");
    this.status = this.boot.status;
    this.filter.nodes = (this.filter.nodes || []).filter((i) => this.boot.nodes.some((n) => n.id === i));
    this.toasts = h("div", { class: "jobs", "aria-live": "polite" });
    this.side = h("nav", { class: "side", "aria-label": "Pages" });
    this.top = h("div", { class: "top" });
    this.main = h("main", { class: "page" });
    document.getElementById("app").replaceChildren(h("div", { class: "shell" }, this.side, h("div", {}, this.top, this.main)), this.toasts);
    addEventListener("hashchange", () => this.go());
    this.frame();
    this.go();
    this.poll(3000);
  },
  frame() {
    const here = (location.hash.slice(2) || "").split("/")[0], b = this.boot, f = this.filter;
    document.body.classList.toggle("nopics", isHidden("show:pics"));
    const counts = { review: this.status.waiting || null, settings: this.status.update ? "New" : null };
    const link = ([path, name, ic], count = counts[path]) => path && isHidden("page:" + path) ? null : h("a", { class: "nav", href: "#/" + path, "aria-current": here === path ? "page" : null, onclick: () => document.body.classList.remove("menu") }, icon(ic), name, count ? h("span", { class: "count" }, count) : null);
    put(this.side, h("a", { class: "brand", href: "#/" }, h("img", { src: "/icon.svg", alt: "" }), "Roost"), PAGES.map((p) => link(p)),
      h("div", { class: "foot" }, b.demo ? "Demo with made-up birds" : `${b.settings.site_name} · v${b.version}`));
    const set = (v) => { Object.assign(this.filter, v); localStorage.setItem("roost-filter", JSON.stringify(this.filter)); this.frame(); this.go(true); };
    const today = Charts.isoDay(new Date());
    const seg = h("div", { class: "seg", role: "group", "aria-label": "Period" }, PERIODS.map(([k, short, long]) => h("button", { type: "button", title: long, "aria-pressed": String(f.period === k), onclick: () => set(k === "custom" ? { period: k, from: f.from || Charts.isoDay(new Date(Date.now() - 90 * 864e5)), to: f.to || today } : { period: k }) }, short)));
    const conf = isHidden("bar:conf") ? null : h("select", { "aria-label": "Lowest confidence", title: "Lowest confidence. Birds you confirmed or changed always count.", onchange: (e) => set({ min_conf: e.target.value }) }, [["", "Any confidence"], ["0.7", "70% and up"], ["0.75", "75% and up"], ["0.8", "80% and up"], ["0.85", "85% and up"], ["0.9", "90% and up"], ["0.95", "95% and up"]].map(([v, t]) => h("option", { value: v, selected: String(f.min_conf) === v }, t)));
    const all = !f.nodes.length;
    const flip = (id) => { const s = new Set(all ? [] : f.nodes); s.has(id) ? s.delete(id) : s.add(id); set({ nodes: s.size === b.nodes.length ? [] : [...s] }); };
    const chips = b.nodes.length > 1 && !isHidden("bar:nodes") ? h("div", { class: "row", role: "group", "aria-label": "Nodes" }, h("button", { class: "chip", type: "button", "aria-pressed": String(all), onclick: () => set({ nodes: [] }) }, "All nodes"), b.nodes.map((n) => h("button", { class: "chip", type: "button", "aria-pressed": String(!all && f.nodes.includes(n.id)), onclick: () => flip(n.id) }, h("i", { class: "dot", style: `background:${nodeColor(n.id)};opacity:1` }), n.name))) : null;
    const busy = jobRunning("sync"), sp = SYNCS.find(([k]) => k === b.settings.sync_period) || SYNCS[0];
    // pages that look at the whole history, so choosing a period would do nothing
    const timeless = ["rare", "forecast", "history", "nearby"].includes(here) || (here === "review" && !/all|removed/.test(location.hash));
    this.top.replaceChildren(...[iconBtn("menu", "Menu", () => document.body.classList.toggle("menu"), "menu-btn"), here === "settings" || here === "offload" ? null : [timeless || isHidden("bar:period") ? null : seg,
      !timeless && f.period === "custom" && !isHidden("bar:period") ? h("div", { class: "row" }, h("input", { type: "date", value: f.from, max: today, "aria-label": "First day", onchange: (e) => e.target.value && set({ from: e.target.value }) }), "to", h("input", { type: "date", value: f.to, max: today, "aria-label": "Last day", onchange: (e) => e.target.value && set({ to: e.target.value }) })) : null,
      chips, conf], h("div", { class: "grow" }),
      this.status.waiting ? btn(`Write ${plural(this.status.waiting, "change")} to node${b.nodes.filter((n) => n.waiting).length === 1 ? "" : "s"}`, doing(() => pushAll()), "", "pen") : null,
      b.nodes.length ? h("div", { class: "split" }, h("button", { type: "button", class: "btn main", disabled: busy, title: `Sync ${b.nodes.length > 1 ? "all nodes" : b.nodes[0].name}: ${sp[1].toLowerCase()}`, onclick: doing(() => startSync({ period: sp[0] })) }, icon("sync"), busy ? "Syncing…" : `Sync${b.nodes.length > 1 ? " all" : ""}`), iconBtn("down", "Choose the period and nodes", () => syncDialog(), "main")) : null].flat(2).filter(Boolean));
    // a script's own setting of the menu button's class
    this.top.firstChild.classList.add("menu-btn");
  },
  go(same) {
    const [name, ...rest] = (location.hash.slice(2) || "").split("/"), arg = decodeURIComponent(rest.join("/").split("?")[0]);
    if (!same) { this.frame(); scrollTo(0, 0); }
    Charts.hideTip();
    this.page?.leave?.();
    const make = Pages[name] || Pages[""];
    const view = h("div", { class: "stack", style: "gap:18px" });
    this.main.replaceChildren(...[this.notices(), view].flat().filter(Boolean));
    if (!this.boot.nodes.length && !["settings", "nodes"].includes(name)) { this.page = { }; Pages.welcome(view); return; }
    this.page = make(view, arg) || {};
    document.title = `${view.querySelector("h1")?.textContent || "Roost"} · Roost`;
  },
  /** Things worth saying on top of any page. */
  notices() {
    const out = [];
    if (isHidden("show:notices")) return out;
    for (const n of this.boot.nodes) {
      const first = n.coverage.spans[0], gap = n.coverage.gaps[n.coverage.gaps.length - 1];
      const later = JSON.parse(sessionStorage.getItem("roost-later") || "[]"), key = `${n.id}:${gap ? gap[0] : "start"}`;
      if (later.includes(key)) continue;
      const hide = iconBtn("x", "Not now", () => { sessionStorage.setItem("roost-later", JSON.stringify([...later, key])); this.go(true); });
      if (gap) out.push(h("div", { class: "notice" }, h("span", { class: "grow" }, `${n.name}: ${shortDate(gap[0])} to ${shortDate(gap[1])} hasn't been synced yet.`), btn("Sync that stretch", doing(() => startSync({ nodes: [n.id], period: "custom", from: gap[0].slice(0, 10), to: gap[1].slice(0, 10) })), "sm"), hide));
      else if (first && !first[0].startsWith("0000") && !n.info.whole) out.push(h("div", { class: "notice" }, h("span", { class: "grow" }, `${n.name}: only synced from ${shortDate(first[0])}. Trends and forecasts get better with its whole history.`), btn("Sync all time", doing(() => startSync({ nodes: [n.id], period: "all" })), "sm"), hide));
    }
    return out;
  },
  async refresh(redraw = true) {
    const saves = this.saves, boot = await api("boot");
    if (saves !== this.saves) boot.settings = this.boot.settings;   // something was saved meanwhile: this answer is older
    this.boot = boot;
    this.status = this.boot.status;
    this.frame();
    if (redraw) this.go(true);
  },
  poll(ms) {
    clearTimeout(this.timer);
    this.timer = setTimeout(async () => {
      let next = document.hidden ? 15000 : 4000;
      try {
        const old = this.status, s = await api("status");
        this.lost = false;
        const ended = Math.max(0, ...s.jobs.filter((j) => j.state !== "running").map((j) => j.id));     // also catches jobs too quick to be seen running
        this.ended ??= ended;
        const wasBusy = (old.jobs || []).filter((j) => j.state === "running").length, busy = s.jobs.filter((j) => j.state === "running");
        this.status = { ...s };
        this.showJobs(s.jobs);
        if (busy.length) next = 700;
        const typing = document.querySelector("dialog[open]") || /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName) || document.body.classList.contains("editing");
        if (s.rev !== old.rev || ended > this.ended) { if (typing) this.status.rev = old.rev; else { this.ended = ended; await this.refresh(!this.page?.steady); } } else if (wasBusy !== busy.length || s.waiting !== old.waiting || s.update !== old.update) this.frame();
        if (s.photos.waiting || old.photos?.waiting) await this.newPictures();
      } catch (e) {
        if (!this.lost && this.updating) { next = 1500; } else if (!this.lost) { this.lost = true; oops(e); }
        next = Math.max(next, 1500);
      }
      this.poll(next);
    }, ms);
  },
  async newPictures() {
    this.boot.pictures = await api("pictures");
    for (const e of document.querySelectorAll("span.pic[data-sci]")) if (this.boot.pictures[e.dataset.sci]) e.replaceWith(pic(e.dataset.sci, "", e.dataset.cls));
  },
  shown: {},
  showJobs(jobs) {
    for (const j of jobs) {
      if (j.quiet) continue;
      let t = this.shown[j.id];
      if (j.state === "running") {
        if (!t) { t = this.shown[j.id] = h("div", { class: "toast", role: "status" }, h("div", { class: "grow" }, h("b", {}, j.title), h("div", { class: "small muted", "data-t": "" }), h("progress", { "aria-label": j.title }))); this.toasts.append(t); }
        t.querySelector("[data-t]").textContent = j.text;
        const p = t.querySelector("progress");
        if (j.total) { p.max = j.total; p.value = j.done; } else p.removeAttribute("value");
      } else if (t && t !== true) {
        t.remove(); this.shown[j.id] = true;
        toast(`${j.title}: ${j.text}`, j.state === "failed");
      } else if (!t) {
        this.shown[j.id] = true;
        if (Date.now() / 1000 - j.ended < 8) toast(`${j.title}: ${j.text}`, j.state === "failed");
      }
    }
  },
};
document.addEventListener("DOMContentLoaded", () => App.start().catch((e) => { document.getElementById("app").replaceChildren(h("p", { class: "loading" }, e.message)); }));
