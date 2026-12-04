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

const WIN_PAST = [["rel20", "1 Monat"], ["rel60", "3 Monate"], ["rel120", "6 Monate"]];
const WIN_NOW = [["rel5", "1 Woche"], ["rel10", "2 Wochen"], ["rel20", "1 Monat"]];
const SORTS = [["rel5", "1 Woche"], ["rel20", "1 Monat"], ["rel60", "3 Monate"]];
const S = {data: null, past: "rel60", now: "rel5", sel: null, sortKey: "rel20", cache: {}, loaded: {}, breadth: {}, odds: null};

function seg(box, items, cur, pick) {
  box.innerHTML = "";
  items.forEach(([k, l]) => {
    const b = document.createElement("button"); b.type = "button"; b.setAttribute("role", "radio"); b.textContent = l; b.dataset.k = k;
    b.setAttribute("aria-checked", String(k === cur())); b.tabIndex = k === cur() ? 0 : -1;
    b.addEventListener("click", () => { pick(k); box.querySelectorAll("button").forEach(x => { x.setAttribute("aria-checked", String(x.dataset.k === k)); x.tabIndex = x.dataset.k === k ? 0 : -1; }); });
    box.appendChild(b);
  });
}
const order = () => S.data.sectors.slice().sort((a, b) => b.mom.score - a.mom.score || b.rel20 - a.rel20);
const sectorData = etf => S.cache[etf] || (S.cache[etf] = api("/api/sector?etf=" + etf + "&universe=40").catch(e => { delete S.cache[etf]; throw e; }));

