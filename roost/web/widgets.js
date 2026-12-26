"use strict";
/* Everything that can go on a dashboard. The fixed pages use the same pieces.
   Each: name, about (one line), size, options it understands, ask(options) -> data, draw(element, data, options, card), table(data).
   views: the ways it can be drawn, the first being the usual one; o.view says which was chosen. "table" comes by itself with table().
   card.room: the height to fill when the person made the card a certain height. */
const xName = (b) => ({ hour: (x) => fmtHour(+x.slice(11, 13)), day: shortDate, week: shortDate, month: (x) => dateOf(x + "-01").toLocaleDateString(undefined, { month: "short", year: "2-digit" }), year: String, moy: (x) => MONTHS[+x - 1], hod: (x) => fmtHour(+x), woy: (x) => new Date(2023, 0, 1 + x * 7).toLocaleDateString(undefined, { month: "short" }), doy: (x) => new Date(2023, 0, x).toLocaleDateString(undefined, { day: "numeric", month: "short" }) })[b] || String;
const xLong = (b) => ({ hour: (x) => `${fmtDate(x.slice(0, 10), { weekday: "short", day: "numeric", month: "short" })}, ${fmtHour(+x.slice(11, 13))}`, day: (x) => fmtDate(x, { weekday: "short", day: "numeric", month: "long", year: "numeric" }), week: (x) => `Week of ${fmtDate(x)}`, month: (x) => dateOf(x + "-01").toLocaleDateString(undefined, { month: "long", year: "numeric" }), woy: (x) => `Week of ${new Date(2023, 0, 1 + x * 7).toLocaleDateString(undefined, { day: "numeric", month: "long" })}`, hod: (x) => `${fmtHour(+x)} to ${fmtHour((+x + 1) % 24)}` })[b] || xName(b);
const goDay = (d) => { App.filter = { ...App.filter, period: "custom", from: d, to: d }; localStorage.setItem("roost-filter", JSON.stringify(App.filter)); location.hash === "#/review/all" ? App.go() : (location.hash = "#/review/all"); };
const speciesAxis = (d) => d.map((r) => ({ name: r.com, onPick: goBird(r.sci) }));
const change = (now, before) => {
  if (before === undefined || before === null) return null;
  if (!before) return now ? h("small", {}, "none in the period before") : null;
  const p = Math.round((100 * (now - before)) / before);
  return h("small", { class: p > 0 ? "up" : p < 0 ? "down" : "" }, p === 0 ? "same as the period before" : `${p > 0 ? "▲" : "▼"} ${Math.abs(p)}% from the period before`);
};

const LINES = { columns: "Columns", line: "Line", area: "Filled line" }, ROWS = { bars: "Bars", list: "List with pictures", tiles: "Pictures" };
/** One series the way that was chosen. */
function plot(b, o, c, spec) {
  const view = o?.view || spec.view || "columns", height = c?.room || spec.height || 220;
  if (view === "columns") Charts.columns(b, { ...spec, height });
  else Charts.lines(b, { ...spec, height, area: view === "area" && spec.series.length < 2 });
}
/** Birds with a number or a remark: rows [{sci, com, value, text, tip}]. */
function birdRows(b, o, rows, { view = "bars", max, fmt } = {}) {
  view = o?.view || view;
  if (view === "bars") return Charts.bars(b, rows.map((r) => ({ name: r.com, value: r.value, onPick: goBird(r.sci), tip: r.tip })), { max, fmt });
  const say = (r) => r.text ?? (fmt || Charts.compact)(r.value);
  b.append(view === "tiles" ? h("div", { class: "tiles" }, rows.map((r) => h("a", { href: birdUrl(r.sci), title: r.com }, pic(r.sci, r.com, "m"), h("b", {}, r.com), h("span", { class: "small dim" }, say(r)))))
    : h("div", { class: "list" }, rows.map((r) => h("div", { class: "item" }, pic(r.sci, r.com), h("div", { class: "grow" }, birdLink(r.sci, r.com), h("span", { class: "small dim" }, say(r))), r.badge !== undefined && h("span", { class: "badge", title: r.why }, r.badge)))));
}
const NUMBERS = { n: "Detections", species: "Species", new: "First-ever species", life: "Species on the list", listening: "Listening days", conf: "Average confidence" };
const METRICS = [["n", "Detections"], ["rate", "Detections per day"], ["days", "Share of days heard"], ["species", "Different species"], ["conf", "Average confidence"]];
const ALONG = [["hour", "Hour by hour"], ["day", "Day by day"], ["week", "Week by week"], ["month", "Month by month"], ["year", "Year by year"], ["hod", "Hour of the day"], ["woy", "Week of the year"], ["moy", "Month of the year"]];
const SPLITS = [["", "One line"], ["year", "One line per year"], ["node", "One line per node"]];
const seriesName = (s, birds, split) => [birds > 1 || !s.split ? s.com : "", s.split === null ? "" : split === "node" ? node(s.split).name : s.split].filter((x) => x !== "").join(", ");
/** What an own chart shows, on the Explore page and on dashboards. */
function exploreChart(b, d, o, c, height) {
  if (!d.series.length) return b.append(empty("Nothing was heard in this period. Try a longer one."));
  const n = (o.birds || []).length, unit = o.metric === "days" || o.metric === "conf" ? (v) => `${Math.round(v)}%` : o.metric === "rate" ? (v) => v.toFixed(1) : undefined;
  if (d.series.length > 8) b.append(h("p", { class: "small dim" }, `Showing the first 8 of ${d.series.length} lines; the table has them all.`));
  // stacked columns would add up averages and percentages, so several series are only stacked when they are counts
  const several = d.series.length > 1, view = o.view === "columns" && several && (o.metric || "n") !== "n" ? "line" : o.view;
  plot(b, { view }, c, { view: "line", height, x: d.x, fmtX: xName(d.bucket), fmtTip: xLong(d.bucket), fmtY: unit, series: d.series.slice(0, 8).map((s, i) => ({ name: seriesName(s, n, o.split), y: s.y, color: o.split === "node" && n < 2 ? nodeColor(s.split) : Charts.SERIES[i] })) });
}
const exploreTable = (d, o) => ({ cols: ["", ...d.series.map((s) => seriesName(s, (o.birds || []).length, o.split))], rows: d.x.map((x, i) => [xLong(d.bucket)(x), ...d.series.map((s) => s.y[i])]) });
const askExplore = (o) => ask("explore", { ...o, birds: (o.birds || []).map((b) => b.sci).join("|"), metric: o.metric || "n", bucket: o.bucket || "week", split: o.split || "" });

