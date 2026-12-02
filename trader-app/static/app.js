"use strict";
const $ = (s, r) => (r || document).querySelector(s);
const esc = s => String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const f2 = x => x == null ? "-" : Number(x).toFixed(2);
const pc = x => x == null ? "-" : (100 * x).toFixed(1) + " %";
const sgn = x => x > 0 ? "up" : x < 0 ? "dn" : "";
const usd = x => x == null ? "-" : (x < 0 ? "-$" : "$") + Math.abs(x).toFixed(2);

async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
function fail(el, e) { el.innerHTML = '<div class="err">' + esc(e.message || e) + "</div>"; }
function fields(form, spec) {
  form.innerHTML = spec.map(([k, label, val, opts]) => '<label>' + label + (opts
    ? '<select name="' + k + '">' + opts.map(o => '<option' + (o === val ? " selected" : "") + ">" + o + "</option>").join("") + "</select>"
    : '<input name="' + k + '" value="' + esc(val) + '">') + "</label>").join("") + '<button class="go">Start</button>';
}
function read(form) { const o = {}; new FormData(form).forEach((v, k) => o[k] = v); return o; }
function cards(list) {
  return '<div class="cards">' + list.map(([l, v, c]) => '<div class="card"><b class="' + (c || "") + '">' + v + "</b><span>" + l + "</span></div>").join("") + "</div>";
}

// ---- SVG charts
function lineChart(ys, labels, opt) {
  opt = opt || {};
  const W = 900, H = 220, L = 52, R = 10, T = 10, B = 22;
  const lo = Math.min(...ys), hi = Math.max(...ys), pad = (hi - lo) * .08 || 1;
  const a = lo - pad, b = hi + pad;
  const x = i => L + (W - L - R) * (ys.length < 2 ? .5 : i / (ys.length - 1));
  const y = v => T + (H - T - B) * (1 - (v - a) / (b - a));
  let g = "";
  for (let i = 0; i <= 4; i++) { const v = a + (b - a) * i / 4; g += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + y(v) + '" y2="' + y(v) + '" stroke="var(--line)"/><text x="4" y="' + (y(v) + 3) + '">' + v.toFixed(opt.dec == null ? 0 : opt.dec) + "</text>"; }
  if (opt.base != null) g += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + y(opt.base) + '" y2="' + y(opt.base) + '" stroke="var(--mute)" stroke-dasharray="4 3"/>';
  const pts = ys.map((v, i) => x(i).toFixed(1) + "," + y(v).toFixed(1)).join(" ");
  const first = labels && labels[0], last = labels && labels[labels.length - 1];
  return '<svg viewBox="0 0 ' + W + " " + H + '">' + g + '<polyline fill="none" stroke="var(--acc)" stroke-width="2" points="' + pts + '"/>'
    + (labels ? '<text x="' + L + '" y="' + (H - 6) + '">' + esc(first) + '</text><text text-anchor="end" x="' + (W - R) + '" y="' + (H - 6) + '">' + esc(last) + "</text>" : "") + "</svg>";
}
function bars(h, title) {
  const W = 900, H = 160, L = 10, B = 22, n = h.bins.length, bw = (W - 2 * L) / n, m = Math.max(1, ...h.bins);
  let s = "";
  h.bins.forEach((c, i) => {
    const v = h.lo + i * h.width, bh = (H - B - 14) * c / m;
    s += '<rect x="' + (L + i * bw + 1) + '" y="' + (H - B - bh) + '" width="' + (bw - 2) + '" height="' + bh + '" fill="' + (v + h.width / 2 >= 0 ? "var(--up)" : "var(--dn)") + '"/>';
    if (i % 2 === 0) s += '<text x="' + (L + i * bw) + '" y="' + (H - 6) + '">' + v.toFixed(1) + "</text>";
  });
  return '<svg viewBox="0 0 ' + W + " " + H + '"><text x="' + L + '" y="11">' + esc(title) + "</text>" + s + "</svg>";
}
function fan(mc, plan) {
  const bands = mc.bands, W = 900, H = 260, L = 52, R = 10, T = 10, B = 22;
  const all = [].concat(...bands, plan.stop, plan.target), a = Math.min(...all), b = Math.max(...all), pad = (b - a) * .05;
  const x = i => L + (W - L - R) * i / (bands.length - 1);
  const y = v => T + (H - T - B) * (1 - (v - (a - pad)) / (b - a + 2 * pad));
  const path = q => bands.map((r, i) => x(i).toFixed(1) + "," + y(r[q]).toFixed(1));
  const area = (lo, hi, op) => '<polygon fill="var(--acc)" opacity="' + op + '" points="' + path(lo).concat(path(hi).reverse()).join(" ") + '"/>';
  const hl = (v, c, t) => '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + y(v) + '" y2="' + y(v) + '" stroke="' + c + '" stroke-dasharray="5 3"/><text x="' + (W - R - 4) + '" text-anchor="end" y="' + (y(v) - 3) + '">' + t + " " + f2(v) + "</text>";
  return '<svg viewBox="0 0 ' + W + " " + H + '">' + area(0, 4, .15) + area(1, 3, .3) + '<polyline fill="none" stroke="var(--acc)" stroke-width="2" points="' + path(2).join(" ") + '"/>'
    + hl(plan.target, "var(--up)", "Ziel") + hl(plan.stop, "var(--dn)", "Stop") + hl(plan.entry, "var(--mute)", "Einstieg")
    + '<text x="' + L + '" y="' + (H - 6) + '">' + mc.band_times[0] + '</text><text text-anchor="end" x="' + (W - R) + '" y="' + (H - 6) + '">' + mc.band_times[mc.band_times.length - 1] + "</text></svg>";
}

// ---- tabs
document.querySelectorAll("#tabs button").forEach(b => b.onclick = () => {
  document.querySelectorAll("#tabs button,.tab").forEach(e => e.classList.remove("on"));
  b.classList.add("on"); $("#" + b.dataset.tab).classList.add("on");
  if (b.dataset.tab === "paper") loadPaper();
  if (b.dataset.tab === "sweep") runSweep();
  if (b.dataset.tab === "cmp") runCompare();
  if (b.dataset.tab === "sec") loadSectors();
});