// ---------------------------------------------------------------- headline and market
function headline() {
  const ss = order(), top = ss[0], m = S.data.market, v = m.vix, spy = m.spy;
  const inflow = S.data.sectors.filter(s => s.rel5 > 0 && s.flow.cmf_rel > 0).sort((a, b) => b.rel5 - a.rel5).slice(0, 3).map(s => s.etf);
  $("#headline").textContent = top.name + " (" + top.etf + ") hat das beste Momentum";
  $("#subline").textContent = top.mom.score + " von 5 Momentum-Punkten, " + nf(100 * top.rel20, 1, true) + " PP gegen den S&P 500 auf einem Monat. "
    + (inflow.length ? "Geld fließt zurzeit vor allem in " + inflow.join(", ") + " (vorn gegen den S&P 500 und mehr Kaufdruck). " : "Zurzeit zeigt kein ETF zugleich Vorsprung und Kaufdruck. ")
    + (m.risk ? "Offensive und defensive Sektoren: " + m.risk.label + "." : "");
  $("#kicker").textContent = "S&P 500 " + pct(spy.dist200) + " zum 200er" + (v ? " · VIX " + nf(v.close, 1) + " (" + v.level + ")" : "");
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

// ---------------------------------------------------------------- radar
const ranksBy = key => { const o = S.data.sectors.slice().sort((a, b) => (b[key] || 0) - (a[key] || 0)), m = {}; o.forEach((s, i) => m[s.etf] = i); return m; };
let radarTimer = 0;
function drawRadarSoon() { clearTimeout(radarTimer); radarTimer = setTimeout(drawRadar, 150); }
function drawRadar() {
  const el = $("#radar"); if (!el || !S.data) return;
  el.innerHTML = "";
  const ss = S.data.sectors, N = ss.length, RH = 46, v = S.data.market.vix;
  const Wr = Math.max(300, Math.round(el.parentNode.clientWidth - 40)), full = Wr >= 900, H0 = full ? 58 : 46, Hr = H0 + N * RH + 8;
  el.setAttribute("viewBox", "0 0 " + Wr + " " + Hr);
  const L = full ? 150 : 92, slope = full ? Math.min(240, Math.round(Wr * .2)) : Math.max(60, Wr - L - 20 - 130);
  const xs = L + 10, xe = xs + slope, xN = xe + 10, xT = xN + 150, tW = 120, xF = xT + tW + 24, fW = 110, xB = xF + fW + 24, bW = 110, xM = xB + bW + 22;
  const rp = ranksBy(S.past), rn = ranksBy(S.now), yP = s => H0 + rp[s.etf] * RH + RH / 2, yN = s => H0 + rn[s.etf] * RH + RH / 2;
  const pastName = WIN_PAST.find(w => w[0] === S.past)[1], nowName = WIN_NOW.find(w => w[0] === S.now)[1];
  const T = (x, y, txt, cls, anchor) => { const t = svg("text", {x, y, class: cls || "", "text-anchor": anchor || "start"}, el); t.textContent = txt; return t; };
  T(L, 18, "FRÜHER", "rd-h", "end"); T(L, 34, full ? pastName + " vs. SPY" : pastName, "sm", "end");
  T(xN, 18, "JETZT", "rd-h"); T(xN, 34, full ? nowName + " vs. SPY" : nowName, "sm");
  if (full) {
    T(xT, 18, "TEMPO", "rd-h"); T(xT, 34, "PP pro Tag", "sm");
    T(xF, 18, "GELDFLUSS", "rd-h"); T(xF, 34, "CMF, Volumen", "sm");
    T(xB, 18, "BREITE", "rd-h"); T(xB, 34, "50er / 200er EMA", "sm");
    T(xM, 18, "MOMENTUM", "rd-h"); T(xM, 34, "von 5 Punkten", "sm");
  }
  const drawn = ss.slice().sort((a, b) => ((b.mom.score >= 4) - (a.mom.score >= 4)) || ((rp[a.etf] - rn[a.etf]) - (rp[b.etf] - rn[b.etf])));   // strong ones are drawn last, on top
  drawn.forEach(s => {
    const yp = yP(s), yn = yN(s), climb = rp[s.etf] - rn[s.etf], hl = s.mom.score >= 4, up = climb >= 3, down = climb <= -3;
    const w = up ? Math.min(18, 3 + 1.5 * climb) : down ? Math.min(6, 2 + .6 * -climb) : 2, col = up ? "var(--lead)" : down ? "var(--lag)" : "var(--muted)";
    const g = svg("g", {class: "rd", tabindex: 0, role: "button", "data-etf": s.etf}, el);
    g.setAttribute("aria-label", s.etf + " " + s.name + ", früher Platz " + (rp[s.etf] + 1) + ", jetzt Platz " + (rn[s.etf] + 1) + ", " + (climb > 0 ? climb + " Plätze gutgemacht" : climb < 0 ? -climb + " Plätze verloren" : "Platz gehalten") + ", Momentum " + s.mom.score + " von 5. Aktien öffnen");
    svg("rect", {class: "hit", x: 0, y: yn - RH / 2, width: Wr, height: RH, rx: 10}, g);
    svg("rect", {class: "hit", x: 0, y: yp - RH / 2, width: L + 6, height: RH, rx: 10}, g);
    const d = "M" + xs + " " + yp + " C" + (xs + slope * .5) + " " + yp + ", " + (xe - 12 - slope * .5) + " " + yn + ", " + (xe - 12) + " " + yn;
    const lineG = svg("g", {class: hl ? "hl" : "", opacity: hl ? 1 : up ? .55 : .35}, g);
    svg("path", {d, fill: "none", stroke: col, "stroke-width": w, "stroke-linecap": "round"}, lineG);
    const hw = Math.max(5, w * .75);
    svg("polygon", {points: (xe - 15) + "," + (yn - hw) + " " + xe + "," + yn + " " + (xe - 15) + "," + (yn + hw), fill: col}, lineG);
    if (up) svg("path", {d, class: "flow"}, lineG);
    T(L, yp + 4, "", "lbl", "end").innerHTML = '<tspan style="font-weight:700;fill:var(--text)">' + s.etf + "</tspan> " + nf(100 * s[S.past], 1, true);
    T(xN, yn + 4, "", "lbl").innerHTML = '<tspan style="font-weight:700;fill:var(--text)">' + s.etf + "</tspan> " + nf(100 * s[S.now], 1, true) + (climb !== 0 ? "  " + (climb > 0 ? "▲" : "▼") + Math.abs(climb) : "");
    if (!full) T(xN, yn + 18, "Momentum " + s.mom.score + "/5", "sm");
    if (full) {
      const cy = yn + 8, f = s.flow;
      const tr = x => xT + tW * (Math.max(-1, Math.min(1, x)) + 1) / 2, z = tr(0);
      T(xT, yn - 5, nf(s.pace5, 2, true) + " " + (s.accel > 0 ? "▲" : "▼") + (s.accel > 0 ? " schneller" : " langsamer"), "sm");
      svg("rect", {x: xT, y: cy - 3, width: tW, height: 6, rx: 3, fill: "var(--surface2)"}, g);
      svg("line", {x1: z, x2: z, y1: cy - 7, y2: cy + 7, stroke: "var(--muted)", "stroke-width": 1}, g);
      svg("rect", {x: Math.min(z, tr(s.pace5)), y: cy - 4, width: Math.max(2, Math.abs(tr(s.pace5) - z)), height: 8, rx: 3, fill: s.pace5 >= 0 ? "var(--lead)" : "var(--lag)"}, g);
      const cx = x => xF + fW * (Math.max(-.3, Math.min(.3, x)) + .3) / .6, zf = cx(0);
      T(xF, yn - 5, f.cmf_rel != null ? nf(f.cmf_rel, 2, true) + "  ·  Vol ×" + nf(f.vol_rel, 2) : "-", "sm");
      svg("rect", {x: xF, y: cy - 3, width: fW, height: 6, rx: 3, fill: "var(--surface2)"}, g);
      svg("line", {x1: zf, x2: zf, y1: cy - 7, y2: cy + 7, stroke: "var(--muted)", "stroke-width": 1}, g);
      if (f.cmf_rel != null) {
        const x1 = cx(f.cmf_rel);
        svg("rect", {x: Math.min(zf, x1), y: cy - 4, width: Math.max(2, Math.abs(x1 - zf)), height: 8, rx: 3, fill: f.cmf_rel >= 0 ? "var(--lead)" : "var(--lag)"}, g);
        if (f.cmf_rel10 != null) { svg("line", {x1: cx(f.cmf_rel10), x2: x1, y1: cy, y2: cy, stroke: "var(--text)", "stroke-width": 1, "stroke-dasharray": "2 2"}, g); svg("circle", {cx: cx(f.cmf_rel10), cy, r: 3.2, fill: "var(--surface)", stroke: "var(--text)", "stroke-width": 1.4}, g); }
      }
      const br = S.breadth[s.etf];
      T(xB, yn - 5, br ? Math.round(br.pct50 * 100) + " %  /  " + Math.round(br.pct200 * 100) + " %" : "lädt ...", "sm");
      svg("rect", {x: xB, y: cy - 3, width: bW, height: 6, rx: 3, fill: "var(--surface2)"}, g);
      if (br) { svg("rect", {x: xB, y: cy - 3, width: bW * br.pct50, height: 6, rx: 3, fill: br.pct50 >= .5 ? "var(--lead)" : "var(--lag)"}, g); svg("line", {x1: xB + bW / 2, x2: xB + bW / 2, y1: cy - 7, y2: cy + 7, stroke: "var(--muted)", "stroke-width": 1}, g); }
      const sc = s.mom.score;
      if (sc >= 4) svg("rect", {x: xM, y: yn - 12, width: 86, height: 24, rx: 12, fill: "var(--lead)"}, g);
      else if (sc === 3) svg("rect", {x: xM + 1, y: yn - 11, width: 84, height: 22, rx: 11, fill: "none", stroke: "var(--weak)", "stroke-width": 1.6}, g);
      const bt = T(xM + 43, yn + 4, sc + " von 5 · " + s.mom.label, "badge-t", "middle"); bt.setAttribute("fill", sc >= 4 ? "var(--on-q)" : "var(--text)"); bt.style.fontSize = "11px";
    }
    const show = () => { el.querySelectorAll(".rd").forEach(x => x.classList.toggle("dim", x !== g)); radarInfo(s, rp, rn); };
    const hide = () => { el.querySelectorAll(".rd").forEach(x => x.classList.remove("dim")); $("#radar-readout").textContent = "Fahre über eine Zeile für die Details."; };
    g.addEventListener("pointerenter", show); g.addEventListener("pointerleave", hide); g.addEventListener("focus", show); g.addEventListener("blur", hide);
    g.addEventListener("click", () => selectEtf(s.etf, true));
    g.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); selectEtf(s.etf, true); } });
  });
}
function radarInfo(s, rp, rn) {
  const f = s.flow, br = S.breadth[s.etf], climb = rp[s.etf] - rn[s.etf];
  $("#radar-readout").innerHTML = "<b>" + s.etf + " " + esc(s.name) + "</b>: früher Platz " + (rp[s.etf] + 1) + " (" + pct(s[S.past]) + "), jetzt Platz " + (rn[s.etf] + 1) + " (" + pct(s[S.now]) + ") gegen den S&P 500"
    + (climb ? ", " + Math.abs(climb) + (climb > 0 ? " Plätze gutgemacht" : " Plätze verloren") : "")
    + ". Tempo " + nf(s.pace5, 2, true) + " PP pro Tag (" + esc(s.pace_label) + ")"
    + (f.cmf_rel != null ? ". Geldfluss gegen S&P " + nf(f.cmf_rel, 2, true) + " (vor 10 Tagen " + nf(f.cmf_rel10, 2, true) + "), Volumenanstieg " + nf(f.vol_rel, 2) + "× des S&P-Anstiegs" : "")
    + (br ? ". Breite: " + Math.round(br.pct50 * 100) + " % der " + br.n + " größten Werte über dem 50er, " + Math.round(br.pct200 * 100) + " % über dem 200er EMA" : "")
    + ". Momentum " + s.mom.score + " von 5 (" + s.mom.label + ").";
}

