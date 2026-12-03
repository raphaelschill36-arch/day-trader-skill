"use strict";
(() => {
const $ = (s, r) => (r || document).querySelector(s);
const NS = "http://www.w3.org/2000/svg";
const svg = (tag, attrs, parent) => { const n = document.createElementNS(NS, tag); for (const k in attrs || {}) n.setAttribute(k, attrs[k]); if (parent) parent.appendChild(n); return n; };
const esc = s => String(s).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const nf = (v, d, sign) => v == null || isNaN(v) ? "-" : v.toLocaleString("de-DE", {minimumFractionDigits: d, maximumFractionDigits: d, signDisplay: sign ? "exceptZero" : "auto"});
const pct = (v, d = 1) => v == null ? "-" : nf(v * 100, d, true) + "\u00a0%";
const pp = (v, d = 1) => v == null ? "-" : nf(v, d, true) + "\u00a0PP";
const usd = v => v == null ? "-" : nf(v, 0) + " $";
const px = v => nf(v, 2);
const day = d => new Date(d + "T12:00:00").toLocaleDateString("de-DE", {day: "numeric", month: "short"});
const dayY = d => new Date(d + "T12:00:00").toLocaleDateString("de-DE", {day: "numeric", month: "short", year: "numeric"});
const reduce = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const api = async (p) => { const r = await fetch(p), j = await r.json(); if (!r.ok) throw new Error(j.error || r.statusText); return j; };

const Q = {Leading: ["lead", "Führend"], Improving: ["impr", "Verbessernd"], Weakening: ["weak", "Nachlassend"], Lagging: ["lag", "Zurückliegend"]};
const PERIODS = [["ret5", "1W"], ["ret20", "1M"], ["ret60", "3M"], ["ret120", "6M"], ["retytd", "YTD"]];
const PNAME = {ret5: "1 Woche", ret20: "1 Monat", ret60: "3 Monate", ret120: "6 Monate", retytd: "seit Jahresanfang"};
const SPEEDS = [["Langsam", 0.4], ["Normal", 1], ["Schnell", 4]];   // weeks per second
const S = {past: "rel60", now: "rel5", breadth: {}, speed: 0.4, cache: {}, data: null, t: 0, N: 0, period: "ret60", sel: null, hover: null, raf: 0, playing: false, bub: {}, last: null};

// ---------------------------------------------------------------- map
const M = {l: 52, r: 16, t: 18, b: 38};
let W = 720, H = 540, X, Y, mapG;
function qOf(x, y) { return x >= 100 ? (y >= 100 ? "Leading" : "Weakening") : (y >= 100 ? "Improving" : "Lagging"); }
function buildMap() {
  const map = $("#map"); map.innerHTML = "";
  W = Math.max(300, Math.round(map.parentNode.clientWidth - 40)); H = Math.round(Math.max(360, Math.min(560, W * 0.78))); M.l = W < 500 ? 30 : 52;   // 1 unit = 1 CSS pixel, so text keeps its size on a phone
  map.setAttribute("viewBox", "0 0 " + W + " " + H);
  const all = [].concat(...S.data.sectors.map(s => s.rrg.tail));
  const ex = Math.max(...all.map(p => Math.abs(p[0] - 100))) + .5, ey = Math.max(...all.map(p => Math.abs(p[1] - 100))) + .5;
  X = v => M.l + (W - M.l - M.r) * (v - (100 - ex)) / (2 * ex);
  Y = v => M.t + (H - M.t - M.b) * (1 - (v - (100 - ey)) / (2 * ey));
  const x0 = X(100), y0 = Y(100);
  [["Improving", M.l, M.t, x0 - M.l, y0 - M.t], ["Leading", x0, M.t, W - M.r - x0, y0 - M.t], ["Lagging", M.l, y0, x0 - M.l, H - M.b - y0], ["Weakening", x0, y0, W - M.r - x0, H - M.b - y0]].forEach(([q, x, y, w, h]) => {
    svg("rect", {x, y, width: w, height: h, fill: "var(--" + Q[q][0] + "-t)"}, map);
    const left = q === "Improving" || q === "Lagging", top = q === "Improving" || q === "Leading";
    const t = svg("text", {x: left ? x + 10 : x + w - 10, y: top ? y + 20 : y + h - 10, "text-anchor": left ? "start" : "end", class: "q-label", fill: "var(--" + Q[q][0] + ")"}, map); t.textContent = Q[q][1];
  });
  svg("line", {x1: x0, x2: x0, y1: M.t, y2: H - M.b, class: "grid-l"}, map);
  svg("line", {x1: M.l, x2: W - M.r, y1: y0, y2: y0, class: "grid-l"}, map);
  let t = svg("text", {x: (M.l + W - M.r) / 2, y: H - 10, "text-anchor": "middle", class: "axis-t"}, map); t.textContent = "Relative Stärke gegen SPY  →";
  t = svg("text", {transform: "translate(" + (M.l > 40 ? 14 : 10) + " " + ((M.t + H - M.b) / 2) + ") rotate(-90)", "text-anchor": "middle", class: "axis-t"}, map); t.textContent = "Momentum  →";
  S.wk = $("#wk-text");
  mapG = svg("g", {}, map);
  S.bub = {};
  S.data.sectors.forEach(s => {
    const g = svg("g", {class: "bub", tabindex: 0, role: "button", "aria-pressed": "false"}, mapG);
    const tail = svg("polyline", {class: "tail"}, g);
    const dots = []; for (let k = 0; k < 6; k++) dots.push(svg("circle", {r: 2.8, opacity: 0}, g));
    const body = svg("g", {}, g);
    if (s.signal.signal !== "keins") svg("circle", {class: "halo", r: 19, stroke: "var(--lead)"}, body);
    const core = svg("circle", {class: "core", r: 19}, body);
    svg("circle", {class: "ring", r: 24}, body);
    const tx = svg("text", {"text-anchor": "middle", y: 3.5}, body); tx.textContent = s.etf;
    g.addEventListener("click", () => openSheet(s.etf));
    g.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openSheet(s.etf); } });
    g.addEventListener("pointerenter", () => hover(s.etf)); g.addEventListener("focus", () => hover(s.etf));
    g.addEventListener("pointerleave", () => hover(null)); g.addEventListener("blur", () => hover(null));
    S.bub[s.etf] = {g, tail, dots, body, core, s};
  });
}
const lerp = (a, b, f) => a + (b - a) * f;
function point(s, t) { const i = Math.min(Math.floor(t), S.N - 1), j = Math.min(i + 1, S.N - 1), f = t - i, a = s.rrg.tail[i], b = s.rrg.tail[j]; return [lerp(a[0], b[0], f), lerp(a[1], b[1], f)]; }
function render(t) {
  S.t = t;
  const i = Math.floor(t), keys = Object.keys(S.bub), pos = {}, raw = {};
  keys.forEach(k => { const p = point(S.bub[k].s, t); raw[k] = p; pos[k] = [X(p[0]), Y(p[1])]; });
  for (let it = 0; it < 8; it++) for (let a = 0; a < keys.length; a++) for (let c = a + 1; c < keys.length; c++) {      // keep touching bubbles readable
    const A = pos[keys[a]], B = pos[keys[c]]; let dx = B[0] - A[0], dy = B[1] - A[1], d = Math.hypot(dx, dy);
    if (d < 40) { if (d < .01) { dx = 1; dy = 0; d = 1; } const m = (40 - d) / 2 / d; A[0] -= dx * m; A[1] -= dy * m; B[0] += dx * m; B[1] += dy * m; }
  }
  keys.forEach(k => {
    const b = S.bub[k], s = b.s, p = raw[k], pts = [], q = qOf(p[0], p[1]);
    for (let w = Math.max(0, i - 5); w <= i; w++) pts.push(X(s.rrg.tail[w][0]).toFixed(1) + "," + Y(s.rrg.tail[w][1]).toFixed(1));
    pts.push(pos[k][0].toFixed(1) + "," + pos[k][1].toFixed(1));
    b.dots.forEach((c, n) => { const w = i - 5 + n; if (w < 0 || w > i) { c.setAttribute("opacity", 0); return; } c.setAttribute("cx", X(s.rrg.tail[w][0]).toFixed(1)); c.setAttribute("cy", Y(s.rrg.tail[w][1]).toFixed(1)); c.setAttribute("fill", "var(--" + Q[q][0] + ")"); c.setAttribute("opacity", (.25 + .15 * n).toFixed(2)); });
    b.tail.setAttribute("points", pts.join(" ")); b.tail.setAttribute("stroke", "var(--" + Q[q][0] + ")"); b.tail.setAttribute("opacity", ".5");
    b.body.setAttribute("transform", "translate(" + pos[k][0].toFixed(1) + " " + pos[k][1].toFixed(1) + ")");
    b.core.setAttribute("fill", "var(--" + Q[q][0] + ")");
    b.g.setAttribute("aria-label", s.etf + " " + s.name + ", " + Q[q][1] + ", Stärke " + nf(p[0], 1) + ", Momentum " + nf(p[1], 1));
  });
  const w = Math.round(t);
  $("#weeks").value = w; $("#week-label").textContent = day(S.data.sectors[0].rrg.tail[w][2]);
  S.wk.textContent = "Woche bis " + day(S.data.sectors[0].rrg.tail[w][2]) + "  (" + (w + 1) + "/" + S.N + ")";
  $("#prev").disabled = w <= 0; $("#next").disabled = w >= S.N - 1;
  if (S.hover) hover(S.hover, true);
}
function tween(to, ms, linear) {
  cancelAnimationFrame(S.raf);
  if (reduce() || ms <= 0) { render(to); setPlaying(false); return; }
  const from = S.t, t0 = performance.now();
  const step = now => {
    const f = Math.max(0, Math.min(1, (now - t0) / ms)), e = linear ? f : 1 - Math.pow(1 - f, 3);
    render(lerp(from, to, e));
    if (f < 1) S.raf = requestAnimationFrame(step); else setPlaying(false);
  };
  setPlaying(true); S.raf = requestAnimationFrame(step);
}
function setPlaying(on) {
  S.playing = on;
  $("#play-ico").setAttribute("d", on ? "M7 5h4v14H7zM13 5h4v14h-4z" : "M8 5v14l11-7z");
  $("#play").setAttribute("aria-label", on ? "Pausieren" : "Rotation abspielen");
}
function hover(etf, keep) {
  S.hover = etf;
  const ro = $("#readout");
  for (const k in S.bub) S.bub[k].g.classList.toggle("dim", !!etf && k !== etf);
  if (!etf) { ro.innerHTML = S.sel ? "" : "Wähle einen Sektor."; return; }
  const b = S.bub[etf], s = b.s, p = point(s, S.t), q = qOf(p[0], p[1]);
  ro.innerHTML = '<span class="dot" style="background:var(--' + Q[q][0] + ')"></span><b>' + s.etf + " " + esc(s.name) + "</b> · " + Q[q][1] + " · Stärke " + nf(p[0], 1) + ", Momentum " + nf(p[1], 1) + " · " + PNAME[S.period] + " " + pct(s[S.period]) + " · Tempo gegen SPY " + pp(s.pace5, 2) + " pro Tag";
}

