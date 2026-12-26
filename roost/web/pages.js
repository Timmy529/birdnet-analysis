"use strict";
const Pages = {};
const head = (title, text, ...tools) => h("div", { class: "head" }, h("div", { class: "grow" }, h("h1", {}, title), text && h("p", {}, text)), tools);
const tabs = (now, list, base) => h("div", { class: "tabs", role: "tablist" }, list.map(([k, name]) => h("button", { type: "button", role: "tab", "aria-selected": String(k === now), onclick: () => { location.hash = base + k; } }, name)));
const field = (name, input, hint) => h(/^(BUTTON|DIV)$/.test(input.tagName) ? "div" : "label", { class: "field" }, h("span", {}, name), input, hint && h("small", {}, hint));
const text = (value = "", o = {}) => h("input", { type: "text", value: value ?? "", ...o });
const choose = (value, options, o = {}) => h("select", o, options.map(([v, t]) => h("option", { value: v, selected: String(v) === String(value ?? "") }, t)));

// ------------------------------------------------------------------ first start
Pages.welcome = (view) => {
  view.append(head("Welcome to Roost", "Your BirdNET-Pi's detections, copied to this computer, where there is room to look at them properly."),
    h("section", { class: "card", style: "max-width:720px" }, h("h2", {}, "Connect your first node"), nodeForm({ name: "", kind: "pi", enabled: 1 }, () => { location.hash = "#/nodes"; })));
};

// ------------------------------------------------------------------ dashboard
Pages[""] = (view) => {
  const S = App.boot.settings;
  let boards = structuredClone(S.dashboards || DEFAULT_BOARDS), now = localStorage.getItem("roost-board"), editing = false;
  if (!boards.some((b) => b.id === now)) now = boards[0].id;
  const box = h("div", { class: "stack", style: "gap:18px" });
  const board = () => boards.find((b) => b.id === now);
  const save = async () => { App.boot.settings.dashboards = structuredClone(boards); await api("settings", { dashboards: boards }); };
  const stopEdit = () => { if (editing) { editing = false; document.body.classList.remove("editing"); } };
  let grid;
  const make = (item) => {
    const b = board(), tools = [iconBtn("sliders", "Options of this card", () => widgetOptions(item, () => { swap(); if (!editing) save().catch(oops); }))];
    const c = widgetCard(item, tools, true), swap = () => { const n = make(item); c.replaceWith(n); return n; };
    c.item = item;
    if (editing) arrange(c, grid, {
      changed: () => { b.widgets = [...grid.children].map((x) => x.item).filter(Boolean); },
      redraw: swap,
      remove: () => {
        const at = b.widgets.indexOf(item);
        b.widgets.splice(at, 1);
        c.remove();
        toast(`“${item.title || WIDGETS[item.w].name}” removed`, false, ["Undo", () => { b.widgets.splice(at, 0, item); if (board() === b) draw(); if (!editing) save().catch(oops); }]);
      },
    });
    return c;
  };
  const draw = () => {
    const b = board();
    const strip = h("div", { class: "row" }, boards.map((x) => h("button", { type: "button", class: "chip", "aria-pressed": String(x.id === now), onclick: () => { now = x.id; localStorage.setItem("roost-board", now); draw(); } }, x.name)));
    if (editing) strip.append(btn("New dashboard", () => { const id = "b" + Date.now(); boards.push({ id, name: "New dashboard", widgets: [] }); now = id; localStorage.setItem("roost-board", now); draw(); }, "sm ghost", "plus"));
    const tools = editing ? [btn("Add a card", () => addWidget((item) => { b.widgets.push(item); draw(); grid.lastElementChild?.scrollIntoView({ behavior: "smooth", block: "center" }); }), "", "plus"), btn("Done", doing(async () => { await save(); stopEdit(); draw(); }), "main")] : [btn("Edit dashboard", () => { editing = true; document.body.classList.add("editing"); draw(); }, "", "pen")];
    const name = editing ? h("div", { class: "row" }, text(b.name, { "aria-label": "Name of this dashboard", oninput: (e) => { b.name = e.target.value; } }),
      boards.length > 1 && btn("Delete this dashboard", async () => { if (await confirmBox("Delete this dashboard?", `“${b.name}” and its layout go. Your data isn't affected.`, "Delete", "bad")) { boards = boards.filter((x) => x !== b); now = boards[0].id; draw(); } }, "sm ghost bad"),
      btn("Back to the original layout", async () => { if (await confirmBox("Start over?", "All dashboards go back to how they came.", "Start over", "bad")) { boards = structuredClone(DEFAULT_BOARDS); now = boards[0].id; draw(); } }, "sm ghost"),
      h("span", { class: "small dim" }, "Drag a card to move it, and its corner to resize it. Changes are kept when you press Done.")) : null;
    grid = h("div", { class: "grid board" });
    for (const item of b.widgets) if (WIDGETS[item.w]) grid.append(make(item));
    put(box, head(S.site_name === "Home" ? "Dashboard" : S.site_name, "", ...tools), (boards.length > 1 || editing) && strip, name, grid, !b.widgets.length && empty("Nothing on this dashboard yet. Press Edit dashboard, then Add a card."));
  };
  view.append(box);
  draw();
  return { leave: () => { if (editing) save().catch(oops); stopEdit(); } };
};

const SNAP = 20;                          // heights go in steps of this many pixels, widths in twelfths of the page
/** Make a card on a dashboard movable and resizable, by mouse, finger or keyboard. */
function arrange(c, grid, { changed, redraw, remove }) {
  const item = c.item, w = WIDGETS[item.w];
  const step = (d) => { const o = d < 0 ? c.previousElementSibling : c.nextElementSibling; if (!o) return; d < 0 ? o.before(c) : o.after(c); changed(); };
  const grip = h("button", { type: "button", class: "btn icon ghost sm grip", title: "Drag to move, or use the arrow keys", "aria-label": `Move ${item.title || w.name}`, onkeydown: (e) => {
    const d = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[e.key];
    if (d) { e.preventDefault(); step(d); grip.focus(); c.scrollIntoView({ block: "nearest" }); }
  } }, icon("grip"));
  c.firstElementChild.prepend(grip);
  c.firstElementChild.append(iconBtn("x", "Remove this card", remove, "ghost sm bad"));
  // moving: the other cards make room while it is dragged
  c.firstElementChild.addEventListener("pointerdown", (e) => {
    if (e.button || (e.target.closest("button, a, input, select") && !e.target.closest(".grip"))) return;
    e.preventDefault();
    const r = c.getBoundingClientRect(), dx = e.clientX - r.left, dy = e.clientY - r.top;
    let last = null, x = e.clientX, y = e.clientY, timer = 0, went = false;
    const follow = () => { c.style.transform = ""; const n = c.getBoundingClientRect(); c.style.transform = `translate(${x - dx - n.left}px, ${y - dy - n.top}px)`; };
    const move = (ev) => {
      x = ev.clientX; y = ev.clientY;
      if (!went && Math.hypot(x - e.clientX, y - e.clientY) < 5) return;
      if (!went) { went = true; c.classList.add("dragging"); }
      const over = document.elementsFromPoint(x, y).map((t) => t.closest(".board > .card")).find((t) => t && t !== c);
      if (over) {
        const o = over.getBoundingClientRect(), after = o.width > grid.clientWidth * 0.7 ? y > o.top + o.height / 2 : x > o.left + o.width / 2, key = over.item, now = `${after}`;
        if (!last || last.key !== key || last.now !== now) { last = { key, now }; if (after ? over.nextElementSibling !== c : over.previousElementSibling !== c) after ? over.after(c) : over.before(c); }
      } else last = null;
      follow();
    };
    const scroll = () => { const d = y < 90 ? -14 : y > innerHeight - 70 ? 14 : 0; if (d && went) { scrollBy(0, d); follow(); } timer = requestAnimationFrame(scroll); };
    const end = () => { cancelAnimationFrame(timer); removeEventListener("pointermove", move); removeEventListener("pointerup", end); removeEventListener("pointercancel", end); c.classList.remove("dragging"); c.style.transform = ""; if (went) changed(); };
    addEventListener("pointermove", move); addEventListener("pointerup", end); addEventListener("pointercancel", end);
    timer = requestAnimationFrame(scroll);
  });
  // resizing: the corner snaps to twelfths of the width and steps of the height
  const setSize = (size, height) => {
    if (size !== undefined) { c.classList.remove(`w${item.size || w.size}`); item.size = Math.max(2, Math.min(12, size)); c.classList.add(`w${item.size}`); }
    if (height !== undefined) { if (height === null) delete item.h; else item.h = Math.max(120, Math.min(1200, Math.round(height / SNAP) * SNAP)); c.style.height = item.h ? item.h + "px" : ""; c.classList.toggle("set", !!item.h); }
  };
  const corner = h("button", { type: "button", class: "corner", title: "Drag to resize, or use the arrow keys. Double-click for the usual height.", "aria-label": `Resize ${item.title || w.name}`,
    ondblclick: () => { setSize(undefined, null); redraw(); },
    onkeydown: (e) => {
      const dw = { ArrowLeft: -1, ArrowRight: 1 }[e.key], dh = { ArrowUp: -SNAP, ArrowDown: SNAP }[e.key];
      if (!dw && !dh) return;
      e.preventDefault();
      dw ? setSize((item.size || w.size) + dw) : setSize(undefined, c.offsetHeight + dh);
      redraw().querySelector(".corner").focus();
    } });
  corner.addEventListener("pointerdown", (e) => {
    if (e.button) return;
    e.preventDefault(); e.stopPropagation();
    const r = c.getBoundingClientRect(), gap = parseFloat(getComputedStyle(grid).columnGap) || 16, col = (grid.clientWidth + gap) / 12, tag = h("span", { class: "sizetag" });
    let went = false;
    const narrow = matchMedia("(max-width: 1180px)").matches;             // there the widths are fixed by the screen
    const move = (ev) => {
      const mx = ev.clientX - e.clientX, my = ev.clientY - e.clientY;
      if (!went && Math.hypot(mx, my) < 5) return;
      if (!went) { went = true; c.append(tag); c.classList.add("sizing"); }
      if (!narrow) setSize(Math.round((r.width + mx + gap) / col));
      if (Math.abs(my) > 9 || item.h) setSize(undefined, r.height + my);
      tag.textContent = `${item.size || w.size} of 12 wide${item.h ? `, ${item.h} high` : ""}`;
    };
    const end = () => { removeEventListener("pointermove", move); removeEventListener("pointerup", end); removeEventListener("pointercancel", end); if (went) redraw(); };
    addEventListener("pointermove", move); addEventListener("pointerup", end); addEventListener("pointercancel", end);
  });
  c.append(corner);
}