// ---- backtest
let D = {};
function paramFields(form, p) {
  fields(form, [
    ["symbols", "Ticker (Komma)", p.symbols.join(",")], ["setup", "Setup", p.setup, ["orb", "vwap", "ema9", "vwap_ema", "vol_vwap"]], ["side", "Richtung", p.side, ["long", "short", "both"]],
    ["or_minutes", "Opening Range (Min)", p.or_minutes], ["stop_rule", "Stop", p.stop_rule, ["or_mid", "or_far", "bar", "pct"]],
    ["stop_pct", "Stop % (bei pct)", p.stop_pct], ["target_r", "Ziel (R)", p.target_r],
    ["entry_until", "Einstieg bis", p.entry_until], ["flat_by", "Flat bis", p.flat_by],
    ["fill", "Fill", p.fill, ["close", "next_open"]], ["gap_fills", "Gap-Fills", String(p.gap_fills), ["true", "false"]],
    ["vol_mult", "Volumen-Kerze: x Ø (vol_vwap)", p.vol_mult], ["vol_lookback", "Ø der letzten Kerzen", p.vol_lookback], ["vwap_cross", "Neuer VWAP-Durchbruch", String(p.vwap_cross), ["true", "false"]],
    ["account", "Konto $", p.account], ["risk_usd", "Risiko/Trade $", p.risk_usd],
    ["slippage_bps", "Slippage (bp)", p.slippage_bps], ["commission_per_share", "Gebühr/Aktie $", p.commission_per_share],
    ["commission_min", "Gebühr min $", p.commission_min]]);
}
function summaryCards(s) {
  if (!s.trades) return '<div class="warn">Keine Trades mit diesen Einstellungen.</div>';
  return cards([["Trades", s.trades], ["Trefferquote", pc(s.win_rate)], ["Ø R (netto)", f2(s.avg_R), sgn(s.avg_R)], ["Ø R vor Kosten", f2(s.avg_R_ideal), sgn(s.avg_R_ideal)],
    ["Netto", usd(s.net), sgn(s.net)], ["Rendite", pc(s.return_pct), sgn(s.return_pct)], ["Profit-Faktor", s.profit_factor == null ? "-" : s.profit_factor],
    ["Max. Drawdown", usd(-s.max_drawdown_usd) + " (" + pc(s.max_drawdown_pct) + ")", "dn"], ["Längste Verlustserie", s.worst_losing_streak],
    ["Kosten gesamt", usd(s.costs)], ["Trigger-Quote", pc(s.trigger_rate)], ["SQN", s.sqn == null ? "-" : s.sqn]]);
}
function tradeTable(ts) {
  return '<div class="scroll"><table><tr><th>Datum</th><th>Ticker</th><th>Seite</th><th>Ein</th><th>Einstieg</th><th>Stop</th><th>Ziel</th><th>Stk</th><th>Aus</th><th>Ergebnis</th><th>R</th><th>Netto</th></tr>'
    + ts.map(t => "<tr><td>" + t.date + "</td><td>" + t.symbol + "</td><td>" + t.side + "</td><td>" + t.entry_time + "</td><td>" + f2(t.entry) + "</td><td>" + f2(t.stop) + "</td><td>" + f2(t.target) + "</td><td>" + t.qty + "</td><td>" + t.exit_time + "</td><td>" + t.outcome + '</td><td class="' + sgn(t.R) + '">' + f2(t.R) + '</td><td class="' + sgn(t.net) + '">' + usd(t.net) + "</td></tr>").join("") + "</table></div>";
}
$("#bt-form").onsubmit = async e => {
  e.preventDefault(); const out = $("#bt-out"); out.innerHTML = '<p class="hint">Lade Daten und rechne ...</p>';
  const btn = $(".go", e.target); btn.disabled = true;
  try {
    const r = await api("/api/backtest", read(e.target)), s = r.summary;
    let h = r.warnings.map(w => '<div class="warn">' + esc(w) + "</div>").join("") + r.errors.map(x => '<div class="err">' + esc(x.symbol + ": " + x.error) + "</div>").join("") + summaryCards(s);
    if (s.trades) {
      h += "<h3>Equity-Kurve</h3>" + lineChart(s.equity, ["Start", "Trade " + s.trades], {base: r.params.account})
        + "<h3>Verteilung der Trades in R</h3>" + bars(r.histogram, "Trades pro R-Bereich")
        + "<h3>Pro Ticker</h3><table><tr><th>Ticker</th><th>Trades</th><th>Quote</th><th>Ø R</th><th>Netto</th></tr>" + r.per_symbol.map(x => "<tr><td>" + x.symbol + "</td><td>" + x.trades + "</td><td>" + pc(x.win_rate) + '</td><td class="' + sgn(x.avg_R) + '">' + f2(x.avg_R) + '</td><td class="' + sgn(x.net) + '">' + usd(x.net) + "</td></tr>").join("") + "</table>"
        + "<h3>Alle Trades</h3>" + tradeTable(r.trades) + '<p class="hint">' + esc(r.note) + "</p>";
    }
    out.innerHTML = h; D.last = r.params;
  } catch (x) { fail(out, x); }
  btn.disabled = false;
};

// ---- sweep
async function runSweep() {
  const out = $("#sw-out"); out.innerHTML = '<p class="hint">Rechne ...</p>';
  try {
    const r = await api("/api/sweep", {params: read($("#bt-form"))});
    const cell = (rule, tr) => r.cells.find(c => c.stop_rule === rule && c.target_r === tr);
    let best = r.cells.filter(c => c.trades).sort((a, b) => b.avg_R - a.avg_R)[0];
    out.innerHTML = "<table><tr><th>Stop \\ Ziel (R)</th>" + r.target_rs.map(t => "<th>" + t + "R</th>").join("") + "</tr>"
      + r.stop_rules.map(rule => "<tr><td>" + rule + "</td>" + r.target_rs.map(t => { const c = cell(rule, t); return '<td class="' + (c.trades ? sgn(c.avg_R) : "mute") + '">' + (c.trades ? f2(c.avg_R) + "<br><span class=mute>" + pc(c.win_rate) + ", " + c.trades + "</span>" : "-") + "</td>"; }).join("") + "</tr>").join("")
      + '</table><p class="hint">Zelle: Ø R netto, darunter Trefferquote und Trades. '
      + (best ? "Beste Zelle: " + best.stop_rule + " / " + best.target_r + "R mit " + f2(best.avg_R) + " R. " : "") + esc(r.note) + "</p>";
  } catch (x) { fail(out, x); }
}