// ---------------------------------------------------------------- ranking
function chips(s) {
  const q = Q[s.rrg.quadrant];
  return '<span class="chip ' + q[0] + '"><span class="dot" style="background:currentColor;margin:0"></span>' + q[1] + "</span>" + (s.signal.signal !== "keins" ? '<span class="chip sig">Signal ' + s.signal.signal + "</span>" : "");
}
function buildRank() {
  const ol = $("#rank"); ol.innerHTML = "";
  S.data.sectors.forEach(s => {
    const li = document.createElement("li"); li.dataset.etf = s.etf;
    li.innerHTML = '<button class="row" type="button"><span class="nm"><span class="t1"><b>' + s.etf + "</b> " + esc(s.name) + '</span><span class="chips">' + chips(s) + '</span></span><span class="bar-wrap"><span class="bar"></span></span><span class="val"></span></button>';
    const btn = $("button", li);
    btn.addEventListener("click", () => openSheet(s.etf));
    btn.addEventListener("pointerenter", () => hover(s.etf)); btn.addEventListener("pointerleave", () => hover(null));
    btn.addEventListener("focus", () => hover(s.etf)); btn.addEventListener("blur", () => hover(null));
    ol.appendChild(li);
  });
  paintRank(true);
}
function paintRank(first) {
  const key = S.period, ol = $("#rank"), items = [...ol.children];
  const before = new Map(items.map(li => [li, li.getBoundingClientRect().top]));
  items.sort((a, b) => (S.data.sectors.find(s => s.etf === b.dataset.etf)[key] || 0) - (S.data.sectors.find(s => s.etf === a.dataset.etf)[key] || 0));
  items.forEach(li => ol.appendChild(li));
  const vals = S.data.sectors.map(s => s[key] || 0).concat(0), lo = Math.min(...vals), hi = Math.max(...vals), span = (hi - lo) || 1, zero = (0 - lo) / span * 100;
  items.forEach((li, idx) => {
    const s = S.data.sectors.find(x => x.etf === li.dataset.etf), v = s[key] || 0, vp = (v - lo) / span * 100, bar = $(".bar", li);
    $(".bar-wrap", li).style.setProperty("--zero", zero + "%");
    $(".val", li).textContent = pct(v); $(".val", li).className = "val " + (v >= 0 ? "up" : "dn");
    bar.style.background = v >= 0 ? "var(--lead)" : "var(--lag)";
    const set = () => { bar.style.left = Math.min(zero, vp) + "%"; bar.style.width = Math.max(.6, Math.abs(vp - zero)) + "%"; };
    if (first) { bar.style.left = zero + "%"; bar.style.width = "0%"; setTimeout(() => requestAnimationFrame(set), reduce() ? 0 : 500 + idx * 45); } else set();
    $("button", li).setAttribute("aria-label", s.etf + " " + s.name + ", " + PNAME[key] + " " + pct(v) + ", " + Q[s.rrg.quadrant][1] + (s.signal.signal !== "keins" ? ", Signal " + s.signal.signal : ""));
    if (!first && !reduce()) {
      const d = before.get(li) - li.getBoundingClientRect().top;
      if (d) { li.style.transition = "none"; li.style.transform = "translateY(" + d + "px)"; li.getBoundingClientRect(); li.style.transition = "transform .6s cubic-bezier(.2,.8,.2,1)"; li.style.transform = ""; }
    }
  });
  $("#rank-sub").textContent = PNAME[key] + ". SPY: " + pct(S.data.benchmark[key]) + ". Sortiert nach Performance.";
}
function buildPeriods() {
  const box = $("#periods"); box.innerHTML = "";
  PERIODS.forEach(([k, l]) => {
    const b = document.createElement("button"); b.type = "button"; b.setAttribute("role", "radio"); b.textContent = l; b.dataset.k = k;
    b.setAttribute("aria-checked", String(k === S.period)); b.tabIndex = k === S.period ? 0 : -1;
    b.addEventListener("click", () => setPeriod(k));
    b.addEventListener("keydown", e => { const i = PERIODS.findIndex(p => p[0] === S.period); if (e.key === "ArrowRight" || e.key === "ArrowLeft") { e.preventDefault(); const n = PERIODS[(i + (e.key === "ArrowRight" ? 1 : PERIODS.length - 1)) % PERIODS.length][0]; setPeriod(n); $('[data-k="' + n + '"]', box).focus(); } });
    box.appendChild(b);
  });
}
function buildSpeed(play) {
  const box = $("#speed"); box.innerHTML = "";
  SPEEDS.forEach(([l, v]) => {
    const b = document.createElement("button"); b.type = "button"; b.setAttribute("role", "radio"); b.textContent = l; b.dataset.v = v;
    b.setAttribute("aria-checked", String(v === S.speed)); b.tabIndex = v === S.speed ? 0 : -1;
    b.addEventListener("click", () => {
      S.speed = v; box.querySelectorAll("button").forEach(x => { x.setAttribute("aria-checked", String(+x.dataset.v === v)); x.tabIndex = +x.dataset.v === v ? 0 : -1; });
      if (S.playing) play();      // carry on from here at the new speed
    });
    box.appendChild(b);
  });
}
function setPeriod(k) { S.period = k; $("#periods").querySelectorAll("button").forEach(b => { b.setAttribute("aria-checked", String(b.dataset.k === k)); b.tabIndex = b.dataset.k === k ? 0 : -1; }); paintRank(false); if (S.hover) hover(S.hover); }

// ---------------------------------------------------------------- plan ladder
function ladder(p) {
  const lv = [["Ziel 2R", p.partial_at, "up"], ["+1R", p.breakeven_at], ["Einstieg", p.entry], ["Stop", p.stop, "dn"]];
  const top = p.partial_at, bot = p.stop, h = 150, y = v => 20 + (h - 46) * (1 - (v - bot) / (top - bot || 1));
  let g = '<rect x="22" y="' + y(p.partial_at) + '" width="8" height="' + (y(p.entry) - y(p.partial_at)) + '" rx="4" fill="var(--lead)" opacity=".28"/><rect x="22" y="' + y(p.entry) + '" width="8" height="' + (y(p.stop) - y(p.entry)) + '" rx="4" fill="var(--lag)" opacity=".28"/>';
  lv.forEach(([n, v, c]) => { g += '<circle cx="26" cy="' + y(v) + '" r="5" fill="' + (c === "up" ? "var(--lead)" : c === "dn" ? "var(--lag)" : "var(--text)") + '"/><text class="lbl" x="38" y="' + (y(v) - 1) + '">' + n + '</text><text x="38" y="' + (y(v) + 11) + '">' + px(v) + "</text>"; });
  return '<svg class="ladder" viewBox="0 0 150 ' + h + '" width="150" height="' + h + '" role="img" aria-label="Preisleiter: Stop ' + px(p.stop) + ", Einstieg " + px(p.entry) + ", plus 1R " + px(p.breakeven_at) + ", Ziel plus 2R " + px(p.partial_at) + '">' + g + "</svg>";
}

