"use strict";
/* Small SVG charts, no library. Each takes a holder element and redraws itself when its width changes. */
const Charts = (() => {
  const NS = "http://www.w3.org/2000/svg";
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const RAMP = ["--q0", "--q1", "--q2", "--q3", "--q4", "--q5"].map(css);
  const SERIES = [0, 1, 2, 3, 4, 5, 6, 7].map((i) => css(`--s${i}`));

  function el(tag, attrs = {}, ...kids) {
    const e = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) if (v !== null && v !== undefined) e.setAttribute(k, v);
    for (const k of kids) e.append(k);
    return e;
  }
  const compact = (v) => (v >= 1e6 ? +(v / 1e6).toFixed(1) + "M" : v >= 1e4 ? +(v / 1e3).toFixed(1) + "K" : (+v.toFixed(2)).toLocaleString());

  function ticks(max, n = 4) {
    if (!(max > 0)) return [0, 1];
    const raw = max / n, p = 10 ** Math.floor(Math.log10(raw));
    const step = (raw < 10 ? [1, 2, 5, 10] : [1, 2, 2.5, 5, 10]).map((m) => m * p).find((s) => s >= raw * 0.999);
    const out = [];
    for (let v = 0; v < max + step * 0.999; v += step) out.push(+v.toPrecision(10));
    return out;
  }

  // ---------------------------------------------------------------- tooltip
  const tip = document.createElement("div");
  tip.id = "tip";
  document.addEventListener("DOMContentLoaded", () => document.body.append(tip));
  document.body && document.body.append(tip);
  function showTip(ev, title, rows = []) {
    tip.replaceChildren();
    const b = document.createElement("b");
    b.textContent = title;
    tip.append(b);
    for (const r of rows) {
      const d = document.createElement("div");
      if (r.color) { const s = document.createElement("span"); s.className = "dot"; s.style.background = r.color; d.append(s); }
      d.append(r.name);
      if (r.value !== undefined) { const v = document.createElement("em"); v.textContent = r.value; d.append(v); }
      tip.append(d);
    }
    tip.style.display = "block";
    const w = tip.offsetWidth, h = tip.offsetHeight;
    tip.style.left = Math.max(6, Math.min(innerWidth - w - 6, ev.clientX + 14 + w > innerWidth ? ev.clientX - w - 14 : ev.clientX + 14)) + "px";
    tip.style.top = Math.max(6, Math.min(innerHeight - h - 6, ev.clientY + 14)) + "px";
  }
  const hideTip = () => { tip.style.display = "none"; };
  addEventListener("scroll", hideTip, true);

  // ---------------------------------------------------------------- frame
  const seen = new ResizeObserver((list) => {
    for (const { target, contentRect } of list) {
      const w = Math.round(contentRect.width);
      if (w > 40 && target._draw && Math.abs(w - (target._w || 0)) > 2) { target._w = w; target.replaceChildren(...[target._draw(w)].flat()); }
    }
  });
  function holder(parent, draw, label) {
    const d = document.createElement("div");
    d.className = "chart";
    d._draw = draw;
    if (label) { d.setAttribute("role", "img"); d.setAttribute("aria-label", label); }
    d.addEventListener("pointerleave", hideTip);
    parent.append(d);
    seen.observe(d);
    return d;
  }
  function legend(parent, series) {
    if (series.length < 2) return;
    const l = document.createElement("div");
    l.className = "legend";
    for (const s of series) {
      const x = document.createElement("span"), d = document.createElement("i");
      d.className = "dot"; d.style.background = s.color;
      x.append(d, s.name);
      l.append(x);
    }
    parent.append(l);
  }
  /** Which labels of a crowded axis to print. */
  function thin(n, room, need) { return Math.max(1, Math.ceil((n * need) / room)); }

  function yAxis(svg, max, H, L, W, T, B, fmt) {
    const ts = ticks(max, H > 170 ? 4 : 3), top = ts[ts.length - 1], y = (v) => T + (H - T - B) * (1 - v / top);
    for (const t of ts) {
      svg.append(el("line", { x1: L, x2: W, y1: y(t), y2: y(t), class: t ? "grid-line" : "axis" }));
      svg.append(Object.assign(el("text", { x: L - 7, y: y(t) + 4, "text-anchor": "end" }), { textContent: fmt(t) }));
    }
    return y;
  }
  function xLabels(svg, xs, at, W, L, H, fmt, need = 52) {
    const skip = thin(xs.length, W - L, need);
    let end = -99;
    xs.forEach((x, i) => {
      if (i % skip) return;
      const t = fmt(x), w = t.length * 6.1, c = Math.min(at(i), W - w / 2 - 1);
      if (!t || c - w / 2 < end + 6 || c < at(i) - 24) return;
      svg.append(Object.assign(el("text", { x: c, y: H - 5, "text-anchor": "middle" }), { textContent: t }));
      end = c + w / 2;
    });
  }

  /** Columns, stacked when there is more than one series. */
  function columns(parent, { x, series, height = 200, fmtX = String, fmtTip = fmtX, fmtY = compact, unit = "", onPick, label, need }) {
    series = series.map((s, i) => ({ color: SERIES[i], ...s }));
    legend(parent, series);
    const total = x.map((_, i) => series.reduce((a, s) => a + (s.y[i] || 0), 0));
    return holder(parent, (W) => {
      const svg = el("svg", { height, viewBox: `0 0 ${W} ${height}` }), L = 40, T = 10, B = 24;
      const y = yAxis(svg, Math.max(...total, 0) && Math.max(...total, 3), height, L, W, T, B, fmtY), slot = (W - L) / x.length;
      const bw = Math.max(1, Math.min(24, slot - Math.max(1, Math.min(3, slot * 0.25))));
      x.forEach((v, i) => {
        const cx = L + slot * (i + 0.5);
        let base = 0;
        series.forEach((s, k) => {
          const n = s.y[i] || 0;
          if (!n) return;
          const top = y(base + n), bottom = y(base) - (base ? 2 : 0), last = !series.slice(k + 1).some((o) => o.y[i]);
          const h = Math.max(1, bottom - top), r = last ? Math.min(4, bw / 2, h) : 0, x0 = cx - bw / 2;
          svg.append(el("path", { d: `M${x0},${top + h}V${top + r}Q${x0},${top} ${x0 + r},${top}H${x0 + bw - r}Q${x0 + bw},${top} ${x0 + bw},${top + r}V${top + h}Z`, fill: s.color }));
          base += n;
        });
        const hit = el("rect", { x: L + slot * i, y: 0, width: slot, height: height - B, fill: "transparent", class: onPick ? "hot" : null });
        hit.addEventListener("pointermove", (ev) => showTip(ev, fmtTip(v), series.length > 1
          ? [...series.map((s) => ({ name: s.name, value: fmtY(s.y[i] || 0), color: s.color })), { name: "Total", value: fmtY(total[i]) }]
          : [{ name: unit || series[0].name, value: (series[0].y[i] || 0).toLocaleString(undefined, { maximumFractionDigits: 1 }) }]));
        if (onPick) hit.addEventListener("click", () => onPick(v));
        svg.append(hit);
      });
      xLabels(svg, x, (i) => L + slot * (i + 0.5), W, L, height, fmtX, need);
      return svg;
    }, label);
  }

  /** Lines. A null is a gap. band: {low, high} for the first series. mark: index from which it is a forecast. */
  function lines(parent, { x, series, height = 220, fmtX = String, fmtTip = fmtX, fmtY = compact, area, band, mark, markText, refs = [], zero = true, label, need, onPick }) {
    series = series.map((s, i) => ({ color: SERIES[i % 8], ...s }));
    legend(parent, series);
    const all = series.flatMap((s) => s.y).concat(band ? band.high : [], refs.map((r) => r.y)).filter((v) => v !== null && v !== undefined);
    return holder(parent, (W) => {
      const svg = el("svg", { height, viewBox: `0 0 ${W} ${height}` }), L = 40, T = 12, B = 24, R = 8;
      const y = yAxis(svg, Math.max(...all, 0), height, L, W, T, B, fmtY), at = (i) => L + (x.length > 1 ? ((W - L - R) * i) / (x.length - 1) : (W - L) / 2);
      if (mark !== undefined && mark < x.length) {
        svg.append(el("rect", { x: at(mark), y: T, width: W - R - at(mark), height: height - T - B, fill: "#ffffff06" }));
        svg.append(Object.assign(el("text", { x: at(mark) + 6, y: T + 11 }), { textContent: markText || "" }));
      }
      if (band) {
        const pts = x.map((_, i) => i).filter((i) => band.low[i] !== null && band.low[i] !== undefined);
        if (pts.length) svg.append(el("path", { d: "M" + pts.map((i) => `${at(i)},${y(band.high[i])}`).join("L") + "L" + pts.reverse().map((i) => `${at(i)},${y(band.low[i])}`).join("L") + "Z", fill: series[0].color, opacity: 0.16 }));
      }
      for (const s of series) {
        let d = "", run = [], fills = "";
        const flush = () => { if (area && run.length > 1) fills += `M${run[0][0]},${y(0)}L${run.map((p) => p.join(",")).join("L")}L${run[run.length - 1][0]},${y(0)}Z`; run = []; };
        s.y.forEach((v, i) => {
          if (v === null || v === undefined) { flush(); return; }
          const p = [at(i), y(v)];
          d += (run.length ? "L" : "M") + p.join(",");
          if (!run.length && (s.y[i + 1] === null || s.y[i + 1] === undefined)) svg.append(el("circle", { cx: p[0], cy: p[1], r: 2.5, fill: s.color }));
          run.push(p);
        });
        flush();
        if (area) svg.append(el("path", { d: fills, fill: s.color, opacity: 0.12 }));
        svg.append(el("path", { d, fill: "none", stroke: s.color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }));
      }
      for (const r of refs) {
        svg.append(el("line", { x1: L, x2: W, y1: y(r.y), y2: y(r.y), stroke: css("--ink-3"), "stroke-width": 1.5, "stroke-dasharray": "6 4" }));
        svg.append(Object.assign(el("text", { x: W, y: y(r.y) - 5, "text-anchor": "end", class: "lab" }), { textContent: r.name }));
      }
      const cross = el("line", { y1: T, y2: height - B, stroke: css("--line-2"), visibility: "hidden" }), dots = series.map((s) => el("circle", { r: 4.5, fill: s.color, stroke: css("--surface"), "stroke-width": 2, visibility: "hidden" }));
      const hit = el("rect", { x: L - 6, y: 0, width: Math.max(1, W - L + 6), height: height - B, fill: "transparent", class: onPick ? "hot" : null });
      const near = (ev) => { const b = svg.getBoundingClientRect(); return Math.max(0, Math.min(x.length - 1, Math.round(((ev.clientX - b.left - L) / (W - L - R)) * (x.length - 1)))) || 0; };
      hit.addEventListener("pointermove", (ev) => {
        const i = near(ev);
        cross.setAttribute("x1", at(i)); cross.setAttribute("x2", at(i)); cross.setAttribute("visibility", "visible");
        const rows = [];
        series.forEach((s, k) => {
          const v = s.y[i], on = v !== null && v !== undefined;
          dots[k].setAttribute("visibility", on ? "visible" : "hidden");
          if (on) { dots[k].setAttribute("cx", at(i)); dots[k].setAttribute("cy", y(v)); rows.push({ name: s.name, value: fmtY(v), color: s.color, v }); }
        });
        rows.sort((a, b) => b.v - a.v);
        if (band && band.low[i] !== null && band.low[i] !== undefined) rows.push({ name: "Likely range", value: `${fmtY(Math.round(band.low[i]))} to ${fmtY(Math.round(band.high[i]))}` });
        showTip(ev, fmtTip(x[i]), rows.length ? rows : [{ name: "No data" }]);
      });
      hit.addEventListener("pointerleave", () => { cross.setAttribute("visibility", "hidden"); dots.forEach((d) => d.setAttribute("visibility", "hidden")); });
      if (onPick) hit.addEventListener("click", (ev) => onPick(x[near(ev)]));
      svg.append(cross, ...dots, hit);
      xLabels(svg, x, at, W, L, height, fmtX, need);
      return svg;
    }, label);
  }

  /** Horizontal bars, one row per thing. */
  function bars(parent, rows, { fmt = compact, max } = {}) {
    const top = max || Math.max(...rows.map((r) => r.value), 0) || 1, box = document.createElement("div");
    box.className = "bars";
    for (const r of rows) {
      const b = document.createElement(r.onPick ? "button" : "div"), n = document.createElement("span"), t = document.createElement("span"), i = document.createElement("i"), v = document.createElement("span");
      b.className = "bar"; n.className = "name"; t.className = "track";
      n.textContent = r.name; n.title = r.name; v.textContent = fmt(r.value);
      i.style.width = `calc((100% - 62px) * ${r.value / top})`;
      if (r.color) i.style.background = r.color;
      t.append(i, v); b.append(n, t);
      if (r.onPick) b.addEventListener("click", r.onPick);
      if (r.tip) { b.addEventListener("pointermove", (ev) => showTip(ev, r.name, r.tip)); b.addEventListener("pointerleave", hideTip); }
      box.append(b);
    }
    parent.append(box);
    return box;
  }

  const shade = (v, max) => (v === null || v === undefined ? "transparent" : v <= 0 ? RAMP[0] : RAMP[Math.max(1, Math.min(5, Math.ceil(Math.sqrt(v / max) * 5)))]);
  function scale(parent, low, high) {
    const s = document.createElement("div");
    s.className = "scale";
    s.append(low);
    for (const c of RAMP) { const i = document.createElement("i"); i.style.background = c; s.append(i); }
    s.append(high);
    parent.append(s);
  }

  /** Rows of cells. rows: [{name, cells, onPick}], cols: names. perRow: each row has its own scale. */
  function heat(parent, { rows, cols, fmtCol = String, tipCol = fmtCol, fmt = compact, perRow, cell = 19, nameW = 160, need = 30, low = "none", high = "most", onCell, label }) {
    const max = Math.max(...rows.flatMap((r) => r.cells.map((c) => c || 0)), 0) || 1;
    const h = holder(parent, (W) => {
      const L = Math.min(nameW, W * 0.36), cw = (W - L) / cols.length, H = rows.length * cell + 22, svg = el("svg", { height: H, viewBox: `0 0 ${W} ${H}` });
      rows.forEach((r, j) => {
        const m = perRow ? Math.max(...r.cells.map((c) => c || 0), 0) || 1 : max;
        const t = el("text", { x: L - 9, y: j * cell + cell / 2 + 4, "text-anchor": "end", class: "lab" + (r.onPick ? " hot" : "") });
        const room = Math.floor((L - 9) / 6.4);
        t.textContent = r.name.length > room ? r.name.slice(0, room - 1) + "…" : r.name;
        if (r.onPick) t.addEventListener("click", r.onPick);
        svg.append(t);
        r.cells.forEach((v, i) => {
          const c = el("rect", { x: L + cw * i, y: j * cell, width: Math.max(0.5, cw - (cw > 6 ? 2 : 0.6)), height: cell - 2, rx: Math.min(2.5, cw / 4), fill: shade(v, m), class: onCell ? "hot" : null });
          c.addEventListener("pointermove", (ev) => showTip(ev, r.name, [{ name: tipCol(cols[i], i), value: v === null || v === undefined ? "not listening" : fmt(v) }]));
          if (onCell) c.addEventListener("click", () => onCell(r, i));
          svg.append(c);
        });
      });
      const skip = thin(cols.length, W - L, need);
      cols.forEach((c, i) => { if (i % skip === 0) { const s = fmtCol(c, i); if (s) svg.append(Object.assign(el("text", { x: L + cw * (i + 0.5), y: H - 5, "text-anchor": "middle" }), { textContent: s })); } });
      return svg;
    }, label);
    scale(parent, low, high);
    return h;
  }

  /** One year, a square per day. */
  function calendar(parent, { year, value, tipRows, onPick, label }) {
    const start = new Date(year, 0, 1), first = (start.getDay() + 6) % 7, days = new Date(year, 1, 29).getMonth() === 1 ? 366 : 365, vals = [];
    for (let i = 0; i < days; i++) { const d = new Date(year, 0, 1 + i); vals.push([d, value(isoDay(d))]); }
    const max = Math.max(...vals.map((v) => v[1] || 0), 1);
    holder(parent, (W) => {
      const L = 28, c = Math.min(20, (W - L) / 53.5), H = c * 7 + 20, svg = el("svg", { height: H, viewBox: `0 0 ${W} ${H}` });
      ["Mon", "", "Wed", "", "Fri", "", ""].forEach((t, i) => t && svg.append(Object.assign(el("text", { x: 0, y: 18 + c * i + c / 2 + 3 }), { textContent: t })));
      vals.forEach(([d, v], i) => {
        const w = Math.floor((i + first) / 7), k = (i + first) % 7;
        if (d.getDate() === 1) svg.append(Object.assign(el("text", { x: L + c * w, y: 11 }), { textContent: d.toLocaleDateString(undefined, { month: "short" }) }));
        const r = el("rect", { x: L + c * w, y: 18 + c * k, width: c - 2, height: c - 2, rx: 2.5, fill: v === null || v === undefined ? "none" : shade(v, max), stroke: v === null || v === undefined ? css("--line") : null, class: v && onPick ? "hot" : null });
        r.addEventListener("pointermove", (ev) => showTip(ev, d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "long", year: "numeric" }), tipRows(isoDay(d))));
        if (v && onPick) r.addEventListener("click", () => onPick(isoDay(d)));
        svg.append(r);
      });
      return svg;
    }, label);
    scale(parent, "quiet", "busy");
  }
  const isoDay = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

  /** Bars floating on a common scale: rows [{name, spans: [{a, b, color, line}], lines, dot}]. */
  function spans(parent, { rows, min, max, ticks: marks, zero, nameW = 170, cell = 24, label }) {
    return holder(parent, (W) => {
      const L = Math.min(nameW, W * 0.36), H = rows.reduce((a, r) => a + Math.max(cell, (r.lines || 1) * 9 + 8), 0) + 24, svg = el("svg", { height: H, viewBox: `0 0 ${W} ${H}` });
      const at = (v) => L + ((W - L - 10) * (Math.max(min, Math.min(max, v)) - min)) / (max - min);
      for (const [v, t] of marks) {
        svg.append(el("line", { x1: at(v), x2: at(v), y1: 0, y2: H - 20, class: v === zero ? "axis" : "grid-line" }));
        svg.append(Object.assign(el("text", { x: at(v), y: H - 5, "text-anchor": "middle" }), { textContent: t }));
      }
      let y = 0;
      for (const r of rows) {
        const many = r.lines || 1, h = Math.max(cell, many * 9 + 8), t = el("text", { x: L - 9, y: y + h / 2 + 4, "text-anchor": "end", class: "lab" + (r.onPick ? " hot" : "") }), room = Math.floor((L - 9) / 6.4);
        t.textContent = r.name.length > room ? r.name.slice(0, room - 1) + "…" : r.name;
        if (r.onPick) t.addEventListener("click", r.onPick);
        svg.append(t);
        const bar = many > 1 ? 7 : 11, gap = (h - many * (bar + 2)) / 2;
        r.spans.forEach((s) => svg.append(el("rect", { x: at(s.a), y: y + gap + (s.line || 0) * (bar + 2), width: Math.max(3, at(s.b) - at(s.a)), height: bar, rx: 3.5, fill: s.color || SERIES[0], opacity: s.faint ? 0.45 : 1 })));
        if (r.dot !== undefined) svg.append(el("circle", { cx: at(r.dot), cy: y + h / 2, r: 5, fill: css("--ink"), stroke: css("--surface"), "stroke-width": 2 }));
        const hit = el("rect", { x: L, y, width: W - L, height: h, fill: "transparent" });
        hit.addEventListener("pointermove", (ev) => showTip(ev, r.name, r.tip || []));
        svg.append(hit);
        y += h;
      }
      return svg;
    }, label);
  }

  /** The hours of a day as a clock: midnight on top, longer spokes are busier hours. */
  function clock(parent, { values, height = 260, fmtHour, name = "Detections", label }) {
    const top = Math.max(...values, 1);
    return holder(parent, (W) => {
      const svg = el("svg", { height, viewBox: `0 0 ${W} ${height}` }), cx = W / 2, cy = height / 2, R = Math.min(W, height) / 2 - 18, r0 = R * 0.26;
      const at = (a, r) => [cx + r * Math.sin(a), cy - r * Math.cos(a)];
      for (const f of [0.5, 1]) svg.append(el("circle", { cx, cy, r: r0 + (R - r0) * f, fill: "none", class: "grid-line" }));
      values.forEach((v, i) => {
        const a = (i / 24) * 2 * Math.PI + 0.025, b = ((i + 1) / 24) * 2 * Math.PI - 0.025, wedge = (r) => `M${at(a, r0)}L${at(a, r)}A${r},${r} 0 0 1 ${at(b, r)}L${at(b, r0)}A${r0},${r0} 0 0 0 ${at(a, r0)}Z`;
        if (v) svg.append(el("path", { d: wedge(r0 + Math.max(2, (R - r0) * (v / top))), fill: SERIES[0] }));
        const hit = el("path", { d: wedge(R), fill: "transparent" });
        hit.addEventListener("pointermove", (ev) => showTip(ev, `${fmtHour(i)} to ${fmtHour((i + 1) % 24)}`, [{ name, value: v.toLocaleString() }]));
        svg.append(hit);
      });
      for (const i of [0, 6, 12, 18]) { const [x, y] = at((i / 24) * 2 * Math.PI, R + 10); svg.append(Object.assign(el("text", { x, y: y + 4, "text-anchor": i === 6 ? "start" : i === 18 ? "end" : "middle" }), { textContent: fmtHour(i) })); }
      return svg;
    }, label);
  }

  /** Rarity against evidence: points [{x, y, name, color, tip, onPick}], both 0-100. */
  function scatter(parent, { points, height = 340, xName, yName, corners = [], label }) {
    return holder(parent, (W) => {
      const L = 40, B = 38, T = 10, R = 12, svg = el("svg", { height, viewBox: `0 0 ${W} ${height}` }), px = (v) => L + ((W - L - R) * v) / 100, py = (v) => T + (height - T - B) * (1 - v / 100);
      for (const t of [0, 20, 40, 60, 80, 100]) {
        svg.append(el("line", { x1: L, x2: W - R, y1: py(t), y2: py(t), class: t ? "grid-line" : "axis" }), Object.assign(el("text", { x: L - 7, y: py(t) + 4, "text-anchor": "end" }), { textContent: t }));
        svg.append(Object.assign(el("text", { x: px(t), y: height - 20, "text-anchor": "middle" }), { textContent: t }));
      }
      for (const c of corners) svg.append(el("rect", { x: px(c.x0), y: py(c.y1), width: px(c.x1) - px(c.x0), height: py(c.y0) - py(c.y1), fill: c.color, opacity: 0.09 }), Object.assign(el("text", { x: px(c.x1) - 8, y: py(c.y1) + 16, "text-anchor": "end", class: "lab" }), { textContent: c.name }));
      svg.append(Object.assign(el("text", { x: (L + W) / 2, y: height - 3, "text-anchor": "middle", class: "lab" }), { textContent: xName }));
      svg.append(Object.assign(el("text", { x: 11, y: height / 2, "text-anchor": "middle", class: "lab", transform: `rotate(-90 11 ${height / 2})` }), { textContent: yName }));
      for (const p of points) {
        const c = el("circle", { cx: px(p.x), cy: py(p.y), r: 6, fill: p.color, stroke: css("--surface"), "stroke-width": 2, class: "hot" });
        const g = el("circle", { cx: px(p.x), cy: py(p.y), r: 13, fill: "transparent", class: "hot" });
        for (const o of [c, g]) { o.addEventListener("pointermove", (ev) => showTip(ev, p.name, p.tip)); if (p.onPick) o.addEventListener("click", p.onPick); }
        svg.append(c, g);
      }
      // a name goes right of its dot, else left, above or below; where nothing is free the tooltip has it
      const taken = points.map((p) => [px(p.x) - 7, py(p.y) - 7, 14, 14]);
      for (const p of points.filter((q) => q.named)) {
        const w = p.name.length * 6.5, cx = px(p.x), cy = py(p.y);
        const spot = [[cx + 10, cy - 7], [cx - 10 - w, cy - 7], [cx - w / 2, cy - 23], [cx - w / 2, cy + 9]].find(([x, y]) => x > L && x + w < W && y > 0 && !taken.some((t) => x < t[0] + t[2] && x + w > t[0] && y < t[1] + t[3] && y + 14 > t[1]));
        if (!spot) continue;
        taken.push([...spot, w, 14]);
        svg.append(Object.assign(el("text", { x: spot[0], y: spot[1] + 11, class: "lab" }), { textContent: p.name }));
      }
      return svg;
    }, label);
  }

  function spark(values, { w = 110, h = 26, color = SERIES[0] } = {}) {
    const max = Math.max(...values, 1), svg = el("svg", { width: w, height: h, viewBox: `0 0 ${w} ${h}`, "aria-hidden": "true" }), at = (i) => (values.length > 1 ? 1 + ((w - 2) * i) / (values.length - 1) : w / 2), y = (v) => h - 2 - (h - 5) * (v / max);
    const pts = values.map((v, i) => `${at(i).toFixed(1)},${y(v).toFixed(1)}`);
    svg.append(el("path", { d: `M${at(0)},${h - 2}L${pts.join("L")}L${at(values.length - 1)},${h - 2}Z`, fill: color, opacity: 0.16 }), el("path", { d: "M" + pts.join("L"), fill: "none", stroke: color, "stroke-width": 1.5, "stroke-linejoin": "round" }));
    return svg;
  }
  return { columns, lines, bars, clock, heat, calendar, spans, scatter, spark, compact, SERIES, RAMP, showTip, hideTip, isoDay };
})();