// ---- sector rotation
const PERIODS = [["ret1d", "1 Tag"], ["ret5", "1 Woche"], ["ret20", "1 Monat"], ["ret60", "3 Monate"], ["ret120", "6 Monate"], ["retytd", "YTD"], ["ret250", "1 Jahr"]];
const pp = v => v == null ? "-" : (v > 0 ? "+" : "") + v.toFixed(2) + " PP";
const MCOL = {"beschleunigt": "var(--up)", "verliert Tempo": "#e5a23c", "fällt schneller": "var(--dn)", "Abgabe lässt nach": "var(--acc)"};
const TCOL = {"Rotation rein": "var(--acc)", "Führend": "var(--up)", "Rotation raus": "#e5a23c", "Schwach": "var(--dn)"};
const QCOL = {Leading: "var(--up)", Improving: "var(--acc)", Weakening: "#e5a23c", Lagging: "var(--dn)"};
let SEC = {data: null, period: "ret60", pick: null};
const pc1 = x => x == null ? "-" : (x > 0 ? "+" : "") + (100 * x).toFixed(1) + " %";
function secBars(rows, key, bench) {
  const W = 520, rowH = 26, L = 128, R = 52, H = rows.length * rowH + 28;
  const vals = rows.map(r => r[key] || 0).concat(bench || 0, 0), lo = Math.min(...vals), hi = Math.max(...vals), span = (hi - lo) || 1;
  const X = v => L + (W - L - R) * (v - lo) / span;
  let g = '<line x1="' + X(0) + '" x2="' + X(0) + '" y1="4" y2="' + (H - 20) + '" stroke="var(--mute)"/>';
  if (bench != null) g += '<line x1="' + X(bench) + '" x2="' + X(bench) + '" y1="4" y2="' + (H - 20) + '" stroke="var(--acc)" stroke-dasharray="4 3"/><text x="' + X(bench) + '" y="' + (H - 6) + '" text-anchor="middle" style="fill:var(--acc)">SPY ' + pc1(bench) + "</text>";
  rows.forEach((r, i) => {
    const v = r[key] || 0, y = 6 + i * rowH, x0 = X(Math.min(0, v)), w = Math.abs(X(v) - X(0));
    g += '<g class="pickbar" data-etf="' + r.etf + '" style="cursor:pointer"><rect x="0" y="' + y + '" width="' + W + '" height="' + (rowH - 2) + '" fill="transparent"/><text x="4" y="' + (y + 15) + '" style="fill:var(--fg);font-size:11px">' + r.etf + " " + esc(r.name) + '</text><rect x="' + x0 + '" y="' + (y + 3) + '" width="' + Math.max(1, w) + '" height="' + (rowH - 8) + '" fill="' + (v >= 0 ? "var(--up)" : "var(--dn)") + '" opacity="' + (SEC.pick === r.etf ? 1 : .8) + '"/><text x="' + (v >= 0 ? X(v) + 4 : X(v) - 4) + '" y="' + (y + 15) + '" text-anchor="' + (v >= 0 ? "start" : "end") + '" style="fill:var(--fg)">' + pc1(r[key]) + "</text></g>";
  });
  return '<svg viewBox="0 0 ' + W + " " + H + '">' + g + "</svg>";
}
function secRrg(rows) {
  const W = 560, H = 440, L = 40, T = 14, B = 30, R = 14, pts = [].concat(...rows.filter(r => r.rrg).map(r => r.rrg.tail.slice(-5)));
  const rs = pts.map(p => p[0]).concat(100), ms = pts.map(p => p[1]).concat(100), pad = .6;
  const rx = Math.max(Math.abs(Math.min(...rs) - 100), Math.abs(Math.max(...rs) - 100)) + pad, ry = Math.max(Math.abs(Math.min(...ms) - 100), Math.abs(Math.max(...ms) - 100)) + pad;
  const X = v => L + (W - L - R) * (v - (100 - rx)) / (2 * rx), Y = v => T + (H - T - B) * (1 - (v - (100 - ry)) / (2 * ry));
  let g = [["Improving", L, T, "start"], ["Leading", W - R, T, "end"], ["Lagging", L, H - B - 6, "start"], ["Weakening", W - R, H - B - 6, "end"]].map(q => '<text x="' + (q[1] + (q[3] === "start" ? 6 : -6)) + '" y="' + (q[2] + 12) + '" text-anchor="' + q[3] + '" style="fill:' + QCOL[q[0]] + ';font-size:12px;font-weight:600">' + q[0] + "</text>").join("");
  g += '<line x1="' + X(100) + '" x2="' + X(100) + '" y1="' + T + '" y2="' + (H - B) + '" stroke="var(--line)"/><line x1="' + L + '" x2="' + (W - R) + '" y1="' + Y(100) + '" y2="' + Y(100) + '" stroke="var(--line)"/>'
    + '<text x="' + ((L + W - R) / 2) + '" y="' + (H - 8) + '" text-anchor="middle">Relative Stärke gegen SPY &rarr;</text><text transform="translate(12 ' + ((T + H - B) / 2) + ') rotate(-90)" text-anchor="middle">Momentum &rarr;</text>';
  rows.filter(r => r.rrg).forEach(r => {
    const t = r.rrg.tail.slice(-5), col = QCOL[r.rrg.quadrant], last = t[t.length - 1];
    g += '<g class="pickbar" data-etf="' + r.etf + '" style="cursor:pointer"><polyline fill="none" stroke="' + col + '" stroke-width="1.5" opacity=".55" points="' + t.map(p => X(p[0]).toFixed(1) + "," + Y(p[1]).toFixed(1)).join(" ") + '"/>'
      + t.slice(0, -1).map(p => '<circle cx="' + X(p[0]) + '" cy="' + Y(p[1]) + '" r="2" fill="' + col + '" opacity=".5"/>').join("")
      + '<circle cx="' + X(last[0]) + '" cy="' + Y(last[1]) + '" r="' + (SEC.pick === r.etf ? 8 : 6) + '" fill="' + col + '"/><text x="' + (X(last[0]) + 9) + '" y="' + (Y(last[1]) + 4) + '" style="fill:var(--fg);font-size:11px;font-weight:600">' + r.etf + "</text></g>";
  });
  return '<svg viewBox="0 0 ' + W + " " + H + '">' + g + "</svg>";
}
function spark(c, e) {
  const w = 110, h = 30, all = c.concat(e.filter(x => x != null)), lo = Math.min(...all), hi = Math.max(...all), n = c.length;
  const X = i => i / (n - 1) * w, Y = v => h - 2 - (h - 4) * (v - lo) / ((hi - lo) || 1);
  return '<svg viewBox="0 0 ' + w + " " + h + '" style="width:110px;margin:0;border:0;background:none"><polyline fill="none" stroke="var(--mute)" stroke-dasharray="3 2" points="' + e.map((v, i) => v == null ? "" : X(i).toFixed(1) + "," + Y(v).toFixed(1)).join(" ") + '"/><polyline fill="none" stroke="var(--acc)" stroke-width="1.6" points="' + c.map((v, i) => X(i).toFixed(1) + "," + Y(v).toFixed(1)).join(" ") + '"/></svg>';
}
function signalPanel(sectors) {
  const hit = sectors.filter(r => r.signal.signal === "stark" || r.signal.signal === "mittel").sort((a, b) => (a.signal.signal === "stark" ? 0 : 1) - (b.signal.signal === "stark" ? 0 : 1));
  const head = "<h3>Signal-Check für ganze ETFs</h3>" + '<p class="hint">Stark: alle sechs Prüfpunkte erfüllt (Delta zu SPY auf 1 Monat ab +1,5 PP, Tempo 1 Woche ab +0,2 PP pro Tag, positive Beschleunigung, Rotation Leading oder Improving, über dem 200er EMA, nicht überdehnt). Mittel: Delta und Tempo plus mindestens drei weitere. Stop = 2 mal die durchschnittliche Tagesbewegung unter dem Kurs, Ziel 2R, Größe aus deinem Risiko pro Trade. Das ist ein Vorschlag nach einer Regel, kein Rat und keine Prognose.</p>';
  if (!hit.length) return head + '<div class="warn">Zurzeit erfüllt kein ETF die Regel.</div>';
  return head + '<div class="cards" style="grid-template-columns:repeat(auto-fill,minmax(300px,1fr))">' + hit.map(r => { const g = r.signal, p = g.plan;
    return '<div class="card"><b style="font-size:15px;color:' + (g.signal === "stark" ? "var(--up)" : "#e5a23c") + '">' + r.etf + " " + esc(r.name) + ": " + g.signal + "</b><span><b>Einstieg:</b> " + p.tranche1 + " Stück jetzt zu " + f2(p.entry) + (p.tranche2 ? ", weitere " + p.tranche2 + (p.tranche2_limit ? " als Limit auf " + f2(p.tranche2_limit) + " (9er EMA, 5 Tage gültig)" : " ebenfalls jetzt") : "") + " = " + p.qty + " Stück (" + usd(p.position_usd) + ")<br><b>Risiko:</b> Stop " + f2(p.stop) + " (-" + p.stop_pct + " %), das kostet höchstens " + usd(p.risk_usd) + ". Höchstens " + p.max_positions + " ETFs gleichzeitig, Gesamtrisiko " + usd(p.max_total_risk) + "<br><b>Ausstieg:</b> bei " + f2(p.breakeven_at) + " (+1R) Stop auf Einstand. Bei " + f2(p.partial_at) + " (+2R) die Hälfte verkaufen, der Rest mit Nachziehstop " + f2(p.trail_distance) + " unter dem höchsten Schluss. Raus, wenn das Tempo gegen SPY negativ wird oder nach " + p.time_stop_days + " Tagen ohne +1R<br>" + g.checks.map(c => (c.ok ? "&#10003; " : "&#10007; ") + esc(c.check.split(":")[0].split(" mindestens")[0])).join(" &middot; ") + "</span></div>"; }).join("") + "</div>";
}
async function runRotationTest(min) {
  const el = $("#sec-test"); el.innerHTML = '<p class="hint">Lade 5 Jahre Kurse für 12 ETFs und spiele die Regel Tag für Tag durch (beim ersten Mal etwa 30 Sekunden) ...</p>';
  try {
    const r = await api("/api/rotation-backtest?min=" + min), s = r.summary, ex = s.exits;
    el.innerHTML = cards([["Trades", s.count], ["Trefferquote", pc(s.win_rate)], ["Ø R", f2(s.avg_R), sgn(s.avg_R)], ["Netto (" + usd(r.params.account) + " Konto)", usd(s.net), sgn(s.net)], ["Rendite auf Konto", pc(s.return), sgn(s.return)], ["Max. Drawdown", usd(-s.max_drawdown), "dn"], ["SPY kaufen und halten, gleicher Zeitraum", pc1(s.spy_return)]])
      + lineChart(r.equity, [r.from, r.to], {base: r.params.account})
      + '<p class="hint">' + r.from + " bis " + r.to + ", Signal " + r.params.min_signal + ", Risiko " + usd(r.params.risk_usd) + " pro Trade, höchstens " + r.params.max_pos + " ETFs, Kosten " + r.params.cost_bps + " bp je Seite. Ausstiege: Stop " + ex.stop + ", Nachziehstop " + ex.trail + ", Tempo dreht " + ex["tempo dreht"] + ", Zeit " + ex.zeit + ". Jetzt offen: " + (s.open_now.join(", ") || "nichts") + ". Der Vergleich mit SPY hinkt: SPY ist voll investiert, die Regel setzt nur das Risiko pro Trade ein. " + esc(r.note) + "</p>";
  } catch (x) { fail(el, x); }
}
function drawSectors() {
  const d = SEC.data, key = SEC.period, out = $("#sec-out");
  const rows = d.sectors.slice().sort((a, b) => (b[key] || 0) - (a[key] || 0)), label = PERIODS.find(p => p[0] === key)[1];
  $("#sec-periods").innerHTML = PERIODS.map(p => '<button data-k="' + p[0] + '" class="' + (p[0] === key ? "on" : "") + '">' + p[1] + "</button>").join("");
  $("#sec-periods").querySelectorAll("button").forEach(b => b.onclick = () => { SEC.period = b.dataset.k; drawSectors(); });
  const grp = t => d.sectors.filter(r => r.tendency === t).map(r => r.etf).join(", ") || "-";
  out.innerHTML = '<div class="cards" style="grid-template-columns:repeat(auto-fill,minmax(210px,1fr))">' + [["Rotation rein (Geld kommt)", "Rotation rein", "var(--acc)"], ["Führend", "Führend", "var(--up)"], ["Rotation raus (Geld geht)", "Rotation raus", "#e5a23c"], ["Schwach", "Schwach", "var(--dn)"]].map(x => '<div class="card"><b style="color:' + x[2] + ';font-size:15px">' + grp(x[1]) + "</b><span>" + x[0] + "</span></div>").join("") + "</div>"
    + '<p class="hint">Tendenz: der Sektor im Vergleich zu SPY auf 1 Woche, 1 Monat und 3 Monate. Rein = über 3 Monate hinten, aber Woche und Monat vorn. Raus = über 3 Monate vorn, aber Woche und Monat hinten. Tempo = Mehrrendite gegen SPY pro Handelstag in Prozentpunkten (PP). Beschleunigung = Tempo der letzten Woche minus Tempo des letzten Monats: positiv heißt, das Momentum wächst.</p>'
    + signalPanel(d.sectors)
    + '<p><button class="go" id="rt-stark" type="button">Regel über 4 Jahre testen (stark)</button> <button class="sm" id="rt-mittel" type="button">auch mittel</button></p><div id="sec-test" class="out"></div>'
    + '<div class="grid2"><div><h3>Performance, ' + label + '</h3>' + secBars(rows, key, d.benchmark[key]) + '</div><div><h3>Rotation (letzte 5 Wochen)</h3>' + secRrg(d.sectors) + "</div></div>"
    + '<p class="hint">Rechts: Wer oben rechts ist, führt und gewinnt an Dynamik. Die Spur zeigt, woher ein Sektor kommt. Links oben "Improving" sind Sektoren, die sich aus der Schwäche herausarbeiten. Vereinfachte Berechnung. Klick auf einen Sektor lädt seine größten Werte.</p>'
    + '<div class="scroll" style="max-height:none"><table><tr><th>Sektor</th><th>Kurs</th><th>1 Tag</th><th>' + label + '</th><th>zum 200er EMA</th><th>zum 50er EMA</th><th>RSI</th><th>Rotation</th><th>Tendenz vs. SPY</th><th title="Mehrrendite gegen SPY pro Handelstag, in Prozentpunkten">Tempo/Tag 1W</th><th>1M</th><th>3M</th><th title="Tempo 1 Woche minus Tempo 1 Monat">Beschleunigung</th><th>Momentum</th><th>Signal</th></tr>'
    + rows.map(r => '<tr class="pick' + (SEC.pick === r.etf ? " on" : "") + '" data-etf="' + r.etf + '"><td><b>' + r.etf + "</b> " + esc(r.name) + "</td><td>" + f2(r.close) + '</td><td class="' + sgn(r.ret1d) + '">' + pc1(r.ret1d) + '</td><td class="' + sgn(r[key]) + '">' + pc1(r[key]) + '</td><td class="' + sgn(r.dist200) + '">' + pc1(r.dist200) + (r.near200 ? '<span class="tag hot">nah am 200er</span>' : "") + '</td><td class="' + sgn(r.dist50) + '">' + pc1(r.dist50) + "</td><td>" + (r.rsi == null ? "-" : r.rsi) + '</td><td style="color:' + (r.rrg ? QCOL[r.rrg.quadrant] : "") + '">' + (r.rrg ? r.rrg.quadrant : "-") + '</td><td title="relativ zu SPY: 1 Woche ' + pc1(r.rel5) + ", 1 Monat " + pc1(r.rel20) + ", 3 Monate " + pc1(r.rel60) + '" style="color:' + (TCOL[r.tendency] || "") + '">' + r.tendency + "</td>" + [r.pace5, r.pace20, r.pace60].map(v => '<td class="' + sgn(v) + '">' + pp(v) + "</td>").join("") + '<td class="' + sgn(r.accel) + '">' + (r.accel == null ? "-" : (r.accel > 0 ? "&#9650; " : "&#9660; ") + pp(r.accel)) + '</td><td style="color:' + (MCOL[r.momentum] || "") + '">' + r.momentum + '</td><td title="' + esc(r.signal.checks.map(c => (c.ok ? "ja: " : "nein: ") + c.check).join("\n")) + '" style="font-weight:600;color:' + (r.signal.signal === "stark" ? "var(--up)" : r.signal.signal === "mittel" ? "#e5a23c" : "var(--mute)") + '">' + r.signal.signal + "</td></tr>").join("")
    + "</table></div>" + d.errors.map(x => '<div class="err">' + esc(x.symbol + ": " + x.error) + "</div>").join("")
    + '<p class="hint">Stand ' + d.asof + ". SPY: " + pc1(d.benchmark[key]) + " (" + label + "), " + pc1(d.benchmark.dist200) + " zum 200er EMA. " + esc(d.note) + "</p>";
  $("#rt-stark").onclick = () => runRotationTest("stark"); $("#rt-mittel").onclick = () => runRotationTest("mittel");
  out.querySelectorAll("[data-etf]").forEach(el => el.onclick = () => { SEC.pick = el.dataset.etf; drawSectors(); loadSectorStocks(SEC.pick); });
}
async function loadSectors() {
  const out = $("#sec-out"); if (SEC.data) return;
  out.innerHTML = '<p class="hint">Lade 12 Kursreihen ...</p>';
  try { SEC.data = await api("/api/sectors"); drawSectors(); } catch (x) { fail(out, x); }
}
async function loadSectorStocks(etf) {
  const el = $("#sec-stocks"); el.innerHTML = '<p class="hint">Lade Holdings von State Street und die Kurse der größten 40 Werte (beim ersten Mal etwa 15 Sekunden) ...</p>';
  try {
    const r = await api("/api/sector?etf=" + etf + "&universe=40&top=15");
    const E = r.etf_ret;
    el.innerHTML = "<h3>" + r.etf + " " + esc(r.name) + ": frische Gewinner gegen den ETF</h3>"
      + '<p class="hint">ETF selbst: 1 Woche ' + pc1(E.ret5) + ", 1 Monat " + pc1(E.ret20) + ", 3 Monate " + pc1(E.ret60) + ". Gewinner = schlägt den ETF auf 1 Woche und 1 Monat, steigt in der Woche und das Tempo gegen den ETF nimmt zu (Beschleunigung positiv). Sortiert nach Beschleunigung in Prozentpunkten pro Tag.</p>"
      + (r.winners.length ? '<div class="scroll" style="max-height:none"><table><tr><th>#</th><th>Wert</th><th>Gewicht</th><th>Kurs</th><th>1 Woche</th><th>vs. ETF 1W</th><th>vs. ETF 1M</th><th>vs. ETF 3M</th><th>Beschleunigung</th><th>zum 200er</th><th>RSI</th></tr>'
        + r.winners.map((s, i) => "<tr><td>" + (i + 1) + "</td><td><b>" + s.ticker + "</b> " + esc(s.name.slice(0, 22)) + "</td><td>" + s.weight.toFixed(2) + " %</td><td>" + f2(s.close) + '</td><td class="' + sgn(s.ret5) + '">' + pc1(s.ret5) + '</td><td class="' + sgn(s.rel5) + '">' + pc1(s.rel5) + '</td><td class="' + sgn(s.rel20) + '">' + pc1(s.rel20) + '</td><td class="' + sgn(s.rel60) + '">' + pc1(s.rel60) + '</td><td class="up">&#9650; ' + pp(s.accel) + '</td><td class="' + sgn(s.dist200) + '">' + pc1(s.dist200) + "</td><td>" + s.rsi + "</td></tr>").join("") + "</table></div>" : '<div class="warn">Zurzeit schlägt kein Wert den ETF mit wachsendem Tempo.</div>')
      + "<h3>" + r.etf + ": die 15 mit dem stärksten Turnaround-Bild</h3>"
      + '<p class="hint">Aus den ' + r.scored + " größten Werten (" + r.weight_covered + " % des Fonds, Holdings vom " + esc(r.holdings_asof) + "). Punkte: +2 am 200er EMA (−8 bis +5 %), +2 200er in den letzten 10 Tagen zurückerobert, +1 über EMA21, +1 dreht nach oben (über EMA9, EMA9 steigt, 5-Tage-Plus), +1 Bounce ab 5 % vom 30-Tage-Tief, +1 mindestens 10 % unter dem 120-Tage-Hoch, −2 tiefer als 15 % unter dem 200er. Gleichstand: näher am 200er zuerst.</p>"
      + '<div class="scroll" style="max-height:none"><table><tr><th>#</th><th>Wert</th><th>Gewicht</th><th>Kurs</th><th>zum 200er</th><th>5 Tage</th><th>1 Monat</th><th>3 Monate</th><th>Bounce</th><th>vs. Hoch</th><th>RSI</th><th>Punkte</th><th>Verlauf (gestrichelt: 200er)</th></tr>'
      + r.stocks.map((s, i) => "<tr><td>" + (i + 1) + "</td><td><b>" + s.ticker + "</b> " + esc(s.name.slice(0, 22)) + "</td><td>" + s.weight.toFixed(2) + " %</td><td>" + f2(s.close) + '</td><td class="' + sgn(s.dist200) + '">' + pc1(s.dist200) + '</td><td class="' + sgn(s.ret5) + '">' + pc1(s.ret5) + '</td><td class="' + sgn(s.ret20) + '">' + pc1(s.ret20) + '</td><td class="' + sgn(s.ret60) + '">' + pc1(s.ret60) + '</td><td class="up">' + pc1(s.bounce30) + '</td><td class="dn">' + pc1(s.dd120) + "</td><td>" + s.rsi + "</td><td><b>" + s.score + "</b></td><td>" + spark(s.spark, s.spark200) + "</td></tr>").join("") + "</table></div>"
      + r.errors.map(x => '<div class="err">' + esc(x.symbol + ": " + x.error) + "</div>").join("") + '<p class="hint">' + esc(r.note) + "</p>";
  } catch (x) { fail(el, x); }
}