// ------------------------------------------------------------------ around the site
const MOVES = { coming: "Heading your way", around: "In your region now", here: "On the move, and with you", leaving: "Leaving you", gone: "Mostly gone past" };
const BELT = ["Far north", "North", "Around you", "South", "Far south"];
const needsNearby = (b, d) => {
  if (d.saved) return false;
  b.append(empty("See which birds are heading your way, and what was heard near you.", h("a", { class: "btn sm", href: "#/nearby", style: "margin-top:10px" }, "Set it up")));
  return true;
};
/** Where a bird is now, from far north to far south: five cells, brightest where it is heard most. */
function belts(row, title) {
  const top = Math.max(...row.filter((v) => v !== null), 0) || 1;
  return h("span", { class: "belts", role: "img", title, "aria-label": title }, row.map((v, i) => h("i", { class: i === 2 ? "you" : "", style: v === null ? "background:none" : `background:${Charts.RAMP[v ? Math.max(1, Math.ceil((v / top) * 5)) : 0]}` })));
}
function moveText(r) {
  const way = `Moving ${r.toward}`;
  if (r.state === "coming") return `${way}, ${Math.abs(r.centre) > 120 && (r.centre > 0) === (r.toward === "south") ? `mostly still ${r.toward === "south" ? "north" : "south"} of you` : "already around you in places"}. ${r.due ? `Going by last year, due in number around ${shortDate(r.due)}.` : "Could be any day now."}`;
  if (r.state === "around") return `${way}. Stations around you are hearing it${r.listed ? `; you last did on ${fmtDate(r.last)}` : ", you haven't yet"}.`;
  if (r.state === "here") return `${way}, and passing through. You heard it on ${shortDate(r.last)}.`;
  if (r.state === "leaving") return `${way}. Fewer around you every week; you last heard it on ${shortDate(r.last)}.`;
  return `${way}. Most have already gone past you.`;
}
const moveList = (rows) => h("div", { class: "list" }, rows.map((r) => h("div", { class: "item" }, pic(r.sci, r.com), h("div", { class: "grow wrap" }, birdLink(r.sci, r.com), !r.listed && h("span", { class: "badge good", style: "margin-left:8px" }, "New for you"), h("span", { class: "small muted" }, moveText(r))), belts(r.belts[r.belts.length - 1], `This week, from north to south: ${r.belts[r.belts.length - 1].map((v, i) => (v === null ? null : `${BELT[i].toLowerCase()} ${v.toFixed(v < 1 ? 2 : 0)}`)).filter(Boolean).join(", ")} detections per station and day`))));
function closeText(r) {
  const where = r.km === undefined ? "" : `${dist(r.km)} ${r.way}${r.spot ? ` (${r.spot})` : ""}`, by = r.by.includes("eBird") && r.by.includes("BirdWeather") ? "heard and seen" : r.by[0] === "eBird" ? "seen" : "heard";
  const last = [r.last, r.last_seen].filter(Boolean).sort().pop();
  return [where && `Nearest ${where}`, last ? `last ${by} ${shortDate(last)}` : r.n ? `${by} ${r.n.toLocaleString()} times this week` : by, r.at ? plural(r.at, "station") : ""].filter(Boolean).join(" · ");
}
const NOTHING_COMING = "Nothing is on its way at the moment. Roost looks for it while birds migrate: mid January to early June, and mid July to November. In between they only wander, and a forecast would be a guess.";
const closeList = (rows) => h("div", { class: "list" }, rows.map((r) => h("div", { class: "item" }, pic(r.sci, r.com), h("div", { class: "grow wrap" }, birdLink(r.sci, r.com), h("span", { class: "small muted" }, closeText(r))), r.sure === false ? h("span", { class: "badge warn", title: "One sound station only, and nobody reported seeing it. It could be a mix-up there." }, "Unsure") : r.fresh ? h("span", { class: "badge good", title: "Stations near you didn't hear it the week before" }, "Just arrived") : !r.listed ? h("span", { class: "badge", title: "Not on your list yet" }, "New for you") : null)));
const credit = (d) => h("p", { class: "small dim", style: "margin-top:10px" }, "From ", h("a", { href: "https://www.birdweather.com", target: "_blank", rel: "noreferrer" }, "BirdWeather"), d.ebird && [" and ", h("a", { href: "https://ebird.org", target: "_blank", rel: "noreferrer" }, "eBird")], `, ${ago(d.fetched)}.`);