/** Everything that can be chosen about one card. */
function widgetOptions(item, done) {
  const w = WIDGETS[item.w], o = structuredClone(item.o || {}), form = h("div", { class: "stack" });
  let title = item.title || "";
  const set = (k) => (e) => { if (e.target.value === "") delete o[k]; else o[k] = e.target.value; };
  const views = { ...(w.views || {}), ...(w.table ? { table: "Table" } : {}) }, fields = h("div", { class: "fields" });
  if (Object.keys(views).length > 1) fields.append(field("Shown as", choose(o.view || Object.keys(views)[0], Object.entries(views), { onchange: set("view") })));
  if (w.opts.includes("number")) fields.append(field("Number", choose(o.number || "n", Object.entries(NUMBERS), { onchange: set("number") })));
  if (w.opts.includes("explore")) fields.append(field("Measure", choose(o.metric || "n", METRICS, { onchange: set("metric") })), field("Along", choose(o.bucket || "week", ALONG, { onchange: set("bucket") })), field("Split", choose(o.split || "", SPLITS, { onchange: set("split") })));
  if (w.opts.includes("period")) fields.append(field("Period", choose(o.period, [["", "The one at the top"], ...PERIODS.slice(0, 6).map(([k, , long]) => [k, long])], { onchange: set("period") })));
  if (w.opts.includes("period") && App.boot.nodes.length > 1) fields.append(field("Nodes", choose(o.nodes, [["", "The ones at the top"], ...App.boot.nodes.map((n) => [n.id, `Only ${n.name}`])], { onchange: set("nodes") })));
  if (w.opts.includes("n")) fields.append(field("How many", choose(o.n, [["", "The usual"], ...[3, 5, 8, 10, 15, 20, 30].map((n) => [n, n])], { onchange: set("n") })));
  if (w.opts.includes("by") && App.boot.nodes.length > 1) fields.append(field("Split", choose(o.by, [["", "Unified"], ["node", "By node"]], { onchange: set("by") })));
  const birds = h("div", { class: "row" });
  const drawBirds = () => {
    if (w.opts.includes("sci")) put(birds, btn(o.com || "Choose a bird", async () => { const s = await pickSpecies("Which bird?"); if (s) { o.sci = s.sci; o.com = s.com; drawBirds(); } }, "", "bird"));
    else put(birds, (o.birds || []).map((b, i) => h("span", { class: "chip", "aria-pressed": "true" }, b.com, h("button", { type: "button", class: "bird-link", "aria-label": `Leave out ${b.com}`, onclick: () => { o.birds.splice(i, 1); drawBirds(); } }, "×"))), (o.birds || []).length < (item.w === "own" ? 8 : 30) && btn("Add a bird", async () => { const s = await pickSpecies("Which bird?"); if (s && !(o.birds || []).some((b) => b.sci === s.sci)) { (o.birds ||= []).push({ sci: s.sci, com: s.com }); drawBirds(); } }, "sm", "plus"), item.w === "own" && !(o.birds || []).length && h("span", { class: "small dim" }, "Without any: all birds together"));
  };
  if (w.opts.includes("sci") || w.opts.includes("birds")) { drawBirds(); form.append(field(w.opts.includes("sci") ? "Bird" : "Birds", birds)); }
  if (w.opts.includes("text")) { const t = h("textarea", { rows: 5, oninput: (e) => { o.text = e.target.value; } }); t.value = o.text || ""; form.append(field("Text", t)); }
  form.append(fields, field("Title", text(title, { placeholder: w.name, oninput: (e) => { title = e.target.value; } })));
  return dialog(w.name, form, [["Cancel", () => {}], ["Use these", () => { item.o = o; if (title.trim()) item.title = title.trim(); else delete item.title; done(); }, "main"]]);
}
const CATALOG = [["To track", ["number", "own", "watch", "bird", "note"]], ["Around you", ["coming", "close", "notable"]], ["Now", ["overview", "recent", "top", "newest", "movers", "families", "rare", "review"]], ["Looking ahead", ["likely", "outlook"]],
  ["Time and seasons", ["timeline", "species_time", "hours", "activity", "dayhour", "dawn", "calendar", "seasonality", "phenology"]], ["The long run", ["accumulation", "years", "diversity", "records", "onthisday", "nodes"]]];
function addWidget(add) {
  const d = dialog("Add a card", h("div", { class: "stack", style: "gap:16px" }, CATALOG.map(([group, keys]) => h("div", {}, h("h3", { style: "margin-bottom:7px" }, group), h("div", { class: "catalog" }, keys.map((k) => { const w = WIDGETS[k]; return h("button", { type: "button", onclick: () => {
    d.close();
    const item = { w: k, size: w.size, o: {} };
    // the ones that say nothing until something is chosen ask right away
    if (["number", "own", "watch", "bird", "note"].includes(k)) widgetOptions(item, () => add(item)); else add(item);
  } }, h("b", {}, w.name), h("small", {}, w.about)); }))))));
  d.style.width = "min(860px, calc(100vw - 24px))";
}

// ------------------------------------------------------------------ around you
Pages.nearby = (view) => {
  const box = h("div", { class: "stack", style: "gap:18px" });
  const look = doing(async () => { await api("nearby", {}); App.poll(300); });
  const keyBox = (sub) => {
    const input = h("input", { type: "password", autocomplete: "off", placeholder: App.boot.settings.has_ebird_key ? "Saved. Type to replace it" : "Your eBird key", "aria-label": "eBird key" });
    return h("div", { class: "stack" }, sub && h("p", { class: "small muted" }, "Birders' sightings, from the Cornell Lab. Sign in at ", h("a", { href: "https://ebird.org/api/keygen", target: "_blank", rel: "noreferrer" }, "ebird.org/api/keygen"), " to get a free key for yourself, for personal, non-commercial use."),
      h("div", { class: "row" }, h("div", { class: "grow" }, input), btn("Save the key", doing(async () => { if (!input.value.trim()) throw new Error("Paste the key first."); App.boot.settings = (await api("settings", { ebird_key: input.value })).settings; await api("nearby", {}); App.poll(300); toast("Saved. Asking eBird now"); }), "", "save"),
        App.boot.settings.has_ebird_key && btn("Remove it", doing(async () => { App.boot.settings = (await api("settings", { ebird_key: "" })).settings; App.go(true); }), "ghost")));
  };
  view.append(head("Around you", "Which birds are on their way to you, and what others near you are hearing and seeing."), box);
  ask("nearby").then((d) => {
    if (!d.place) return box.append(empty("Your node has no location yet.", h("a", { class: "btn sm", href: "#/nodes", style: "margin-top:10px" }, "Set it under Nodes")));
    if (!d.saved) return box.append(h("section", { class: "card", style: "max-width:760px" }, h("h2", {}, "Look around you"),
      h("p", { class: "muted" }, "BirdWeather collects what thousands of public sound stations hear, many of them BirdNET-Pis. Roost compares the weeks to see which birds are moving north or south, and lists what was heard near you."),
      h("p", { class: "small muted" }, "This needs the internet, twice a day while Roost is open. Only a rough place is sent (rounded to about 11 km), and nothing about your detections. You can switch it off in Settings."),
      h("div", {}, btn("Look around me", look, "main", "compass")), h("h3", { style: "margin-top:6px" }, "Add eBird (optional)"), keyBox(true)));
    const by = (...st) => d.moving.filter((r) => st.includes(r.state)), grid = h("div", { class: "grid" });
    const add = (o, rows, none, make = moveList) => { const c = card(o); grid.append(c); c.show((b) => b.append(rows.length ? make(rows) : empty(none))); };
    box.append(h("div", { class: "row" }, h("span", { class: "small muted grow" }, `${d.stations.reduce((a, n) => a + n, 0).toLocaleString()} sound stations compared, ${plural(d.near, "station")} within about ${dist(50)} of you. Updated ${ago(d.fetched)}.`), App.boot.demo ? null : btn("Look again", look, "sm", "sync")), grid);
    if (d.thin) grid.append(h("section", { class: "card w12" }, empty("There are too few sound stations in your part of the world to see birds moving.")));
    else {
      add({ title: "Heading your way", sub: "The cells run from far north to far south: the brighter, the more it is heard there this week. The outlined one is around you.", cls: d.moving.length ? "w6" : "w12" }, by("coming"), NOTHING_COMING);
      if (d.moving.length) add({ title: "In your region now", sub: "On the move and heard around you, but not lately at your place", cls: "w6" }, by("around"), "Nothing you're missing.");
    }
    add({ title: "Near you, not heard by you", sub: `Within about ${dist(50)} in the last week${d.ebird ? " (eBird: two weeks)" : ""}, and not at your place for a month`, cls: "w6" }, d.close.slice(0, 20), d.near ? "Your nodes heard everything the others did." : "No sound station near you is on BirdWeather.", closeList);
    const w = widgetCard({ w: "notable", size: 6, o: { n: 15 } }, []);
    if (d.ebird) grid.append(w); else { const c = card({ title: "Unusual sightings, from eBird", cls: "w6" }); grid.append(c); c.show((b) => b.append(keyBox(true))); }
    if (by("here", "leaving").length) add({ title: "On the move, and with you", sub: "Migrants you heard in the last ten days", cls: "w12" }, by("here", "leaving"), "");
    if (d.moving.length) {
      const c = card({ title: "Follow a bird", cls: "w12" }), pick = choose(d.moving[0].sci, d.moving.map((r) => [r.sci, `${r.com} (${MOVES[r.state].toLowerCase()})`]), { "aria-label": "Bird", onchange: () => show() });
      const show = () => { const r = d.moving.find((x) => x.sci === pick.value); c.setSub("Detections per station and day, week by week"); c.show((b) => { b.append(h("div", { class: "row", style: "margin-bottom:12px" }, pick, h("span", { class: "small muted" }, moveText(r))));
        Charts.heat(b, { rows: BELT.map((name, i) => ({ name: i === 2 ? name : `${name} (${dist(Math.min(...d.belts[i].map(Math.abs)))}+)`, cells: r.belts.map((x) => x[i]) })), cols: d.weeks, fmtCol: (x) => shortDate(x.from), tipCol: (x) => `Week of ${fmtDate(x.from)}`, fmt: (v) => (v === null ? "too few stations" : `${v.toFixed(v < 1 ? 2 : 1)} a day`), cell: 30, need: 56, nameW: 190 }); },
      () => ({ cols: ["Week of", ...BELT], rows: d.weeks.map((x, i) => [fmtDate(x.from), ...r.belts[i]]) })); };
      grid.append(c); show();
    }
    box.append(h("p", { class: "small dim", style: "max-width:85ch" }, `How it is worked out: the detections per station in five belts, each about ${dist(333)} deep and 10 degrees of longitude wide, compared over five weeks and with the same weeks last year. It is made for the migration seasons, is less sure in November, and knows nothing about the weather. Sound stations make mistakes too, so one station alone is marked as unsure.`), credit(d));
  }).catch((e) => box.append(empty(e.message)));
};