// ---- indicator comparison
const SETUP_NAME = {orb: "Opening Range", vwap: "VWAP-Kreuzung", ema9: "9er EMA-Kreuzung", vwap_ema: "VWAP + 9er EMA", vol_vwap: "Volumen-Kerze über VWAP, Exit unter 9er EMA"};
const SERIES = ["#5aa0ff", "#e5a23c", "#2fbf71", "#c06cf0", "#e5534b"];
async function runCompare() {
  const out = $("#cmp-out"); out.innerHTML = '<p class="hint">Rechne alle Varianten ...</p>';
  try {
    const r = await api("/api/compare", {params: read($("#bt-form"))});
    const W = 900, H = 240, L = 56, T = 10, B = 22, all = [].concat(...r.rows.map(x => x.equity));
    const lo = Math.min(...all), hi = Math.max(...all), pad = (hi - lo) * .08 || 1, a = lo - pad, b = hi + pad, n = Math.max(...r.rows.map(x => x.equity.length));
    const X = i => L + (W - L - 10) * (n < 2 ? .5 : i / (n - 1)), Y = v => T + (H - T - B) * (1 - (v - a) / (b - a));
    let g = ""; for (let i = 0; i <= 4; i++) { const v = a + (b - a) * i / 4; g += '<line x1="' + L + '" x2="' + (W - 10) + '" y1="' + Y(v) + '" y2="' + Y(v) + '" stroke="var(--line)"/><text x="4" y="' + (Y(v) + 3) + '">' + v.toFixed(0) + "</text>"; }
    g += r.rows.map((x, k) => '<polyline fill="none" stroke="' + SERIES[k] + '" stroke-width="2" points="' + x.equity.map((v, i) => X(i).toFixed(1) + "," + Y(v).toFixed(1)).join(" ") + '"/>').join("");
    out.innerHTML = r.errors.map(x => '<div class="err">' + esc(x.symbol + ": " + x.error) + "</div>").join("")
      + "<table><tr><th>Setup</th><th>Trades</th><th>Quote</th><th>Ø R netto</th><th>Ø R vor Kosten</th><th>Netto</th><th>Max. DD</th><th>Profit-F.</th></tr>"
      + r.rows.map((x, k) => { const s = x.summary; return s.trades ? '<tr><td><span style="color:' + SERIES[k] + '">&#9632;</span> ' + SETUP_NAME[x.setup] + "</td><td>" + s.trades + "</td><td>" + pc(s.win_rate) + '</td><td class="' + sgn(s.avg_R) + '">' + f2(s.avg_R) + '</td><td class="' + sgn(s.avg_R_ideal) + '">' + f2(s.avg_R_ideal) + '</td><td class="' + sgn(s.net) + '">' + usd(s.net) + "</td><td>" + usd(-s.max_drawdown_usd) + "</td><td>" + (s.profit_factor == null ? "-" : s.profit_factor) + "</td></tr>" : "<tr><td>" + SETUP_NAME[x.setup] + '</td><td colspan="7" class="mute">keine Trades</td></tr>'; }).join("")
      + '</table><h3>Equity-Kurven</h3><svg viewBox="0 0 ' + W + " " + H + '">' + g + "</svg>"
      + '<p class="hint">' + r.rows.map((x, k) => '<span style="color:' + SERIES[k] + '">&#9632;</span> ' + SETUP_NAME[x.setup]).join(" &nbsp; ") + "<br>" + esc(r.note) + "</p>";
  } catch (x) { fail(out, x); }
}

