"use strict";
(() => {
const $ = (s, r) => (r || document).querySelector(s);
const NS = "http://www.w3.org/2000/svg";
const svg = (tag, attrs, parent) => { const n = document.createElementNS(NS, tag); for (const k in attrs || {}) n.setAttribute(k, attrs[k]); if (parent) parent.appendChild(n); return n; };
const esc = s => String(s).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const nf = (v, d, sign) => v == null || isNaN(v) ? "-" : v.toLocaleString("de-DE", {minimumFractionDigits: d, maximumFractionDigits: d, signDisplay: sign ? "exceptZero" : "auto"});
const pct = (v, d = 1) => v == null ? "-" : nf(v * 100, d, true) + " %";
const pp = (v, d = 1) => v == null ? "-" : nf(v, d, true) + " PP";
const usd = v => v == null ? "-" : nf(v, 0) + " $";
const px = v => nf(v, 2);
const dayY = d => new Date(d + "T12:00:00").toLocaleDateString("de-DE", {day: "numeric", month: "short", year: "numeric"});
const num = id => Math.max(0, parseFloat(String($("#" + id).value).replace(",", ".")) || 0);
const api = async (p) => { const r = await fetch(p), j = await r.json(); if (!r.ok) throw new Error(j.error || r.statusText); return j; };

const WINS = [["3", "3 Tage"], ["5", "1 Woche"], ["10", "2 Wochen"]];
const SORTS = [["rel5", "1 Woche"], ["rel20", "1 Monat"], ["rel60", "3 Monate"]];
const S = {focus: null, data: null, win: "5", sel: null, sortKey: "rel20", cache: {}, loaded: {}, breadth: {}, odds: null, pick: null};

function seg(box, items, cur, pick) {
  box.innerHTML = "";
  items.forEach(([k, l]) => {
    const b = document.createElement("button"); b.type = "button"; b.setAttribute("role", "radio"); b.textContent = l; b.dataset.k = k;
    b.setAttribute("aria-checked", String(k === cur())); b.tabIndex = k === cur() ? 0 : -1;
    b.addEventListener("click", () => { pick(k); box.querySelectorAll("button").forEach(x => { x.setAttribute("aria-checked", String(x.dataset.k === k)); x.tabIndex = x.dataset.k === k ? 0 : -1; }); });
    box.appendChild(b);
  });
}
const order = () => S.data.sectors.slice().sort((a, b) => R(b).now - R(a).now);
const sectorData = etf => S.cache[etf] || (S.cache[etf] = api("/api/sector?etf=" + etf + "&universe=40").catch(e => { delete S.cache[etf]; throw e; }));

// ---------------------------------------------------------------- headline and market
function headline() {
  const rows = S.data.sectors.map(s => ({s, v: R(s).now})).sort((a, b) => b.v - a.v), m = S.data.market, v = m.vix, spy = m.spy, win = WINS.find(w => w[0] === S.win)[1];
  const gain = rows.filter(x => x.v > 0).slice(0, 2), lose = rows.filter(x => x.v < 0).slice(-2).reverse();
  const nm = arr => arr.map(x => x.s.name).join(" und ");
  $("#headline").textContent = gain.length && lose.length ? "Das Geld geht aus " + nm(lose) + " in " + nm(gain) : "Zurzeit keine klare Rotation";
  const gO = gain.filter(x => OFFENSIVE.includes(x.s.etf)).length, lD = lose.filter(x => DEFENSIVE.includes(x.s.etf)).length, gD = gain.filter(x => DEFENSIVE.includes(x.s.etf)).length, lO = lose.filter(x => OFFENSIVE.includes(x.s.etf)).length;
  const kind = gO && lD && gO + lD >= 3 ? "Das ist eine Bewegung von defensiven in offensive Sektoren (Risk-on)." : gD && lO && gD + lO >= 3 ? "Das ist eine Bewegung von offensiven in defensive Sektoren (Risk-off)." : "Die Bewegung ist gemischt, kein klares Risk-on oder Risk-off.";
  $("#subline").textContent = gain.length && lose.length ? "In den letzten " + win + " lagen " + gain.map(x => x.s.etf + " " + nf(100 * x.v, 1, true) + " PP").join(" und ") + " vor dem S&P 500, " + lose.map(x => x.s.etf + " " + nf(100 * x.v, 1, true) + " PP").join(" und ") + " dahinter. " + kind : "";
  $("#kicker").textContent = "S&P 500 " + pct(spy.dist200) + " zum 200er" + (v ? " \u00B7 VIX " + nf(v.close, 1) + " (" + v.level + ")" : "");
  $("#asof").textContent = "Kurse vom " + dayY(S.data.asof) + ", abgerufen " + new Date(S.data.fetched).toLocaleTimeString("de-DE", {hour: "2-digit", minute: "2-digit"}) + " Uhr";
}
function vixSpark(v) {
  const c = v.spark, W = 200, H = 46, lo = Math.min(...c, 12), hi = Math.max(...c, 32), X = i => i / (c.length - 1) * W, Y = x => H - 3 - (H - 6) * (x - lo) / (hi - lo);
  let g = [20, 30].filter(x => x > lo && x < hi).map(x => '<line x1="0" x2="' + W + '" y1="' + Y(x) + '" y2="' + Y(x) + '" stroke="var(--muted)" stroke-dasharray="3 3" opacity=".6"/><text x="' + (W - 2) + '" y="' + (Y(x) - 2) + '" text-anchor="end" style="fill:var(--muted);font-size:9px">' + x + "</text>").join("");
  g += '<polyline fill="none" stroke="var(--accent)" stroke-width="2" points="' + c.map((x, i) => X(i).toFixed(1) + "," + Y(x).toFixed(1)).join(" ") + '"/><circle cx="' + X(c.length - 1) + '" cy="' + Y(c[c.length - 1]) + '" r="3.2" fill="var(--accent)"/>';
  return '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="VIX der letzten 90 Tage, heute ' + nf(v.close, 1) + '">' + g + "</svg>";
}
function renderMarket() {
  const m = S.data.market, spy = m.spy, v = m.vix, r = m.risk, tiles = [];
  tiles.push('<div class="tile"><span class="t-l">S&amp;P 500 (SPY)</span><b>' + px(spy.close) + '</b><span class="t-s">' + pct(spy.dist200) + " zum 200er EMA · " + pct(spy.ret20) + " in 1 Monat</span></div>");
  if (v) {
    const lc = v.level === "Angst" ? "lag" : v.level === "nervös" ? "weak" : "lead";
    tiles.push('<div class="tile"><span class="t-l">VIX</span><b>' + nf(v.close, 1) + ' <span class="chip ' + lc + '" style="vertical-align:middle">' + v.level + "</span></b><span class=\"t-s\">" + nf(v.chg1d, 1, true) + " heute, " + nf(v.chg5, 1, true) + " in 5 Tagen. Höher als " + Math.round(100 * v.percentile) + " % der letzten " + Math.round(v.years) + " Jahre.</span>" + vixSpark(v) + "</div>");
    tiles.push('<div class="tile"><span class="t-l">Erwartete Bewegung</span><b>±' + nf(v.daily, 1) + '&nbsp;% am Tag</b><span class="t-s">Woche ±' + nf(v.weekly, 1) + " %, Monat ±" + nf(v.monthly, 1) + " % (VIX geteilt durch 16, 7,2 und 3,5; eine Standardabweichung)</span></div>");
    tiles.push('<div class="tile"><span class="t-l">VIX gegen tatsächlich</span><b class="' + (v.premium >= 0 ? "" : "dn") + '">' + nf(v.premium, 1, true) + ' Punkte</b><span class="t-s">VIX ' + nf(v.close, 1) + " gegen " + nf(v.realized20, 1) + " tatsächliche Schwankung der letzten 20 Tage. Positiv heißt: der Markt preist mehr Schwankung ein, als zuletzt war.</span></div>");
  } else tiles.push('<div class="tile"><span class="t-l">VIX</span><b>-</b><span class="t-s">Der VIX ist gerade nicht verfügbar.</span></div>');
  if (r) tiles.push('<div class="tile"><span class="t-l">Wohin das Geld geht</span><b>' + r.label + '</b><span class="t-s">Offensive Sektoren (Tech, Zyklischer Konsum, Kommunikation, Finanzen, Industrie, Rohstoffe, Energie) ' + pct(r.offensive20) + " gegen defensive (Basiskonsum, Versorger, Gesundheit, Immobilien) " + pct(r.defensive20) + " gegenüber dem S&P 500, 1 Monat.</span></div>");
  $("#market-tiles").innerHTML = tiles.join("");
  $("#market-sentence").textContent = v ? "Der S&P 500 steht " + pct(spy.dist200) + " vom 200er EMA, der VIX bei " + nf(v.close, 1) + " (" + v.level + "). Ein typischer Tag bewegt ihn um ±" + nf(v.daily, 1) + " %. Faustregel: Ein Stop, der enger liegt als zwei Tagesbewegungen (" + nf(2 * v.daily, 1) + " %), wird oft vom normalen Rauschen getroffen." : "Der VIX liegt gerade nicht vor.";
}

// ---------------------------------------------------------------- rotation: from where to where does the money go
const R = (s, n) => s.rot.windows[n || S.win];
const OFFENSIVE = ["XLK", "XLY", "XLC", "XLF", "XLI", "XLB", "XLE"], DEFENSIVE = ["XLP", "XLU", "XLV", "XLRE"];
let tableTimer = 0;
function refreshTableSoon() { clearTimeout(tableTimer); tableTimer = setTimeout(renderTable, 150); }
function drawFlow() {
  const el = $("#flow"); if (!el || !S.data) return;
  el.innerHTML = "";
  const rows = S.data.sectors.map(s => ({s, v: R(s).now})), L = rows.filter(x => x.v < 0).sort((a, b) => a.v - b.v), G = rows.filter(x => x.v >= 0).sort((a, b) => b.v - a.v);
  const winName = WINS.find(w => w[0] === S.win)[1];
  if (!L.length || !G.length) { el.setAttribute("viewBox", "0 0 300 60"); const t = svg("text", {x: 150, y: 34, "text-anchor": "middle"}, el); t.style.fill = "var(--muted)"; t.textContent = "In diesem Zeitraum liegen alle ETFs auf einer Seite des S&P 500."; return; }
  const W = Math.max(300, Math.round(el.parentNode.clientWidth - 40)), narrow = W < 600, lw = narrow ? 96 : 200, nw = 14, gap = 8, hmin = 28, avail = 300, y0 = 30;
  const sumL = L.reduce((a, x) => a - x.v, 0), sumG = G.reduce((a, x) => a + x.v, 0);
  const hts = (arr, sum) => arr.map(x => Math.max(hmin, avail * Math.abs(x.v) / sum));
  const hL = hts(L, sumL), hG = hts(G, sumG);
  const place = (arr, h) => { let y = y0; return arr.map((x, i) => { const o = {y, h: h[i]}; y += h[i] + gap; return o; }); };
  const pL = place(L, hL), pG = place(G, hG), totalH = y0 + Math.max(pL[pL.length - 1].y + pL[pL.length - 1].h, pG[pG.length - 1].y + pG[pG.length - 1].h) - y0 + 14;
  el.setAttribute("viewBox", "0 0 " + W + " " + totalH);
  const xL = lw, xG = W - lw - nw, xm = (xL + nw + xG) / 2;
  const defs = svg("defs", {}, el), grad = svg("linearGradient", {id: "fg", x1: 0, x2: 1, y1: 0, y2: 0}, defs);
  svg("stop", {offset: "0%", "stop-color": "var(--lag)"}, grad); svg("stop", {offset: "100%", "stop-color": "var(--lead)"}, grad);
  const T = (x, y, txt, cls, anchor) => { const t = svg("text", {x, y, class: cls || "", "text-anchor": anchor || "start"}, el); t.textContent = txt; return t; };
  T(xL + nw, 16, "GEHT RAUS", "rd-h", "end").style.fill = "var(--lag)"; T(xG, 16, "GEHT REIN", "rd-h", "start").style.fill = "var(--lead)";
  if (W > 560) T(W / 2, 16, "letzte " + winName + " gegen den S&P 500", "sm", "middle");
  const offL = pL.map(() => 0), offG = pG.map(() => 0), ribbons = svg("g", {}, el), nodes = svg("g", {}, el);
  L.forEach((l, i) => G.forEach((g, j) => {
    const shG = g.v / sumG, shL = -l.v / sumL, tl = hL[i] * shG, tr = hG[j] * shL;
    const yl = pL[i].y + offL[i], yr = pG[j].y + offG[j]; offL[i] += tl; offG[j] += tr;
    const x1 = xL + nw, x2 = xG, d = "M" + x1 + " " + yl + " C" + xm + " " + yl + "," + xm + " " + yr + "," + x2 + " " + yr + " L" + x2 + " " + (yr + tr) + " C" + xm + " " + (yr + tr) + "," + xm + " " + (yl + tl) + "," + x1 + " " + (yl + tl) + " Z";
    svg("path", {d, fill: "url(#fg)", opacity: .38, class: "rb", "data-l": l.s.etf, "data-g": g.s.etf}, ribbons);
  }));
  const node = (x, p, x_, side) => {
    const s = x_.s, r = R(s), cmf = r.cmf_rel, g = svg("g", {class: "nd", tabindex: 0, role: "button", "data-etf": s.etf}, nodes);
    g.setAttribute("aria-label", s.etf + " " + s.name + ", " + nf(100 * x_.v, 1, true) + " Prozentpunkte gegen den S&P 500 in den letzten " + winName + (cmf != null ? ", Geldfluss " + nf(cmf, 2, true) : "") + ". Kerzen und Geldquellen öffnen");
    svg("rect", {x, y: p.y, width: nw, height: p.h, rx: 4, fill: side === "L" ? "var(--lag)" : "var(--lead)"}, g);
    const cy = p.y + p.h / 2, tx = side === "L" ? x - 8 : x + nw + 8, an = side === "L" ? "end" : "start";
    const t1 = svg("text", {x: tx, y: cy - 2, "text-anchor": an, class: "lbl"}, g); t1.innerHTML = '<tspan style="font-weight:700;fill:var(--text)">' + s.etf + "</tspan>" + (s.rot.turn && s.rot.turn.status === "turn" ? '<tspan style="fill:var(--turn)"> ◆</tspan>' : "") + (narrow ? "" : " " + esc(s.name));
    T(tx, cy + 13, nf(100 * x_.v, 1, true) + " PP" + (narrow || cmf == null ? "" : " · Geldfluss " + nf(cmf, 2, true)), "sm", an);
    g.querySelectorAll("text").forEach(t => g.appendChild(t));
    const on = () => { ribbons.querySelectorAll(".rb").forEach(r => r.classList.toggle("dim", r.dataset.l !== s.etf && r.dataset.g !== s.etf)); };
    const off = () => ribbons.querySelectorAll(".rb").forEach(r => r.classList.toggle("dim", !!S.pick && r.dataset.l !== S.pick && r.dataset.g !== S.pick));
    if (S.pick === s.etf) g.classList.add("picked");
    g.addEventListener("pointerenter", on); g.addEventListener("pointerleave", off); g.addEventListener("focus", on); g.addEventListener("blur", off);
    g.addEventListener("click", () => pickEtf(s.etf, false));
    g.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pickEtf(s.etf, false); } });
  };
  L.forEach((x, i) => node(xL, pL[i], x, "L")); G.forEach((x, j) => node(xG, pG[j], x, "G"));
  if (S.pick) ribbons.querySelectorAll(".rb").forEach(r => r.classList.toggle("dim", r.dataset.l !== S.pick && r.dataset.g !== S.pick));
}
function colorFor(v) {
  const a = Math.min(1, Math.abs(v) / 0.015);
  return {fill: v >= 0 ? "var(--lead)" : "var(--lag)", op: (0.12 + 0.78 * a).toFixed(2)};
}
function drawHeat() {
  const el = $("#heat"); if (!el || !S.data) return;
  el.innerHTML = "";
  const W = Math.max(300, Math.round(el.parentNode.clientWidth - 40)), narrow = W < 600, K = narrow ? 7 : 10, lw = narrow ? 52 : 150, top = 30, rh = 26;
  const rows = S.data.sectors.slice().sort((a, b) => R(b).now - R(a).now), dates = rows[0].rot.daily.slice(-K).map(d => d.date);
  const cw = (W - lw) / K, H = top + rows.length * rh + 6, n = +S.win;
  el.setAttribute("viewBox", "0 0 " + W + " " + H);
  dates.forEach((d, k) => { const t = svg("text", {x: lw + cw * (k + .5), y: 18, "text-anchor": "middle", class: "sm"}, el); t.textContent = d.slice(8) + "." + d.slice(5, 7) + "."; });
  const from = Math.max(0, dates.length - n);
  svg("rect", {x: lw + cw * from + 1, y: 23, width: cw * (dates.length - from) - 2, height: rows.length * rh + 8, rx: 8, fill: "none", stroke: "var(--accent)", "stroke-width": 1.5, "stroke-dasharray": "4 3"}, el);
  rows.forEach((s, i) => {
    const y = top + i * rh, t = svg("text", {x: 4, y: y + 17, class: "lbl"}, el);
    t.innerHTML = '<tspan style="font-weight:700;fill:var(--text)">' + s.etf + "</tspan>" + (narrow ? "" : " " + esc(s.name));
    const by = {}; s.rot.daily.forEach(d => by[d.date] = d.rel);
    dates.forEach((d, k) => {
      const v = by[d]; if (v == null) return;
      const c = colorFor(v), g = svg("g", {}, el);
      const ti = svg("title", {}, g); ti.textContent = s.etf + " " + d + ": " + nf(100 * v, 2, true) + " PP gegen den S&P 500";
      svg("rect", {x: lw + cw * k + 1.5, y: y + 1.5, width: cw - 3, height: rh - 3, rx: 5, fill: c.fill, opacity: c.op}, g);
      if (cw >= 30) { const tt = svg("text", {x: lw + cw * (k + .5), y: y + 17, "text-anchor": "middle"}, g); tt.style.fontSize = cw >= 44 ? "11.5px" : "10px"; tt.style.fill = "var(--text)"; tt.style.fontWeight = "600"; tt.textContent = nf(100 * v, 1, true); }
    });
  });
  el.setAttribute("aria-label", "Tag für Tag Rendite gegen den S&P 500 der letzten " + dates.length + " Handelstage für elf Sektoren. Der gestrichelte Rahmen markiert die gewählten " + n + " Tage.");
}
function renderTable() {
  const el = $("#rot-table"); if (!el || !S.data) return;
  const rows = S.data.sectors.slice().sort((a, b) => R(b).now - R(a).now), winName = WINS.find(w => w[0] === S.win)[1];
  el.innerHTML = "<thead><tr><th>ETF</th><th>Letzte " + winName + "</th><th>Davor</th><th>Wechsel</th><th>Geldfluss</th><th>Breite</th><th>Momentum</th></tr></thead><tbody>"
    + rows.map(s => {
      const r = R(s), br = S.breadth[s.etf], sc = s.mom.score;
      return '<tr tabindex="0" role="button" data-etf="' + s.etf + '" aria-label="' + s.etf + " " + esc(s.name) + ', Momentum ' + sc + ' von 5. Kerzen öffnen"><td><b>' + s.etf + "</b> " + esc(s.name) + '</td><td class="' + (r.now >= 0 ? "up" : "dn") + '">' + nf(100 * r.now, 1, true) + " PP</td><td>" + nf(100 * r.prev, 1, true) + ' PP</td><td class="' + (r.delta >= 0 ? "up" : "dn") + '">' + (r.delta >= 0 ? "▲ " : "▼ ") + nf(100 * r.delta, 1, true) + " PP</td><td class=\"" + ((r.cmf_rel || 0) >= 0 ? "up" : "dn") + '">' + (r.cmf_rel == null ? "-" : nf(r.cmf_rel, 2, true)) + "</td><td>" + (br ? Math.round(br.pct50 * 100) + " % / " + Math.round(br.pct200 * 100) + " %" : "lädt ...") + '</td><td><span class="chip ' + (sc >= 4 ? "lead" : sc === 3 ? "weak" : "sig") + '">' + sc + " von 5</span></td></tr>";
    }).join("") + "</tbody>";
  el.querySelectorAll("tbody tr").forEach(tr => { const go = () => pickEtf(tr.dataset.etf, true); tr.addEventListener("click", go); tr.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } }); });
}
function drawRotation() { drawFlow(); drawHeat(); renderTable(); renderDetail(); renderAlerts(); }