const WIDGETS = {
  number: {
    name: "One number", about: "Large, with its change and its course", size: 3, opts: ["number", "period"], views: { course: "With its course", plain: "Only the number" },
    ask: async (o) => { const q = { ...o, number: undefined }; const [a, t] = await Promise.all([ask("overview", q), o.view === "plain" ? null : ask("timeline", q)]); return { a, t }; },
    draw(b, d, o, c) {
      const k = o.number || "n", v = d.a[k], y = d.t && { n: d.t.n, species: d.t.species }[k];
      if (!o.title) c?.setTitle(NUMBERS[k]);
      b.append(h("div", { class: "kpi big" }, h("b", {}, k === "conf" ? (v ? pct(v) : "–") : (v ?? 0).toLocaleString()), k === "n" || k === "species" ? change(v, d.a.before?.[k]) : null));
      if (y && y.length > 1) b.append(Charts.spark(y, { w: 220, h: 38 }));
    },
  },
  own: {
    name: "Your own chart", about: "Any birds, any measure, any grouping", size: 6, opts: ["period", "birds", "explore"], views: { line: "Lines", area: "Filled line", columns: "Columns" },
    ask: askExplore,
    draw(b, d, o, c) { c?.setSub([METRICS.find(([k]) => k === (o.metric || "n"))[1], ALONG.find(([k]) => k === (o.bucket || "week"))[1].toLowerCase()].join(", ") + ((o.birds || []).length === 1 ? `, ${o.birds[0].com}` : "")); exploreChart(b, d, o, c, 230); },
    table: exploreTable,
  },
  watch: {
    name: "Birds to watch", about: "The ones you pick: how often, and when last", size: 4, opts: ["period", "birds"], views: { list: "List with pictures", tiles: "Pictures", bars: "Bars" },
    ask: async (o) => { if (!(o.birds || []).length) return null; const q = { ...o, birds: undefined }; const [now, ever] = await Promise.all([ask("species", q), ask("species", { ...q, period: "all" })]); return o.birds.map((w) => ({ ...w, n: now.find((r) => r.sci === w.sci)?.n || 0, last: ever.find((r) => r.sci === w.sci)?.last })); },
    draw(b, d, o) { if (!d) return b.append(empty("Choose the birds under this card's options.")); birdRows(b, o, d.map((r) => ({ ...r, value: r.n, text: r.last ? `last heard ${shortDate(r.last)}` : "never heard here", badge: `${r.n.toLocaleString()}×`, why: "Detections in this period" })), { view: "list" }); },
    table: (d) => ({ cols: ["Bird", "Detections", "Last heard"], rows: (d || []).map((r) => [birdLink(r.sci, r.com), r.n, r.last ? fmtDate(r.last) : "never"]) }),
  },
  families: {
    name: "Bird families", about: "Which families do the singing", size: 4, opts: ["period", "n"],
    ask: (o) => ask("species", o),
    draw(b, d, o) {
      const by = {};
      for (const r of d) { const f = (by[r.family || "Other"] ||= { value: 0, birds: [] }); f.value += r.n; f.birds.push(r); }
      const rows = Object.entries(by).sort((x, y) => y[1].value - x[1].value).slice(0, +(o?.n || 10));
      rows.length ? Charts.bars(b, rows.map(([name, f]) => ({ name, value: f.value, tip: [{ name: "Species", value: f.birds.length }, { name: f.birds.sort((x, y) => y.n - x.n).slice(0, 3).map((r) => r.com).join(", ") }] }))) : b.append(empty("Nothing was heard in this period."));
    },
  },
  note: {
    name: "Note", about: "A few words of your own", size: 3, opts: ["text"],
    ask: () => Promise.resolve(null),
    draw(b, d, o) { b.append(o.text ? h("p", { style: "white-space:pre-wrap" }, o.text) : empty("Write something under this card's options.")); },
  },
  coming: {
    name: "Heading your way", about: "Birds on migration towards you", size: 6, opts: ["n"],
    ask: () => ask("nearby"),
    draw(b, d, o, c) {
      if (needsNearby(b, d)) return;
      c?.setSub("The cells show where each bird is this week, from far north to far south. The outlined one is around you.");
      if (d.thin) return b.append(empty("Too few sound stations in your part of the world to tell."));
      const rows = d.moving.filter((r) => r.state === "coming" || r.state === "around").slice(0, +(o?.n || 6));
      b.append(rows.length ? moveList(rows) : empty(NOTHING_COMING), credit(d));
    },
    table: (d) => ({ cols: ["Bird", "What", "Moving", "Due"], rows: (d.moving || []).map((r) => [r.com, MOVES[r.state], r.toward, r.due ? fmtDate(r.due) : ""]) }),
  },
  close: {
    name: "Near you, not heard by you", about: "Heard or seen within about 50 km lately", size: 6, opts: ["n"],
    ask: () => ask("nearby"),
    draw(b, d, o, c) {
      if (needsNearby(b, d)) return;
      c?.setSub(`Within about ${dist(50)} in the last week${d.ebird ? " (eBird: two weeks)" : ""}, and not at your place for a month`);
      const rows = d.close.slice(0, +(o?.n || 6));
      b.append(rows.length ? closeList(rows) : empty(d.near ? "Your nodes heard everything the others did." : "No sound station near you is on BirdWeather."), credit(d));
    },
    table: (d) => ({ cols: ["Bird", "Detections", "Nearest", "Last"], rows: (d.close || []).map((r) => [r.com, r.n, r.km === undefined ? "" : `${dist(r.km)} ${r.way}`, r.last || r.last_seen ? shortDate(r.last || r.last_seen) : ""]) }),
  },
  notable: {
    name: "Unusual sightings", about: "What eBird calls notable near you", size: 6, opts: ["n"],
    ask: () => ask("nearby"),
    draw(b, d, o, c) {
      if (needsNearby(b, d)) return;
      if (!d.ebird) return b.append(empty("This comes from eBird, and needs your own free key.", h("a", { class: "btn sm", href: "#/nearby", style: "margin-top:10px" }, "Add the key")));
      c?.setSub(`Seen by birders within ${dist(50)} in the last two weeks`);
      if (d.ebird_error) b.append(h("p", { class: "small", style: "color:var(--warn)" }, d.ebird_error));
      const rows = d.notable.slice(0, +(o?.n || 8));
      b.append(rows.length ? h("div", { class: "list" }, rows.map((r) => h("div", { class: "item" }, pic(r.sci, r.com), h("div", { class: "grow wrap" }, birdLink(r.sci, r.com), h("span", { class: "small muted" }, `${dist(r.km)} ${r.way}${r.spot ? `, ${r.spot}` : ""} · ${shortDate(r.last)} · ${plural(r.places, "place")}`)), h("span", { class: "badge " + (r.checked ? "good" : ""), title: r.checked ? "Checked by an eBird reviewer" : "Not checked by a reviewer yet" }, r.checked ? "Checked" : "Unchecked")))) : empty("Nothing unusual was reported."), credit(d));
    },
    table: (d) => ({ cols: ["Bird", "Nearest", "Last", "Places"], rows: (d.notable || []).map((r) => [r.com, `${dist(r.km)} ${r.way}`, shortDate(r.last), r.places]) }),
  },
  overview: {
    name: "Key numbers", about: "Detections, species, new birds and the latest one", size: 12, opts: ["period"],
    ask: (o) => ask("overview", o),
    draw(b, d) {
      const k = (v, name, ...more) => h("div", { class: "kpi" }, h("b", {}, v), h("span", {}, name), ...more);
      b.append(h("div", { class: "kpis" }, k(d.n.toLocaleString(), "detections", change(d.n, d.before?.n)), k(d.species, "species", change(d.species, d.before?.species)),
        k(d.new, d.new === 1 ? "first-ever species" : "first-ever species", h("small", {}, `${d.life} on the site's list`)), k(d.listening, d.listening === 1 ? "listening day" : "listening days"),
        k(d.conf ? pct(d.conf) : "–", "average confidence"),
        d.latest && h("div", { class: "kpi" }, h("div", { class: "row", style: "flex-wrap:nowrap;align-items:start" }, pic(d.latest.sci, d.latest.com, "m"), h("div", { style: "min-width:0" }, birdLink(d.latest.sci, d.latest.com), h("small", {}, `latest, ${shortDate(d.latest.date)} ${fmtTime(d.latest.time)}`))))));
      if (App.boot.nodes.length > 1 && !App.filter.nodes.length && d.merged) b.append(h("p", { class: "small dim", style: "margin-top:12px" }, `${plural(d.merged, "detection")} heard by more than one node within ${App.boot.settings.dedupe_seconds} s counted once.`));
    },
  },
  timeline: {
    name: "Detections over time", about: "Per hour, day, week or month", size: 8, opts: ["period", "by"], views: LINES,
    ask: (o) => ask("timeline", o),
    draw(b, d, o, c) {
      const series = d.series ? d.series.map((s) => ({ name: node(s.node).name, y: s.y, color: nodeColor(s.node) })) : [{ name: "Detections", y: d.n }];
      c?.setSub(`Per ${d.bucket}${d.series ? ", by node (a bird heard by two nodes shows in both)" : ""}`);
      plot(b, o, c, { x: d.x, series, fmtX: xName(d.bucket), fmtTip: xLong(d.bucket), onPick: d.bucket === "day" ? goDay : null, label: "Detections over time", height: c?.classList.contains("w8") ? 290 : 220 });
    },
    table: (d) => ({ cols: ["When", ...(d.series ? d.series.map((s) => node(s.node).name) : ["Detections", "Species"])], rows: d.x.map((x, i) => [xLong(d.bucket)(x), ...(d.series ? d.series.map((s) => s.y[i]) : [d.n[i], d.species[i]])]) }),
  },
  species_time: {
    name: "Species over time", about: "How many different birds per day, week or month", size: 6, opts: ["period"], views: { area: "Filled line", line: "Line", columns: "Columns" },
    ask: (o) => ask("timeline", o),
    draw(b, d, o, c) { c?.setSub(`Different species per ${d.bucket}`); plot(b, o, c, { view: "area", x: d.x, series: [{ name: "Species", y: d.species }], fmtX: xName(d.bucket), fmtTip: xLong(d.bucket), height: 200 }); },
    table: (d) => ({ cols: ["When", "Species"], rows: d.x.map((x, i) => [xLong(d.bucket)(x), d.species[i]]) }),
  },
  top: {
    name: "Most heard", about: "The birds with the most detections", size: 4, opts: ["period", "n"], views: ROWS,
    ask: (o) => ask("top", { n: 10, ...o }),
    draw(b, d, o) { d.length ? birdRows(b, o, d.map((r) => ({ sci: r.sci, com: r.com, value: r.n, text: plural(r.n, "detection"), tip: [{ name: "Detections", value: r.n.toLocaleString() }, { name: "Days heard", value: r.days }, { name: "Best confidence", value: pct(r.best) }] }))) : b.append(empty("Nothing was heard in this period.")); },
    table: (d) => ({ cols: ["Bird", "Detections", "Days", "Best confidence"], rows: d.map((r) => [birdLink(r.sci, r.com), r.n, r.days, pct(r.best)]) }),
  },
  hours: {
    name: "Time of day", about: "When the birds are busy", size: 4, opts: ["period"], views: { ...LINES, clock: "24-hour clock" },
    ask: (o) => ask("hours", o),
    draw(b, d, o, c) { if (o?.view === "clock") return Charts.clock(b, { values: d.n, fmtHour, height: c?.room || 270, label: "Detections by hour" }); plot(b, o, c, { x: d.n.map((_, i) => i), series: [{ name: "Detections", y: d.n }], fmtX: fmtHour, fmtTip: (x) => `${fmtHour(x)} to ${fmtHour((x + 1) % 24)}`, need: 30, height: 270, label: "Detections by hour" }); },
    table: (d) => ({ cols: ["Hour", "Detections", "Species"], rows: d.n.map((n, i) => [fmtHour(i), n, d.species[i]]) }),
  },
  activity: {
    name: "Who sings when", about: "The most heard birds by hour of the day", size: 6, opts: ["period", "n"],
    ask: (o) => ask("activity", { n: 14, ...o }),
    draw(b, d, o, c) { c?.setSub("Each row has its own scale: bright is that bird's busiest hour"); d.length ? Charts.heat(b, { rows: d.map((r) => ({ name: r.com, cells: r.hours, onPick: goBird(r.sci) })), cols: d[0].hours.map((_, i) => i), fmtCol: fmtHour, tipCol: (x) => `${fmtHour(x)} to ${fmtHour((x + 1) % 24)}`, perRow: true, low: "none", high: "busiest hour" }) : b.append(empty("Nothing was heard in this period.")); },
    table: (d) => ({ cols: ["Bird", ...Array.from({ length: 24 }, (_, i) => fmtHour(i))], rows: d.map((r) => [r.com, ...r.hours]) }),
  },
  calendar: {
    name: "Calendar", about: "A year at a glance, one square per day", size: 12, opts: [],
    ask: (o) => ask("calendar", o),
    draw(b, d, o, c) {
      const y = h("div", { class: "row", style: "margin-bottom:8px" }, d.years.map((v) => h("button", { type: "button", class: "chip", "aria-pressed": String(v === d.year), onclick: () => fill(c, ask("calendar", { ...o, year: v }), (e, n) => this.draw(e, n, o, c), this.table) }, v)));
      if (d.years.length > 1 && c) b.append(y);
      Charts.calendar(b, { year: d.year, value: (k) => d.days[k]?.[0] ?? null, tipRows: (k) => (d.days[k] ? [{ name: "Detections", value: d.days[k][0].toLocaleString() }, { name: "Species", value: d.days[k][1] }] : [{ name: "Nothing heard" }]), onPick: goDay, label: `Detections per day in ${d.year}` });
    },
    table: (d) => ({ cols: ["Day", "Detections", "Species"], rows: Object.entries(d.days).map(([k, v]) => [fmtDate(k), ...v]) }),
  },
  recent: {
    name: "Just heard", about: "The latest detections, with their recordings", size: 4, opts: ["period", "n"], views: { list: "List with recordings", tiles: "Pictures" },
    ask: (o) => ask("recent", { n: 6, ...o }),
    draw(b, d, o) { if (o?.view === "tiles" && d.length) return birdRows(b, o, d.map((r) => ({ ...r, text: `${shortDate(r.date)} ${fmtTime(r.time)}` }))); b.append(d.length ? h("div", { class: "list" }, d.map((r) => h("div", { class: "item" }, pic(r.sci, r.com), h("div", { class: "grow" }, birdLink(r.sci, r.com), h("span", { class: "small dim" }, `${shortDate(r.date)} ${fmtTime(r.time)}${App.boot.nodes.length > 1 ? " · " + node(r.node_id).name : ""}`)), h("span", { class: "small muted num" }, pct(r.conf)), playBtn(r.id)))) : empty("Nothing was heard in this period.")); },
  },
  newest: {
    name: "New to the list", about: "The latest species to be heard for the first time", size: 4, opts: ["n"], views: { list: "List", tiles: "Pictures" },
    ask: (o) => ask("newest", { n: 6, ...o }),
    draw(b, d, o) { d.length ? birdRows(b, o, d.map((r) => ({ ...r, text: `first heard ${fmtDate(r.first)}`, badge: `${r.n.toLocaleString()}×`, why: "Detections since" })), { view: "list" }) : b.append(empty("No birds yet.")); },
  },
  movers: {
    name: "Ups and downs", about: "Birds heard much more, or much less, than two weeks before", size: 6, opts: ["n"],
    ask: () => ask("movers"),
    draw(b, d, o, c) {
      if (d.need) return b.append(empty(`Needs ${plural(d.need, "more listening day")}.`));
      c?.setSub(`Last ${d.span} listening days against the ${d.span} before, detections per day`);
      const n = +(o?.n || 6), up = d.rows.filter((r) => r.change > 0.4).slice(0, n), down = d.rows.filter((r) => r.change < -0.4).slice(0, n);
      const col = (name, rows, sign) => h("div", { class: "grow", style: "min-width:210px" }, h("h3", { style: "margin-bottom:4px" }, name), rows.length ? h("div", { class: "list" }, rows.map((r) => h("div", { class: "item" }, pic(r.sci, r.com), h("div", { class: "grow" }, birdLink(r.sci, r.com), h("span", { class: "small dim num" }, `${r.before.toFixed(1)} → ${r.now.toFixed(1)} a day`)), h("span", { class: sign > 0 ? "up" : "down" }, sign > 0 ? "▲" : "▼")))) : h("p", { class: "dim small" }, "None"));
      b.append(h("div", { class: "row", style: "align-items:start;gap:26px" }, col("Heard more", up, 1), col("Heard less", down, -1)));
    },
    table: (d) => ({ cols: ["Bird", "Per day before", "Per day now"], rows: d.rows.map((r) => [r.com, r.before, r.now]) }),
  },
  accumulation: {
    name: "The list, growing", about: "Species recorded here since the start", size: 6, opts: [],
    ask: () => ask("accumulation"),
    draw(b, d, o, c) {
      if (!d.length) return b.append(empty("No birds yet."));
      const a = dateOf(d[0].date), days = Math.max(1, Math.round((Date.now() - a) / 864e5)), x = [], y = [], by = {};
      for (const r of d) (by[r.date] ||= []).push(r.com);
      let n = 0;
      for (let i = 0; i <= days; i++) { const k = Charts.isoDay(new Date(a.getFullYear(), a.getMonth(), a.getDate() + i)); n += (by[k] || []).length; x.push(k); y.push(n); }
      Charts.lines(b, { x, series: [{ name: "Species", y }], area: true, fmtX: days > 200 ? (s) => dateOf(s).toLocaleDateString(undefined, { month: "short", year: "2-digit" }) : shortDate, height: c?.room || 220, fmtTip: (k) => fmtDate(k) + (by[k] ? ": " + by[k].slice(0, 4).join(", ") + (by[k].length > 4 ? ` and ${by[k].length - 4} more` : "") : ""), need: 66 });
    },
    table: (d) => ({ cols: ["#", "Bird", "First heard"], rows: d.map((r) => [r.count, birdLink(r.sci, r.com), fmtDate(r.date)]).reverse() }),
  },
  years: {
    name: "Year against year", about: "Species count through each year", size: 6, opts: [],
    ask: () => ask("years"),
    draw(b, d, o, c) {
      const ys = Object.keys(d), x = Array.from({ length: 366 }, (_, i) => i + 1), now = new Date(), doy = Math.floor((now - new Date(now.getFullYear(), 0, 0)) / 864e5);
      Charts.lines(b, { x, fmtX: xName("doy"), need: 60, height: c?.room || 220, series: ys.slice(-6).map((y) => { const m = new Map(d[y]); let n = null; return { name: y, y: x.map((k) => { if (m.has(k)) n = m.get(k); return +y === now.getFullYear() && k > doy ? null : n; }) }; }) });
    },
  },
  diversity: {
    name: "Diversity", about: "How evenly the singing is shared, per week", size: 6, opts: ["period"], views: { line: "Line", area: "Filled line", columns: "Columns" },
    ask: (o) => ask("diversity", o),
    draw(b, d, o, c) { c?.setSub("Shannon index per week. Higher: many species share the air. Lower: one or two do all the singing."); plot(b, o, c, { view: "line", x: d.map((r) => r.x), series: [{ name: "Shannon index", y: d.map((r) => r.shannon) }], fmtX: shortDate, fmtTip: xLong("week") }); },
    table: (d) => ({ cols: ["Week of", "Shannon index", "Species", "Detections"], rows: d.map((r) => [fmtDate(r.x), r.shannon, r.species, r.n]) }),
  },
  dayhour: {
    name: "Hours through the year", about: "How the busy hours shift with the seasons", size: 6, opts: ["period"],
    ask: (o) => ask("dayhour", { period: "all", ...o }),
    draw(b, d, o, c) { c?.setSub("Detections per listening day"); Charts.heat(b, { rows: d.grid.map((g, i) => ({ name: MONTHS[i], cells: g })), cols: Array.from({ length: 24 }, (_, i) => i), fmtCol: fmtHour, tipCol: (x) => `${fmtHour(x)} to ${fmtHour((x + 1) % 24)}`, nameW: 44, fmt: (v) => v.toFixed(1) }); },
    table: (d) => ({ cols: ["Month", ...Array.from({ length: 24 }, (_, i) => fmtHour(i))], rows: d.grid.map((g, i) => [MONTHS[i], ...g]) }),
  },
  seasonality: {
    name: "Seasons", about: "The share of days each bird is heard, week by week", size: 12, opts: ["n"],
    ask: (o) => ask("seasonality", { period: "all", n: 30, ...o }),
    draw(b, d, o, c) { c?.setSub("All years together. Birds with a season come first, in calendar order; residents follow."); Charts.heat(b, { rows: d.rows.map((r) => ({ name: r.com, cells: r.weeks, onPick: goBird(r.sci) })), cols: d.listened.map((_, i) => i), fmtCol: (x) => (new Date(2023, 0, 1 + x * 7).getDate() <= 7 ? MONTHS[new Date(2023, 0, 1 + x * 7).getMonth()] : ""), tipCol: xLong("woy"), need: 1, fmt: (v) => `heard on ${pct(v)} of days`, high: "every day", cell: 20 }); },
  },
  dawn: {
    name: "Dawn chorus", about: "Who sings first, in minutes from sunrise", size: 6, opts: ["period"],
    ask: (o) => ask("dawn", o),
    draw(b, d, o, c) {
      if (d.need) return b.append(empty("Give a node its location (under Nodes) to work out sunrise."));
      if (!d.rows.length) return b.append(empty("Needs at least four mornings in this period."));
      c?.setSub("First detection of the morning, against sunrise. Bar: the middle half of mornings; dot: the usual time.");
      const lo = Math.min(-60, Math.floor(Math.min(...d.rows.map((r) => r.early)) / 60) * 60), hi = Math.max(120, Math.ceil(Math.max(...d.rows.map((r) => r.late)) / 60) * 60), marks = [];
      for (let v = lo; v <= hi; v += hi - lo > 420 ? 120 : 60) marks.push([v, v ? `${v > 0 ? "+" : "−"}${Math.abs(v / 60)} h` : "sunrise"]);
      const say = (m) => `${Math.round(Math.abs(m))} min ${m < 0 ? "before" : "after"}`;
      Charts.spans(b, { min: lo, max: hi, ticks: marks, zero: 0, rows: d.rows.map((r) => ({ name: r.com, onPick: goBird(r.sci), spans: [{ a: r.early, b: r.late }], dot: r.median, tip: [{ name: "Usually", value: say(r.median) }, { name: "Middle half", value: `${say(r.early)} to ${say(r.late)}` }, { name: "Mornings", value: r.mornings }] })) });
    },
    table: (d) => ({ cols: ["Bird", "Usual minutes from sunrise", "Mornings"], rows: d.rows.map((r) => [r.com, Math.round(r.median), r.mornings]) }),
  },
  phenology: {
    name: "Comings and goings", about: "When the seasonal birds came and left, year by year", size: 12, opts: [],
    ask: () => ask("phenology"),
    draw(b, d, o, c) {
      c?.setSub("Each bar is a stay: heard again and again, without a month's silence. Birds here all year are left out.");
      if (!d.rows.length) return b.append(empty("No bird with a clear season yet. This fills in as the year goes round."));
      const ys = d.years, colors = Object.fromEntries(ys.map((y, i) => [y, Charts.SERIES[i % 8]]));
      if (ys.length > 1) b.append(h("div", { class: "legend" }, ys.map((y) => h("span", {}, h("i", { class: "dot", style: `background:${colors[y]}` }), y))));
      const say = (s) => `${s.cut_a ? "before " : ""}${shortDate(s.first)} to ${s.cut_b ? "after " : ""}${shortDate(s.last)}`;
      Charts.spans(b, { min: 1, max: 366, ticks: MONTHS.map((m, i) => [Math.round((new Date(2023, i, 1) - new Date(2023, 0, 1)) / 864e5) + 1, m]), rows: d.rows.map((r) => ({ name: r.com, onPick: goBird(r.sci), lines: ys.length,
        spans: r.stays.map((s) => ({ a: s.a, b: s.b, color: colors[s.year], line: ys.indexOf(s.year) })), tip: r.stays.map((s) => ({ name: String(s.year), color: colors[s.year], value: say(s) })) })) });
    },
    table: (d) => ({ cols: ["Bird", "Year", "First", "Last"], rows: d.rows.flatMap((r) => r.stays.map((s) => [r.com, String(s.year), fmtDate(s.first), fmtDate(s.last)])) }),
  },
  records: {
    name: "Records", about: "Busiest day, longest streak and more", size: 4, opts: [],
    ask: () => ask("records"),
    draw(b, d) { b.append(d.length ? h("div", { class: "list" }, d.map((r) => h("div", { class: "item" }, h("div", { class: "grow" }, h("span", { class: "small dim" }, r.what), h("b", { title: r.value }, r.value)), h("span", { class: "small muted" }, fmtDate(r.date))))) : empty("No records yet.")); },
  },
  rare: {
    name: "Rarest lately", about: "The highest rarity scores of the period", size: 4, opts: ["period", "n"], views: { list: "List", tiles: "Pictures", bars: "Bars" },
    ask: (o) => ask("rarity", o),
    draw(b, d, o) { const r = d.rows.slice(0, +(o?.n || 7)); r.length ? birdRows(b, o, r.map((x) => ({ sci: x.sci, com: x.com, value: x.rarity, text: x.verdict, badge: x.rarity, why: `Rarity ${x.rarity} of 100, evidence ${x.evidence} of 100` })), { view: "list", max: 100 }) : b.append(empty("Nothing was heard in this period.")); },
    table: (d) => ({ cols: ["Bird", "Rarity", "Evidence", "Verdict"], rows: d.rows.map((r) => [r.com, r.rarity, r.evidence, r.verdict]) }),
  },
  review: {
    name: "Worth a listen", about: "Unusual birds with little evidence: likely mix-ups", size: 4, opts: ["n"],
    ask: () => ask("review", { period: "all" }),
    draw(b, d, o) { b.append(d.length ? h("div", { class: "list" }, d.slice(0, +(o?.n || 6)).map((r) => h("div", { class: "item" }, pic(r.sci, r.com), h("div", { class: "grow" }, birdLink(r.sci, r.com), h("span", { class: "small dim", title: r.doubts.join(", ") }, r.doubts[0] || r.reasons[0])), playBtn(r.clips[0].id))), h("a", { class: "btn sm", href: "#/review", style: "margin-top:10px;justify-self:start" }, "Review them")) : empty("Nothing looks doubtful.")); },
  },
  outlook: {
    name: "Activity forecast", about: "Detections per day, the next two weeks", size: 8, opts: [],
    ask: () => ask("outlook"),
    draw(b, d, o, c) {
      if (d.need) return b.append(empty(`Needs ${plural(d.need, "more listening day")} of history.`));
      c?.setSub(d.seasonal ? "The recent level, moved along last year's curve. The shaded range held 8 times out of 10 in tests." : "The recent level. With a full year of history it will follow the seasons too.");
      const x = [...d.past.map((r) => r.date), ...d.next.map((r) => r.date)], gap = d.next.map(() => null), old = d.past.map(() => null);
      Charts.lines(b, { x, height: c?.room || 220, fmtX: shortDate, fmtTip: xLong("day"), mark: d.past.length, markText: "Forecast", series: [{ name: "Expected", y: [...old, ...d.next.map((r) => Math.round(r.mid))], color: Charts.SERIES[3] }, { name: "Heard", y: [...d.past.map((r) => r.n), ...gap], color: Charts.SERIES[0] }], band: { low: [...old, ...d.next.map((r) => r.low)], high: [...old, ...d.next.map((r) => r.high)] } });
    },
    table: (d) => ({ cols: ["Day", "Expected", "Low", "High"], rows: (d.next || []).map((r) => [fmtDate(r.date), Math.round(r.mid), Math.round(r.low), Math.round(r.high)]) }),
  },
  likely: {
    name: "Likely this week", about: "The chance of hearing each bird in the next 7 days", size: 4, opts: ["n"], views: ROWS,
    ask: () => ask("forecast"),
    draw(b, d, o) { if (d.need) return b.append(empty(`Needs ${plural(d.need, "more listening day")}.`)); const r = d.rows.filter((x) => x.week < 0.97).slice(0, +(o?.n || 10)); birdRows(b, o, r.map((x) => ({ sci: x.sci, com: x.com, value: x.week, text: `${pct(x.week)} chance` })), { max: 1, fmt: pct }); b.append(h("p", { class: "small dim", style: "margin-top:8px" }, "Birds that are all but certain are left out.")); },
  },
  nodes: {
    name: "Nodes compared", about: "What each node hears", size: 6, opts: ["period"],
    ask: (o) => ask("nodes", { ...o, nodes: "" }),
    draw(b, d) {
      Charts.bars(b, d.nodes.map((n) => ({ name: node(n.node).name, value: n.n, color: nodeColor(n.node), tip: [{ name: "Species", value: n.species }, { name: "Only here", value: n.only.length }, { name: "Average confidence", value: n.conf ? pct(n.conf) : "–" }] })));
      b.append(h("p", { class: "small muted", style: "margin:12px 0 4px" }, d.nodes.map((n) => `${node(n.node).name}: ${n.species} species${d.nodes.length > 1 ? `, ${n.only.length} only there` : ""}`).join(" · ")));
      if (d.nodes.length > 1) Charts.lines(b, { x: Array.from({ length: 24 }, (_, i) => i), fmtX: fmtHour, fmtTip: xLong("hod"), need: 34, height: 150, fmtY: (v) => `${+v.toFixed(1)}%`, series: d.nodes.map((n) => ({ name: node(n.node).name, color: nodeColor(n.node), y: n.hours.map((v) => (n.n ? (100 * v) / n.n : 0)) })) });
    },
    table: (d) => ({ cols: ["Node", "Detections", "Species", "Only there"], rows: d.nodes.map((n) => [node(n.node).name, n.n, n.species, n.only.length]) }),
  },
  onthisday: {
    name: "On this day", about: "What was here around this date in earlier years", size: 4, opts: [],
    ask: () => ask("onthisday"),
    draw(b, d) { b.append(d.length ? h("div", { class: "stack" }, d.map((y) => h("div", {}, h("h3", {}, `${y.year}: ${y.species} species, ${plural(y.n, "detection")} in the week around it`), h("p", { class: "small muted" }, y.top.map((t) => t.com).join(", "))))) : empty("There is no earlier year yet.")); },
  },
  bird: {
    name: "One bird", about: "A chosen species over time", size: 6, opts: ["period", "sci"], views: LINES,
    ask: (o) => (o.sci ? ask("timeline", o) : Promise.resolve(null)),
    draw(b, d, o, c) {
      if (!d) return b.append(empty("Choose the bird under this card's options."));
      c?.setSub(`${o.com || o.sci}, detections per ${d.bucket}`);
      plot(b, o, c, { x: d.x, series: [{ name: "Detections", y: d.n }], fmtX: xName(d.bucket), fmtTip: xLong(d.bucket) });
    },
  },
};
const DEFAULT_BOARDS = [
  { id: "home", name: "Overview", widgets: [["overview", 12], ["timeline", 8], ["recent", 4], ["top", 4], ["hours", 4], ["newest", 4], ["activity", 6], ["movers", 6], ["coming", 6], ["close", 6], ["rare", 4], ["review", 4], ["likely", 4], ["calendar", 12]].map(([w, size]) => ({ w, size, o: {} })) },
  { id: "seasons", name: "Seasons", widgets: [["seasonality", 12], ["accumulation", 6], ["years", 6], ["dayhour", 6], ["dawn", 6], ["phenology", 12]].map(([w, size]) => ({ w, size, o: {} })) },
];