// ---- time machine
$("#tm-form").onsubmit = async e => {
  e.preventDefault(); const out = $("#tm-out"), v = read(e.target); out.innerHTML = '<p class="hint">10.000 Replays ...</p>';
  try {
    const plan = {symbol: v.symbol, side: v.side, date: v.date, entry: +v.entry, stop: +v.stop, target: +v.target, entry_time: v.entry_time};
    const r = await api("/api/timemachine", {plan, replays: +v.replays, seed: +v.seed, until: v.until || null}), mc = r.mc, h = r.history;
    out.innerHTML = cards([["Ziel zuerst", pc(mc.p_target), "up"], ["Stop zuerst", pc(mc.p_stop), "dn"], ["Keins von beiden", pc(mc.p_neither)], ["Grün", pc(mc.p_green)], ["Ø R", f2(mc.avg_R), sgn(mc.avg_R)], ["Median Schluss", f2(mc.median_close)]])
      + '<div class="warn"><b>' + esc(r.verdict) + "</b></div>" + r.warnings.map(w => '<div class="warn">' + esc(w) + "</div>").join("") + fan(mc, r.plan)
      + "<h3>Echte Historie derselben Regel</h3>" + (h.triggered ? "<p>" + h.triggered + " Auslösungen in " + h.sessions + " Sessions: Ziel " + h.target + ", Stop " + h.stop + ", keins " + h.close + ", Ø R " + f2(h.avg_R) + "</p>" : '<p class="hint">' + esc(h.note || "keine Auslösung") + "</p>") + '<p class="hint">' + esc(r.note) + "</p>";
  } catch (x) { fail(out, x); }
};

