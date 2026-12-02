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