// ---------------------------------------------------------------- the stocks inside an ETF
function renderChips() {
  const box = $("#etf-chips"); box.innerHTML = "";
  order().forEach(s => {
    const b = document.createElement("button"); b.type = "button"; b.setAttribute("role", "radio"); b.dataset.etf = s.etf;
    b.setAttribute("aria-checked", String(s.etf === S.sel)); b.tabIndex = s.etf === S.sel ? 0 : -1;
    b.innerHTML = "<b>" + s.etf + "</b><span>" + s.mom.score + "/5 · " + nf(100 * s.rel20, 1, true) + " PP</span>";
    b.setAttribute("aria-label", s.etf + " " + s.name + ", Momentum " + s.mom.score + " von 5");
    b.addEventListener("click", () => selectEtf(s.etf, false));
    box.appendChild(b);
  });
}
function selectEtf(etf, scroll) {
  S.sel = etf; renderChips(); renderStocks();
  if (scroll) $("#stocks").scrollIntoView({behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start"});
  sectorData(etf).then(r => { S.loaded[etf] = r; S.breadth[etf] = r.breadth; drawRadarSoon(); if (S.sel === etf) renderStocks(); })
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
  const hidden = d.stocks.filter(extended).length, list = d.stocks.filter(s => S.showExt || !extended(s)).sort((a, b) => b[key] - a[key]).slice(0, 12);
  prog.textContent += (S.showExt ? "" : " " + hidden + " schon stark gelaufene Werte sind ausgeblendet.");
  box.innerHTML = list.map(s => {
    const p = planFor(s), up = s.ret20 >= 0;
    return '<article class="scard"><div class="row"><div><h3>' + s.ticker + ' <span>' + esc(s.name.slice(0, 24)) + '</span></h3><div class="chips" style="margin-top:6px"><span class="chip ' + (s[key] > 0 ? "lead" : "lag") + '">' + pp(100 * s[key]) + " gegen " + d.etf + "</span>"
      + '<span class="chip sig">' + nf(s.weight, 2) + " % des ETF</span>" + (s.accel > 0 ? '<span class="chip lead">wird schneller</span>' : "") + (extended(s) ? '<span class="chip weak">schon stark gelaufen</span>' : "") + "</div></div>" + spark(s.spark, up) + "</div>"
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
    drawRadarSoon();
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
  S.data.sectors = S.data.sectors.filter(s => s.rs && s.flow.cmf_rel != null);
  S.sel = order()[0].etf;
  headline(); renderMarket();
  seg($("#seg-past"), WIN_PAST, () => S.past, k => { S.past = k; drawRadar(); });
  seg($("#seg-now"), WIN_NOW, () => S.now, k => { S.now = k; drawRadar(); });
  seg($("#sort-seg"), SORTS, () => S.sortKey, k => { S.sortKey = k; renderStocks(); });
  $("#k-ext").addEventListener("change", e => { S.showExt = e.target.checked; renderStocks(); });
  drawRadar(); renderChips(); renderStocks();
  loadAll();
  new ResizeObserver(() => { const w = $("#radar").parentNode.clientWidth; if (Math.abs(w - (S.lastW || 0)) > 12) { S.lastW = w; drawRadar(); } }).observe($("#radar").parentNode);
  $("#refresh").onclick = async e => { e.target.disabled = true; e.target.textContent = "Lade ..."; try { await api("/api/sectors?fresh=1"); } catch (x) {} location.reload(); };
  try { S.odds = await api("/api/odds"); } catch (e) { $("#calc-out").innerHTML = '<div class="err">' + esc(e.message) + "</div>"; return; }
  document.querySelectorAll("#calc input,#calc select,#k-account,#k-risk").forEach(el => el.addEventListener("input", () => { clearTimeout(S.calcT); S.calcT = setTimeout(() => { runCalc(); if (el.id.startsWith("k-")) renderStocks(); }, 120); }));
  runCalc();
}
start();
})();