// ---- paper
function paperForm(sym) {
  fields($("#pp-form"), [["broker", "Ziel", D.info && D.info.alpaca ? "alpaca" : "lokal", ["lokal", "alpaca"]], ["symbol", "Ticker", sym || "TSLA"], ["side", "Seite", "buy", ["buy", "sell"]], ["type", "Typ", "market", ["market", "limit"]], ["limit", "Limit", ""], ["qty", "Stück", "1"], ["stop", "Stop", ""], ["target", "Ziel", ""], ["flat_by", "Flat bis", "15:55"]]);
  $("#pp-form .go").textContent = "Prüfen";
  $("#pp-chart-btn").onclick = loadChart;
}
async function loadAlpaca() {
  const el = $("#pp-alpaca"); if (!D.info || !D.info.alpaca) { el.innerHTML = '<p class="hint">Alpaca Paper aus: ALPACA_KEY_ID und ALPACA_SECRET_KEY setzen und die App neu starten.</p>'; return; }
  try {
    const a = await api("/api/alpaca"), ac = a.account;
    el.innerHTML = "<h3>Alpaca Paper</h3>" + cards([["Status", ac.status], ["Cash", usd(+ac.cash)], ["Equity", usd(+ac.equity)], ["Kaufkraft", usd(+ac.buying_power)]])
      + (a.positions.length ? "<table><tr><th>Ticker</th><th>Stk</th><th>Einstand</th><th>Kurs</th><th>P&amp;L</th><th></th></tr>" + a.positions.map(p => "<tr><td>" + esc(p.symbol) + "</td><td>" + esc(p.qty) + "</td><td>" + f2(p.avg_entry_price) + "</td><td>" + f2(p.current_price) + '</td><td class="' + sgn(+p.unrealized_pl) + '">' + usd(+p.unrealized_pl) + '</td><td><button class="sm" data-a="close" data-s="' + esc(p.symbol) + '">Schließen</button></td></tr>').join("") + '</table><p><button class="sm" data-a="flatten">Alles schließen</button></p>' : '<p class="hint">Keine offenen Positionen.</p>')
      + (a.orders.length ? '<div class="scroll"><table><tr><th>Ticker</th><th>Seite</th><th>Stk</th><th>Typ</th><th>Status</th><th></th></tr>' + a.orders.map(o => "<tr><td>" + esc(o.symbol) + "</td><td>" + esc(o.side) + "</td><td>" + esc(o.qty) + "</td><td>" + esc(o.order_class || o.type) + "</td><td>" + esc(o.status) + "</td><td>" + (["new", "accepted", "held", "partially_filled"].includes(o.status) ? '<button class="sm" data-a="cancel" data-i="' + esc(o.id) + '">Abbrechen</button>' : "") + "</td></tr>").join("") + "</table></div>" : "");
    el.querySelectorAll("button[data-a]").forEach(b => b.onclick = async () => { if (b.dataset.a === "flatten" && !confirm("Alle Positionen und Orders im Alpaca-Paper-Konto schließen?")) return; try { await api("/api/alpaca/" + b.dataset.a, {id: b.dataset.i, symbol: b.dataset.s}); } catch (x) { fail(el, x); return; } loadAlpaca(); });
  } catch (x) { fail(el, x); }
}
async function loadPaper() {
  loadAlpaca();
  const out = $("#pp-state");
  try {
    const s = await api("/api/paper");
    out.innerHTML = cards([["Cash", usd(s.cash)], ["Frei", usd(s.cash_free)], ["Realisiert", usd(s.realized), sgn(s.realized)], ["Heute", usd(s.today_realized), sgn(s.today_realized)], ["Geschlossen", s.closed], ["Ø R", s.avg_R == null ? "-" : f2(s.avg_R)]])
      + (s.errors.length ? '<div class="warn">' + esc(s.errors.join("; ")) + "</div>" : "")
      + (s.orders.length ? '<div class="scroll"><table><tr><th>Ticker</th><th>Seite</th><th>Stk</th><th>Status</th><th>Ein</th><th>Stop</th><th>Ziel</th><th>Aus</th><th>P&amp;L</th><th></th></tr>'
        + s.orders.slice().reverse().map(o => "<tr><td>" + o.symbol + "</td><td>" + o.side + "</td><td>" + o.qty + "</td><td>" + o.status + (o.exit_reason ? " (" + o.exit_reason + ")" : "") + "</td><td>" + f2(o.fill_price || o.entry) + "</td><td>" + f2(o.stop) + "</td><td>" + f2(o.target) + "</td><td>" + (o.exit_price ? f2(o.exit_price) : "") + '</td><td class="' + sgn(o.pnl) + '">' + (o.pnl == null ? "" : usd(o.pnl)) + "</td><td>"
          + (o.status === "open" ? '<button class="sm" data-act="close" data-id="' + o.id + '">Schließen</button>' : o.status === "pending" ? '<button class="sm" data-act="cancel" data-id="' + o.id + '">Abbrechen</button>' : "") + "</td></tr>").join("") + "</table></div>" : '<p class="hint">Noch keine Orders.</p>');
    out.querySelectorAll("button[data-act]").forEach(b => b.onclick = async () => { try { await api("/api/paper/" + b.dataset.act, {id: b.dataset.id}); } catch (x) { fail(out, x); return; } loadPaper(); });
  } catch (x) { fail(out, x); }
}