// ---------------------------------------------------------------- ready cards
function buildReady() {
  const box = $("#ready-list"); box.innerHTML = "";
  const hit = S.data.sectors.filter(s => s.signal.signal !== "keins").sort((a, b) => (a.signal.signal === "stark" ? 0 : 1) - (b.signal.signal === "stark" ? 0 : 1));
  const card = (s, near) => {
    const g = s.signal, p = g.plan, b = document.createElement("button"); b.type = "button"; b.className = "rcard" + (near ? " near" : "");
    const missing = g.checks.filter(c => !c.ok).map(c => c.check.split(":")[0].replace(/ mindestens.*/, ""));
    b.innerHTML = "<div><h3>" + esc(s.name) + " " + s.etf + '</h3><div class="chips" style="margin-top:6px">' + (near ? '<span class="chip sig">' + g.checks.filter(c => c.ok).length + " von 6 erfüllt</span>" : '<span class="chip sig">Signal ' + g.signal + "</span>") + "</div>"
      + (near ? "<p>Es fehlt: <b>" + esc(missing.join(", ")) + "</b></p>" : "<p><b>" + p.tranche1 + " Stück</b> jetzt zu " + px(p.entry) + (p.tranche2 ? ", " + p.tranche2 + (p.tranche2_limit ? " als Limit auf " + px(p.tranche2_limit) : " ebenfalls jetzt") : "") + ".</p><p>Stop " + px(p.stop) + " (" + nf(-p.stop_pct, 1, true) + " %), höchster Verlust <b>" + usd(p.risk_usd) + "</b>. Position " + usd(p.position_usd) + ".</p>") + "</div>" + (near ? "" : ladder(p));
    if (near) b.style.gridTemplateColumns = "1fr";
    b.setAttribute("aria-label", s.etf + " " + s.name + (near ? ", " + g.checks.filter(c => c.ok).length + " von 6 Prüfpunkten, Details öffnen" : ", Signal " + g.signal + ", Details öffnen"));
    b.addEventListener("click", () => openSheet(s.etf));
    return b;
  };
  if (hit.length) hit.forEach(s => box.appendChild(card(s, false)));
  else {
    const e = document.createElement("div"); e.className = "empty"; e.textContent = "Zurzeit erfüllt kein Sektor die Regel. Am nächsten dran:"; box.appendChild(e);
    S.data.sectors.slice().sort((a, b) => b.signal.checks.filter(c => c.ok).length - a.signal.checks.filter(c => c.ok).length).slice(0, 3).forEach(s => box.appendChild(card(s, true)));
  }
}

// ---------------------------------------------------------------- sheet
let lastFocus = null;
function inertMain(on) { ["#main", "#dock", ".top"].forEach(q => { const n = $(q); if (n) n.inert = on; }); }
function closeSheet() {
  const sh = $("#sheet"); sh.classList.remove("on"); $("#scrim").classList.remove("on"); inertMain(false);
  S.sel = null; for (const k in S.bub) S.bub[k].g.setAttribute("aria-pressed", "false");
  setTimeout(() => { sh.hidden = true; $("#scrim").hidden = true; }, reduce() ? 0 : 400);
  if (lastFocus) lastFocus.focus();
}
function spark(c, e, i) {
  const w = 84, h = 30, all = c.concat(e.filter(v => v != null)), lo = Math.min(...all), hi = Math.max(...all), n = c.length;
  const P = a => a.map((v, k) => v == null ? "" : (k / (n - 1) * w).toFixed(1) + "," + (h - 2 - (h - 4) * (v - lo) / ((hi - lo) || 1)).toFixed(1)).filter(Boolean).map((p, k) => (k ? "L" : "M") + p).join("");
  return '<svg class="spark ' + (c[n - 1] >= c[0] ? "up" : "dn") + '" style="--i:' + i + '" viewBox="0 0 84 30" aria-hidden="true"><path class="e" d="' + P(e) + '"/><path class="p" pathLength="1" d="' + P(c) + '"/></svg>';
}
function stockRows(list, mode) {
  if (!list.length) return '<div class="empty" style="margin-top:8px">' + (mode === "w" ? "Zurzeit schlägt kein Wert den ETF mit wachsendem Tempo." : "Keine Werte.") + "</div>";
  return list.map((s, i) => '<div class="stk" style="--i:' + i + '"><div><b>' + s.ticker + "</b> " + esc(s.name.slice(0, 24)) + "<small>" + nf(s.weight, 2) + " % des ETF"
    + (mode === "t" ? " · " + esc(s.flags.join(", ") || "keine Signale") : " · zum 200er " + pct(s.dist200)) + "</small></div>" + spark(s.spark, s.spark200, i)
    + '<div class="v ' + ((mode === "w" ? s.rel5 : s.dist200) >= 0 ? "up" : "dn") + '">' + (mode === "w" ? pct(s.ret5) + "<small>gegen ETF " + pct(s.rel5) + "</small>" : s.score + " Pkt.<small>zum 200er " + pct(s.dist200) + "</small>") + "</div></div>").join("");
}
const sectorData = etf => S.cache[etf] || (S.cache[etf] = api("/api/sector?etf=" + etf + "&universe=40&top=15").catch(e => { delete S.cache[etf]; throw e; }));
async function buildPick() {
  const box = $("#pick-list"); box.innerHTML = "";
  const hit = S.data.sectors.filter(s => s.signal.signal !== "keins").sort((a, b) => (a.signal.signal === "stark" ? 0 : 1) - (b.signal.signal === "stark" ? 0 : 1) || b.accel - a.accel);
  if (!hit.length) { const e = document.createElement("div"); e.className = "empty"; e.textContent = "Zurzeit erfüllt kein Sektor alle Prüfpunkte, also gibt es nach der Regel heute nichts zur Auswahl. Unten steht, wer am nächsten dran ist."; box.appendChild(e); return; }
  const cards = hit.map(s => {
    const g = s.signal, p = g.plan, b = document.createElement("button"); b.type = "button"; b.className = "rcard"; b.style.gridTemplateColumns = "1fr";
    b.innerHTML = "<div><h3>" + esc(s.name) + " " + s.etf + '</h3><div class="chips" style="margin-top:6px">' + chips(s) + "</div>"
      + "<p><b>Ganzer ETF:</b> Einstieg " + px(p.entry) + ", Stop " + px(p.stop) + " (" + nf(-p.stop_pct, 1, true) + "&nbsp;%), höchster Verlust " + usd(p.risk_usd) + ".</p>"
      + '<p><b>Einzelwerte, die den ETF schlagen:</b></p><div class="pickstk"><div class="skel" style="height:22px;margin:6px 0"></div><div class="skel" style="height:22px;margin:6px 0"></div></div></div>';
    b.setAttribute("aria-label", s.etf + " " + s.name + ", Signal " + g.signal + ", Details öffnen");
    b.addEventListener("click", () => openSheet(s.etf));
    box.appendChild(b);
    return [s.etf, $(".pickstk", b)];
  });
  for (const [etf, el] of cards) {      // one sector after the other, the first call per sector takes a while
    try {
      const r = await sectorData(etf), w = r.winners.slice(0, 3);
      el.innerHTML = w.length ? w.map(x => '<div style="display:flex;justify-content:space-between;gap:10px;font-size:14px;padding:3px 0"><span><b>' + x.ticker + "</b> " + esc(x.name.slice(0, 20)) + '</span><span class="up" style="font-variant-numeric:tabular-nums;white-space:nowrap">' + pct(x.ret5) + " <small style=\"color:var(--muted)\">in 1 W" + (x.ret5 > 0.15 ? ", schon stark gelaufen" : "") + "</small></span></div>").join("") : '<p style="margin:4px 0 0">Zurzeit schlägt kein Einzelwert den ETF mit wachsendem Tempo.</p>';
    } catch (e) { el.innerHTML = '<p style="margin:4px 0 0;color:var(--lag)">' + esc(e.message) + "</p>"; }
  }
}
async function openSheet(etf) {
  const s = S.data.sectors.find(x => x.etf === etf), sh = $("#sheet"), body = $("#sheet-body");
  lastFocus = document.activeElement; S.sel = etf;
  for (const k in S.bub) S.bub[k].g.setAttribute("aria-pressed", String(k === etf));
  S.bub[etf].g.parentNode.appendChild(S.bub[etf].g);
  const g = s.signal, p = g.plan, q = Q[s.rrg.quadrant];
  body.innerHTML = '<h2 id="sheet-title">' + esc(s.name) + " " + s.etf + '</h2><p class="meta">' + px(s.close) + " $ · " + pct(s.ret1d) + " heute · " + pct(s.dist200) + " zum 200er EMA · RSI " + nf(s.rsi, 0) + '</p><div class="chips" style="margin:-6px 0 16px">' + chips(s) + '<span class="chip sig">' + esc(s.tendency) + '</span><span class="chip sig">' + esc(s.momentum) + "</span></div>"
    + "<h3 style=\"margin:0 0 8px;font:600 16px var(--serif)\">Wende-Prüfpunkte, alles gegen den S&P 500: " + esc(s.comeback.label) + " (" + s.comeback.score + " von 6)</h3><ul class=\"checks\">" + s.comeback.checks.map(c => '<li class="' + (c.ok ? "yes" : "no") + '"><span class="mk" aria-hidden="true">' + (c.ok ? "\u2713" : "\u2715") + "</span><span><span class=\"sr\">" + (c.ok ? "erfüllt: " : "nicht erfüllt: ") + "</span>" + esc(c.check) + "</span></li>").join("") + "</ul>"
    + "<h3 style=\"margin:0 0 8px;font:600 16px var(--serif)\">Kaufbereit-Prüfpunkte (Trendregel)</h3><ul class=\"checks\">" + g.checks.map(c => '<li class="' + (c.ok ? "yes" : "no") + '"><span class="mk" aria-hidden="true">' + (c.ok ? "✓" : "✕") + "</span><span><span class=\"sr\">" + (c.ok ? "erfüllt: " : "nicht erfüllt: ") + "</span>" + esc(c.check) + "</span></li>").join("") + "</ul>"
    + '<div style="display:flex;gap:16px;align-items:center;flex-wrap:wrap;margin-bottom:6px">' + ladder(p) + '<div style="flex:1;min-width:200px;font-size:14px"><p style="margin:0 0 6px"><b>Einstieg:</b> ' + p.tranche1 + " Stück jetzt" + (p.tranche2 ? ", " + p.tranche2 + (p.tranche2_limit ? " als Limit auf " + px(p.tranche2_limit) + " (9er EMA, 5 Tage gültig)" : " ebenfalls jetzt") : "") + '.</p><p style="margin:0 0 6px"><b>Stop:</b> ' + px(p.stop) + " (" + nf(-p.stop_pct, 1, true) + " %). Höchster Verlust " + usd(p.risk_usd) + ".</p><p style=\"margin:0\"><b>Ausstieg:</b> bei +1R Stop auf Einstand, bei +2R die Hälfte verkaufen, Rest mit Nachziehstop " + px(p.trail_distance) + " unter dem höchsten Schluss. Raus bei negativem Tempo gegen SPY oder nach " + p.time_stop_days + " Tagen ohne +1R.</p></div></div>"
    + '<h3 style="margin:18px 0 0;font:600 16px var(--serif)">Einzelwerte im ETF</h3><div class="subseg" role="radiogroup" aria-label="Ansicht"><button type="button" role="radio" aria-checked="true" data-m="w">Frische Gewinner</button><button type="button" role="radio" aria-checked="false" data-m="t">Turnaround</button></div><div id="stocks" aria-live="polite"><div class="skel"></div><div class="skel"></div><div class="skel"></div></div><p class="note" id="stocks-note"></p>';
  $("#scrim").hidden = false; sh.hidden = false; inertMain(true);
  requestAnimationFrame(() => { $("#scrim").classList.add("on"); sh.classList.add("on"); $("#sheet-close").focus(); });
  sh.scrollTop = 0;
  try {
    const r = await sectorData(etf);
    if (S.sel !== etf) return;
    const draw = m => { $("#stocks").innerHTML = stockRows(m === "w" ? r.winners : r.stocks, m); body.querySelectorAll(".subseg button").forEach(b => b.setAttribute("aria-checked", String(b.dataset.m === m))); };
    body.querySelectorAll(".subseg button").forEach(b => b.onclick = () => draw(b.dataset.m));
    draw(r.winners.length ? "w" : "t");
    $("#stocks-note").textContent = "Breite: " + Math.round(r.breadth.pct50 * 100) + " % der " + r.breadth.n + " größten Werte über dem 50er, " + Math.round(r.breadth.pct200 * 100) + " % über dem 200er EMA. Aus den " + r.scored + " größten Werten (" + nf(r.weight_covered, 0) + " % des Fonds, Holdings vom " + r.holdings_asof + "). ETF: 1 Woche " + pct(r.etf_ret.ret5) + ", 1 Monat " + pct(r.etf_ret.ret20) + ". Gewinner: schlägt den ETF auf 1 Woche und 1 Monat bei wachsendem Tempo. Turnaround: eigene Punkteregel um den 200er EMA. Keine Prognose.";
  } catch (e) { if (S.sel === etf) $("#stocks").innerHTML = '<div class="err">' + esc(e.message) + "</div>"; }
}