/** Put a widget on the page. fixed: on a dashboard, where it is removed rather than hidden. */
function widgetCard(item, tools = [], fixed = false) {
  const w = WIDGETS[item.w], o = { ...item.o, title: item.title }, size = item.size || w.size;
  const query = Object.fromEntries(Object.entries(o).filter(([k]) => ["period", "n", "by", "sci", "nodes"].includes(k)));
  const c = card({ title: item.title || (item.w === "bird" && o.com ? o.com : w.name), key: item.title || w.name, sub: o.period ? PERIODS.find(([k]) => k === o.period)?.[2] : "", cls: "w" + size, tools, fixed });
  if (item.h) { c.style.height = item.h + "px"; c.classList.add("set"); c.room = Math.max(90, item.h - 104); }
  const more = ["number", "own", "watch"].includes(item.w) ? { ...query, view: o.view, number: o.number, birds: o.birds, metric: o.metric, bucket: o.bucket, split: o.split } : query;
  const table = w.table && ((d) => (d ? w.table(d, o) : { cols: [], rows: [] })), asTable = o.view === "table" && table;
  fill(c, w.ask(more), (b, d) => { if (asTable) { const t = table(d); b.append(tableOf(t.cols, t.rows)); } else w.draw(b, d, o, c); }, asTable ? null : table);
  return c;
}
async function pinTo(item) {
  const boards = structuredClone(App.boot.settings.dashboards || DEFAULT_BOARDS), b = boards.find((x) => x.id === localStorage.getItem("roost-board")) || boards[0];
  b.widgets.push(structuredClone(item));
  App.boot.settings = (await api("settings", { dashboards: boards })).settings;
  toast(`Added to “${b.name}”`, false, ["Open it", () => { location.hash = "#/"; }]);
}
const pinBtn = (item) => iconBtn("plus", "Put on the dashboard", doing(() => pinTo(item)));
const widgetGrid = (...items) => h("div", { class: "grid" }, items.map(([w, size, o, title]) => { const item = { w, size, o: o || {}, title }; return widgetCard(item, [pinBtn(item)]); }));