// ---- order by chart: click above the price for the target, below it for the stop
let CH = null;
function drawChart() {
  const c = CH, el = $("#pp-chart"), W = 900, H = 320, L = 52, R = 100, T = 10, B = 22, N = 78;
  const hi = Math.max(...c.bars.map(b => b.h), c.target || 0), lo = Math.min(...c.bars.map(b => b.l), c.stop || 1e9);
  const pad = (hi - lo) * .06 || 1, a = lo - pad, b = hi + pad;
  const x = i => L + (W - L - R) * (i + .5) / N, y = v => T + (H - T - B) * (1 - (v - a) / (b - a)), bw = (W - L - R) / N * .6;
  let g = "";
  for (let i = 0; i <= 4; i++) { const v = a + (b - a) * i / 4; g += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + y(v) + '" y2="' + y(v) + '" stroke="var(--line)"/><text x="4" y="' + (y(v) + 3) + '">' + v.toFixed(2) + "</text>"; }
  g += '<rect x="' + (x(0) - bw) + '" y="' + T + '" width="' + (x(2) - x(0) + 2 * bw) + '" height="' + (H - T - B) + '" fill="var(--acc)" opacity=".08"/><text x="' + L + '" y="' + (T + 10) + '">Opening Range</text>';
  c.bars.forEach(k => { const up = k.c >= k.o, col = up ? "var(--up)" : "var(--dn)";
    g += '<line x1="' + x(k.i) + '" x2="' + x(k.i) + '" y1="' + y(k.h) + '" y2="' + y(k.l) + '" stroke="' + col + '"/><rect x="' + (x(k.i) - bw / 2) + '" y="' + y(Math.max(k.o, k.c)) + '" width="' + bw + '" height="' + Math.max(1, Math.abs(y(k.o) - y(k.c))) + '" fill="' + col + '"/>'; });
  [["entry", "var(--mute)", "Einstieg"], ["stop", "var(--dn)", "Stop"], ["target", "var(--up)", "Ziel"]].forEach(([k, col, t]) => { if (c[k]) g += '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + y(c[k]) + '" y2="' + y(c[k]) + '" stroke="' + col + '" stroke-width="1.5" stroke-dasharray="6 3"/><text x="' + (W - R + 3) + '" y="' + (y(c[k]) + 3) + '" style="fill:' + col + '">' + t + " " + c[k].toFixed(2) + "</text>"; });
  [0, 12, 24, 36, 48, 60, 72].forEach(i => g += '<text x="' + x(i) + '" y="' + (H - 6) + '" text-anchor="middle">' + ["9:30", "10:30", "11:30", "12:30", "13:30", "14:30", "15:30"][i / 12] + "</text>");
  const risk = c.entry && c.stop ? Math.abs(c.entry - c.stop) : 0, qty = risk ? Math.max(0, Math.floor(c.maxLoss / risk)) : 0;
  el.innerHTML = '<svg id="cv" viewBox="0 0 ' + W + " " + H + '" style="cursor:crosshair">' + g + "</svg>"
    + '<p class="hint">Klick über dem Kurs setzt das Ziel, unter dem Kurs den Stop. ' + (risk ? "Risiko pro Aktie " + f2(risk) + ", bei " + usd(c.maxLoss) + " max. Verlust passen " + qty + " Stück. " : "") + "Gezeigt: " + c.symbol + " am " + c.date + ", Einstieg = letzter Kurs.</p>";
  const f = $("#pp-form").elements;
  f.symbol.value = c.symbol; if (c.stop) f.stop.value = c.stop.toFixed(2); if (c.target) f.target.value = c.target.toFixed(2); if (qty) f.qty.value = qty;
  $("#cv").onclick = ev => { const r = ev.currentTarget.getBoundingClientRect(), vy = (ev.clientY - r.top) / r.height * H, v = a + (b - a) * (1 - (vy - T) / (H - T - B));
    if (v < c.entry) c.stop = Math.round(v * 100) / 100; else c.target = Math.round(v * 100) / 100; drawChart(); };
}
async function loadChart() {
  const el = $("#pp-chart"), sym = $("#pp-form").elements.symbol.value || "TSLA";
  try {
    const d = await api("/api/bars?symbol=" + encodeURIComponent(sym)), s = await api("/api/paper");
    if (!d.bars.length) throw new Error("keine Kerzen für " + sym);
    const last = d.bars[d.bars.length - 1].c, orb = d.bars.slice(0, 3), mid = (Math.max(...orb.map(b => b.h)) + Math.min(...orb.map(b => b.l))) / 2;
    const stop = Math.round(Math.min(mid, last - .01) * 100) / 100, risk = last - stop;
    CH = {symbol: d.symbol, date: d.date, bars: d.bars, entry: Math.round(last * 100) / 100, stop, target: Math.round((last + risk) * 100) / 100, maxLoss: +s.limits.max_loss_per_trade_usd};
    drawChart();
  } catch (x) { fail(el, x); }
}
let pending = null;
$("#pp-form").onsubmit = async e => {
  e.preventDefault(); const t = $("#pp-ticket");
  try {
    pending = read(e.target); const via = pending.broker === "alpaca" ? "/api/alpaca/" : "/api/paper/"; delete pending.broker; pending.via = via;
    const r = await api(via + "preview", Object.assign({}, pending, {via: undefined})), o = r.order;
    t.innerHTML = '<div class="ticket"><b>' + o.side.toUpperCase() + " " + o.qty + " " + o.symbol + "</b> " + o.type + " @ " + f2(o.entry) + ", Stop " + f2(o.stop) + ", Ziel " + f2(o.target) + ", flat " + o.flat_by
      + "<ul>" + r.checks.map(c => '<li class="' + (c.ok ? "ok" : "no") + '">' + esc(c.why) + "</li>").join("") + "</ul>"
      + (r.pass ? '<p>' + (via === "/api/alpaca/" ? "Geht an das Alpaca-Paper-Konto (Bracket, Tagesorder). Positionen werden um " + o.flat_by + " automatisch geschlossen, solange die App läuft." : "Lokale Paper-Order.") + ' Tippe <b>yes</b> für genau diese Order.</p><input id="yes" placeholder="yes"> <button class="go" id="send">Paper-Order senden</button>' : '<p class="dn">Gesperrt: erst die BLOCK-Punkte beheben.</p>') + "</div>";
    if (r.pass) $("#send").onclick = async () => { try { await api(pending.via + "place", Object.assign({}, pending, {via: undefined, reply: $("#yes").value})); t.innerHTML = ""; loadPaper(); } catch (x) { fail(t, x); } };
  } catch (x) { fail(t, x); }
};

(async function init() {
  try {
    const i = await api("/api/info"); D.info = i;
    paramFields($("#bt-form"), i.defaults);
    $("#bt-form .go").textContent = "Backtest starten";
    fields($("#tm-form"), [["symbol", "Ticker", "TSLA"], ["side", "Seite", "buy", ["buy", "sell"]], ["date", "Datum", ""], ["entry_time", "Einstieg (Bar-Schluss)", "10:15 AM"], ["entry", "Einstieg", ""], ["stop", "Stop", ""], ["target", "Ziel", ""], ["until", "Bis", "15:55"], ["replays", "Replays", "10000"], ["seed", "Seed", "19"]]);
    const p = await api("/api/pipeline");
    if (p.plan && !p.plan.error) { const f = $("#tm-form"); ["symbol", "side", "date", "entry_time", "entry", "stop", "target"].forEach(k => { if (p.plan[k] != null) f.elements[k].value = p.plan[k]; }); }
    paperForm(p.plan && p.plan.symbol);
    const o = p.orders && p.orders.orders && p.orders.orders[0];
    if (o) { const f = $("#pp-form"); f.elements.symbol.value = o.symbol; f.elements.qty.value = o.qty; f.elements.stop.value = o.stop_loss_stop_price; f.elements.target.value = o.take_profit_limit_price; }
  } catch (x) { fail($("#bt-out"), x); }
})();