// ---------------------------------------------------------------- proof
async function runProof(min) {
  const out = $("#proof-out"); out.innerHTML = '<div class="skel"></div><div class="skel"></div>';
  try {
    const r = await api("/api/rotation-backtest?min=" + min), s = r.summary, eq = r.equity;
    const lo = Math.min(...eq), hi = Math.max(...eq), w = 900, h = 260, L = 8, pad = (hi - lo) * .1 || 1, a = lo - pad, b = hi + pad;
    const X2 = i => L + (w - 2 * L) * i / (eq.length - 1), Y2 = v => 12 + (h - 36) * (1 - (v - a) / (b - a));
    const d = eq.map((v, i) => (i ? "L" : "M") + X2(i).toFixed(1) + " " + Y2(v).toFixed(1)).join("");
    out.innerHTML = '<div class="stats">' + [["Trades", s.count], ["Trefferquote", s.win_rate == null ? "-" : nf(s.win_rate * 100, 0) + " %"], ["Ø R pro Trade", nf(s.avg_R, 2, true)], ["Gewinn auf " + usd(r.params.account), usd(s.net)], ["Rendite auf Konto", pct(s.return)], ["Größter Rückgang", usd(s.max_drawdown)], ["SPY halten, gleicher Zeitraum", pct(s.spy_return)]].map(x => '<div class="stat"><b>' + x[1] + "</b><span>" + x[0] + "</span></div>").join("") + "</div>"
      + '<svg class="eq" viewBox="0 0 ' + w + " " + h + '" role="img" aria-label="Kontoverlauf der Regel von ' + dayY(r.from) + " bis " + dayY(r.to) + ", Start " + usd(eq[0]) + ", Ende " + usd(eq[eq.length - 1]) + '"><line x1="' + L + '" x2="' + (w - L) + '" y1="' + Y2(eq[0]) + '" y2="' + Y2(eq[0]) + '" stroke="var(--line)" stroke-dasharray="4 4"/><path class="line" pathLength="1" d="' + d + '"/><text x="' + L + '" y="' + (h - 8) + '" fill="var(--muted)" font-size="12">' + dayY(r.from) + '</text><text x="' + (w - L) + '" y="' + (h - 8) + '" fill="var(--muted)" font-size="12" text-anchor="end">' + dayY(r.to) + "</text></svg>"
      + '<p class="note">Signal ' + r.params.min_signal + ", Risiko " + usd(r.params.risk_usd) + " pro Trade, höchstens " + r.params.max_pos + " ETFs, Kosten " + r.params.cost_bps + " bp je Seite. Der Vergleich mit SPY hinkt: SPY ist voll investiert, die Regel setzt nur das Risiko pro Trade ein. " + esc(r.note) + "</p>";
  } catch (e) { out.innerHTML = '<div class="err">' + esc(e.message) + "</div>"; }
}