// ---------------------------------------------------------------- one ETF: candles, against the S&P 500, and where its money comes from / goes to
function pickEtf(etf, scroll) {
  S.pick = S.pick === etf && !scroll ? null : etf;
  drawFlow(); renderDetail();
  if (S.pick && scroll) $("#detail").scrollIntoView({behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "center"});
}
function candleSvg(c, n, W, turn, gaps) {
  const H = 190, pl = 6, pr = 44, pt = 8, pb = 20, ev = c.flatMap(x => [x.e50, x.e200]).filter(v => v != null), gz = (gaps || []).flatMap(g => [g.lo, g.hi]), lo = Math.min(...c.map(x => x.l), ...ev, ...gz), hi = Math.max(...c.map(x => x.h), ...ev, ...gz), sp = (hi - lo) || 1;
  const y = v => pt + (H - pt - pb) * (1 - (v - lo) / sp), cw = (W - pl - pr) / c.length;
  let o = '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="Kerzenchart der letzten ' + c.length + ' Handelstage">';
  if (n) o += '<rect x="' + (pl + cw * (c.length - n)) + '" y="' + pt + '" width="' + cw * n + '" height="' + (H - pt - pb) + '" rx="6" fill="var(--accent)" opacity=".10"/>';
  (gaps || []).forEach(g => {
    const i0 = c.findIndex(x => x.d === g.date); if (i0 < 0) return;
    const i1 = g.closed ? c.findIndex(x => x.d === g.closed) : c.length - 1, x0 = pl + cw * (i0 - .5), x1 = pl + cw * ((i1 < 0 ? c.length - 1 : i1) + .5), op = g.status === "closed" ? .12 : .28;
    o += '<rect x="' + x0 + '" y="' + y(g.hi) + '" width="' + Math.max(4, x1 - x0) + '" height="' + Math.max(2, y(g.lo) - y(g.hi)) + '" fill="var(--gap)" opacity="' + op + '" stroke="var(--gap)" stroke-dasharray="3 3"/>';
  });
  for (let k = 0; k <= 3; k++) { const v = lo + sp * k / 3, yy = y(v); o += '<line x1="' + pl + '" x2="' + (W - pr) + '" y1="' + yy + '" y2="' + yy + '" stroke="var(--line)"/><text x="' + (W - pr + 4) + '" y="' + (yy + 4) + '" class="sm">' + nf(v, 2) + "</text>"; }
  const ema = (k, attrs) => { const pts = c.map((x, i) => x[k] == null ? null : (pl + cw * (i + .5)).toFixed(1) + "," + y(x[k]).toFixed(1)).filter(Boolean); return pts.length > 1 ? '<polyline fill="none" ' + attrs + ' points="' + pts.join(" ") + '"/>' : ""; };
  o += ema("e200", 'stroke="var(--ema200)" stroke-width="2.4"') + ema("e50", 'stroke="var(--ema50)" stroke-width="2" stroke-dasharray="5 4"');
  if (turn && turn.level != null) { const yy = y(turn.level); o += '<line x1="' + pl + '" x2="' + (W - pr) + '" y1="' + yy + '" y2="' + yy + '" stroke="var(--turn)" stroke-width="2.2" stroke-linecap="round"/><text x="' + (pl + 2) + '" y="' + (yy - 5) + '" class="sm" style="fill:var(--turn);font-weight:700">Wendepunkt ' + nf(turn.level, 2) + "</text>"; }
  c.forEach((x, i) => {
    const up = x.c >= x.o, col = up ? "var(--lead)" : "var(--lag)", cx = pl + cw * (i + .5), bw = Math.max(2, cw * .62), top = y(Math.max(x.o, x.c)), bh = Math.max(1.5, Math.abs(y(x.o) - y(x.c)));
    o += '<g><title>' + x.d + "  O " + nf(x.o, 2) + "  H " + nf(x.h, 2) + "  L " + nf(x.l, 2) + "  S " + nf(x.c, 2) + '</title><line x1="' + cx + '" x2="' + cx + '" y1="' + y(x.h) + '" y2="' + y(x.l) + '" stroke="' + col + '" stroke-width="1.4"/><rect x="' + (cx - bw / 2) + '" y="' + top + '" width="' + bw + '" height="' + bh + '" rx="1.5" fill="' + col + '"/></g>';
    if (i % Math.ceil(c.length / (W < 500 ? 4 : 7)) === 0) o += '<text x="' + cx + '" y="' + (H - 5) + '" text-anchor="middle" class="sm">' + x.d.slice(8) + "." + x.d.slice(5, 7) + ".</text>";
  });
  return o + "</svg>";
}
function relSvg(r, n, W) {
  const H = 150, pl = 6, pr = 44, pt = 10, pb = 20, vals = r.flatMap(x => [x.etf, x.spy]), lo = Math.min(...vals), hi = Math.max(...vals), sp = (hi - lo) || 1;
  const y = v => pt + (H - pt - pb) * (1 - (v - lo) / sp), x = i => pl + (W - pl - pr) * i / (r.length - 1);
  const pts = k => r.map((d, i) => x(i).toFixed(1) + "," + y(d[k]).toFixed(1)).join(" ");
  const i0 = r.length - 1 - n, last = r[r.length - 1], lead = last.etf >= last.spy;
  let o = '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="ETF und S&P 500 nebeneinander, beide am Anfang auf 100 gesetzt">';
  o += '<rect x="' + x(i0) + '" y="' + pt + '" width="' + (x(r.length - 1) - x(i0)) + '" height="' + (H - pt - pb) + '" rx="6" fill="var(--accent)" opacity=".10"/>';
  o += '<line x1="' + pl + '" x2="' + (W - pr) + '" y1="' + y(100) + '" y2="' + y(100) + '" stroke="var(--line)" stroke-dasharray="3 3"/>';
  o += '<polyline fill="none" stroke="var(--muted)" stroke-width="2" stroke-linejoin="round" points="' + pts("spy") + '"/>';
  o += '<polyline fill="none" stroke="' + (lead ? "var(--lead)" : "var(--lag)") + '" stroke-width="2.6" stroke-linejoin="round" points="' + pts("etf") + '"/>';
  o += '<text x="' + (W - pr + 4) + '" y="' + (y(last.etf) + 4) + '" class="sm" style="fill:var(--text);font-weight:700">ETF</text><text x="' + (W - pr + 4) + '" y="' + (y(last.spy) + (Math.abs(y(last.etf) - y(last.spy)) < 12 ? (lead ? 14 : -6) : 4)) + '" class="sm">S&amp;P</text>';
  [0, Math.floor((r.length - 1) / 2), r.length - 1].forEach(i => o += '<text x="' + Math.min(Math.max(x(i), 22), W - pr - 10) + '" y="' + (H - 5) + '" text-anchor="middle" class="sm">' + r[i].d.slice(8) + "." + r[i].d.slice(5, 7) + ".</text>");
  return o + "</svg>";
}
const STAGE = {early: ["früh", "lead"], running: ["läuft schon", "weak"], late: ["schon gelaufen", "lag"]};
const dm = d => d.slice(8) + "." + d.slice(5, 7) + ".";
function turnLine(t) {
  return "Tief " + nf(t.level, 2) + " am " + dm(t.date) + ", seitdem " + pct(t.bounce_pct) + " (" + nf(t.bounce_atr, 1) + " ATR)" + (t.rel_since != null ? ", " + nf(100 * t.rel_since, 1, true) + " PP gegen den S&P 500" : "");
}
function turnText(t) {
  if (!t || !t.status) return '<p class="hint">' + (t && t.reason === "am Tief" ? "Der ETF steht gerade am Tief der letzten drei Wochen, eine Wende ist noch nicht zu sehen." : "Kein klarer Wendepunkt in den letzten drei Wochen: entweder gab es keinen deutlichen Rücksetzer, oder der Kurs ist noch nicht genug vom Tief weg.") + "</p>";
  const st = STAGE[t.stage], strong = t.status === "turn";
  return '<p><span class="chip ' + (strong ? "lead" : "weak") + '">' + (strong ? "Wende mit Volumen" : "erste Erholung") + '</span> <span class="chip ' + st[1] + '">' + st[0] + "</span> " + turnLine(t) + ".</p><p>"
    + (strong ? "An den Steigetagen lief " + nf(t.updown, 1) + "-mal so viel Volumen wie an den Falltagen, und der ETF läuft dem S&amp;P 500 davon." : "Noch fehlt etwas: " + (t.vol_ok ? "" : "an den Steigetagen kommt noch nicht deutlich mehr Volumen als an den Falltagen. ") + (t.rel_since != null && t.rel_since <= 0 ? "Der ETF läuft dem S&amp;P 500 seit dem Tief noch hinterher." : ""))
    + " Ein Stop unter dem Tief wäre " + nf(100 * t.stop_pct, 1) + " % vom Kurs entfernt."
    + (t.stage === "late" ? " Das meiste der Bewegung ist schon gelaufen: für einen frühen Einstieg ist es vorbei." : t.stage === "early" ? " Der Abstand zum Tief ist noch klein: das ist die günstigste Phase, falls die Wende hält." : "") + "</p>"
    + '<p class="hint">Wendepunkt = tiefstes Tief der letzten 15 Handelstage nach einem klaren Rücksetzer (mindestens 2,5 ATR vom Hoch davor). Das ist ein Hinweis zum Hinschauen, kein Kaufsignal.</p>';
}
const GAPST = {open: "offen", partial: "teilweise gefüllt", closed: "geschlossen"};
function gapLine(g) {
  return (g.type === "up" ? "Lücke nach oben " : "Lücke nach unten ") + px(g.lo) + " bis " + px(g.hi) + " (" + nf(100 * g.size_pct, 1) + " %, " + nf(g.size_atr, 1) + " ATR) am " + dm(g.date) + (g.closed ? ", geschlossen am " + dm(g.closed) : "");
}
function gapItems() {
  const out = [], dates = S.data.sectors[0].rot.candles.map(x => x.d), recent = dates[Math.max(0, dates.length - 6)];
  const add = (etf, ticker, name, gaps) => (gaps || []).forEach(g => {
    const fresh = g.status !== "closed" && g.days <= 5, justClosed = g.status === "closed" && g.closed >= recent;
    if (fresh || justClosed) out.push({etf, ticker, name, g, kind: fresh ? "open" : "closed"});
  });
  S.data.sectors.forEach(sec => { add(sec.etf, null, sec.name, sec.rot.gaps); const d = S.loaded[sec.etf]; if (d) d.stocks.forEach(st => add(sec.etf, st.ticker, st.name, st.gaps)); });
  const rank = x => x.g.days * 100 - x.g.size_atr;
  return out.sort((a, b) => rank(a) - rank(b));
}
function gapHtml() {
  const items = gapItems(), loaded = Object.keys(S.loaded).length, opens = items.filter(x => x.kind === "open").slice(0, 8), closes = items.filter(x => x.kind === "closed").slice(0, 5);
  const card = x => '<button type="button" class="al gap" data-etf="' + x.etf + '"' + (x.ticker ? ' data-ticker="' + x.ticker + '"' : "") + '><span class="al-h"><b>' + (x.ticker || x.etf) + "</b> " + esc((x.ticker ? x.name : x.name + " (ETF)").slice(0, 30)) + ' <span class="chip ' + (x.kind === "closed" ? "sig" : x.g.type === "up" ? "lead" : "lag") + '">' + (x.kind === "closed" ? "gerade geschlossen" : x.g.type === "up" ? "Gap offen ▲" : "Gap offen ▼") + '</span></span><span class="al-t">' + esc(gapLine(x.g)) + (x.kind === "open" ? "; Kurs steht " + (x.g.status === "partial" ? "schon im Gap" : x.g.type === "up" ? "über der Lücke" : "unter der Lücke") : "") + ".</span></button>";
  return "<h2 class=\"sub\">Kurslücken (Gaps)</h2>" + '<p class="hint">Neue Lücken der letzten 5 Handelstage in den ETFs und den 40 größten Aktien jedes ETFs (' + loaded + " von 11 ETFs geladen).</p>"
    + (opens.length ? '<div class="al-list">' + opens.map(card).join("") + "</div>" : '<p class="hint">Keine neue offene Lücke gefunden.</p>')
    + (closes.length ? '<h3 class="sub3">Gerade geschlossen</h3><div class="al-list">' + closes.map(card).join("") + "</div>" : "")
    + '<p class="hint">Gemessen an den letzten zwei Jahren: kleine Lücken (0,5 bis 1 ATR) schließen sich in 15 Handelstagen zu 54 bis 63 %. Große Lücken (ab 2 ATR, meist Zahlen) schließen sich nur zu 8 bis 11 %: da ist ein offener Gap eher der Normalfall. Das Gegenhandeln der Lücke (Einstieg am Schluss des Gap-Tages, Stop 0,5 ATR hinter dem Extrem) brachte im Schnitt 0 bis −0,2 R bei kleinen und −0,45 R bei großen Lücken. Auch das ist ein Hinweis zum Hinschauen, kein Signal.</p>';
}
function focusStock(etf, ticker) {
  S.focus = ticker; selectEtf(etf, false);
  setTimeout(() => (document.querySelector(".scard.focus") || $("#stocks")).scrollIntoView({behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start"}), 80);
}
function renderAlerts() {
  const el = $("#alerts"); if (!el || !S.data) return;
  const list = S.data.sectors.filter(s => s.rot.turn && s.rot.turn.status === "turn").sort((a, b) => ({early: 0, running: 1, late: 2}[a.rot.turn.stage] - {early: 0, running: 1, late: 2}[b.rot.turn.stage]) || b.rot.turn.rel_since - a.rot.turn.rel_since);
  const mt = S.data.market && S.data.market.turn, mk = mt && mt.status ? "Der S&amp;P 500 selbst hat am " + dm(mt.date) + " gedreht (" + nf(mt.level, 2) + ", seitdem " + pct(mt.bounce_pct) + "). Die ETFs unten laufen seit ihrem Tief schneller als der Index." : "";
  el.innerHTML = "<h2>Schau mal rein</h2>" + (mk ? '<p class="hint">' + mk + "</p>" : "")
    + (list.length ? '<div class="al-list">' + list.map(s => { const t = s.rot.turn, st = STAGE[t.stage]; return '<button type="button" class="al" data-etf="' + s.etf + '"><span class="al-h"><b>' + s.etf + "</b> " + esc(s.name) + ' <span class="chip ' + st[1] + '">' + st[0] + "</span></span><span class=\"al-t\">" + esc(turnLine(t)) + ". Mehr Volumen an Steigetagen.</span></button>"; }).join("") + "</div>"
      : '<p class="hint">Gerade hat kein ETF einen Wendepunkt mit Volumen, der zugleich dem S&amp;P 500 davonläuft.</p>')
    + '<p class="hint">Kein Kaufsignal: Meine Tests haben gezeigt, dass solche Wenden keinen verlässlichen Vorteil gegenüber dem Zufall bringen. Es ist eine Erinnerung, wo ein Blick lohnt.</p>'
    + gapHtml();
  el.querySelectorAll(".al").forEach(b => b.addEventListener("click", () => b.dataset.ticker ? focusStock(b.dataset.etf, b.dataset.ticker) : pickEtf(b.dataset.etf, true)));
}
function extText(e) {
  if (!e || e.dist50 == null) return '<p class="hint">Zu wenig Kursverlauf für die EMAs.</p>';
  const a50 = e.atr50, up200 = e.dist200 != null && e.dist200 > 0;
  let tag, cls, txt;
  if (e.dist200 != null && !up200) { tag = "unter dem 200er"; cls = "weak"; txt = "Der Kurs liegt unter dem 200er EMA: kein Aufwärtstrend im großen Bild. Ein Einstieg wäre ein Turnaround-Versuch."; }
  else if (a50 >= 3 || (e.dist200 != null && e.dist200 >= 0.12)) { tag = "weit gelaufen"; cls = "dn"; txt = "Der Kurs ist weit vom Durchschnitt weggelaufen. Wer jetzt einsteigt, hat den sinnvollen Stop (unter dem 50er) weit weg: das Risiko pro Aktie ist groß oder die Stückzahl klein. Meist ist es besser, auf einen Rücksetzer zum 50er zu warten."; }
  else if (a50 >= 1.5) { tag = "etwas gedehnt"; cls = "weak"; txt = "Der Kurs ist ein Stück über dem 50er. Einstieg geht, der Stop ist aber schon ein Stück entfernt."; }
  else if (a50 >= 0) { tag = "nah am 50er"; cls = "up"; txt = "Der Kurs liegt nah am 50er EMA: ein Stop darunter ist kurz, das Chance-Risiko-Verhältnis ist hier am günstigsten."; }
  else { tag = "unter dem 50er"; cls = "weak"; txt = "Der Kurs liegt unter dem 50er, aber noch über dem 200er: eine Schwächephase im Aufwärtstrend."; }
  return '<p><span class="chip ' + (cls === "up" ? "lead" : cls === "dn" ? "lag" : "weak") + '">' + tag + "</span> " + txt + "</p>"
    + '<div class="ex-grid"><div><span class="mute">Abstand zum 50er</span><b>' + pct(e.dist50) + " · " + nf(e.atr50, 1, true) + ' ATR</b></div><div><span class="mute">Abstand zum 200er</span><b>' + (e.dist200 == null ? "-" : pct(e.dist200) + " · " + nf(e.atr200, 1, true) + " ATR") + '</b></div><div><span class="mute">Stop unter dem 50er wäre</span><b>' + (e.dist50 > 0 ? nf(100 * e.dist50, 1) + " % entfernt" : "schon unterschritten") + "</b></div></div>"
    + '<p class="hint">ATR = die durchschnittliche Tagesspanne der letzten 14 Tage. Faustregel, kein Gesetz: ab etwa 3 ATR über dem 50er gilt ein Wert als gedehnt.</p>';
}
function partners(s) {
  const rows = S.data.sectors.map(t => ({t, v: R(t).now})), L = rows.filter(x => x.v < 0), G = rows.filter(x => x.v >= 0);
  const mine = R(s).now, isG = mine >= 0, other = isG ? L : G, sum = other.reduce((a, x) => a + Math.abs(x.v), 0);
  return {isG, list: other.map(x => ({etf: x.t.etf, name: x.t.name, v: x.v, share: Math.abs(x.v) / sum})).sort((a, b) => b.share - a.share)};
}
function renderDetail() {
  const el = $("#detail"); if (!el) return;
  const s = S.data && S.pick && S.data.sectors.find(t => t.etf === S.pick);
  if (!s) { el.hidden = true; el.innerHTML = ""; return; }
  const n = +S.win, winName = WINS.find(w => w[0] === S.win)[1], r = R(s), W = Math.max(280, Math.round(el.clientWidth || el.parentNode.clientWidth - 40));
  const c = s.rot.candles, rel = s.rot.rel, p = partners(s), cm = r.cmf_rel;
  const verb = p.isG ? "Woher kommt das Geld?" : "Wohin geht das Geld?", pw = p.isG ? "kommt von" : "geht zu";
  el.hidden = false;
  el.innerHTML = '<div class="dt-head"><div><h3><b>' + s.etf + "</b> " + esc(s.name) + '</h3><p class="hint">Letzte ' + winName + ": " + '<b class="' + (r.now >= 0 ? "up" : "dn") + '">' + nf(100 * r.now, 1, true) + " PP</b> gegenüber dem S&amp;P 500 (ETF " + nf(100 * r.ret, 1, true) + " %, davor " + nf(100 * r.prev, 1, true) + " PP)"
    + (cm != null ? ", Geldfluss " + nf(cm, 2, true) : "") + '.</p></div><div class="dt-btns"><button type="button" class="btn" id="dt-stocks">Aktien ansehen</button><button type="button" class="btn ghost" id="dt-close" aria-label="Schließen">✕</button></div></div>'
    + '<div class="dt-grid"><div><h4>Kerzen, letzte ' + c.length + " Tage</h4>" + candleSvg(c, n, W > 700 ? W / 2 - 12 : W, s.rot.turn, s.rot.gaps) + '<p class="hint"><span class="lg e200"></span> 200er EMA <span class="lg e50"></span> 50er EMA (gestrichelt) <span class="lg tn"></span> Wendepunkt <span class="lg gp"></span> Kurslücke. Grün = Schluss über Eröffnung, das getönte Feld sind die gewählten ' + winName + '.</p></div>'
    + "<div><h4>Im Verhältnis zum S&amp;P 500</h4>" + relSvg(rel, n, W > 700 ? W / 2 - 12 : W) + '<p class="hint">Beide starten bei 100. Die dicke Linie ist der ETF, die graue der S&amp;P 500. Liegt die dicke Linie darüber, läuft der ETF dem Index davon.</p></div></div>'
    + "<h4>Wendepunkt</h4>" + turnText(s.rot.turn) + "<h4>Wie weit ist er schon gelaufen?</h4>" + extText(s.rot.ext)
    + "<h4>" + verb + "</h4><div class=\"pt-list\">" + p.list.map(x => '<div class="pt-row"><span><b>' + x.etf + "</b> " + esc(x.name) + '</span><span class="pt-bar"><i style="width:' + Math.round(x.share * 100) + '%;background:var(' + (p.isG ? "--lag" : "--lead") + ')"></i></span><span class="pt-v">' + Math.round(x.share * 100) + " % · " + nf(100 * x.v, 1, true) + " PP</span></div>").join("") + "</div>"
    + '<p class="hint">' + s.etf + " " + pw + " rechnerisch anteilig zu den ETFs auf der anderen Seite, im Verhältnis ihrer Mehr- oder Minderrendite gegen den S&amp;P 500. Das ist die Aufteilung der Bänder oben, keine gemessenen Einzelflüsse.</p>";
  $("#dt-stocks").addEventListener("click", () => selectEtf(s.etf, true));
  $("#dt-close").addEventListener("click", () => { S.pick = null; drawFlow(); renderDetail(); });
}

// ---------------------------------------------------------------- the stocks inside an ETF
function renderChips() {
  const box = $("#etf-chips"); box.innerHTML = "";
  order().forEach(s => {
    const b = document.createElement("button"); b.type = "button"; b.setAttribute("role", "radio"); b.dataset.etf = s.etf;
    b.setAttribute("aria-checked", String(s.etf === S.sel)); b.tabIndex = s.etf === S.sel ? 0 : -1;
    b.innerHTML = "<b>" + s.etf + "</b><span>" + nf(100 * R(s).now, 1, true) + " PP · " + s.mom.score + "/5</span>";
    b.setAttribute("aria-label", s.etf + " " + s.name + ", Momentum " + s.mom.score + " von 5");
    b.addEventListener("click", () => selectEtf(s.etf, false));
    box.appendChild(b);
  });
}
function selectEtf(etf, scroll) {
  S.sel = etf; renderChips(); renderStocks();
  if (scroll) $("#stocks").scrollIntoView({behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start"});
  sectorData(etf).then(r => { S.loaded[etf] = r; S.breadth[etf] = r.breadth; refreshTableSoon(); if (S.sel === etf) renderStocks(); })
    .catch(e => { if (S.sel === etf) $("#stock-list").innerHTML = '<div class="err">' + esc(e.message) + "</div>"; });
}
function spark(c, up) {
  const W = 130, H = 40, lo = Math.min(...c), hi = Math.max(...c), n = c.length;
  return '<svg class="spark" viewBox="0 0 ' + W + " " + H + '" aria-hidden="true"><polyline fill="none" stroke="' + (up ? "var(--lead)" : "var(--lag)") + '" stroke-width="2" stroke-linejoin="round" points="' + c.map((x, i) => (i / (n - 1) * W).toFixed(1) + "," + (H - 3 - (H - 6) * (x - lo) / ((hi - lo) || 1)).toFixed(1)).join(" ") + '"/></svg>';
}
function planFor(s) {
  const acct = num("k-account"), rp = num("k-risk") / 100, entry = s.close;
  let stop = Math.round((s.low10 - 0.1 * s.atr) * 100) / 100, atrCap = false;
  const farthest = Math.round((entry - 3 * s.atr) * 100) / 100;
  if (stop < farthest) { stop = farthest; atrCap = true; }              // never wider than 3 ATR: a stock that just ran has its 10-day low far away
  if (!(stop < entry)) stop = Math.round((entry - 2 * s.atr) * 100) / 100;
  const risk = entry - stop;
  let qty = Math.floor(acct * rp / risk), capped = false;
  if (qty * entry > acct) { qty = Math.floor(acct / entry); capped = true; }
  const vix = S.data.market.vix;
  return {entry, stop, risk, atrCap, low10: s.low10, stopPct: risk / entry, qty, capped, atrs: risk / s.atr, noise: vix ? (100 * risk / entry) / vix.daily : null,
          targets: [2, 3].map(k => ({r: k, px: entry + k * risk, pct: k * risk / entry})), res: s.high20 > entry ? {px: s.high20, r: (s.high20 - entry) / risk} : null, acct, rp};
}
const extended = s => s.ret5 > 0.12 || s.dist50 > 0.12;      // already ran: over +12 % in a week or 12 % over the 50 EMA
function renderStocks() {
  const box = $("#stock-list"), prog = $("#stocks-progress"); if (!S.data || !S.sel) return;
  const sec = S.data.sectors.find(s => s.etf === S.sel), key = S.sortKey;
  const done = S.loaded[S.sel];
  if (!done) { prog.textContent = "Lade die Bestände von State Street und die Kurse der 40 größten Werte von " + S.sel + " (beim ersten Mal etwa 15 Sekunden) ..."; box.innerHTML = '<div class="skel"></div><div class="skel"></div>'; return; }
  const d = done;
  prog.textContent = d.scored + " Werte (" + nf(d.weight_covered, 0) + " % des Fonds, Holdings vom " + d.holdings_asof + "). " + d.etf + ": 1 Woche " + pct(d.etf_ret.ret5) + ", 1 Monat " + pct(d.etf_ret.ret20) + ", 3 Monate " + pct(d.etf_ret.ret60) + ". " + Math.round(100 * d.breadth.beat_etf20) + " % der Werte schlagen den ETF auf 1 Monat.";
  const hidden = d.stocks.filter(extended).length, foc = d.stocks.find(s => s.ticker === S.focus), list = d.stocks.filter(s => (S.showExt || !extended(s)) && s !== foc).sort((a, b) => b[key] - a[key]).slice(0, 12);
  if (foc) list.unshift(foc);
  prog.textContent += (S.showExt ? "" : " " + hidden + " schon stark gelaufene Werte sind ausgeblendet.");
  box.innerHTML = list.map(s => {
    const p = planFor(s), up = s.ret20 >= 0;
    const g0 = (s.gaps || [])[0], cw = Math.max(280, Math.round(box.clientWidth - 36));
    const gapBlock = s.candles && s.gaps && s.gaps.length ? '<details class="gchart"' + (s === foc ? " open" : "") + "><summary>" + (g0 ? esc(GAPST[g0.status]) + ": " + esc(gapLine(g0)) : "Chart") + "</summary>" + candleSvg(s.candles, 0, cw, null, s.gaps) + '<p class="hint"><span class="lg e200"></span> 200er EMA <span class="lg e50"></span> 50er EMA <span class="lg gp"></span> Kurslücke (offen kräftig, geschlossen blass)</p></details>' : "";
    return '<article class="scard' + (s === foc ? " focus" : "") + '"><div class="row"><div><h3>' + s.ticker + ' <span>' + esc(s.name.slice(0, 24)) + '</span></h3><div class="chips" style="margin-top:6px"><span class="chip ' + (s[key] > 0 ? "lead" : "lag") + '">' + pp(100 * s[key]) + " gegen " + d.etf + "</span>"
      + '<span class="chip sig">' + nf(s.weight, 2) + " % des ETF</span>" + (s.accel > 0 ? '<span class="chip lead">wird schneller</span>' : "") + (extended(s) ? '<span class="chip weak">schon stark gelaufen</span>' : "") + (g0 && g0.days <= 10 ? '<span class="chip ' + (g0.status === "closed" ? "sig" : g0.type === "up" ? "lead" : "lag") + '">Gap ' + (g0.type === "up" ? "▲ " : "▼ ") + GAPST[g0.status] + "</span>" : "") + "</div></div>" + spark(s.spark, up) + "</div>" + gapBlock
      + '<div class="mets"><div><span>Kurs</span><b>' + px(s.close) + "</b></div><div><span>1 Woche</span><b>" + pct(s.ret5) + "</b></div><div><span>1 Monat</span><b>" + pct(s.ret20) + "</b></div><div><span>zum 50er</span><b>" + pct(s.dist50) + "</b></div><div><span>zum 200er</span><b>" + pct(s.dist200) + "</b></div><div><span>RSI</span><b>" + nf(s.rsi, 0) + "</b></div><div><span>ATR</span><b>" + nf(100 * s.atr_pct, 1) + "&nbsp;%</b></div></div>"
      + '<div class="plan"><div><span>Einstieg</span><b>' + px(p.entry) + " (letzter Schluss)</b></div>"
      + "<div><span>Stop " + (p.atrCap ? "(3 ATR, das 10-Tage-Tief liegt bei " + px(p.low10) + ")" : "(unter dem 10-Tage-Tief)") + "</span><b>" + px(p.stop) + " (" + nf(-100 * p.stopPct, 1, true) + "&nbsp;%)</b></div>"
      + '<div><span>Stop entspricht</span><b>' + nf(p.atrs, 1) + " ATR" + (p.noise ? " · " + nf(p.noise, 1) + " Markt-Tagesbewegungen" : "") + "</b></div>"
      + "<div><span>Stück bei " + nf(100 * p.rp, 1) + "&nbsp;% Risiko</span><b>" + p.qty + (p.qty ? " (" + usd(p.qty * p.entry) + ", " + nf(100 * p.qty * p.entry / p.acct, 0) + "&nbsp;% des Kontos)" : " (Risiko je Aktie " + px(p.risk) + " über deinem Limit von " + usd(p.acct * p.rp) + ")") + "</b></div>"
      + p.targets.map(t => "<div><span>Ziel " + t.r + " R (Chance-Risiko " + t.r + " zu 1)</span><b>" + px(t.px) + " (" + pct(t.pct) + ")</b></div>").join("")
      + (p.res ? "<div><span>20-Tage-Hoch als Ziel</span><b>" + px(p.res.px) + " (" + nf(p.res.r, 1) + " R)</b></div>" : "<div><span>20-Tage-Hoch</span><b>Kurs steht am Hoch</b></div>")
      + '<span class="note">Break-even-Trefferquote: ' + Math.round(100 / 3) + " % bei 2 R, 25 % bei 3 R, vor Kosten." + (p.capped ? " Das Konto reicht nur für " + p.qty + " Stück, das Risiko ist dann kleiner." : "") + "</span></div></article>";
  }).join("") || '<div class="empty">Keine Werte gefunden.</div>';
}
async function loadAll() {
  const first = [S.sel].concat(order().map(s => s.etf).filter(e => e !== S.sel));
  for (const etf of first) {
    try { const r = await sectorData(etf); S.loaded[etf] = r; S.breadth[etf] = r.breadth; }
    catch (e) { S.breadth[etf] = null; if (etf === S.sel) $("#stock-list").innerHTML = '<div class="err">' + esc(e.message) + "</div>"; }
    refreshTableSoon(); renderAlerts();
    if (etf === S.sel) renderStocks();
  }
}

// ---------------------------------------------------------------- chance-risk calculator
function rng(seed) { let a = seed >>> 0; return () => { a = (a + 0x6D2B79F5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
const CALC_COST = 0.001;           // 5 basis points a side
function calcInputs() {
  const v = id => $("#" + id).value;
  return {account: num("k-account"), risk: num("k-risk") / 100, target: +v("c-target") / 100, stop: +v("c-stop") / 100, source: v("c-source"), trades: +v("c-trades"), size: v("c-size"), wish: num("c-wish") / 100, pT: num("c-pt") / 100, pS: num("c-ps") / 100};
}
function oddsFor(i) {
  if (i.source === "own") { const pT = Math.min(1, i.pT), pS = Math.min(1 - pT, i.pS); return {p_target: pT, p_stop: pS, p_time: 1 - pT - pS, time_ret: 0, days_target: null, n: null}; }
  return (S.odds[i.source] || {})[Math.round(i.target * 100) + "|" + Math.round(i.stop * 100)] || null;
}
function runCalc() {
  const out = $("#calc-out"); if (!S.odds) return;
  const i = calcInputs(), o = oddsFor(i), vix = S.data && S.data.market.vix;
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
  const hm = Math.max(...hist), W = 560, H = 140, Lm = 6, xs = v => Lm + (W - 2 * Lm) * (v - lo) / (hi - lo || 1);
  let g = hist.map((c, k) => { const x0 = lo + k * bw, h = (H - 34) * c / hm; return '<rect x="' + (Lm + (W - 2 * Lm) * k / bins + 1) + '" y="' + (H - 22 - h) + '" width="' + ((W - 2 * Lm) / bins - 2) + '" height="' + h + '" fill="' + (x0 + bw / 2 >= 0 ? "var(--lead)" : "var(--lag)") + '" opacity=".85"/>'; }).join("");
  g += '<line x1="' + xs(0) + '" x2="' + xs(0) + '" y1="6" y2="' + (H - 22) + '" stroke="var(--muted)"/>' + [lo, q(.5), hi].map((v, k) => '<text x="' + (k === 0 ? Lm : k === 2 ? W - Lm : xs(v)) + '" y="' + (H - 6) + '" text-anchor="' + (k === 0 ? "start" : k === 2 ? "end" : "middle") + '" style="fill:var(--muted);font-size:11px">' + (k === 1 ? "Median " : "") + pct(v, 0) + "</text>").join("");
  const wmax = Math.max(...winsHist);
  const wins = winsHist.map((c, k) => '<div class="wrow"><span>' + k + '</span><div class="wbar"><i style="width:' + (100 * c / wmax) + '%"></i></div><b>' + nf(100 * c / N, 1) + " %</b></div>").join("");
  const noise = vix ? i.stop * 100 / vix.daily : null;
  out.innerHTML = '<div class="cards">'
    + '<div class="card"><b>' + nf(i.target / i.stop, 1) + ' zu 1</b><span>Chance-Risiko (Ziel ' + pct(i.target, 0) + ", Stop " + pct(-i.stop, 0) + "). Nötig: " + P(be) + " Treffer</span></div>"
    + '<div class="card"><b>' + P(o.p_target) + '</b><span>erreichen das Ziel (gemessen)' + (o.days_target ? ", nach etwa " + Math.round(o.days_target) + " Tagen" : "") + "</span></div>"
    + '<div class="card"><b>' + P(o.p_stop) + '</b><span>enden am Stop</span></div>'
    + '<div class="card"><b>' + P(o.p_time) + '</b><span>laufen ohne Ergebnis aus (nach 120 Tagen raus)</span></div>'
    + '<div class="card"><b>' + usd(stake) + '</b><span>Einsatz pro Trade (' + P(f) + ' des Kontos)</span></div>'
    + '<div class="card"><b class="up">' + money(win) + '</b><span>bei Ziel</span></div>'
    + '<div class="card"><b class="dn">' + money(-loss) + '</b><span>bei Stop</span></div>'
    + '<div class="card"><b class="' + (ev >= 0 ? "up" : "dn") + '">' + money(ev) + '</b><span>im Schnitt pro Trade (' + pct(ev, 2) + " des Kontos)</span></div>"
    + (noise ? '<div class="card"><b>' + nf(noise, 1) + '</b><span>Markt-Tagesbewegungen entspricht dein Stop (VIX ' + nf(vix.close, 1) + ": ±" + nf(vix.daily, 1) + " % am Tag)" + (noise < 2 ? ". Das ist eng." : "") + "</span></div>" : "") + "</div>"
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
    + '<p class="note">Annahmen: Die Trades sind unabhängig und folgen den gemessenen Quoten (' + (i.source === "own" ? "eigene Eingabe" : "Messung" + (o.n ? ", " + o.n.toLocaleString("de-DE") + " Trades" : "")) + "). "
    + (i.size === "all" ? "Du setzt jedes Mal das ganze Konto ein. " : "Der Einsatz wird so gewählt, dass ein Stop dich " + nf(100 * i.risk, 1) + " % des Kontos kostet. ") + "Die Ergebnisse der Zeit-Ausstiege sind aus dem Messwert zurückgerechnet. " + esc(S.odds.meta.note) + " Gaps über Nacht, Steuern und Gebühren über 5 Basispunkte sind nicht eingerechnet. Das ist eine Rechnung mit Annahmen, keine Prognose und keine Anlageberatung.</p>";
}

// ---------------------------------------------------------------- start
async function start() {
  try { S.data = await api("/api/sectors"); }
  catch (e) { $("#headline").textContent = "Keine Daten"; $("#subline").innerHTML = '<span class="err">' + esc(e.message) + "</span>"; return; }
  S.data.sectors = S.data.sectors.filter(s => s.rs && s.flow.cmf_rel != null && ["3", "5", "10"].every(n => s.rot.windows[n]));
  S.sel = order()[0].etf;
  headline(); renderMarket();
  seg($("#seg-win"), WINS, () => S.win, k => { S.win = k; headline(); drawRotation(); renderChips(); });
  seg($("#sort-seg"), SORTS, () => S.sortKey, k => { S.sortKey = k; renderStocks(); });
  $("#k-ext").addEventListener("change", e => { S.showExt = e.target.checked; renderStocks(); });
  drawRotation(); renderChips(); renderStocks();
  loadAll();
  new ResizeObserver(() => { const w = $("#flow").parentNode.clientWidth; if (Math.abs(w - (S.lastW || 0)) > 12) { S.lastW = w; drawFlow(); drawHeat(); } }).observe($("#flow").parentNode);
  $("#refresh").onclick = async e => { e.target.disabled = true; e.target.textContent = "Lade ..."; try { await api("/api/sectors?fresh=1"); } catch (x) {} location.reload(); };
  try { S.odds = await api("/api/odds"); } catch (e) { $("#calc-out").innerHTML = '<div class="err">' + esc(e.message) + "</div>"; return; }
  document.querySelectorAll("#calc input,#calc select,#k-account,#k-risk").forEach(el => el.addEventListener("input", () => { clearTimeout(S.calcT); S.calcT = setTimeout(() => { runCalc(); if (el.id.startsWith("k-")) renderStocks(); }, 120); }));
  runCalc();
}
start();
})();