// ------------------------------------------------------------------ species
Pages.species = (view, sci) => {
  if (sci) return speciesPage(view, sci);
  let look = localStorage.getItem("roost-look") || "cards", sort = localStorage.getItem("roost-sort") || "n", rows = [];
  const box = h("div"), find = h("input", { type: "search", placeholder: "Find a bird or family", "aria-label": "Find a bird", oninput: () => draw() });
  const SORT = { n: ["Most heard", (a, b) => b.n - a.n], last: ["Latest", (a, b) => b.last.localeCompare(a.last)], ever: ["Newest to the list", (a, b) => b.ever.localeCompare(a.ever)], com: ["Name", (a, b) => a.com.localeCompare(b.com)], order: ["Field guide order", (a, b) => a.order - b.order], best: ["Confidence", (a, b) => b.best - a.best] };
  const count = h("span", { class: "dim" });
  const draw = () => {
    const q = find.value.trim().toLowerCase(), list = rows.filter((r) => !q || `${r.com} ${r.sci} ${r.family}`.toLowerCase().includes(q)).sort(SORT[sort][1]);
    count.textContent = `${plural(list.length, "species", "species")}`;
    put(box, !list.length ? empty(rows.length ? "No bird by that name here." : "Nothing was heard in this period. Try a longer one.") : look === "cards" ? h("div", { class: "birds" }, list.map((r) => h("a", { class: "bird", href: birdUrl(r.sci) }, pic(r.sci, r.com, "m"), h("div", { class: "in" }, h("b", {}, r.com),
      h("span", { class: "small dim" }, r.family || r.sci), h("div", { class: "row", style: "justify-content:space-between;flex-wrap:nowrap;margin-top:4px" }, h("span", { class: "small muted num" }, `${r.n.toLocaleString()}× on ${plural(r.days, "day")}`), Charts.spark(r.spark, { w: 72 })),
      h("div", { class: "row", style: "gap:5px" }, App.boot.nodes.length > 1 && r.nodes.map((n) => h("i", { class: "dot", title: node(n).name, style: `background:${nodeColor(n)}` })), h("span", { class: "small dim" }, `last ${shortDate(r.last)}`), r.ever === r.first && App.filter.period !== "all" ? h("span", { class: "badge good" }, "New") : null)))))
      : h("section", { class: "card" }, tableOf(["Bird", "Family", "Detections", "Days", "First ever", "Last", "Average confidence", "Best"], list.map((r) => [h("span", { class: "row", style: "flex-wrap:nowrap" }, pic(r.sci, r.com), birdLink(r.sci, r.com)), r.family, r.n, r.days, fmtDate(r.ever), fmtDate(r.last), pct(r.conf), pct(r.best)]))));
  };
  view.append(head("Species"), h("div", { class: "row" }, find, choose(sort, Object.entries(SORT).map(([k, v]) => [k, v[0]]), { "aria-label": "Sort", onchange: (e) => { sort = e.target.value; localStorage.setItem("roost-sort", sort); draw(); } }),
    h("div", { class: "seg" }, [["cards", "Pictures"], ["table", "Table"]].map(([k, t]) => h("button", { type: "button", "aria-pressed": String(look === k), onclick: (e) => { look = k; localStorage.setItem("roost-look", k); for (const b of e.target.parentNode.children) b.setAttribute("aria-pressed", String(b === e.target)); draw(); } }, t))), count, h("span", { class: "grow" }), h("a", { class: "btn", href: "/api/export.csv?" + params(App.scope()), download: "" }, icon("save"), "Export CSV")), box);
  ask("species").then((d) => { rows = d; draw(); }).catch(oops);
};
async function speciesPage(view, sci) {
  view.append(h("p", { class: "dim" }, "…"));
  let d, rare, fc;
  try { [d, rare, fc] = await Promise.all([ask("detail", { sci }), ask("rarity", { period: "all" }).catch(() => null), ask("forecast").catch(() => null)]); } catch (e) { put(view, empty(e.message)); return; }
  if (!d.com) {
    const near = await ask("nearby").catch(() => ({})), move = near.moving?.find((x) => x.sci === sci), spot = near.close?.find((x) => x.sci === sci) || near.notable?.find((x) => x.sci === sci), name = move?.com || spot?.com || sci;
    put(view, head(name, "You haven't recorded this bird."), h("section", { class: "card", style: "max-width:720px" }, h("div", { class: "row", style: "align-items:start;gap:16px" }, pic(sci, name, "m"), h("div", { class: "grow stack" }, h("p", { class: "dim" }, h("i", {}, sci)), move && h("p", {}, moveText(move)), spot?.by && h("p", {}, closeText(spot) + "."),
      h("div", { class: "row" }, h("a", { class: "chip", href: "https://www.allaboutbirds.org/guide/" + name.replace(/'/g, "").replace(/ /g, "_"), target: "_blank", rel: "noreferrer" }, "All About Birds"), h("a", { class: "chip", href: "https://xeno-canto.org/species/" + sci.replace(" ", "-"), target: "_blank", rel: "noreferrer" }, "xeno-canto"))))),
      h("div", { class: "row" }, h("a", { class: "btn", href: "#/nearby" }, "Around you"), h("a", { class: "btn", href: "#/species" }, "All species")));
    return;
  }
  const r = rare?.rows.find((x) => x.sci === sci), f = fc?.rows?.find((x) => x.sci === sci), p = App.boot.pictures[sci], T = d.taxon;
  const own = h("input", { type: "file", accept: "image/*", class: "hide", onchange: async () => { try { await api("photo/" + encodeURIComponent(sci), own.files[0], true); await App.refresh(); } catch (e) { oops(e); } } });
  const k = (v, n, s) => h("div", { class: "kpi" }, h("b", {}, v), h("span", {}, n), s && h("small", {}, s));
  const link = (t, u) => h("a", { class: "chip", href: u, target: "_blank", rel: "noreferrer" }, t);
  const about = d.about, slug = (T?.common || d.com).replace(/'/g, "").replace(/ /g, "_");
  put(view, h("div", { class: "hero" }, h("figure", {}, pic(sci, d.com, "m"), h("figcaption", {}, p ? p.credit : "No picture yet", " ", h("button", { class: "bird-link small", type: "button", style: "font-weight:400;text-decoration:underline", onclick: () => own.click() }, "Use my own"), p?.credit === "Your photo" && [" · ", h("button", { class: "bird-link small", type: "button", style: "font-weight:400;text-decoration:underline", onclick: () => api("pictures/reset", { sci }).then(() => { App.asked.delete(sci); return App.refresh(); }).catch(oops) }, "back to Wikipedia's")], own)),
    h("div", { class: "stack" }, h("div", {}, h("h1", {}, d.com), h("p", { class: "muted" }, h("i", {}, sci), T ? ` · ${T.familyCommon}` : "")),
      h("div", { class: "kpis" }, k(d.ever.n.toLocaleString(), "detections ever", `${d.now.n.toLocaleString()} in this period`), k(d.ever.days, "days heard"), k(fmtDate(d.ever.first), "first heard"), k(shortDate(d.ever.last), "last heard", fmtTime(d.ever.last.slice(11))), k(pct(d.ever.best), "best confidence", `${pct(d.ever.conf)} on average`),
        d.busiest && k(d.busiest.n, "on its busiest day", fmtDate(d.busiest.date)), f && k(pct(f.p[0]), "chance tomorrow", `${pct(f.week)} this week`)),
      r && h("div", { class: "row" }, h("span", { class: "badge" }, `Rarity ${r.rarity}: ${r.tier.toLowerCase()}`), h("span", { class: "badge" + (r.evidence >= 60 ? " good" : r.rarity >= 40 ? " warn" : "") }, `Evidence ${r.evidence}`), h("span", { class: "small muted" }, [...r.reasons, ...r.doubts].join(" · "))),
      h("div", { class: "row" }, btn("Review its detections", () => { reviewState.text = d.com; location.hash = "#/review/all"; }, "", "check"), btn("All of these are another bird", doing(() => retagDialog(null, { filter: { period: "all", sci }, count: d.ever.n, from: d.com })), "", "tag"),
        btn("Compare years", () => { exploreState.birds = [{ sci, com: d.com }]; exploreState.split = "year"; exploreState.bucket = "woy"; location.hash = "#/explore"; }, "", "trend"), btn("Area history", () => { areaBird = { sci, com: d.com }; location.hash = "#/history/area"; }, "", "clock")),
      h("div", { class: "row" }, about && link("Wikipedia", about.url), T?.ebird && link("eBird", "https://ebird.org/species/" + T.ebird), T && link("All About Birds", "https://www.allaboutbirds.org/guide/" + slug), link("xeno-canto", "https://xeno-canto.org/species/" + sci.replace(" ", "-"))))));
  const grid = h("div", { class: "grid" }), add = (o, draw, tab) => { const c = card(o); grid.append(c); c.show(draw, tab); };
  view.append(grid);
  add({ title: "Over time", sub: `Detections per ${d.timeline.bucket}`, cls: "w8" }, (b) => Charts.columns(b, { x: d.timeline.x, series: [{ name: "Detections", y: d.timeline.n }], fmtX: xName(d.timeline.bucket), fmtTip: xLong(d.timeline.bucket), height: 300 }), () => ({ cols: ["When", "Detections"], rows: d.timeline.x.map((x, i) => [xLong(d.timeline.bucket)(x), d.timeline.n[i]]) }));
  add({ title: "Best recordings", cls: "w4" }, (b) => b.append(h("div", { class: "list" }, d.best.map((c) => h("div", { class: "item" }, h("div", { class: "grow" }, h("b", { class: "num" }, pct(c.conf)), h("span", { class: "small dim" }, `${fmtDate(c.date)} ${fmtTime(c.time)} · ${node(c.node_id).name}`)), c.tag && h("span", { class: "badge good" }, c.tag === "confirmed" ? "Confirmed" : "Changed"), playBtn(c.id))))));
  add({ title: "Time of day", cls: "w6" }, (b) => WIDGETS.hours.draw(b, d.hours), () => WIDGETS.hours.table(d.hours));
  add({ title: "Through the year", sub: "Detections per week, a row per year", cls: "w6" }, (b) => Charts.heat(b, { rows: Object.entries(d.weeks).map(([y, w]) => ({ name: y, cells: w })), cols: Array.from({ length: 53 }, (_, i) => i), fmtCol: (x) => (new Date(2023, 0, 1 + x * 7).getDate() <= 7 ? MONTHS[new Date(2023, 0, 1 + x * 7).getMonth()] : ""), tipCol: xLong("woy"), need: 1, nameW: 48, cell: 26 }));
  add({ title: "Confidence", sub: "How sure BirdNET was, in steps of 5%", cls: "w4" }, (b) => { const from = Math.max(0, d.conf.findIndex((n) => n)); Charts.columns(b, { x: d.conf.map((_, i) => i * 5).slice(from), series: [{ name: "Detections", y: d.conf.slice(from) }], fmtX: (x) => x + "%", fmtTip: (x) => `${x} to ${x + 5}%`, height: 170, need: 40 }); });
  if (App.boot.nodes.length > 1) add({ title: "By node", cls: "w4" }, (b) => Charts.bars(b, d.nodes.map((n) => ({ name: node(n.node_id).name, value: n.n, color: nodeColor(n.node_id), tip: [{ name: "Best confidence", value: pct(n.best) }, { name: "Last heard", value: shortDate(n.last) }] }))));
  add({ title: "Heard together with", sub: "Birds that share its hours", cls: "w4" }, (b) => (d.with.length ? Charts.bars(b, d.with.map((w) => ({ name: w.com, value: w.score, onPick: goBird(w.sci), tip: [{ name: "Hours with both", value: w.hours }] })), { fmt: pct }) : b.append(empty("Not enough detections yet."))));
  if (about) add({ title: "About", sub: `From Wikipedia: “${about.title}”, CC BY-SA`, cls: "w12" }, (b) => b.append(h("div", { class: "about stack" }, h("p", {}, about.text), about.facts.map((x) => h("p", {}, h("b", {}, "Did you know? "), x)), about.sections.map(([t, x]) => h("details", {}, h("summary", {}, t), h("p", {}, x))))));
}

// ------------------------------------------------------------------ review and fix
const reviewState = { text: "", status: "ok", sort: "new", max_conf: "", hours: "", page: 0 };
Pages.review = (view, tab = "") => {
  tab = tab || "listen";
  const box = h("div", { class: "stack" });
  view.append(head("Review & fix", "Listen, confirm, change or declassify. It shows here at once, and goes to the node's own database when you write it."),
    tabs(tab, [["listen", "Worth a listen"], ["all", "All detections"], ["removed", "Declassified"], ["changes", "Changes"], ["rules", "Rules"]], "#/review/"), box);
  return { listen: reviewListen, all: (b) => detectionList(b, reviewState, "ok"), removed: (b) => detectionList(b, { ...reviewState, text: "", status: "removed", page: 0 }, "removed"), changes: reviewChanges, rules: reviewRules }[tab](box);
};
function reviewListen(box) {
  box.append(h("p", { class: "muted" }, "Birds that would be unusual here and have little behind them, most doubtful first. These are where BirdNET's mix-ups are."));
  const list = h("div", { class: "stack" });
  box.append(list);
  ask("review", { period: "all" }).then((rows) => {
    if (!rows.length) return list.append(empty("Nothing looks doubtful. Every unusual bird has good evidence or has been checked."));
    for (const r of rows) list.append(h("section", { class: "card" }, h("div", { class: "row", style: "align-items:start;gap:16px" }, pic(r.sci, r.com, "m"), h("div", { class: "grow", style: "min-width:230px" }, h("h2", {}, birdLink(r.sci, r.com)), h("p", { class: "small muted" }, `${plural(r.n, "detection")} on ${plural(r.days, "day")} · rarity ${r.rarity}, evidence ${r.evidence}`), h("p", { class: "small dim" }, [...r.doubts, ...r.reasons].join(" · "))),
      h("div", { class: "row", style: "min-width:0" }, r.clips.map((c) => h("span", { class: "badge", style: "padding:2px 8px 2px 2px" }, playBtn(c.id), `${pct(c.conf)}, ${shortDate(c.date)}`))),
      h("div", { class: "row" }, btn("It's right", doing(() => correct(null, "confirm", { filter: { period: "all", sci: r.sci } }).then(() => App.go(true))), "sm", "check"), btn("Change", doing(async () => { const c = await retagDialog(r.n === 1 ? [r.clips[0].id] : null, { from: r.com, together: true, count: r.n, filter: r.n === 1 ? undefined : { period: "all", sci: r.sci } }); if (c) App.go(true); }), "sm", "tag"), btn("Declassify", doing(async () => { if (await removeDialog(null, { count: r.n, filter: { period: "all", sci: r.sci } })) App.go(true); }), "sm", "x"),
        btn("One by one", () => { reviewState.text = r.com; reviewState.page = 0; App.filter.period = "all"; location.hash = "#/review/all"; }, "sm ghost")))));
  }).catch(oops);
}
function detectionList(box, st, mode) {
  let rows = [], total = 0, now = -1, wholeFilter = false;
  const picked = new Set(), list = h("div", { class: "card", style: "padding:8px;gap:0" }), foot = h("div", { class: "row", style: "justify-content:center" }), bar = h("div", { class: "pickbar hide" });
  const q = () => ({ ...st, merged: "" });
  const find = h("input", { type: "search", value: st.text, placeholder: "Bird", "aria-label": "Bird", oninput: () => { clearTimeout(find.t); find.t = setTimeout(() => { st.text = find.value; load(0); }, 250); } });
  const sel = (k, opts, name) => choose(st[k], opts, { "aria-label": name, onchange: (e) => { st[k] = e.target.value; load(0); } });
  box.append(h("div", { class: "row" }, find, mode === "ok" && sel("status", [["ok", "All"], ["untouched", "Not checked yet"], ["confirmed", "Confirmed"], ["retagged", "Changed"]], "Which"), sel("max_conf", [["", "Any confidence"], ["0.7", "At most 70%"], ["0.75", "At most 75%"], ["0.8", "At most 80%"], ["0.85", "At most 85%"]], "Highest confidence"),
    sel("hours", [["", "Any hour"], ["4-8", "Dawn, 4 to 9"], ["9-16", "Daytime, 9 to 5"], ["17-20", "Evening, 5 to 9"], ["21-3", "Night, 9 to 4"]], "Hour"), sel("sort", [["new", "Newest first"], ["old", "Oldest first"], ["low", "Least confident first"], ["conf", "Most confident first"], ["com", "By name"]], "Sort"), h("span", { class: "grow" }),
    h("span", { class: "small dim keys" }, h("kbd", {}, "J"), " ", h("kbd", {}, "K"), " move ", h("kbd", {}, "P"), " play ", h("kbd", {}, "C"), " confirm ", h("kbd", {}, "R"), " change ", h("kbd", {}, "X"), " declassify")), list, foot, bar);
  const after = async (r) => { if (r) { picked.clear(); wholeFilter = false; await load(st.page, true); } };
  const act = { confirm: (ids) => correct(ids, "confirm").then(after), retag: (d) => retagDialog([d.id], { from: d.com, together: true }).then(after), remove: (d) => removeDialog([d.id], { together: d.heard_by > 1 }).then(after), undo: (d) => api("undo", { ids: [d.fix.id] }).then(() => App.refresh(false)).then(() => after(true)) };
  function drawBar() {
    const n = wholeFilter ? total : picked.size, f = wholeFilter ? { ...App.scope(), ...q() } : undefined, ids = wholeFilter ? null : [...picked];
    bar.classList.toggle("hide", !n);
    put(bar, h("b", {}, `${n.toLocaleString()} chosen`), !wholeFilter && total > rows.length && picked.size === rows.length ? btn(`Choose all ${total.toLocaleString()} that match`, () => { wholeFilter = true; drawBar(); }, "sm ghost") : null, h("span", { class: "grow" }),
      ...(mode === "removed" ? [btn("Bring back", doing(async () => { const all = rows.filter((r) => picked.has(r.id) && r.fix).map((r) => r.fix.id); await api("undo", { ids: all }); await App.refresh(false); await after(true); }), "sm main", "undo")]
        : [btn("Confirm", doing(() => correct(ids, "confirm", { filter: f }).then(after)), "sm", "check"), btn("Change to…", doing(() => retagDialog(ids, { filter: f, count: n }).then(after)), "sm main", "tag"), btn("Declassify", doing(() => removeDialog(ids, { filter: f, count: n }).then(after)), "sm", "x")]), btn("Clear", () => { picked.clear(); wholeFilter = false; draw(); }, "sm ghost"));
  }
  function more(d) {
    const spec = h("img", { class: "spec", src: `/api/clip/${d.id}?png=1`, alt: "Spectrogram", onerror: () => spec.remove() }), sound = h("audio", { controls: true, preload: "none", src: `/api/clip/${d.id}` }), sug = h("div", { class: "row" }, h("span", { class: "dim small" }, "…"));
    sound.addEventListener("error", async () => { const r = await fetch(`/api/clip/${d.id}`).catch(() => null); if (r && !r.ok) sound.replaceWith(h("p", { class: "small dim" }, (await r.json()).error)); });
    ask("suggest", { id: d.id }).then((s) => put(sug, ...(s.length ? s.map((x) => h("button", { type: "button", class: "chip", title: x.why, onclick: doing(() => correct([d.id], "retag", { sci: x.sci, com: x.com, together: d.heard_by > 1 }).then(after)) }, x.com)) : [h("span", { class: "dim small" }, "No likely mix-ups found.")]))).catch(() => put(sug, ));
    return h("div", { class: "more" }, h("div", {}, spec, sound), h("div", { class: "stack" }, d.status === "ok" && h("div", {}, h("h3", { style: "margin-bottom:6px" }, "Could it be one of these?"), sug),
      h("p", { class: "small dim" }, h("i", {}, d.sci), d.fix ? ` · ${d.fix.action === "confirm" ? "confirmed" : d.fix.action === "retag" ? `was ${d.fix.from_com}` : `declassified: ${(App.boot.settings.removed_reasons[d.fix.reason] || "").toLowerCase()}`} on ${new Date(d.fix.created * 1000).toLocaleDateString()}${d.fix.source === "hand" ? "" : " by a rule"}${STATE[d.fix.state] ? `, ${STATE[d.fix.state].replace(/^[A-Z](?!.*Roost)/, (x) => x.toLowerCase()).replace(/^In R/, "in R")}` : ""}` : "", d.heard_by > 1 ? ` · heard by ${d.heard_by} nodes at once` : "", d.on_node ? "" : " · no longer on the node"), d.fix?.error && h("p", { class: "small", style: "color:var(--warn)" }, d.fix.error)));
  }
  function draw() {
    put(list, ...(rows.length ? rows.map((d, i) => {
      const box = h("input", { type: "checkbox", checked: picked.has(d.id), "aria-label": `Choose ${d.com}`, onclick: (e) => {
        e.stopPropagation();
        if (e.shiftKey && list.lastPick !== undefined) for (let k = Math.min(i, list.lastPick); k <= Math.max(i, list.lastPick); k++) e.target.checked ? picked.add(rows[k].id) : picked.delete(rows[k].id);
        else e.target.checked ? picked.add(d.id) : picked.delete(d.id);
        list.lastPick = i; wholeFilter = false;
        if (e.shiftKey) draw(); else drawBar();
      } });
      const tag = d.tag === "confirmed" ? h("span", { class: "badge good" }, "Confirmed") : d.tag === "retagged" ? h("span", { class: "badge good", title: `BirdNET said ${d.fix?.from_com || d.raw_com}` }, "Changed") : null;
      const stop = (fn) => doing((e) => { e.stopPropagation(); return fn(); });
      return h("div", { class: "det" + (i === now ? " now" : "") }, h("div", { class: "line", onclick: () => { now = now === i ? -1 : i; draw(); } }, box, pic(d.sci, d.com), h("div", { style: "min-width:0" }, h("b", { style: "display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" }, d.com), h("span", { class: "phone small dim" }, `${shortDate(d.date)}, ${fmtTime(d.time)}${App.boot.nodes.length > 1 ? " · " + node(d.node_id).name : ""}`), tag), h("span", { class: "conf" }, pct(d.conf)), h("span", { class: "small muted num c5" }, `${shortDate(d.date)}, ${fmtTime(d.time)}`), h("span", { class: "c6" }, App.boot.nodes.length > 1 ? nodeTag(d.node_id) : null),
        h("div", { class: "acts" }, playBtn(d.id), ...(d.status === "removed" ? [btn("Bring back", stop(() => act.undo(d)), "sm", "undo")] : [d.tag !== "confirmed" && iconBtn("check", "It's right (C)", stop(() => act.confirm([d.id]))), iconBtn("tag", "Change the bird (R)", stop(() => act.retag(d))), iconBtn("x", "Declassify (X)", stop(() => act.remove(d))), d.fix && iconBtn("undo", "Undo the correction", stop(() => act.undo(d)))]))), i === now ? more(d) : null);
    }) : [empty(mode === "removed" ? "Nothing has been declassified." : "No detections match.")]));
    const pages = Math.ceil(total / 50);
    put(foot, ...(pages > 1 ? [btn("", () => load(st.page - 1), "icon sm" + (st.page ? "" : " hide"), "left"), h("span", { class: "small muted" }, `${(st.page * 50 + 1).toLocaleString()} to ${Math.min(total, st.page * 50 + 50).toLocaleString()} of ${total.toLocaleString()}`), btn("", () => load(st.page + 1), "icon sm" + (st.page + 1 < pages ? "" : " hide"), "right")] : []));
    drawBar();
  }
  async function load(page, stay) {
    try {
      st.page = page;
      const d = await ask("detections", { ...st });
      ({ rows, total } = d);
      if (!rows.length && page) return load(0);
      if (!stay) { now = -1; picked.clear(); }
      now = Math.min(now, rows.length - 1);
      draw();
    } catch (e) { oops(e); }
  }
  const keys = (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey || document.querySelector("dialog[open]") || /^(INPUT|SELECT|TEXTAREA|AUDIO)$/.test(e.target.tagName) && e.target.type !== "checkbox") return;
    const d = rows[now], k = e.key.toLowerCase();
    if (k === "j" || k === "k") { now = Math.max(0, Math.min(rows.length - 1, now + (k === "j" ? 1 : -1))); draw(); list.children[now]?.scrollIntoView({ block: "center" }); } else if (!d) return;
    else if (k === "p") list.children[now].querySelector(".acts button").click();
    else if (mode === "removed") return;
    else if (k === "c") act.confirm([d.id]).catch(oops);
    else if (k === "r") act.retag(d).catch(oops);
    else if (k === "x") act.remove(d).catch(oops);
    else return;
    e.preventDefault();
  };
  document.addEventListener("keydown", keys);
  load(st.page || 0);
  return { steady: true, leave: () => document.removeEventListener("keydown", keys) };
}
const STATE = { pending: "Waiting to be written", applied: "Written to the node", local: "In Roost only", undo: "Waiting to be undone on the node", undone: "Undone" };
function reviewChanges(box) {
  api("corrections").then((rows) => {
    const waiting = rows.filter((r) => r.state === "pending" || r.state === "undo").length;
    box.append(h("div", { class: "row" }, h("p", { class: "muted grow" }, "Everything you changed, newest first. Over SSH it is written to the node a few seconds later, or when the node is back. Undo goes there too."), waiting ? btn(`Write ${plural(waiting, "change")}`, doing(() => pushAll()), "main", "pen") : null));
    if (!rows.length) return box.append(empty("No corrections yet."));
    const what = (r) => (r.action === "retag" ? `${r.from_com} → ${r.to_com}` : r.action === "remove" ? `${r.from_com} declassified (${(App.boot.settings.removed_reasons[r.reason] || "no reason").toLowerCase()})` : `${r.from_com} confirmed`);
    box.append(h("section", { class: "card" }, h("div", { class: "scroll" }, h("table", {}, h("thead", {}, h("tr", {}, ["Correction", "Detection", "Node", "When", "Status", ""].map((x) => h("th", {}, x)))), h("tbody", {}, rows.map((r) => h("tr", {}, h("td", {}, what(r), r.source !== "hand" ? h("span", { class: "badge", style: "margin-left:8px" }, "Rule") : null), h("td", { class: "small muted num" }, r.date ? `${fmtDate(r.date)}, ${fmtTime(r.time)}` : "–"), h("td", {}, nodeTag(r.node_id)), h("td", { class: "small muted" }, ago(r.created)),
      h("td", {}, h("span", { class: "badge" + (r.state === "applied" ? " good" : r.error || r.state === "pending" ? " warn" : "") }, STATE[r.state]), r.error && h("div", { class: "small", style: "color:var(--warn);max-width:46ch" }, r.error)), h("td", {}, ["undone", "undo"].includes(r.state) ? null : iconBtn("undo", "Undo", doing(async () => { await api("undo", { ids: [r.id] }); await App.refresh(); })))))))))); 
  }).catch(oops);
}
function reviewRules(box) {
  const list = h("div", { class: "stack" });
  box.append(h("div", { class: "row" }, h("p", { class: "muted grow", style: "max-width:75ch" }, "For a mix-up that keeps happening, like a squeaky gate that is always heard as an owl. A rule corrects what is here now and everything a sync brings later. Detections you corrected or confirmed by hand are left alone."), btn("New rule", () => ruleDialog(), "main", "plus")), list);
  api("rules").then((rows) => list.append(...(rows.length ? rows.map((r) => h("section", { class: "card" }, h("div", { class: "row" }, h("div", { class: "grow" }, h("h2", {}, `${r.com}${r.below ? ` below ${pct(r.below)}` : ""}${r.node_id ? ` at ${node(r.node_id).name}` : ""} → ${r.action === "retag" ? r.to_com : `declassify (${(App.boot.settings.removed_reasons[r.reason] || "").toLowerCase()})`}`), h("p", { class: "small dim" }, `Corrected ${plural(r.used, "detection")} so far`)), btn("Delete", async () => {
    const undo = h("input", { type: "checkbox" });
    if (await confirmBox("Delete this rule?", h("label", { class: "check" }, undo, `Also undo the ${plural(r.used, "correction")} it made`), "Delete", "bad")) { await api("rules/delete", { id: r.id, undo: undo.checked }).catch(oops); App.refresh(); }
  }, "sm bad"))))  : [empty("No rules yet.")]))).catch(oops);
}
function ruleDialog() {
  const r = { action: "remove", reason: "noise" }, count = h("p", { class: "muted" }, "Choose a bird.");
  const look = async () => { count.textContent = r.sci ? `Would correct ${plural((await api("rules/preview", r)).count, "detection")} now.` : "Choose a bird."; };
  const pick = (k1, k2, title, label) => { const b = btn(label, async () => { const s = await pickSpecies(title); if (s) { r[k1] = s.sci; r[k2] = s.com; put(b, s.com); look().catch(oops); } }); return b; };
  const to = field("It is really", pick("to_sci", "to_com", "What is it really?", "Choose a bird")), why = field("Reason", choose("noise", Object.entries(App.boot.settings.removed_reasons), { onchange: (e) => { r.reason = e.target.value; } }));
  to.classList.add("hide");
  dialog("New rule", h("div", { class: "stack" }, h("div", { class: "fields" }, field("When BirdNET says", pick("sci", "com", "Which bird is the mix-up?", "Choose a bird")), field("At node", choose("", [["", "Any node"], ...App.boot.nodes.map((n) => [n.id, n.name])], { onchange: (e) => { r.node_id = +e.target.value || null; look().catch(oops); } })),
    field("With confidence", choose("", [["", "Any"], ["0.75", "Below 75%"], ["0.8", "Below 80%"], ["0.85", "Below 85%"], ["0.9", "Below 90%"], ["0.95", "Below 95%"]], { onchange: (e) => { r.below = +e.target.value || null; look().catch(oops); } })), field("Then", choose("remove", [["remove", "Declassify it"], ["retag", "Change it to another bird"]], { onchange: (e) => { r.action = e.target.value; to.classList.toggle("hide", r.action !== "retag"); why.classList.toggle("hide", r.action === "retag"); } })), to, why), count),
  [["Cancel", () => {}], ["Save rule", async () => { const x = await api("rules", r); toast(`Rule saved: ${plural(x.count, "detection")} corrected`); await App.refresh(); }, "main"]]);
}

// ------------------------------------------------------------------ trends, explore
Pages.trends = (view) => {
  view.append(head("Trends", "How the site changes: through the day, the seasons and the years."), widgetGrid(["timeline", 6], ["species_time", 6], ["movers", 6], ["dayhour", 6], ["seasonality", 12], ["phenology", 12], ["dawn", 6], ["diversity", 6], ["accumulation", 6], ["years", 6], ["calendar", 12], ["records", 6], ["onthisday", 6]));
};
const exploreState = { birds: [], metric: "n", bucket: "week", split: "", view: "line" };
Pages.explore = (view) => {
  const st = exploreState, birds = h("div", { class: "row" }), c = card({ title: "Result", cls: "w12", fixed: true });
  const run = () => {
    put(birds, st.birds.map((b, i) => h("span", { class: "chip", "aria-pressed": "true" }, b.com, h("button", { type: "button", class: "bird-link", "aria-label": `Leave out ${b.com}`, onclick: () => { st.birds.splice(i, 1); run(); } }, "×"))), st.birds.length < 8 ? btn(st.birds.length ? "Add a bird" : "Choose birds", async () => { const s = await pickSpecies("Which bird?"); if (s && !st.birds.some((b) => b.sci === s.sci)) { st.birds.push({ sci: s.sci, com: s.com }); run(); } }, "sm", "plus") : null, !st.birds.length && h("span", { class: "small dim" }, "All birds together"));
    c.setSub(`${METRICS.find(([k]) => k === st.metric)[1]}. Gaps are times when no node was listening.`);
    fill(c, askExplore(st), (b, d) => exploreChart(b, d, st, null, 360), (d) => exploreTable(d, st));
  };
  const sel = (k, opts, title) => field(title, choose(st[k], opts, { onchange: (e) => { st[k] = e.target.value; run(); } }));
  view.append(head("Explore", "Ask your own question of the history. The period, nodes and confidence at the top apply.",
    btn("Put on the dashboard", doing(async () => { const f = App.filter; await pinTo({ w: "own", size: 6, o: { ...structuredClone(st), ...(f.period !== "custom" ? { period: f.period } : {}) } }); }), "", "plus"),
    h("a", { class: "btn", href: "/api/export.csv?" + params(App.scope()), download: "" }, icon("save"), "Export detections")),
    h("section", { class: "card" }, birds, h("div", { class: "fields" }, sel("metric", METRICS, "Measure"), sel("bucket", ALONG, "Along"), sel("split", SPLITS, "Split"), sel("view", Object.entries(WIDGETS.own.views), "Shown as"))), h("div", { class: "grid" }, c));
  run();
};

// ------------------------------------------------------------------ forecast
Pages.forecast = (view) => {
  view.append(head("Forecast", "The next two weeks, worked out from this site's own history, and from what is moving around you."), widgetGrid(["coming", 6], ["close", 6], ["outlook", 12]));
  const grid = h("div", { class: "grid" }), c = card({ title: "Chance of hearing each bird", cls: "w8" }), back = card({ title: "Expected back", sub: "Birds with an arrival around now in earlier years", cls: "w4" }), could = card({ title: "Not on your list yet", sub: "Often reported in the state, never heard here", cls: "w4" }), test = card({ title: "How good is this?", sub: "Tested on days that already happened", cls: "w8" });
  view.append(grid);
  grid.append(c, back, test, could);
  const data = ask("forecast");
  fill(c, data, (b, d) => {
    if (d.need) return b.append(empty(`Needs ${plural(d.need, "more listening day")} of history.`));
    c.setSub(`From ${plural(d.history, "listening day")}${d.years > 1 ? ` over ${d.years} calendar years` : ". Seasons come in once there is an earlier year"}`);
    Charts.heat(b, { rows: d.rows.slice(0, 32).map((r) => ({ name: r.com, cells: r.p, onPick: goBird(r.sci) })), cols: d.dates, fmtCol: (x) => fmtDate(x, { weekday: "short", day: "numeric" }), tipCol: xLong("day"), fmt: (v) => `${pct(v)} chance`, need: 48, cell: 21, low: "unlikely", high: "certain" });
  }, (d) => ({ cols: ["Bird", "This week", "Last heard", ...(d.dates || []).map(shortDate)], rows: (d.rows || []).map((r) => [r.com, pct(r.week), fmtDate(r.last), ...r.p.map(pct)]) }));
  fill(back, ask("arrivals"), (b, d) => b.append(d.length ? h("div", { class: "list" }, d.map((r) => h("div", { class: "item" }, pic(r.sci, r.com), h("div", { class: "grow" }, birdLink(r.sci, r.com), h("span", { class: "small dim" }, `came on ${fmtDate(r.before)}`)), h("span", { class: "small muted" }, r.in < 0 ? "due" : r.in ? `in ${r.in} days` : "today")))) : empty("No arrivals known for the next six weeks. This needs a spring or autumn from an earlier year.")));
  fill(could, ask("missing"), (b, d) => b.append(!d.state ? empty("Set your state in Settings to see this.") : h("div", { class: "list" }, d.rows.slice(0, 10).map((r) => h("div", { class: "item" }, pic(r.sci, r.com), h("div", { class: "grow" }, h("b", {}, r.com), h("span", { class: "small dim" }, r.family)))), h("p", { class: "small dim", style: "margin-top:8px" }, `By iNaturalist records in ${d.state}. Water birds may need water nearby.`))));
  fill(test, data, (b, d) => {
    const k = d.check;
    if (!k) return b.append(empty("Needs three weeks of history to test itself."));
    const better = Math.round(100 * (1 - k.brier / k.plain));
    b.append(h("p", { class: "muted", style: "margin-bottom:10px" }, better > 2 ? `Three days ahead, over the last ${k.days} days, its error was ${better}% smaller than simply using each bird's all-time average.` : `Three days ahead, over the last ${k.days} days, it did no better than each bird's all-time average. Treat it as a rough guide for now.`), h("h3", { style: "margin-bottom:6px" }, "When it said… the bird was heard"),
      tableOf(["Said", "Was heard", "Cases"], k.bins.map((x) => [pct(x.said), pct(x.was), x.n])));
  });
};

// ------------------------------------------------------------------ rare birds
Pages.rare = (view) => {
  const list = card({ title: "Ranking", cls: "w12" }), plot = card({ title: "Rarity against evidence", sub: "Top right: finds. Top left: listen before you count them.", cls: "w8" }), how = card({ title: "How the scores work", cls: "w4" });
  view.append(head("Rare birds", "How unusual each bird is, and how well the detections back it up."), h("div", { class: "grid" }, plot, how, list));
  const data = ask("rarity", { period: "all" });
  const color = (r) => (r.rarity < 40 ? Charts.SERIES[0] : r.evidence >= 60 ? Charts.SERIES[2] : Charts.SERIES[1]);
  fill(plot, data, (b, d) => {
    if (!d.rows.length) return b.append(empty("Nothing was heard in this period."));
    b.append(h("div", { class: "legend" }, [["Everyday or uncommon", 0], ["Looks like a real find", 2], ["Listen first", 1]].map(([t, i]) => h("span", {}, h("i", { class: "dot", style: `background:${Charts.SERIES[i]}` }), t))));
    Charts.scatter(b, { points: d.rows.map((r) => ({ x: r.evidence, y: r.rarity, name: r.com, color: color(r), named: r.rarity >= 40, onPick: goBird(r.sci), tip: [{ name: "Rarity", value: `${r.rarity} (${r.tier.toLowerCase()})` }, { name: "Evidence", value: r.evidence }, { name: "Detections", value: r.n.toLocaleString() }, { name: r.verdict }] })), xName: "Evidence", yName: "Rarity" });
  }, (d) => ({ cols: ["Bird", "Rarity", "Evidence", "Detections", "Verdict"], rows: d.rows.map((r) => [r.com, r.rarity, r.evidence, r.n, r.verdict]) }));
  fill(how, data, (b, d) => b.append(h("div", { class: "stack small muted" }, h("p", {}, h("b", {}, "Rarity"), ` compares the bird with others by ${d.basis}, how few days it was heard here, its ABA code, and the time of year if you fetched area history.`), h("p", {}, h("b", {}, "Evidence"), " looks at the best confidence, the number of detections and days, whether two nodes heard it, and whether others near you reported it lately (Around you). Confirming a bird sets it to 100."), h("p", {}, "BirdNET always names its best guess, so a bird that shouldn't be here is more often a mix-up than a find. That's why there are two numbers."),
    h("div", { class: "row" }, h("a", { class: "btn sm", href: "#/review" }, "Review the doubtful ones"), h("a", { class: "btn sm", href: "#/history/area" }, "Get area history")))));
  fill(list, data, (b, d) => b.append(...d.rows.slice(0, 40).map((r) => h("div", { class: "rare" }, pic(r.sci, r.com, "m"), h("div", { style: "min-width:0" }, birdLink(r.sci, r.com), h("div", { class: "small dim" }, `${plural(r.n, "detection")} · best ${pct(r.best)} · last ${shortDate(r.last)}`)), h("div", {}, h("div", { class: "small" }, `Rarity ${r.rarity}`), h("div", { class: "meter" }, h("i", { style: `width:${r.rarity}%;background:${color(r)}` }))), h("div", {}, h("div", { class: "small" }, `Evidence ${r.evidence}`), h("div", { class: "meter" }, h("i", { style: `width:${r.evidence}%;background:var(--ink-3)` }))), h("div", { class: "small muted" }, h("b", { style: "display:block;color:var(--ink)" }, r.verdict), [...r.reasons.slice(0, 2), ...r.doubts.slice(0, 1)].join(" · "))))));
};

// ------------------------------------------------------------------ history: twin days and the area
let areaBird = null, areaKm = 25, twinDay = "";
Pages.history = (view, tab) => {
  tab = tab || "twins";
  const box = h("div", { class: "stack", style: "gap:18px" });
  view.append(head("History"), tabs(tab, [["twins", "Twin days"], ["area", "The area through the years"], ["day", "On this day"]], "#/history/"), box);
  if (tab === "day") return void box.append(widgetGrid(["onthisday", 12]));
  if (tab === "area") return areaPage(box);
  const out = h("div", { class: "grid" }), season = h("input", { type: "checkbox", onchange: () => run() }), when = h("input", { type: "date", value: twinDay, max: Charts.isoDay(new Date()), "aria-label": "Day", onchange: () => { twinDay = when.value; run(); } });
  const run = async () => {
    try {
      const d = await ask("twins", { date: when.value, season: season.checked ? 1 : "" });
      if (!when.value) when.value = d.date;
      const mine = card({ key: "The day itself", title: fmtDate(d.date, { weekday: "long", day: "numeric", month: "long", year: "numeric" }), sub: `${d.species.length} species`, cls: "w4" }), list = card({ title: "Its twins", sub: "The days with the most similar birds, and how much of each. The week around it is left out.", cls: "w8" }), line = card({ title: "Likeness through time", sub: "The closest day of each month, 100% would be the same day", cls: "w12" });
      mine.show((b) => Charts.bars(b, d.species.slice(0, 14).map((s) => ({ name: s.com, value: s.n, onPick: goBird(s.sci) }))));
      list.show((b) => b.append(...(d.twins.length ? d.twins.map((t) => h("div", { class: "item", style: "align-items:start" }, h("b", { class: "num", style: "font-size:19px;min-width:54px" }, pct(t.score)), h("div", { class: "grow" }, h("button", { type: "button", class: "bird-link", onclick: () => goDay(t.date) }, fmtDate(t.date, { weekday: "short", day: "numeric", month: "long", year: "numeric" })), h("p", { class: "small muted", style: "white-space:normal" }, `${t.both} of ${t.species} species the same.`, t.only_then.length ? ` Only then: ${t.only_then.slice(0, 4).join(", ")}.` : "", t.only_now.length ? ` Only now: ${t.only_now.slice(0, 4).join(", ")}.` : ""), t.next.length ? h("p", { class: "small dim", style: "white-space:normal" }, `New in the week after it: ${t.next.map((n) => n.com).join(", ")}.`) : null))) : [empty("No other day to compare with yet.")])));
      line.show((b) => Charts.lines(b, { x: d.months.map((m) => m[0]), series: [{ name: "Closest day", y: d.months.map((m) => m[1] * 100) }], fmtX: xName("month"), fmtTip: xLong("month"), fmtY: (v) => `${Math.round(v)}%`, area: true, height: 170 }), () => ({ cols: ["Month", "Likeness"], rows: d.months.map((m) => [xLong("month")(m[0]), pct(m[1])]) }));
      put(out, mine, list, line);
    } catch (e) { put(out, h("div", { class: "w12" }, empty(e.message))); }
  };
  box.append(h("p", { class: "muted", style: "max-width:75ch" }, "Pick a day and find its twins: the days in your own history when the same birds were around. What came in the week after a twin is a hint of what may come next."), h("div", { class: "row" }, when, h("label", { class: "check" }, season, "Only the same time of year")), out);
  run();
};
function areaPage(box) {
  const out = h("div", { class: "grid" });
  const pick = btn(areaBird?.com || "Choose a bird", async () => { const s = await pickSpecies("Which bird?"); if (s) { areaBird = s; put(pick, s.com); run(); } }, "", "bird");
  const km = choose(areaKm, [[10, "Within 10 km"], [25, "Within 25 km"], [50, "Within 50 km"], [100, "Within 100 km"]], { "aria-label": "Distance", onchange: (e) => { areaKm = +e.target.value; run(); } });
  const get = doing(async () => { show(await api("area", { sci: areaBird.sci, km: areaKm })); await App.refresh(false); });
  const show = (d) => {
    if (!d.saved) return put(out, h("section", { class: "card w12" }, h("p", {}, `Not fetched yet for ${areaBird.com}.`), h("p", { class: "small muted" }, "This asks GBIF, the public archive of bird records (eBird's included), once. Only a rough box around your nodes is sent, not their location. The answer is kept for offline use."), h("div", {}, btn("Get it from GBIF", get, "main", "save"))));
    const y = card({ key: "The bird in the area", title: `${areaBird.com} in the area`, cls: "w8" }), m = card({ title: "Its calendar in the area", sub: "Per 10,000 bird reports, by month", cls: "w4" }), n = card({ title: "Reports per year", sub: "The raw numbers. They mostly show how many people were reporting.", cls: "w12" }), t = d.trend;
    y.setSub("Per 10,000 reports of any bird, so that more birders don't look like more birds. Years with under 200 reports are left out.");
    y.show((b) => { if (t) b.append(h("p", { class: "muted", style: "margin-bottom:8px" }, t.clear ? `${t.percent > 0 ? "Up" : "Down"} about ${Math.abs(t.percent).toFixed(1)}% a year from ${t.from} to ${t.to}.` : `No clear change from ${t.from} to ${t.to}.`)); d.years.some((r) => r.per10k !== null) ? Charts.lines(b, { x: d.years.map((r) => r.year), series: [{ name: "Per 10,000 reports", y: d.years.map((r) => r.per10k) }], height: 240 }) : b.append(empty("Too few reports in this area. Try a larger distance.")); }, () => ({ cols: ["Year", "Reports", "All birds", "Per 10,000"], rows: d.years.map((r) => [String(r.year), r.n, r.all, r.per10k]) }));
    m.show((b) => Charts.columns(b, { x: MONTHS, series: [{ name: "Per 10,000 reports", y: d.months }], height: 200, need: 30 }));
    n.show((b) => Charts.columns(b, { x: d.years.map((r) => r.year), series: [{ name: "Reports", y: d.years.map((r) => r.n) }], height: 160 }));
    put(out, y, m, n, h("p", { class: "small dim w12" }, `${d.count.toLocaleString()} records within about ${d.km} km, from GBIF.org on ${new Date(d.fetched * 1000).toLocaleDateString()}.`));
  };
  const run = () => (areaBird ? ask("area", { sci: areaBird.sci, km: areaKm }).then(show).catch(oops) : put(out, ));
  box.append(h("div", { class: "row" }, pick, km, h("span", { class: "grow" }), btn("Fetch for all my birds", doing(async () => { if (await confirmBox("Fetch area history for every bird?", "A few small requests per species to GBIF, a couple of minutes in all. It sharpens the rarity scores and the forecast, and everything is there offline afterwards. Only a rough box around your nodes is sent.", "Fetch")) { await api("area", { all: true, km: areaKm }); App.poll(300); } }), "", "save")), out);
  run();
  return { steady: true };
}

// ------------------------------------------------------------------ nodes
function nodeForm(n, done, cancel) {
  const v = { ...n }, isFile = () => v.kind === "file";
  const inp = (k, o = {}) => text(v[k], { oninput: (e) => { v[k] = e.target.value; }, ...o });
  const secret = (k) => inp(k, { type: "password", autocomplete: "new-password", placeholder: n["has_" + k] ? "Saved. Leave empty to keep it" : "" });
  const web = h("div", { class: "stack" }, h("datalist", { id: "addresses" }, ["birdnetpi.local", "birdframe.local"].map((x) => h("option", { value: x }))), h("div", { class: "fields" }, field("Address", inp("url", { placeholder: "birdnetpi.local", list: "addresses" }), "The name or IP address you open BirdNET-Pi with"), field("BirdNET-Pi password", secret("web_password"), "Only if you set one in BirdNET-Pi's settings")),
    h("details", { open: !!n.ssh_user || !n.id }, h("summary", {}, "SSH login, for changing the database"), h("p", { class: "small muted", style: "margin-bottom:10px" }, "Recommended. Reading works without it, but with it corrections are exact and can be undone, a sync only transfers the period you choose, and offloading can free up the Pi. It's the user name and password you set when you made the Pi's SD card."), h("div", { class: "fields" }, field("User name", inp("ssh_user", { autocomplete: "off" })), field("Password", secret("ssh_password")), field("Or a key file", inp("ssh_key", { placeholder: "~/.ssh/id_ed25519" })), field("Port", inp("ssh_port", { type: "number", value: n.ssh_port || 22 })))),
    h("details", {}, h("summary", {}, "Database somewhere else"), field("Path of birds.db", inp("db_path", { placeholder: "/scripts/birds.db" }), "On the web server, or with SSH a full path like /home/me/BirdNET-Pi/scripts/birds.db. Leave empty for BirdNET-Pi's usual place.")));
  const file = h("div", { class: "fields" }, field("Path of birds.db", inp("db_path", { placeholder: "C:\\Users\\me\\birds.db" }), "On this computer or a shared folder. Corrections are written to this file."), field("Folder with the clips", inp("clips_path"), "The one that has By_Date in it. Optional."));
  const swap = () => { web.classList.toggle("hide", isFile()); file.classList.toggle("hide", !isFile()); };
  swap();
  const result = h("div", { class: "stack", style: "gap:6px" });
  const save = async (test) => {
    const id = (await api("nodes", { ...v, id: n.id })).id;
    n.id = v.id = id;
    App.boot = await api("boot"); App.frame();
    if (test) {
      put(result, h("p", { class: "muted" }, "Trying the connection…"));
      const r = await api("nodes/test", { id });
      put(result, ...r.steps.map((s) => h("div", { class: "row", style: "align-items:start;flex-wrap:nowrap" }, h("span", { class: "badge " + (s.ok ? "good" : "bad") }, s.ok ? "Works" : "Problem"), h("span", {}, h("b", {}, s.name + ": "), s.text))), r.steps.some((s) => s.ok) ? h("div", { class: "row" }, btn("Sync now", () => { done?.(); syncDialog([id]); }, "main", "sync"), h("span", { class: "small muted" }, "Tip: choose “All time” the first time, so trends have something to go on.")) : null);
    } else done?.();
  };
  return h("div", { class: "stack" }, h("div", { class: "fields" }, field("Name", inp("name", { placeholder: "Front yard" }), "Shown as the tag on its detections"), field("Kind", choose(v.kind, [["pi", "A BirdNET-Pi on the network"], ["file", "A birds.db file"]], { onchange: (e) => { v.kind = e.target.value; swap(); } }))), web, file,
    h("details", {}, h("summary", {}, "Location and clock"), h("div", { class: "fields" }, field("Latitude", inp("lat", { inputmode: "decimal" }), "Filled in from the detections by itself"), field("Longitude", inp("lon", { inputmode: "decimal" })), field("Clock correction, seconds", inp("clock_offset", { type: "number", value: n.clock_offset || 0 }), "If this node's clock runs behind the others, a positive number. Only used to match calls between nodes."))),
    h("label", { class: "check" }, h("input", { type: "checkbox", checked: v.enabled !== 0, onchange: (e) => { v.enabled = e.target.checked ? 1 : 0; } }), "Include it in Sync all"), result,
    h("div", { class: "row" }, btn("Save and test", doing(() => save(true)), "main"), btn("Save", doing(() => save(false))), cancel && btn("Cancel", cancel, "ghost")));
}
Pages.nodes = (view) => {
  const form = (n) => { const d = dialog(n.id ? n.name : "Add a node", nodeForm(n, () => { d.close(); App.refresh(); }, () => d.close())); d.style.width = "min(760px, calc(100vw - 24px))"; d.addEventListener("close", () => App.refresh()); };
  view.append(head("Nodes", "Each BirdNET-Pi on the property. Their detections are unified, and tagged with the node they came from.", btn("Add a node", () => form({ kind: "pi", enabled: 1, name: "" }), "main", "plus")));
  const cards = h("div", { class: "grid" });
  for (const n of App.boot.nodes) cards.append(h("section", { class: "card " + (App.boot.nodes.length > 2 ? "w4" : "w6") }, h("div", { class: "row" }, h("i", { class: "dot", style: `background:${nodeColor(n.id)};width:12px;height:12px` }), h("h2", { class: "grow" }, n.name), h("span", { class: "badge " + (n.last_error ? "bad" : n.last_sync ? "good" : "") }, n.last_error ? "Can't sync" : n.last_sync ? `Synced ${ago(n.last_sync)}` : "Not synced yet")),
    n.last_error && h("p", { class: "small", style: "color:var(--bad)" }, n.last_error),
    h("div", { class: "small muted stack", style: "gap:3px" }, h("span", {}, n.kind === "file" ? n.db_path : n.url.replace("http://", ""), n.can_ssh ? " · SSH as " + n.ssh_user : n.kind === "pi" ? " · read over the web, no SSH login" : ""), h("span", {}, n.rows ? `${n.rows.toLocaleString()} detections here, ${fmtDate(n.first)} to ${fmtDate(n.last)}` : "No detections here yet"), n.info.disk && h("span", {}, `${bytes(n.info.disk.free)} free of ${bytes(n.info.disk.total)} on the node`), n.waiting ? h("span", { style: "color:var(--warn)" }, `${plural(n.waiting, "correction")} waiting to be written`) : null),
    h("div", { class: "row" }, btn("Sync", () => syncDialog([n.id]), "sm main", "sync"), btn("Only this node", () => { App.filter.nodes = [n.id]; localStorage.setItem("roost-filter", JSON.stringify(App.filter)); location.hash = "#/"; }, "sm"), n.waiting ? btn("Write changes", doing(() => pushAll([n.id])), "sm", "pen") : null, btn("Edit", () => form(n), "sm"), n.kind === "pi" && h("a", { class: "btn sm ghost", href: n.url, target: "_blank", rel: "noreferrer" }, "Open BirdNET-Pi"),
      btn("Remove", async () => { if (await confirmBox(`Remove ${n.name}?`, `Its ${n.rows.toLocaleString()} detections and your corrections to them are deleted from Roost. The node itself isn't touched, and saved clips stay in the archive folder.`, "Remove", "bad")) { await api("nodes/delete", { id: n.id }).catch(oops); App.refresh(); } }, "sm ghost bad"))));
  view.append(cards);
  if (!App.boot.nodes.length) return;
  view.append(widgetGrid(["nodes", 6], ["timeline", 6, { by: "node" }]));
  const grid = h("div", { class: "grid" }), up = card({ title: "Was it listening?", sub: "Detections per day over the last year. A day without any usually means the node was off or its microphone had trouble.", cls: "w12" }), log = card({ title: "Latest syncs", cls: "w12" });
  grid.append(up, log);
  view.append(grid);
  fill(up, ask("health"), (b, d) => { for (const n of d) { b.append(h("div", { class: "row", style: "margin:10px 0 2px" }, nodeTag(n.node), h("span", { class: "small dim" }, n.gaps.length ? `${plural(n.gaps.length, "silent stretch", "silent stretches")}, the latest ${shortDate(n.gaps[0][0])}${n.gaps[0][2] > 1 ? ` to ${shortDate(n.gaps[0][1])}` : ""}` : n.days.length ? "no silent days" : "nothing yet"))); if (n.days.length) Charts.columns(b, { x: n.days.map((x) => x[0]), series: [{ name: "Detections", y: n.days.map((x) => x[1]), color: nodeColor(n.node) }], height: 90, fmtX: shortDate, fmtTip: xLong("day"), need: 64 }); } });
  fill(log, api("synclog"), (b, d) => b.append(d.length ? tableOf(["Node", "When", "Period", "New", "Removed", "How", "Note"], d.slice(0, 15).map((r) => [node(r.node_id).name, ago(r.at), `${r.start.startsWith("0000") ? "the beginning" : fmtDate(r.start)} to ${fmtDate(r.stop)}`, r.added, r.gone, { web: "Web", ssh: "SSH", file: "File" }[r.via], r.note])) : empty("No sync yet.")));
};

// ------------------------------------------------------------------ archive
Pages.offload = (view) => {
  const nodes = App.boot.nodes, day = (back) => Charts.isoDay(new Date(Date.now() - back * 864e5));
  const a = h("input", { type: "date", value: nodes[0].first || day(90), max: day(1) }), z = h("input", { type: "date", value: day(30), max: day(1) }), specs = h("input", { type: "checkbox" });
  const first = () => nodes.find((n) => n.id === +who.value)?.first || day(365), quick = (t, f, to) => btn(t, () => { a.value = f(); z.value = to; }, "sm ghost");
  const who = choose(nodes[0].id, nodes.map((n) => [n.id, n.name]), { onchange: () => { a.value = first(); } });
  const list = h("div", { class: "list" }), size = h("p", { class: "small dim" }), body = () => ({ node: +who.value, from: a.value, to: z.value, spectrograms: specs.checked });
  view.append(head("Archive", "Move older days from a node to this computer. The node keeps what isn't archived; what is archived lives here."),
    h("section", { class: "card" }, h("div", { class: "fields" }, field("Node", who), field("First day", a), field("Last day", z)),
      h("div", { class: "row" }, quick("Older than 30 days", first, day(30)), quick("Older than 90 days", first, day(90)), quick("Everything up to yesterday", first, day(1))),
      h("label", { class: "check" }, specs, "Save the spectrogram pictures too"),
      h("div", { class: "row" }, btn("Archive and clear the node", doing(() => archiveDialog(body())), "main", "box"), btn("Only save a copy", doing(async () => { await api("archive", body()); App.poll(300); }), "", "save")),
      h("ol", { class: "small muted steps" }, h("li", {}, "The records and sound clips of these days are copied here."), h("li", {}, "Every record is compared, and every clip by its checksum. If anything differs, nothing is cleared."), h("li", {}, "Only then they are cleared from the node. Clips you protected in BirdNET-Pi stay there, and so does today.")), size),
    h("section", { class: "card" }, h("h2", {}, "Archived so far"), list));
  api("storage").then((s) => { size.textContent = `Archives are kept in ${App.boot.archive_dir} (${bytes(s.archive)} so far). You can change the folder in Settings.`; }).catch(() => {});
  api("archives").then((rows) => list.append(...(rows.length ? rows.map((r) => h("div", { class: "item" }, h("div", { class: "grow wrap" }, h("b", {}, `${node(r.node_id).name}: ${fmtDate(r.start)} to ${fmtDate(r.stop)}`), h("div", { class: "small muted" }, `${plural(r.rows, "detection")}, ${plural(r.clips, "clip")}, ${bytes(r.bytes)}${r.missing ? `. ${r.missing.toLocaleString()} had no clip any more` : ""}`), h("div", { class: "small dim", style: "overflow-wrap:anywhere" }, r.path)),
    h("span", { class: "badge " + (r.state === "cleared" ? "good" : "") }, r.state !== "cleared" ? `Copy only, ${ago(r.created)}` : r.cleared === "clips" ? "Clips cleared, records still on the node" : `Checked and cleared ${ago(r.cleared_at)}`),
    r.state === "cleared" && r.cleared !== "clips" ? null : btn("Clear the node", doing(() => archiveDialog({ node: r.node_id, from: r.start, to: r.stop })), "sm"))) : [empty("Nothing yet.")]))).catch(oops);
};
async function archiveDialog(b) {
  const p = await api("archive/plan", b);
  if (!p.ssh) { dialog(`Clearing ${p.node}`, h("p", { class: "muted" }, "Clearing the Pi needs its SSH login, so that every clip can be checked before it goes. Add the login under Nodes, Edit. You can save a copy without it.")); return; }
  if (p.start > p.stop || !p.rows) { toast(p.start > p.stop ? "Today stays on the node, because BirdNET is still writing it." : "There is nothing on the node in that period.", true); return; }
  const keep = h("input", { type: "checkbox" });
  const ok = await confirmBox(`Move ${plural(p.rows, "detection")} from ${p.node} to this computer?`, h("div", { class: "stack" }, h("p", {}, `${fmtDate(p.start)} to ${fmtDate(p.stop)}. They are copied and checked first, and cleared from the node only if everything is the same.`),
    h("p", { class: "muted" }, "After that this computer has the only copy, so back up the archive folder. BirdNET-Pi's own statistics lose these days, and it may announce old birds as new."),
    p.asks > 0 && h("p", { class: "small", style: "color:var(--warn)" }, `${plural(p.asks, "correction")} of this node aren't written yet. If they are from these days, those detections stay there.`),
    h("label", { class: "check" }, keep, "Clear only the sound clips, and leave the records in BirdNET-Pi")), "Archive and clear", "bad");
  if (ok) { await api("archive", { ...b, clear: true, records: !keep.checked }); App.poll(300); }
}

// ------------------------------------------------------------------ settings
Pages.settings = (view) => {
  const S = App.boot.settings, save = (k, f = (x) => x) => doing(async (e) => { const el = e.target; const r = await api("settings", { [k]: f(el.type === "checkbox" ? el.checked : el.value) }); App.boot.settings = r.settings; toast("Saved"); await App.refresh(false); });
  const box = (title, sub, ...kids) => h("section", { class: "card w6" }, h("div", {}, h("h2", {}, title), sub && h("p", { class: "small muted" }, sub)), kids);
  const tick = (k, name) => h("label", { class: "check" }, h("input", { type: "checkbox", checked: S[k], onchange: save(k) }), name);
  const gap = h("b", { class: "num" }, S.dedupe_seconds ? `${S.dedupe_seconds} s` : "off"), slide = h("input", { type: "range", min: "0", max: "120", step: "1", value: String(S.dedupe_seconds), "aria-label": "Seconds", oninput: () => { gap.textContent = +slide.value ? `${slide.value} s` : "off"; }, onchange: save("dedupe_seconds", Number) });
  const up = h("div", { class: "stack" });
  view.append(head("Settings"), h("div", { class: "grid" },
    box("Updates", null, up),
    box("The same bird on several nodes", "When two nodes hear the same species within this many seconds, it counts once in the unified picture. The most confident detection stands for it. Filtering by one node always shows all it heard.", h("div", { class: "row", style: "flex-wrap:nowrap" }, slide, gap), h("p", { class: "small dim" }, "BirdNET listens in 3-second pieces, so 10 to 20 seconds suits nodes in earshot of each other. 0 switches it off. If it merges too little, check the nodes' clocks.")),
    box("Syncing", null, h("div", { class: "fields" }, field("The Sync button brings", choose(S.sync_period, SYNCS.slice(0, 6), { onchange: save("sync_period") })), field("Sync by itself", choose(S.auto_sync, [[0, "Only when I press the button"], [15, "Every 15 minutes"], [60, "Every hour"], [360, "Every 6 hours"], [1440, "Once a day"]], { onchange: save("auto_sync", Number) }), "While Roost is running. Brings what is new since the last sync."),
      field("Deleted on the node", choose(S.on_deleted, [["mirror", "Delete it here too"], ["keep", "Keep it here"]], { onchange: save("on_deleted") }), "For single detections you delete in BirdNET-Pi. Archived ones, and a node that was wiped, never delete anything here."), field("Corrections", choose(S.push_mode, [["ssh", "Write straight away over SSH"], ["auto", "Write straight away, always"], ["ask", "Write when I say so"]], { onchange: save("push_mode") }), "The node is what counts for days that aren't archived. Without an SSH login, BirdNET-Pi can't take a correction back, so there they wait for your yes."))),
    box("This place", null, h("div", { class: "fields" }, field("Name", text(S.site_name, { onchange: save("site_name") })), field("State or province", choose(S.state, [["", App.boot.home_state && !S.state ? `From the nodes: ${App.boot.states[App.boot.home_state]}` : "From the nodes' location"], ...Object.entries(App.boot.states).sort((a, b) => a[1].localeCompare(b[1]))], { onchange: save("state") }), "Used by the rarity score")), tick("clock24", "24-hour clock")),
    box("Around you", "Which birds are heading your way, and what was heard and seen near you.", tick("nearby", "Look at BirdWeather and eBird twice a day while Roost is open"), h("p", { class: "small muted" }, S.has_ebird_key ? "Your eBird key is saved. " : "Sightings from eBird need your own free key. ", h("a", { href: "#/nearby" }, S.has_ebird_key ? "Change it under Around you" : "Add it under Around you")), h("div", { class: "fields" }, field("Distances in", choose(S.units, [["", "The usual here"], ["mi", "Miles"], ["km", "Kilometres"]], { onchange: save("units") })))),
    showBox(),
    box("Not birds", "BirdNET also hears these. They are left out of every page. One per line, as BirdNET names them.", (() => { const t = h("textarea", { rows: 7, "aria-label": "Names to leave out", onchange: save("ignore", (v) => v.split("\n").map((x) => x.trim()).filter(Boolean)) }); t.value = S.ignore.join("\n"); return t; })()),
    box("On this computer", null, h("p", { class: "small muted", id: "where" }, `Everything is in ${App.boot.data_dir}. Back up that folder to back up Roost. The nodes' passwords are in there too, readable by anyone who can open your files.`), field("Archive folder", text(S.archive_dir, { placeholder: App.boot.archive_dir, onchange: save("archive_dir", (v) => v.trim()) }), "Where archives go, for example an external drive. Move existing clips over yourself."), tick("online", "Get bird pictures from Wikipedia"), h("div", { class: "row" }, btn("Get all missing pictures now", doing(async () => { const r = await api("pictures", {}); toast(r.waiting ? `Getting ${plural(r.waiting, "picture")} in the background` : "All pictures are here"); App.poll(500); }), "sm"), h("a", { class: "btn sm", href: "/api/export.csv?period=all", download: "" }, "Export everything as CSV")))));
  const showUpdate = (u) => put(up, ...[h("p", {}, `Version ${u.version}`, u.newer ? h("span", { class: "badge good", style: "margin-left:8px" }, `${u.latest} is out`) : u.latest && !u.error ? h("span", { class: "badge", style: "margin-left:8px" }, "Up to date") : null), u.newer && u.notes && h("details", { open: true }, h("summary", {}, "What's new"), h("div", { class: "small muted", style: "white-space:pre-wrap" }, u.notes)),
    u.last?.result === "failed" && h("p", { class: "small", style: "color:var(--warn)" }, `The update to ${u.last.new} didn't work out, so the earlier version was put back.`), u.error && h("p", { class: "small", style: "color:var(--warn)" }, u.error),
    h("div", { class: "row" }, btn(u.newer ? `Update to ${u.latest}` : "Update from GitHub", doing(async () => { App.updating = true; await api("update/install", {}); App.poll(300); waitForRestart(u.version); }), "main", "sync"), btn("Check", doing(async () => showUpdate(await api("update/check", {}))), ""), u.can_undo && btn(`Back to ${u.last?.old || "the earlier version"}`, doing(async () => { if (await confirmBox("Go back to the earlier version?", "Your data stays as it is.", "Go back")) { App.updating = true; await api("update/undo", {}); waitForRestart(u.version); } }), "ghost")),
    h("p", { class: "small dim" }, "Gets the latest version from your GitHub repository, tests it, and restarts. If it won't run, the earlier one is put back. Your data isn't touched."), tick("check_updates", "Look for updates when Roost starts")].filter(Boolean));
  api("update").then(showUpdate).catch(oops);
};
/** What can be switched off when it isn't wanted. */
function showBox() {
  const el = h("section", { class: "card w6" }), draw = () => {
    const tick = (k, name) => h("label", { class: "check" }, h("input", { type: "checkbox", checked: !isHidden(k), onchange: doing(async (e) => { await setHidden(k, !e.target.checked); App.frame(); draw(); }) }), name);
    const cards = App.boot.settings.hidden.filter((k) => k.startsWith("card:")), group = (name, list) => h("div", {}, h("h3", { style: "margin-bottom:7px" }, name), h("div", { class: "ticks" }, list.map(([k, t]) => tick(k, t))));
    put(el, h("div", {}, h("h2", {}, "What you want to see"), h("p", { class: "small muted" }, "Untick what you don't need. Nothing is deleted, and it can come back any time. Cards on the pages can be hidden with their eye button, and dashboards have their own Edit button.")),
      group("Pages", PAGES.filter(([k]) => k && k !== "settings").map(([k, t]) => ["page:" + k, t])),
      group("Elsewhere", [["bar:period", "Period buttons at the top"], ["bar:nodes", "Node buttons at the top"], ["bar:conf", "Confidence filter at the top"], ["show:pics", "Bird pictures"], ["show:notices", "Reminders about days that aren't synced"]]),
      cards.length ? h("div", {}, h("h3", { style: "margin-bottom:4px" }, "Hidden cards"), h("div", { class: "list" }, cards.map((k) => h("div", { class: "item" }, h("span", { class: "grow" }, k.slice(5).replace("/", ": ")), btn("Show again", doing(async () => { await setHidden(k, false); draw(); }), "sm"))))) : null,
      App.boot.settings.hidden.length ? h("div", {}, btn("Show everything", doing(async () => { App.boot.settings = (await api("settings", { hidden: [] })).settings; App.frame(); draw(); }), "sm")) : null);
  };
  draw();
  return el;
}
async function waitForRestart(old) {
  const t = Date.now();
  let away = false;
  while (Date.now() - t < 240000) {
    await new Promise((r) => setTimeout(r, 1000));
    try {
      const u = await (await fetch("/api/update")).json();
      if (away || u.version !== old) { location.reload(); return; }
      if (u.error && !u.step) { App.updating = false; return; }
    } catch { away = true; }
  }
  App.updating = false;
}