// ---------------------------------------------------------------- wende radar
const WIN_PAST = [["rel20", "1 Monat"], ["rel60", "3 Monate"], ["rel120", "6 Monate"]];
const WIN_NOW = [["rel5", "1 Woche"], ["rel10", "2 Wochen"], ["rel20", "1 Monat"]];
const LABEL_SEQ = {Wende: 0, Kandidat: 1, Beobachten: 2, keine: 3, unklar: 4};
const fnum = (v, d = 2) => v == null ? "-" : nf(v, d, true);
function seg(box, items, cur, pick) {
  box.innerHTML = "";
  items.forEach(([k, l]) => {
    const b = document.createElement("button"); b.type = "button"; b.setAttribute("role", "radio"); b.textContent = l; b.dataset.k = k;
    b.setAttribute("aria-checked", String(k === cur())); b.tabIndex = k === cur() ? 0 : -1;
    b.addEventListener("click", () => { pick(k); box.querySelectorAll("button").forEach(x => { x.setAttribute("aria-checked", String(x.dataset.k === k)); x.tabIndex = x.dataset.k === k ? 0 : -1; }); });
    box.appendChild(b);
  });
}
const ranksBy = key => { const o = S.data.sectors.slice().sort((a, b) => (b[key] || 0) - (a[key] || 0)), m = {}; o.forEach((s, i) => m[s.etf] = i); return m; };
let radarTimer = 0;
function drawRadarSoon() { clearTimeout(radarTimer); radarTimer = setTimeout(drawRadar, 150); }
function drawRadar() {
  const el = $("#radar"); if (!el || !S.data) return;
  el.innerHTML = "";
  const ss = S.data.sectors, N = ss.length, RH = 46;
  const Wr = Math.max(300, Math.round(el.parentNode.clientWidth - 40)), full = Wr >= 900, H0 = full ? 58 : 46, Hr = H0 + N * RH + 8;
  el.setAttribute("viewBox", "0 0 " + Wr + " " + Hr);
  const L = full ? 150 : 92, slope = full ? Math.min(240, Math.round(Wr * .2)) : Math.max(60, Wr - L - 20 - 130);
  const xs = L + 10, xe = xs + slope, xN = xe + 10, xR = xN + 150, rsiW = 130, xF = xR + rsiW + 24, fW = 110, xB = xF + fW + 24, bW = 110, xV = xB + bW + 22;
  const rp = ranksBy(S.past), rn = ranksBy(S.now), yP = s => H0 + rp[s.etf] * RH + RH / 2, yN = s => H0 + rn[s.etf] * RH + RH / 2;
  const pastName = WIN_PAST.find(w => w[0] === S.past)[1], nowName = WIN_NOW.find(w => w[0] === S.now)[1];
  const T = (x, y, txt, cls, anchor) => { const t = svg("text", {x, y, class: cls || "", "text-anchor": anchor || "start"}, el); t.textContent = txt; return t; };
  T(L, 18, "FRÜHER", "rd-h", "end"); T(L, 34, full ? pastName + " vs. SPY" : pastName, "sm", "end");
  T(xN, 18, "JETZT", "rd-h"); T(xN, 34, full ? nowName + " vs. SPY" : nowName, "sm");
  if (full) {
    T(xR, 18, "RSI VS. SPY", "rd-h"); T(xR, 34, "Tief → heute", "sm");
    T(xF, 18, "GELDFLUSS", "rd-h"); T(xF, 34, "CMF · Volumen", "sm");
    T(xB, 18, "BREITE", "rd-h"); T(xB, 34, "50er / 200er EMA", "sm");
    T(xV, 18, "URTEIL", "rd-h");
  }
  const order = ss.slice().sort((a, b) => ((LABEL_SEQ[b.comeback.label] < 3) - (LABEL_SEQ[a.comeback.label] < 3)) || ((rp[a.etf] - rn[a.etf]) - (rp[b.etf] - rn[b.etf])));   // highlighted ones are drawn last, on top
  order.forEach(s => {
    const yp = yP(s), yn = yN(s), climb = rp[s.etf] - rn[s.etf], hl = LABEL_SEQ[s.comeback.label] < 3, up = climb >= 3, down = climb <= -3;
    const w = up ? Math.min(18, 3 + 1.5 * climb) : down ? Math.min(6, 2 + .6 * -climb) : 2, col = up ? "var(--lead)" : down ? "var(--lag)" : "var(--muted)";
    const g = svg("g", {class: "rd", tabindex: 0, role: "button", "data-etf": s.etf}, el);
    const bits = s.etf + " " + s.name + ", früher Platz " + (rp[s.etf] + 1) + ", jetzt Platz " + (rn[s.etf] + 1) + ", " + (climb > 0 ? climb + " Plätze gutgemacht" : climb < 0 ? -climb + " Plätze verloren" : "Platz gehalten") + ", Urteil " + s.comeback.label + ", " + s.comeback.score + " von 6 Wende-Prüfpunkten";
    g.setAttribute("aria-label", bits);
    svg("rect", {class: "hit", x: 0, y: yn - RH / 2, width: Wr, height: RH, rx: 10}, g);
    svg("rect", {class: "hit", x: 0, y: yp - RH / 2, width: L + 6, height: RH, rx: 10}, g);
    const d = "M" + xs + " " + yp + " C" + (xs + slope * .5) + " " + yp + ", " + (xe - 12 - slope * .5) + " " + yn + ", " + (xe - 12) + " " + yn;
    const lineG = svg("g", {class: hl ? "hl" : "", opacity: hl ? 1 : up ? .55 : .35}, g);
    svg("path", {d, fill: "none", stroke: col, "stroke-width": w, "stroke-linecap": "round"}, lineG);
    const hw = Math.max(5, w * .75);
    svg("polygon", {points: (xe - 15) + "," + (yn - hw) + " " + xe + "," + yn + " " + (xe - 15) + "," + (yn + hw), fill: col}, lineG);
    if (up) svg("path", {d, class: "flow"}, lineG);
    const lt = T(L, yp + 4, "", "lbl", "end"); lt.innerHTML = "<tspan class=\"b\" style=\"font-weight:700;fill:var(--text)\">" + s.etf + "</tspan> " + fnum(s[S.past] * 100, 1);
    const nt = T(xN, yn + 4, "", "lbl"); nt.innerHTML = "<tspan style=\"font-weight:700;fill:var(--text)\">" + s.etf + "</tspan> " + fnum(s[S.now] * 100, 1) + (climb !== 0 ? "  " + (climb > 0 ? "▲" : "▼") + Math.abs(climb) : "");
    if (!full) { T(xN, yn + 18, s.comeback.label === "keine" ? "" : s.comeback.label + " " + s.comeback.score + "/6", "sm"); }
    if (full) {
      const rs = s.rs, f = s.flow, cy = yn + 8, rx = v => xR + rsiW * Math.max(0, Math.min(100, v)) / 100;
      T(xR, yn - 5, rs ? Math.round(rs.rsi) + "  (Tief " + Math.round(rs.rsi_low30) + ")" : "-", "sm");
      svg("rect", {x: xR, y: cy - 3, width: rsiW, height: 6, rx: 3, fill: "var(--surface2)"}, g);
      svg("rect", {x: xR, y: cy - 3, width: rsiW * .3, height: 6, rx: 3, fill: "var(--impr)", opacity: .3}, g);
      svg("rect", {x: rx(70), y: cy - 3, width: rsiW * .3, height: 6, rx: 3, fill: "var(--weak)", opacity: .3}, g);
      if (rs) {
        const rec = rs.rsi - rs.rsi_low30 >= 8;
        svg("line", {x1: rx(rs.rsi_low30), x2: rx(rs.rsi), y1: cy, y2: cy, stroke: rec ? "var(--lead)" : "var(--muted)", "stroke-width": 2.4}, g);
        svg("circle", {cx: rx(rs.rsi_low30), cy, r: 3.6, fill: "var(--surface)", stroke: "var(--muted)", "stroke-width": 1.6}, g);
        svg("circle", {cx: rx(rs.rsi), cy, r: 5, fill: rec ? "var(--lead)" : "var(--text)"}, g);
      }
      const cx = v => xF + fW * (Math.max(-.3, Math.min(.3, v)) + .3) / .6, z = cx(0);
      T(xF, yn - 5, f && f.cmf_rel != null ? fnum(f.cmf_rel) + "  ·  Vol ×" + nf(f.vol_rel, 2) : "-", "sm");
      svg("rect", {x: xF, y: cy - 3, width: fW, height: 6, rx: 3, fill: "var(--surface2)"}, g);
      svg("line", {x1: z, x2: z, y1: cy - 7, y2: cy + 7, stroke: "var(--muted)", "stroke-width": 1}, g);
      if (f && f.cmf_rel != null) {
        const v = f.cmf_rel, x1 = cx(v);
        svg("rect", {x: Math.min(z, x1), y: cy - 4, width: Math.max(2, Math.abs(x1 - z)), height: 8, rx: 3, fill: v >= 0 ? "var(--lead)" : "var(--lag)"}, g);
        if (f.cmf_rel10 != null) { svg("line", {x1: cx(f.cmf_rel10), x2: x1, y1: cy, y2: cy, stroke: "var(--text)", "stroke-width": 1, "stroke-dasharray": "2 2"}, g); svg("circle", {cx: cx(f.cmf_rel10), cy, r: 3.2, fill: "var(--surface)", stroke: "var(--text)", "stroke-width": 1.4}, g); }
      }
      const br = S.breadth[s.etf];
      T(xB, yn - 5, br ? Math.round(br.pct50 * 100) + " %  /  " + Math.round(br.pct200 * 100) + " %" : "lädt ...", "sm");
      svg("rect", {x: xB, y: cy - 3, width: bW, height: 6, rx: 3, fill: "var(--surface2)"}, g);
      if (br) { svg("rect", {x: xB, y: cy - 3, width: bW * br.pct50, height: 6, rx: 3, fill: br.pct50 >= .5 ? "var(--lead)" : "var(--lag)"}, g); svg("line", {x1: xB + bW / 2, x2: xB + bW / 2, y1: cy - 7, y2: cy + 7, stroke: "var(--muted)", "stroke-width": 1}, g); }
      const cb = s.comeback, bw = 86, lab = cb.label === "keine" ? "–" : cb.label;
      if (cb.label === "Wende") svg("rect", {x: xV, y: yn - 12, width: bw, height: 24, rx: 12, fill: "var(--lead)"}, g);
      else if (cb.label !== "keine") svg("rect", {x: xV + 1, y: yn - 11, width: bw - 2, height: 22, rx: 11, fill: "none", stroke: cb.label === "Kandidat" ? "var(--lead)" : "var(--weak)", "stroke-width": 1.6}, g);
      const bt = T(xV + bw / 2, yn + 4, lab, "badge-t", "middle"); bt.setAttribute("fill", cb.label === "Wende" ? "var(--on-q)" : "var(--text)");
      T(xV + bw + 8, yn + 4, cb.score + "/6", "sm");
    }
    const show = () => { el.querySelectorAll(".rd").forEach(x => x.classList.toggle("dim", x !== g)); radarInfo(s, rp, rn); };
    const hide = () => { el.querySelectorAll(".rd").forEach(x => x.classList.remove("dim")); $("#radar-readout").textContent = "Tippe auf eine Zeile für die Details."; };
    g.addEventListener("pointerenter", show); g.addEventListener("pointerleave", hide); g.addEventListener("focus", show); g.addEventListener("blur", hide);
    g.addEventListener("click", () => openSheet(s.etf));
    g.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openSheet(s.etf); } });
  });
}
function radarInfo(s, rp, rn) {
  const rs = s.rs, f = s.flow, br = S.breadth[s.etf], cb = s.comeback, climb = rp[s.etf] - rn[s.etf];
  $("#radar-readout").innerHTML = "<b>" + s.etf + " " + esc(s.name) + "</b>: früher Platz " + (rp[s.etf] + 1) + " (" + pct(s[S.past]) + "), jetzt Platz " + (rn[s.etf] + 1) + " (" + pct(s[S.now]) + ") gegen den S&P 500"
    + (climb ? ", " + Math.abs(climb) + (climb > 0 ? " Plätze gutgemacht" : " Plätze verloren") : "")
    + (rs ? ". Relativer RSI: Tief " + Math.round(rs.rsi_low30) + ", heute " + Math.round(rs.rsi) : "")
    + (f && f.cmf_rel != null ? ". Geldfluss gegen S&P " + fnum(f.cmf_rel) + " (vor 10 Tagen " + fnum(f.cmf_rel10) + "), Volumenanstieg " + nf(f.vol_rel, 2) + "× des S&P-Anstiegs" : "")
    + (br ? ". Breite: " + Math.round(br.pct50 * 100) + " % der " + br.n + " größten Werte über dem 50er, " + Math.round(br.pct200 * 100) + " % über dem 200er EMA" : "")
    + ". Wende-Urteil: " + cb.label + " (" + cb.score + " von 6).";
}
async function loadBreadth() {
  const first = S.data.sectors.slice().sort((a, b) => LABEL_SEQ[a.comeback.label] - LABEL_SEQ[b.comeback.label] || b.comeback.score - a.comeback.score);
  for (const s of first) {
    try { const r = await sectorData(s.etf); S.breadth[s.etf] = r.breadth; S.longs[s.etf] = r.longs || []; S.picks[s.etf] = r.picks || []; } catch (e) { S.breadth[s.etf] = null; S.longs[s.etf] = []; S.picks[s.etf] = []; }
    drawRadarSoon(); renderLongsSoon(); renderMineSoon();
  }
}

// ---------------------------------------------------------------- long candidates at the 200 EMA with a reversal candle
S.longs = {}; S.picks = {}; S.mineAll = false;
let longsTimer = 0;
function renderLongsSoon() { clearTimeout(longsTimer); longsTimer = setTimeout(renderLongs, 200); }
function candleSvg(setup, e200, show) {
  const all = setup.candles, c = show ? all.slice(-show) : all, off = all.length - c.length, p = setup.plan, W = 260, H = 118, L = 4, R = 84, T = 8, B = 20, n = c.length;
  const lo = Math.min(...c.map(k => k[2]), p.stop, e200), hi = Math.max(...c.map(k => k[1]), p.entry, e200), pad = (hi - lo) * .06 || 1;
  const Y = v => T + (H - T - B) * (1 - (v - (lo - pad)) / (hi - lo + 2 * pad)), X = i => L + (W - L - R) * (i + .5) / n, bw = Math.max(3, (W - L - R) / n * .62);
  let g = "";
  const marked = new Set([].concat(...setup.patterns.map(x => x.bars.map(k => Math.max(0, k - off)))));
  const first = Math.min(...marked), last = Math.max(...marked);
  g += '<rect x="' + (X(first) - bw) + '" y="' + T + '" width="' + (X(last) - X(first) + 2 * bw) + '" height="' + (H - T - B) + '" rx="4" fill="var(--lead)" opacity=".10"/>';
  const line = (v, col, txt, dash) => '<line x1="' + L + '" x2="' + (W - R + 4) + '" y1="' + Y(v) + '" y2="' + Y(v) + '" stroke="' + col + '" stroke-width="1.2"' + (dash ? ' stroke-dasharray="4 3"' : "") + '/><text x="' + (W - R + 7) + '" y="' + (Y(v) + 3.5) + '" style="fill:' + col + ';font-size:10px">' + txt + "</text>";
  g += line(e200, "var(--muted)", "200er " + px(e200), true) + line(p.entry, "var(--text)", "Ein " + px(p.entry), true) + line(p.stop, "var(--lag)", "Stop " + px(p.stop), true);
  c.forEach((k, i) => { const up = k[3] >= k[0], col = up ? "var(--lead)" : "var(--lag)", top = Math.max(k[0], k[3]), bot = Math.min(k[0], k[3]);
    g += '<line x1="' + X(i) + '" x2="' + X(i) + '" y1="' + Y(k[1]) + '" y2="' + Y(k[2]) + '" stroke="' + col + '" stroke-width="1.3"/><rect x="' + (X(i) - bw / 2) + '" y="' + Y(top) + '" width="' + bw + '" height="' + Math.max(1.2, Y(bot) - Y(top)) + '" fill="' + col + '"/>'; });
  g += '<text x="' + (X(first) - bw) + '" y="' + (H - 6) + '" style="fill:var(--text);font-size:10.5px;font-weight:700">' + esc(setup.patterns.map(x => x.label).join(" + ")) + "</text>";
  return '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Kerzenchart der letzten 20 Tage mit ' + esc(setup.patterns.map(x => x.label).join(", ")) + '">' + g + "</svg>";
}
function renderLongs() {
  const box = $("#longs-list"), prog = $("#longs-progress"); if (!box || !S.data) return;
  const done = Object.keys(S.longs).length, total = S.data.sectors.length, all = [];
  for (const etf in S.longs) (S.longs[etf] || []).forEach(l => all.push(l));
  const sec = etf => S.data.sectors.find(s => s.etf === etf);
  const bonus = l => LABEL_SEQ[sec(l.etf).comeback.label] < 3 ? 1 : 0;
  all.sort((a, b) => b.setup.score - a.setup.score || bonus(b) - bonus(a) || Math.abs(a.dist200) - Math.abs(b.dist200));
  prog.textContent = done < total ? "Durchsuche die Bestände: " + done + " von " + total + " Sektoren (die ersten Treffer erscheinen sofort) ..." : all.length + " Treffer aus den 40 größten Werten jedes Sektors.";
  box.innerHTML = "";
  if (!all.length && done >= total) { const e = document.createElement("div"); e.className = "empty"; e.textContent = "Zurzeit zeigt keine Aktie aus den großen Beständen eine bullische Umkehrkerze am oder unter dem 200er EMA."; box.appendChild(e); return; }
  all.slice(0, 12).forEach(l => {
    const st = l.setup, p = st.plan, s = sec(l.etf), e200 = l.close / (1 + l.dist200), b = document.createElement("button");
    b.type = "button"; b.className = "rcard lcard";
    b.innerHTML = "<div><h3>" + l.ticker + ' <span style="font:400 14px var(--sans);color:var(--muted)">' + esc(l.name.slice(0, 22)) + '</span></h3><div class="chips" style="margin-top:6px">'
      + st.patterns.map(x => '<span class="chip lead">' + esc(x.label) + (x.age ? " (gestern)" : "") + "</span>").join("") + '<span class="chip sig">' + l.etf + " " + esc(s.name) + "</span>" + (bonus(l) ? '<span class="chip impr">Sektor dreht</span>' : "") + "</div>"
      + "<p><b>" + px(l.close) + " $</b> · " + pct(l.dist200) + " zum 200er · RSI " + nf(l.rsi, 0) + " · Punkte <b>" + st.score + "</b>" + (st.flags.length ? " (" + esc(st.flags.join(", ")) + ")" : "") + "</p>"
      + "<p><b>Plan:</b> Einstieg über " + px(p.entry) + " (Buy-Stop), Stop " + px(p.stop) + " (" + nf(-p.stop_pct, 1, true) + "&nbsp;%)" + (p.target_ema200 ? ", Ziel 200er " + px(p.target_ema200) + " (" + nf(p.rr_ema200, 1) + " R)" : "") + ", 2R " + px(p.target_2r) + ". " + (p.qty ? p.qty + " Stück bei " + usd(p.risk_usd) + " Risiko." : "Kein ganzes Stück passt in " + usd(p.risk_usd) + " Risiko (" + px(p.risk_per_share) + " Risiko je Aktie).") + "</p></div>" + candleSvg(st, e200);
    b.setAttribute("aria-label", l.ticker + ", " + st.patterns.map(x => x.label).join(" und ") + ", " + pct(l.dist200) + " zum 200er, Punkte " + st.score + ", Sektor " + s.name + " öffnen");
    b.addEventListener("click", () => openSheet(l.etf));
    box.appendChild(b);
  });
}

// ---------------------------------------------------------------- trade calculator
function rng(seed) { let a = seed >>> 0; return () => { a = (a + 0x6D2B79F5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
const CALC_COST = 0.001;           // 5 basis points a side
function calcInputs() {
  const v = id => $("#" + id).value, n = id => Math.max(0, parseFloat(String(v(id)).replace(",", ".")) || 0);
  return {account: n("c-account"), risk: n("c-risk") / 100, target: +v("c-target") / 100, stop: +v("c-stop") / 100, source: v("c-source"), trades: +v("c-trades"), size: v("c-size"), wish: n("c-wish") / 100,
          pT: n("c-pt") / 100, pS: n("c-ps") / 100};
}
function oddsFor(i) {
  if (i.source === "own") { const pT = Math.min(1, i.pT), pS = Math.min(1 - pT, i.pS); return {p_target: pT, p_stop: pS, p_time: 1 - pT - pS, time_ret: 0, days_target: null, n: null}; }
  return (S.odds[i.source] || {})[Math.round(i.target * 100) + "|" + Math.round(i.stop * 100)] || null;
}
function runCalc() {
  const out = $("#calc-out"); if (!S.odds) return;
  const i = calcInputs(), o = oddsFor(i);
  $("#c-own").hidden = i.source !== "own";
  if (!i.account || !i.risk || !o) { out.innerHTML = '<div class="err">Für diese Auswahl liegt keine Messung vor. Wähle Ziel und Stop aus der Liste oder gib eigene Quoten ein.</div>'; return; }
  const f = i.size === "all" ? 1 : Math.min(1, i.risk / i.stop), stake = i.account * f;
  const win = f * (i.target - CALC_COST), loss = f * (i.stop + CALC_COST), tm = f * o.time_ret;
  const ev = o.p_target * win - o.p_stop * loss + o.p_time * tm, be = i.stop / (i.target + i.stop);
  const N = 20000, n = i.trades, rnd = rng(7), fin = new Array(N), winsHist = new Array(n + 1).fill(0), streakHist = new Array(n + 2).fill(0);
  for (let s = 0; s < N; s++) {
    let e = 1, w = 0, run = 0, best = 0;
    for (let t = 0; t < n; t++) {
      const u = rnd();
      if (u < o.p_target) { e *= 1 + win; w++; run = 0; } else if (u < o.p_target + o.p_stop) { e *= 1 - loss; run++; best = Math.max(best, run); } else { e *= 1 + tm; run = 0; }
    }
    fin[s] = e - 1; winsHist[w]++; streakHist[best]++;
  }
  fin.sort((a, b) => a - b);
  const q = p => fin[Math.min(N - 1, Math.floor(p * N))], below = x => fin.filter(v => v < x).length / N, atLeast = x => fin.filter(v => v >= x).length / N;
  const mean = fin.reduce((a, b) => a + b, 0) / N, streak5 = streakHist.slice(5).reduce((a, b) => a + b, 0) / N;
  const money = x => usd(i.account * x), P = x => nf(100 * x, 0) + " %";
  const lo = q(.01), hi = q(.99), bins = 36, bw = (hi - lo) / bins || 1, hist = new Array(bins).fill(0);
  fin.forEach(v => { hist[Math.max(0, Math.min(bins - 1, Math.floor((Math.min(hi, Math.max(lo, v)) - lo) / bw)))]++; });
  const hm = Math.max(...hist), W = 560, H = 140, Lm = 6;
  const xs = v => Lm + (W - 2 * Lm) * (v - lo) / (hi - lo || 1);
  let g = hist.map((c, k) => { const x0 = lo + k * bw, h = (H - 34) * c / hm; return '<rect x="' + (Lm + (W - 2 * Lm) * k / bins + 1) + '" y="' + (H - 22 - h) + '" width="' + ((W - 2 * Lm) / bins - 2) + '" height="' + h + '" fill="' + (x0 + bw / 2 >= 0 ? "var(--lead)" : "var(--lag)") + '" opacity=".85"/>'; }).join("");
  g += '<line x1="' + xs(0) + '" x2="' + xs(0) + '" y1="6" y2="' + (H - 22) + '" stroke="var(--muted)"/>' + [lo, q(.5), hi].map((v, k) => '<text x="' + (k === 0 ? Lm : k === 2 ? W - Lm : xs(v)) + '" y="' + (H - 6) + '" text-anchor="' + (k === 0 ? "start" : k === 2 ? "end" : "middle") + '" style="fill:var(--muted);font-size:11px">' + (k === 1 ? "Median " : "") + pct(v, 0) + "</text>").join("");
  const wmax = Math.max(...winsHist);
  const wins = winsHist.map((c, k) => '<div class="wrow"><span>' + k + '</span><div class="wbar"><i style="width:' + (100 * c / wmax) + '%"></i></div><b>' + nf(100 * c / N, 1) + " %</b></div>").join("");
  out.innerHTML = '<div class="cards">'
    + '<div class="card"><b>' + usd(stake) + '</b><span>Einsatz pro Trade (' + P(f) + ' des Kontos)</span></div>'
    + '<div class="card"><b class="up">' + money(win) + '</b><span>bei Ziel (' + pct(i.target, 0) + ' auf den Einsatz)</span></div>'
    + '<div class="card"><b class="dn">' + money(-loss) + '</b><span>bei Stop (' + pct(-i.stop, 0) + ' auf den Einsatz)</span></div>'
    + '<div class="card"><b>' + P(o.p_target) + '</b><span>erreichen das Ziel (nötig: ' + P(be) + ')' + (o.days_target ? ", nach etwa " + Math.round(o.days_target) + " Tagen" : "") + '</span></div>'
    + '<div class="card"><b>' + P(o.p_stop) + '</b><span>enden am Stop</span></div>'
    + '<div class="card"><b>' + P(o.p_time) + '</b><span>laufen ohne Ergebnis aus (nach 120 Tagen raus)</span></div>'
    + '<div class="card"><b class="' + (ev >= 0 ? "up" : "dn") + '">' + money(ev) + '</b><span>im Schnitt pro Trade (' + pct(ev, 2) + ' des Kontos)</span></div></div>'
    + "<h3>Nach " + n + " Trades hintereinander</h3><div class=\"cards\">"
    + '<div class="card"><b>' + money(q(.5)) + '</b><span>Median: ' + pct(q(.5), 1) + '</span></div>'
    + '<div class="card"><b>' + money(mean) + '</b><span>Mittelwert: ' + pct(mean, 1) + '</span></div>'
    + '<div class="card"><b class="dn">' + P(below(0)) + '</b><span>enden im Minus</span></div>'
    + '<div class="card"><b>' + money(q(.1)) + '</b><span>schlechtestes Zehntel: ' + pct(q(.1), 0) + ' oder schlechter</span></div>'
    + '<div class="card"><b>' + money(q(.9)) + '</b><span>bestes Zehntel: ' + pct(q(.9), 0) + ' oder besser</span></div>'
    + '<div class="card"><b>' + nf(100 * atLeast(i.wish), 1) + ' %</b><span>erreichen dein Wunschziel von ' + pct(i.wish, 0) + '</span></div>'
    + '<div class="card"><b>' + P(streak5) + '</b><span>erleben irgendwann 5 Stops in Folge</span></div></div>'
    + '<div class="grid2"><div><h3>Wie die ' + N.toLocaleString("de-DE") + ' Durchläufe enden</h3><svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Verteilung des Ergebnisses: Median ' + pct(q(.5), 1) + ", " + P(below(0)) + ' im Minus">' + g + '</svg></div>'
    + '<div><h3>Anzahl der Gewinner unter ' + n + ' Trades</h3><div class="wins">' + wins + "</div></div></div>"
    + '<p class="note">Annahmen: Die Trades sind unabhängig und folgen den gemessenen Quoten (' + (i.source === "own" ? "eigene Eingabe" : S.odds[i.source] ? "Quelle: Messung, " + (o.n ? o.n.toLocaleString("de-DE") + " Trades" : "") : "") + "). "
    + (i.size === "all" ? "Du setzt jedes Mal das ganze Konto ein. " : "Der Einsatz wird so gewählt, dass ein Stop dich " + nf(100 * i.risk, 1) + "\u00A0% des Kontos kostet. ") + "Ergebnisse der Zeit-Ausstiege sind aus dem Messwert zurückgerechnet. " + esc(S.odds.meta.note) + " Gaps über Nacht, Steuern und Gebühren über 5 Basispunkte sind nicht eingerechnet. Das ist eine Rechnung mit Annahmen, keine Prognose und keine Anlageberatung.</p>";
}
async function initCalc() {
  const box = $("#calc"); if (!box) return;
  try { S.odds = await api("/api/odds"); } catch (e) { $("#calc-out").innerHTML = '<div class="err">' + esc(e.message) + "</div>"; return; }
  box.querySelectorAll("input,select").forEach(el => el.addEventListener("input", () => { clearTimeout(S.calcT); S.calcT = setTimeout(runCalc, 120); }));
  runCalc();
}


// ---------------------------------------------------------------- the two-step setup: sector turns up, then double bottom / hammer / RSI at the 200
let mineTimer = 0;
function renderMineSoon() { clearTimeout(mineTimer); mineTimer = setTimeout(renderMine, 200); }
function renderMine() {
  const box = $("#mine-list"), prog = $("#mine-progress"), chips_ = $("#mine-sectors"); if (!box || !S.data) return;
  const turning = S.data.sectors.filter(s => s.turn && s.turn.up).map(s => s.etf), done = Object.keys(S.picks).length, total = S.data.sectors.length;
  chips_.innerHTML = turning.length ? turning.map(e => '<span class="chip lead">' + e + " " + esc(S.data.sectors.find(s => s.etf === e).name) + "</span>").join(" ") : '<span class="chip sig">kein Sektor dreht zurzeit nach oben</span>';
  let all = [];
  for (const etf in S.picks) (S.picks[etf] || []).forEach(p => { if (S.mineAll || turning.includes(etf)) all.push(p); });
  all.sort((a, b) => b.mine.score - a.mine.score || Math.abs(a.dist200) - Math.abs(b.dist200));
  prog.textContent = done < total ? "Durchsuche die Bestände: " + done + " von " + total + " Sektoren ..." : all.length + " Treffer" + (S.mineAll ? " aus allen Sektoren." : " in den Sektoren mit Momentum nach oben.");
  box.innerHTML = "";
  if (!all.length && done >= total) { const e = document.createElement("div"); e.className = "empty"; e.textContent = S.mineAll ? "Zurzeit zeigt keine Aktie am 200er einen doppelten Boden, einen Hammer oder einen RSI-Rücklauf." : "Zurzeit zeigt keine Aktie aus einem Sektor mit Momentum nach oben diese Signale. Mit dem Schalter oben siehst du auch die anderen Sektoren."; box.appendChild(e); return; }
  all.slice(0, 12).forEach(p => {
    const st = p.mine, pl = st.plan, s = S.data.sectors.find(x => x.etf === p.etf), e200 = p.close / (1 + p.dist200), b = document.createElement("button");
    b.type = "button"; b.className = "rcard lcard";
    b.innerHTML = "<div><h3>" + p.ticker + ' <span style="font:400 14px var(--sans);color:var(--muted)">' + esc(p.name.slice(0, 22)) + '</span></h3><div class="chips" style="margin-top:6px">'
      + st.patterns.map(x => '<span class="chip lead">' + esc(x.label) + (x.age ? " (gestern)" : "") + "</span>").join("") + '<span class="chip sig">' + p.etf + " " + esc(s.name) + "</span>" + (s.turn.up ? '<span class="chip lead">Sektor dreht hoch</span>' : "") + "</div>"
      + "<p><b>" + px(p.close) + " $</b> · " + pct(p.dist200) + " zum 200er · RSI " + nf(p.rsi, 0) + " · Punkte <b>" + st.score + "</b>" + (st.flags.length ? " (" + esc(st.flags.join(", ")) + ")" : "") + "</p>"
      + "<p><b>Plan:</b> Einstieg über " + px(pl.entry) + " (Buy-Stop), Stop " + px(pl.stop) + " (" + nf(-pl.stop_pct, 1, true) + "&nbsp;%), Ziel +10&nbsp;% " + px(pl.target_10) + ", 2R " + px(pl.target_2r) + ". " + (pl.qty ? pl.qty + " Stück bei " + usd(pl.risk_usd) + " Risiko." : "Kein ganzes Stück passt in " + usd(pl.risk_usd) + " Risiko (" + px(pl.risk_per_share) + " Risiko je Aktie).") + "</p></div>" + candleSvg(st, e200, 45);
    b.setAttribute("aria-label", p.ticker + ", " + st.patterns.map(x => x.label).join(" und ") + ", " + pct(p.dist200) + " zum 200er, Punkte " + st.score + ", Sektor " + s.name + " öffnen");
    b.addEventListener("click", () => openSheet(p.etf));
    box.appendChild(b);
  });
}

// ---------------------------------------------------------------- start
function headline() {
  const ss = S.data.sectors, ready = ss.filter(s => s.signal.signal !== "keins").map(s => s.etf);
  const cands = ss.filter(s => LABEL_SEQ[s.comeback.label] < 3).sort((a, b) => LABEL_SEQ[a.comeback.label] - LABEL_SEQ[b.comeback.label] || b.comeback.score - a.comeback.score || a.rel60 - b.rel60);
  if (cands.length) {
    const best = cands[0], miss = best.comeback.checks.filter(c => !c.ok).map(c => c.check.split(":")[0]);
    $("#headline").textContent = best.comeback.label === "Wende" ? best.name + " kommt von unten zurück, und das Geld folgt" : best.name + " dreht von unten, aber noch nicht alles passt";
    $("#subline").textContent = best.etf + " erfüllt " + best.comeback.score + " von 6 Wende-Prüfpunkten" + (miss.length ? ", es fehlt: " + miss.join(", ") : "") + ". " + (cands.length > 1 ? "Außerdem im Blick: " + cands.slice(1).map(s => s.etf).join(", ") + ". " : "") + (ready.length ? "Schon im Trend und kaufbereit nach der Trendregel: " + ready.join(", ") + "." : "");
  } else {
    $("#headline").textContent = "Zurzeit kommt kein schwacher Sektor von unten zurück";
    $("#subline").textContent = "Kein Sektor war hinter dem S&P 500 zurück und dreht gleichzeitig mit Geldfluss. " + (ready.length ? "Schon im Trend und kaufbereit nach der Trendregel: " + ready.join(", ") + "." : "");
  }
  const b = S.data.benchmark;
  $("#kicker").textContent = "S&P 500 (SPY) " + pct(b.ret60) + " in 3 Monaten · " + pct(b.dist200) + " zum 200er EMA";
  $("#asof").textContent = "Kurse vom " + dayY(S.data.asof) + ", abgerufen " + new Date(S.data.fetched).toLocaleTimeString("de-DE", {hour: "2-digit", minute: "2-digit"}) + " Uhr";
}
async function start() {
  try { S.data = await api("/api/sectors"); }
  catch (e) { $("#headline").textContent = "Keine Daten"; $("#subline").innerHTML = '<span class="err">' + esc(e.message) + "</span>"; return; }
  S.data.sectors = S.data.sectors.filter(s => s.rrg);
  S.data.sectors.forEach(s => {      // three-week trailing mean: weekly relative-strength data is noisy
    const t = s.rrg.tail;
    s.rrg.tail = t.map((p, i) => { const w = t.slice(Math.max(0, i - 2), i + 1); return [w.reduce((a, x) => a + x[0], 0) / w.length, w.reduce((a, x) => a + x[1], 0) / w.length, p[2]]; });
    const l = s.rrg.tail[s.rrg.tail.length - 1]; s.rrg.ratio = l[0]; s.rrg.mom = l[1]; s.rrg.quadrant = qOf(l[0], l[1]);
  });
  S.N = Math.min(...S.data.sectors.map(s => s.rrg.tail.length));
  S.data.sectors.forEach(s => s.rrg.tail = s.rrg.tail.slice(-S.N));
  $("#weeks").max = S.N - 1;
  headline(); seg($("#seg-past"), WIN_PAST, () => S.past, k => { S.past = k; drawRadar(); }); seg($("#seg-now"), WIN_NOW, () => S.now, k => { S.now = k; drawRadar(); }); drawRadar(); buildMap(); buildRank(); buildPeriods(); buildReady(); buildPick(); loadBreadth(); initCalc(); $("#mine-all").addEventListener("change", e => { S.mineAll = e.target.checked; renderMine(); }); renderMine();
  render(0); tween(S.N - 1, 5000);
  const play = () => { if (S.t >= S.N - 1.01) { S.t = 0; render(0); } tween(S.N - 1, (S.N - 1 - S.t) / S.speed * 1000, true); };
  $("#play").onclick = () => { if (S.playing) { cancelAnimationFrame(S.raf); setPlaying(false); } else { $("#map").scrollIntoView({behavior: reduce() ? "auto" : "smooth", block: "center"}); play(); } };
  const stepBy = d => { cancelAnimationFrame(S.raf); setPlaying(false); tween(Math.max(0, Math.min(S.N - 1, Math.round(S.t) + d)), 900); };
  $("#prev").onclick = () => stepBy(-1); $("#next").onclick = () => stepBy(1);
  $("#weeks").oninput = e => { cancelAnimationFrame(S.raf); setPlaying(false); tween(+e.target.value, 600); };
  buildSpeed(play);
  $("#refresh").onclick = async e => { e.target.disabled = true; e.target.textContent = "Lade ..."; try { await api("/api/sectors?fresh=1"); } catch (x) {} location.reload(); };
  $("#proof-strong").onclick = () => runProof("stark"); $("#proof-mid").onclick = () => runProof("mittel");
  let lastW = $("#map").parentNode.clientWidth, rz = 0;
  new ResizeObserver(() => { clearTimeout(rz); rz = setTimeout(() => { const w = $("#map").parentNode.clientWidth; if (Math.abs(w - lastW) > 12) { lastW = w; drawRadar(); buildMap(); render(S.t); if (S.sel) S.bub[S.sel].g.setAttribute("aria-pressed", "true"); } }, 120); }).observe($("#map").parentNode);
  $("#sheet-close").onclick = closeSheet; $("#scrim").onclick = closeSheet;
  document.addEventListener("keydown", e => { if (e.key === "Escape" && S.sel) closeSheet(); });
}
start();
})();
