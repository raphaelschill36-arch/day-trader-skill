"""Sector rotation for the trader-app. Standard library only, Python 3.8+.

Daily bars (Yahoo v8 chart, range=2y interval=1d) for the eleven Select Sector SPDR ETFs and SPY,
a simplified relative rotation graph, the distance of each ETF to its 200 EMA, and for one sector
the biggest holdings (State Street's daily holdings file) ranked by how much they look like a
turnaround right now.

The turnaround score is this app's own definition, not an industry standard. Each point is a plain
fact about the stock's daily chart (see score_stock). It ranks stocks to look at, it does not say
they will go up. Not financial advice.
"""

import datetime
import gzip
import json
import os
import re
import time
import urllib.error
import zipfile

import engine

tm = engine.tm
AppError = engine.AppError

SECTORS = [
    ("XLB", "Rohstoffe"), ("XLC", "Kommunikation"), ("XLE", "Energie"), ("XLF", "Finanzen"),
    ("XLI", "Industrie"), ("XLK", "Technologie"), ("XLP", "Basiskonsum"), ("XLRE", "Immobilien"),
    ("XLU", "Versorger"), ("XLV", "Gesundheit"), ("XLY", "Zyklischer Konsum"),
]
NAMES = dict(SECTORS)
BENCH = "SPY"
PAUSE = 0.25
HOLD_URL = "https://www.ssga.com/library-content/products/fund-data/etfs/us/holdings-daily-us-en-%s.xlsx"
TICKER = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")


# ---------------------------------------------------------------- indicators

def ema_series(values, n):
    """EMA seeded with the simple average of the first n values; None before that."""
    out = [None] * len(values)
    if len(values) < n:
        return out
    e = sum(values[:n]) / float(n)
    out[n - 1] = e
    a = 2.0 / (n + 1)
    for i in range(n, len(values)):
        e = e + a * (values[i] - e)
        out[i] = e
    return out


def rsi(values, n=14):
    if len(values) <= n:
        return None
    gain = loss = 0.0
    for i in range(1, n + 1):
        d = values[i] - values[i - 1]
        gain += max(d, 0)
        loss += max(-d, 0)
    gain, loss = gain / n, loss / n
    for i in range(n + 1, len(values)):
        d = values[i] - values[i - 1]
        gain = (gain * (n - 1) + max(d, 0)) / n
        loss = (loss * (n - 1) + max(-d, 0)) / n
    return 100.0 if loss == 0 else 100.0 - 100.0 / (1 + gain / loss)


def rsi_series(values, n=14):
    """Wilder RSI for every bar (None before the first n changes)."""
    out = [None] * len(values)
    if len(values) <= n:
        return out
    gain = loss = 0.0
    for i in range(1, n + 1):
        d = values[i] - values[i - 1]
        gain += max(d, 0)
        loss += max(-d, 0)
    gain, loss = gain / n, loss / n
    out[n] = 100.0 if loss == 0 else 100.0 - 100.0 / (1 + gain / loss)
    for i in range(n + 1, len(values)):
        d = values[i] - values[i - 1]
        gain = (gain * (n - 1) + max(d, 0)) / n
        loss = (loss * (n - 1) + max(-d, 0)) / n
        out[i] = 100.0 if loss == 0 else 100.0 - 100.0 / (1 + gain / loss)
    return out


def cmf(b, end, n=20):
    """Chaikin Money Flow over n bars ending at index `end` (inclusive): where each close sits inside the
    day's range, weighted by volume. Above 0 = buying pressure, below 0 = selling pressure.
    Bars without a volume are left out. None when there is no volume at all."""
    num = den = 0.0
    for i in range(max(0, end - n + 1), end + 1):
        v = b["v"][i]
        if not v:
            continue
        h, l, c = b["h"][i], b["l"][i], b["c"][i]
        mfm = 0.0 if h == l else ((c - l) - (h - c)) / (h - l)
        num += mfm * v
        den += v
    return num / den if den else None


def volume_ratio(b, short=5, long=50):
    """Average volume of the last `short` days over the last `long` days (bars without volume left out)."""
    v = [x for x in b["v"] if x]
    if len(v) < long:
        return None
    return (sum(v[-short:]) / short) / (sum(v[-long:]) / long)


def pct_change(values, n):
    return values[-1] / values[-1 - n] - 1 if len(values) > n and values[-1 - n] else None


# ---------------------------------------------------------------- data

class Daily(object):
    """Daily bars per symbol, from Yahoo (cached on disk) or from an offline folder
    holding <SYM>-2y1d.json(.gz)."""

    def __init__(self, data, ttl=900, pause=PAUSE, rng="2y"):
        self.offline, self.cache_dir, self.ttl, self.pause, self.rng = data.offline, data.cache_dir, ttl, pause, rng
        self.mem = {}

    def _text(self, sym):
        if self.offline:
            for name in ("%s-%s1d.json" % (sym, self.rng), "%s-%s1d.json.gz" % (sym, self.rng)):
                path = os.path.join(self.offline, name)
                if os.path.exists(path):
                    opener = gzip.open if name.endswith(".gz") else open
                    with opener(path, "rt", encoding="utf-8") as fh:
                        return fh.read()
            raise AppError("no %s-%s1d.json in %s" % (sym, self.rng, self.offline))
        hit = self.mem.get(sym)
        if hit and time.time() - hit[0] < self.ttl:
            return hit[1]
        path = os.path.join(self.cache_dir, "%s-%s1d.json.gz" % (sym, self.rng)) if self.cache_dir else None
        if path and os.path.exists(path) and time.time() - os.path.getmtime(path) < self.ttl:
            with gzip.open(path, "rt", encoding="utf-8") as fh:
                txt = fh.read()
        else:
            txt = self._fetch(sym)
            if path:
                os.makedirs(self.cache_dir, exist_ok=True)
                with gzip.open(path, "wt", encoding="utf-8") as fh:
                    fh.write(txt)
        self.mem[sym] = (time.time(), txt)
        return txt

    def _fetch(self, sym):
        last = None
        for n, host in enumerate(tm.HOSTS):
            for attempt in (0, 1):
                url = "https://%s.finance.yahoo.com/v8/finance/chart/%s?range=%s&interval=1d" % (
                    host, sym.replace(".", "-"), self.rng)
                try:
                    time.sleep(self.pause)
                    return tm._get(url)
                except urllib.error.HTTPError as e:
                    last = e.code
                    if e.code == 404:
                        raise AppError("Yahoo has no chart for %s" % sym)
                    if e.code == 429 and attempt == 0:
                        time.sleep(tm.BACKOFF)
                        continue
                    if e.code == 429 or e.code >= 500:
                        break
                    raise AppError("Yahoo answered HTTP %d for %s" % (e.code, sym))
                except (urllib.error.URLError, OSError) as e:
                    raise AppError("could not reach Yahoo: %s" % getattr(e, "reason", e))
        raise AppError("Yahoo answered HTTP %s for %s (rate limit?). Try again in a minute." % (last, sym))

    def drop(self):
        """Forget everything cached, so the next read fetches fresh quotes."""
        self.mem.clear()
        if self.cache_dir and os.path.isdir(self.cache_dir):
            for f in os.listdir(self.cache_dir):
                if f.endswith("d1.json.gz") or f.endswith("1d.json.gz"):
                    try:
                        os.remove(os.path.join(self.cache_dir, f))
                    except OSError:
                        pass

    def bars(self, sym):
        """{'dates': [...], 'c': [...]} oldest first, no gaps in the series (None closes dropped)."""
        try:
            res = json.loads(self._text(sym))["chart"]["result"][0]
            stamps = res["timestamp"]
            closes = list(res["indicators"]["quote"][0]["close"])
        except (KeyError, IndexError, TypeError, ValueError):
            raise AppError("no daily chart for %s" % sym)
        # After the close Yahoo can leave today's bar without a close while the quote already holds the
        # day's last price: use that price for today's bar instead of silently dropping the whole day.
        meta = res.get("meta") or {}
        live, live_t = meta.get("regularMarketPrice"), meta.get("regularMarketTime")
        if stamps and closes and closes[-1] is None and isinstance(live, (int, float)) and isinstance(live_t, (int, float)):
            if datetime.datetime.utcfromtimestamp(stamps[-1]).date() == datetime.datetime.utcfromtimestamp(live_t).date():
                closes[-1] = float(live)
        q = res["indicators"]["quote"][0]
        adjs = ((res["indicators"].get("adjclose") or [{}])[0] or {}).get("adjclose") or []
        opens, highs, lows, vols = q.get("open") or [], q.get("high") or [], q.get("low") or [], q.get("volume") or []
        dates, c, op, hi, lo, vo, ad = [], [], [], [], [], [], []
        for i, (ts, x) in enumerate(zip(stamps, closes)):
            if x is None:
                continue
            o = opens[i] if i < len(opens) and opens[i] is not None else x
            h = highs[i] if i < len(highs) and highs[i] is not None else x
            l = lows[i] if i < len(lows) and lows[i] is not None else x
            v = vols[i] if i < len(vols) else None
            aj = adjs[i] if i < len(adjs) and adjs[i] is not None else x
            d = datetime.datetime.utcfromtimestamp(ts).date().isoformat()
            if dates and dates[-1] == d:
                c[-1], op[-1], hi[-1], lo[-1], vo[-1], ad[-1] = x, o, h, l, v, aj      # a live tick on the same day replaces the earlier value
            else:
                dates.append(d)
                c.append(float(x))
                ad.append(float(aj))
                op.append(float(o))
                hi.append(float(h))
                lo.append(float(l))
                vo.append(v)
        if len(c) < 60:
            raise AppError("only %d daily bars for %s" % (len(c), sym))
        return {"dates": dates, "o": op, "c": c, "h": hi, "l": lo, "v": vo, "adj": ad}


# ---------------------------------------------------------------- the sector overview

def weekly(b):
    """{iso week: (date, close)} using each week's last bar."""
    out = {}
    for d, c in zip(b["dates"], b["c"]):
        y, w, _ = datetime.date.fromisoformat(d).isocalendar()
        out[(y, w)] = (d, c)
    return out


def rrg(sector, bench, n=10, m=5, tail=26):
    """Simplified relative rotation: RS = sector / benchmark on weekly closes.
    ratio = 100 * RS / average(RS, n weeks); momentum = 100 * ratio / average(ratio, m weeks).
    Returns [(ratio, momentum, week's last trading day), ...] for the last `tail` weeks, or None."""
    ws, wb = weekly(sector), weekly(bench)
    keys = sorted(k for k in ws if k in wb)
    rs = [ws[k][1] / wb[k][1] for k in keys]
    if len(rs) < n + m + tail:
        return None
    ratio = [100.0 * rs[i] / (sum(rs[i - n + 1:i + 1]) / n) for i in range(n - 1, len(rs))]
    mom = [100.0 * ratio[i] / (sum(ratio[i - m + 1:i + 1]) / m) for i in range(m - 1, len(ratio))]
    ratio = ratio[m - 1:]
    days = [ws[k][0] for k in keys][n - 1 + m - 1:]
    return [(round(r, 2), round(x, 2), d) for r, x, d in zip(ratio[-tail:], mom[-tail:], days[-tail:])]


def quadrant(r, m, _day=None):
    return ("Leading" if m >= 100 else "Weakening") if r >= 100 else ("Improving" if m >= 100 else "Lagging")


def ytd_return(b):
    year = b["dates"][-1][:4]
    prev = [x for d, x in zip(b["dates"], b["c"]) if d[:4] < year]
    return b["c"][-1] / prev[-1] - 1 if prev else None


def vol14(c):
    """Average absolute daily move of the last 14 days, in percent of the price."""
    return 100.0 * sum(abs(c[i] / c[i - 1] - 1) for i in range(len(c) - 14, len(c))) / 14.0


def rs_state(sector, bench):
    """The relative strength line (sector close / S&P 500 close, matched by date) and what it is doing.
    All of these are about the sector against the index, not about the sector alone."""
    pos = {d: i for i, d in enumerate(bench["dates"])}
    idx = [(i, pos[d]) for i, d in enumerate(sector["dates"]) if d in pos]
    rs = [sector["c"][i] / bench["c"][j] for i, j in idx]
    if len(rs) < 80:
        return None
    r = rsi_series(rs)[-30:]
    r = [x for x in r if x is not None]
    e21, e50 = ema_series(rs, 21)[-1], ema_series(rs, 50)[-1]
    return {"rsi": r[-1], "rsi_low30": min(r), "dist21": rs[-1] / e21 - 1, "dist50": rs[-1] / e50 - 1,
            "chg5": rs[-1] / rs[-6] - 1, "chg20": rs[-1] / rs[-21] - 1,
            "at_high60": rs[-1] >= max(rs[-60:]) * 0.999, "at_low60": rs[-1] <= min(rs[-60:]) * 1.001}


def flow_state(b):
    """RSI recovery and money flow facts for the comeback check."""
    c = b["c"]
    rs = [x for x in rsi_series(c)[-30:] if x is not None]
    end = len(c) - 1
    e21 = ema_series(c, 21)[-1]
    return {"rsi": rs[-1] if rs else None, "rsi_low30": min(rs) if rs else None,
            "cmf": cmf(b, end), "cmf10": cmf(b, end - 10), "vol_ratio": volume_ratio(b),
            "dist21": c[-1] / e21 - 1 if e21 else None}


def chart_state(b):
    c = b["c"]
    e200, e50 = ema_series(c, 200)[-1], ema_series(c, 50)[-1]
    return {
        "close": round(c[-1], 2), "date": b["dates"][-1],
        "ret1d": pct_change(c, 1), "ret5": pct_change(c, 5), "ret20": pct_change(c, 20), "ret60": pct_change(c, 60),
        "vol14": vol14(c), "ret120": pct_change(c, 120), "retytd": ytd_return(b), "ret250": pct_change(c, 250),
        "ema9": ema_series(c, 9)[-1], "ema9_prev3": ema_series(c, 9)[-4], "dist200": c[-1] / e200 - 1 if e200 else None, "dist50": c[-1] / e50 - 1 if e50 else None,
        "rsi": round(rsi(c), 1) if rsi(c) is not None else None,
        "ret10": pct_change(c, 10),
        "flow": flow_state(b),
    }


def pace(ret, days):
    """Average change per trading day over the window, in percentage points of the price."""
    return None if ret is None else 100.0 * ret / days


def momentum_trend(p5, p20, p60):
    """Is the relative pace (vs SPY, % points per day) speeding up or slowing down? Compares the last
    week's pace with the last month's. Growing momentum = the short pace is above the longer ones."""
    if None in (p5, p20, p60):
        return "unklar"
    if p5 > 0:
        return "beschleunigt" if p5 > p20 else "verliert Tempo"
    return "fällt schneller" if p5 < p20 else "Abgabe lässt nach"


def tendency(rel1w, rel1m, rel3m):
    """Where is the sector going relative to SPY? Compares the short, middle and long horizon."""
    if None in (rel1w, rel1m, rel3m):
        return "unklar"
    if rel3m < 0 and rel1m > 0 and rel1w > 0:
        return "Rotation rein"
    if rel3m > 0 and rel1m < 0 and rel1w < 0:
        return "Rotation raus"
    if rel3m > 0 and rel1m > 0:
        return "Führend"
    if rel3m < 0 and rel1m < 0:
        return "Schwach"
    return "Gemischt"


def comeback(st):
    """Was weak against the S&P 500, is turning against it, and the money follows: six plain checks on one
    sector ETF (st = overview row). Everything is measured against SPY: the relative strength line
    (sector / S&P 500), its RSI, the money flow and the volume rise compared with the index.
    Only a sector that was weak (check 1) can qualify: 'Wende' needs 5 of 6, 'Kandidat' 4, 'Beobachten' 3 with the relative line already rising (check 2).
    Early-phase rule: it looks for sectors that are only starting to recover, unlike etf_signal, which
    wants a trend that is already running."""
    rs, f = st.get("rs"), st.get("flow") or {}
    if rs is None or f.get("cmf_rel") is None or st.get("rel60") is None:
        return {"score": 0, "label": "unklar", "checks": []}
    rec = rs["rsi_low30"] < 40 and rs["rsi"] - rs["rsi_low30"] >= 8 and rs["rsi"] < 60
    checks = [
        ("War schwach: 3 Monate hinter dem S&P 500", st["rel60"] < 0),
        ("Relative Stärke steigt: die Linie Sektor / S&P 500 ist in 5 Tagen gestiegen", rs["chg5"] > 0),
        ("Relativer RSI kommt von unten zurück: Tief unter 40 in 30 Tagen, jetzt mindestens 8 Punkte darüber und unter 60", rec),
        ("Geld fließt relativ zu: der Money-Flow-Abstand zum S&P 500 ist in 10 Tagen um mindestens 0,05 gestiegen",
         f["cmf_rel10"] is not None and f["cmf_rel"] - f["cmf_rel10"] >= 0.05),
        ("Volumen zieht relativ an: der Volumenanstieg (5 gegen 50 Tage) liegt mindestens 10 % über dem des S&P 500",
         f["vol_rel"] is not None and f["vol_rel"] >= 1.1),
        ("Bestätigung: die Linie Sektor / S&P 500 liegt über ihrem 21-Tage-Mittel", rs["dist21"] > 0),
    ]
    n = sum(1 for _, ok in checks if ok)
    weak = checks[0][1]            # only a sector that was weak can turn; a strong one is a trend, not a comeback
    label = ("Wende" if n >= 5 else "Kandidat" if n == 4 else "Beobachten" if checks[1][1] and n >= 3 else "keine") if weak else "keine"
    return {"score": n, "label": label, "checks": [{"check": t, "ok": ok} for t, ok in checks]}


DELTA_MIN, PACE_MIN, STOP_ATR = 1.5, 0.2, 2.0


def etf_signal(st, risk_usd=50.0, delta_min=DELTA_MIN, pace_min=PACE_MIN):
    """Plain checks on one sector ETF (st = its overview row). 'stark' needs every check,
    'mittel' needs the delta and the pace plus all but one other. The trade plan is a proposal:
    stop = 2 x the average daily move under the price, target = 2R, size from risk_usd."""
    if st.get("rel20") is None or st.get("pace5") is None or st.get("rrg") is None:
        return {"signal": "unklar", "checks": [], "plan": None}
    q = st["rrg"]["quadrant"]
    checks = [
        ("Delta: 1 Monat gegen SPY mindestens +%.1f PP" % delta_min, st["rel20"] * 100 >= delta_min),
        ("Tempo: 1 Woche mindestens +%.1f PP pro Tag gegen SPY" % pace_min, st["pace5"] >= pace_min),
        ("Beschleunigung ist positiv", st["accel"] is not None and st["accel"] > 0),
        ("Rotation: Leading oder Improving", q in ("Leading", "Improving")),
        ("Kurs über dem 200er EMA", st["dist200"] is not None and st["dist200"] > 0),
        ("nicht überdehnt: RSI unter 70 und unter 8 % über dem 200er",
         st["rsi"] is not None and st["rsi"] < 70 and st["dist200"] is not None and st["dist200"] < 0.08),
    ]
    ok = [c[1] for c in checks]
    core = ok[0] and ok[1]
    signal = "stark" if all(ok) else "mittel" if core and sum(ok) >= 5 else "keins"
    return {"signal": signal, "checks": [{"check": c, "ok": o} for c, o in checks],
            "plan": trade_plan(st["close"], st["vol14"], risk_usd, st.get("ema9"))}


def trade_plan(price, vol14_pct, risk_usd, ema9=None):
    """Entry and exit scenarios for a swing position in one ETF, all in numbers.

    Risk: the stop is 2 x the average daily move under the entry (never tighter than 1 %), the size is
    risk_usd / that distance, so a stop-out costs about risk_usd. Entry: half now, half as a limit on the
    daily 9 EMA (good for 5 days) when the price is more than 1 % above it. Exits: stop; breakeven after +1R;
    half sold at +2R and the rest on a trailing stop (highest close minus the stop distance); out when the
    pace against SPY turns negative; out after 20 days without +1R."""
    risk_ps = max(price * STOP_ATR * vol14_pct / 100.0, price * 0.01)
    qty = int(risk_usd // risk_ps)
    first = (qty + 1) // 2
    pull = ema9 is not None and price > ema9 * 1.01
    return {"entry": price, "stop": round(price - risk_ps, 2), "target": round(price + 2 * risk_ps, 2),
            "risk_per_share": round(risk_ps, 2), "qty": qty, "risk_usd": risk_usd,
            "position_usd": round(qty * price, 2), "stop_pct": round(100 * risk_ps / price, 2),
            "tranche1": first, "tranche2": qty - first, "tranche2_limit": round(ema9, 2) if pull else None,
            "breakeven_at": round(price + risk_ps, 2), "partial_at": round(price + 2 * risk_ps, 2),
            "trail_distance": round(risk_ps, 2), "time_stop_days": 20,
            "max_positions": 2, "max_total_risk": 2 * risk_usd}


def momentum_turn(st):
    """Has the first momentum turned up? The ETF closes above its 9 EMA, the 9 EMA is rising (against 3 bars ago),
    the 5-day return is positive and the line sector / S&P 500 has risen over 5 days. Needs no position
    relative to the 200 EMA: a sector under its 200 can turn up too."""
    rs = st.get("rs")
    checks = [("Schluss über dem 9er EMA", st.get("ema9") is not None and st["close"] > st["ema9"]),
              ("9er EMA steigt", st.get("ema9") is not None and st["ema9"] > st["ema9_prev3"]),
              ("5 Tage im Plus", st.get("ret5") is not None and st["ret5"] > 0),
              ("Linie Sektor / S&P 500 steigt", rs is not None and rs["chg5"] > 0)]
    return {"up": all(ok for _, ok in checks), "checks": [{"check": t, "ok": ok} for t, ok in checks]}


def sector_row(etf, name, b, bench, spy0, risk_usd=50.0, with_rrg=True):
    """Everything the page knows about one sector ETF on the last bar of b, measured against the benchmark."""
    spy_flow = spy0["flow"]
    st = chart_state(b)
    tail = rrg(b, bench) if with_rrg else None
    for k, sk in (("rel5", "ret5"), ("rel10", "ret10"), ("rel20", "ret20"), ("rel60", "ret60"), ("rel120", "ret120")):
        st[k] = st[sk] - spy0[sk] if st[sk] is not None and spy0[sk] is not None else None
    st["tendency"] = tendency(st["rel5"], st["rel20"], st["rel60"])
    st["pace5"], st["pace20"], st["pace60"] = (pace(st[k], d) for k, d in (("rel5", 5), ("rel20", 20), ("rel60", 60)))
    st["accel"] = None if st["pace5"] is None or st["pace20"] is None else st["pace5"] - st["pace20"]
    st["momentum"] = momentum_trend(st["pace5"], st["pace20"], st["pace60"])
    st.update(etf=etf, name=name, near200=st["dist200"] is not None and abs(st["dist200"]) <= 0.03,
              rrg=tail and {"tail": tail, "ratio": tail[-1][0], "mom": tail[-1][1],
                            "quadrant": quadrant(*tail[-1][:2])})
    st["rs"] = rs_state(b, bench)
    f = st["flow"]
    f["cmf_rel"] = None if f["cmf"] is None or spy_flow["cmf"] is None else f["cmf"] - spy_flow["cmf"]
    f["cmf_rel10"] = None if f["cmf10"] is None or spy_flow["cmf10"] is None else f["cmf10"] - spy_flow["cmf10"]
    f["vol_rel"] = None if not f["vol_ratio"] or not spy_flow["vol_ratio"] else f["vol_ratio"] / spy_flow["vol_ratio"]
    st["signal"] = etf_signal(st, risk_usd) if with_rrg else None
    st["comeback"] = comeback(st)
    st["turn"] = momentum_turn(st)
    return st


def overview(daily, risk_usd=50.0):
    bench = daily.bars(BENCH)
    spy0 = chart_state(bench)
    rows, errors = [], []
    for etf, name in SECTORS:
        try:
            b = daily.bars(etf)
        except AppError as e:
            errors.append({"symbol": etf, "error": str(e)})
            continue
        rows.append(sector_row(etf, name, b, bench, spy0, risk_usd))
    spy = chart_state(bench)
    return {"asof": bench["dates"][-1], "fetched": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"), "benchmark": dict(spy, etf=BENCH), "sectors": rows, "errors": errors,
            "note": "RRG vereinfacht: wöchentliche relative Stärke gegen SPY, nicht die geschützte JdK-Formel."}


# ---------------------------------------------------------------- holdings

def read_xlsx_rows(raw):
    """First sheet of a simple .xlsx as a list of rows (lists of str). Shared strings and numbers only."""
    import io
    z = zipfile.ZipFile(io.BytesIO(raw))
    strs = [re.sub(r"<[^>]+>", "", x) for x in re.findall(r"<si>(.*?)</si>", z.read("xl/sharedStrings.xml").decode("utf-8"), re.S)]
    unesc = lambda s: s.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&apos;", "'").replace("&quot;", '"')
    rows = []
    for r in re.findall(r"<row[^>]*>(.*?)</row>", z.read("xl/worksheets/sheet1.xml").decode("utf-8"), re.S):
        row = {}
        for col, attr, inner in re.findall(r'<c r="([A-Z]+)\d+"([^>]*?)(?:/>|>(.*?)</c>)', r, re.S):
            v = re.search(r"<v>(.*?)</v>", inner or "")
            v = v.group(1) if v else ""
            if 't="s"' in attr and v:
                v = strs[int(v)]
            row[col] = unesc(v)
        if row:
            rows.append([row.get(c, "") for c in "ABCDEFGH"])
    return rows


def parse_holdings(raw):
    """-> {'asof': ..., 'holdings': [{'ticker', 'name', 'weight'}, ...]} sorted by weight, equities only."""
    rows = read_xlsx_rows(raw)
    asof, out, started = "", [], False
    for r in rows:
        if r[0].startswith("Holdings"):
            asof = r[1].replace("As of", "").strip()
        if r[0] == "Name" and r[1] == "Ticker":
            started = True
            continue
        if not started:
            continue
        t = r[1].strip().upper()
        try:
            w = float(r[4])
        except ValueError:
            continue
        if not TICKER.match(t) or w <= 0 or t in ("USD", "CASH") or "CASH" in r[0].upper():
            continue
        out.append({"ticker": t, "name": r[0].title(), "weight": round(w, 3)})
    if not out:
        raise AppError("no holdings found in the file")
    out.sort(key=lambda x: -x["weight"])
    return {"asof": asof, "holdings": out}


def load_holdings(data, etf, ttl=86400):
    if etf not in NAMES:
        raise AppError("unknown sector ETF %r" % etf)
    if data.offline:
        path = os.path.join(data.offline, "%s-holdings.xlsx" % etf)
        if not os.path.exists(path):
            raise AppError("no %s-holdings.xlsx in %s" % (etf, data.offline))
        with open(path, "rb") as fh:
            return parse_holdings(fh.read())
    path = os.path.join(data.cache_dir, "%s-holdings.xlsx" % etf) if data.cache_dir else None
    if path and os.path.exists(path) and time.time() - os.path.getmtime(path) < ttl:
        with open(path, "rb") as fh:
            return parse_holdings(fh.read())
    import urllib.request
    rq = urllib.request.Request(HOLD_URL % etf.lower(), headers={"User-Agent": tm.UA})
    try:
        with urllib.request.urlopen(rq, timeout=25) as r:
            raw = r.read()
    except (urllib.error.URLError, OSError) as e:
        raise AppError("could not read the %s holdings from State Street: %s" % (etf, getattr(e, "reason", e)))
    parsed = parse_holdings(raw)
    if path:
        os.makedirs(data.cache_dir, exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(raw)
    return parsed


# ---------------------------------------------------------------- candle patterns and the long setup

def atr(b, n=14, end=None):
    """Average true range over the n bars ending at index `end` (default: the last bar)."""
    end = len(b["c"]) - 1 if end is None else end
    tr = []
    for i in range(max(1, end - n + 1), end + 1):
        tr.append(max(b["h"][i] - b["l"][i], abs(b["h"][i] - b["c"][i - 1]), abs(b["l"][i] - b["c"][i - 1])))
    return sum(tr) / len(tr) if tr else 0.0


def candle_patterns(b, i, a):
    """Patterns that COMPLETE on bar i (a = average true range at that time). Each is (name, direction, bars used).
    The five from the chart sheet, in daily candles:
      marubozu     body at least 85 % of the range and the range at least 1.2 x ATR, bullish or bearish
      inside_bar   high below the bar before and low above it, and that mother bar is at least 1 x ATR long
      morning_star long red candle, a small star below it, then a green candle closing above the red one's middle
      evening_star the mirror image: long green, small star above, red candle closing below the green one's middle
      hammer / hanging_man  same shape (small body in the top third, lower wick at least twice the body, almost no
                   upper wick): after a fall (close under the close 5 bars ago) it is a hammer (bullish), after a
                   rise a hanging man (bearish)."""
    o, h, l, c = b["o"], b["h"], b["l"], b["c"]
    out = []
    rng = h[i] - l[i]
    body = abs(c[i] - o[i])
    if rng <= 0 or a <= 0:
        return out
    if rng >= 1.2 * a and body >= 0.85 * rng:
        out.append(("marubozu", "bull" if c[i] > o[i] else "bear", [i]))
    if i >= 1 and h[i] < h[i - 1] and l[i] > l[i - 1] and (h[i - 1] - l[i - 1]) >= a:
        out.append(("inside_bar", "bull", [i - 1, i]))
    if i >= 2:
        r0, b0 = h[i - 2] - l[i - 2], abs(c[i - 2] - o[i - 2])
        star = abs(c[i - 1] - o[i - 1])
        long0 = r0 >= a and b0 >= 0.6 * r0
        if long0 and c[i - 2] < o[i - 2] and star <= 0.3 * b0 and max(o[i - 1], c[i - 1]) <= c[i - 2] + 0.1 * b0 \
                and c[i] > o[i] and c[i] > (o[i - 2] + c[i - 2]) / 2:
            out.append(("morning_star", "bull", [i - 2, i - 1, i]))
        if long0 and c[i - 2] > o[i - 2] and star <= 0.3 * b0 and min(o[i - 1], c[i - 1]) >= c[i - 2] - 0.1 * b0 \
                and c[i] < o[i] and c[i] < (o[i - 2] + c[i - 2]) / 2:
            out.append(("evening_star", "bear", [i - 2, i - 1, i]))
    if i >= 6 and rng >= 0.8 * a:
        top, bot = max(o[i], c[i]), min(o[i], c[i])
        lower, upper = bot - l[i], h[i] - top
        if lower >= 2 * max(body, 0.02 * rng) and upper <= max(0.1 * rng, 0.5 * body) and bot >= l[i] + 0.6 * rng:
            if c[i - 1] < c[i - 6]:
                out.append(("hammer", "bull", [i]))
            elif c[i - 1] > c[i - 6]:
                out.append(("hanging_man", "bear", [i]))
    return out


PATTERN_DE = {"marubozu": "Marubozu", "inside_bar": "Inside Bar", "morning_star": "Morning Star",
              "evening_star": "Evening Star", "hammer": "Hammer", "hanging_man": "Hanging Man"}


def long_setup(b, e200, risk_usd=50.0, end=None, rsi_arr=None, quick=False):
    """A long candidate: the price sits at or under the 200 EMA (from 12 % below to 3 % above it) and a bullish
    candle pattern completed on the last or the bar before, with no bearish pattern on those two bars.
    Score: pattern (morning star, bullish marubozu 3, hammer 2, inside bar 1) plus 1 each for a volume of at
    least 1.3 x the 20-day average on the signal bar, an RSI between 30 and 55 that is rising, and a close above
    the signal bar's middle. Plan: buy stop over the signal bar's high, stop under the pattern's low minus a tenth
    of the ATR, targets: the 200 EMA (when above the entry) and 2R. Returns (setup or None, warnings)."""
    n = (len(b["c"]) - 1 if end is None else end) + 1          # the setup is judged on bar n - 1 (no later bar is read)
    price, a = b["c"][n - 1], atr(b, 14, n - 1)
    dist = price / e200 - 1 if e200 else None
    found, warn = [], []
    if quick and (dist is None or not -0.12 <= dist <= 0.03):
        return None, warn
    for age in (0, 1):
        i = n - 1 - age
        for name, d, bars in candle_patterns(b, i, atr(b, 14, i)):
            item = {"name": name, "label": PATTERN_DE[name], "age": age, "bars": [x - (n - 20) for x in bars]}
            (found if d == "bull" else warn).append(item)
    if dist is None or not -0.12 <= dist <= 0.03 or not found or warn:
        return None, warn
    pts = {"morning_star": 3, "marubozu": 3, "hammer": 2, "inside_bar": 1}
    best = max(found, key=lambda x: (pts[x["name"]], -x["age"]))
    sig = n - 1 - best["age"]
    vol20 = [x for x in b["v"][max(0, sig - 20):sig] if x]
    vol_ratio = (b["v"][sig] / (sum(vol20) / len(vol20))) if vol20 and b["v"][sig] else None
    rs = [x for x in (rsi_arr if rsi_arr is not None else rsi_series(b["c"][:n]))[max(0, n - 4):n] if x is not None]
    score = pts[best["name"]]
    flags = []
    if vol_ratio and vol_ratio >= 1.3:
        score += 1
        flags.append("Volumen \u00D7%.1f" % vol_ratio)
    if rs and 30 <= rs[-1] <= 55 and rs[-1] > rs[0]:
        score += 1
        flags.append("RSI steigt")
    if b["c"][sig] > (b["h"][sig] + b["l"][sig]) / 2:
        score += 1
        flags.append("Schluss über der Kerzenmitte")
    lo = min(b["l"][x + (n - 20)] for x in best["bars"] if x + (n - 20) >= 0)
    hi = b["h"][sig] if best["name"] != "inside_bar" else b["h"][sig - 1]      # an inside bar breaks out over its mother bar
    entry = round(hi + 0.01, 2)
    stop = round(lo - 0.1 * a, 2)
    risk = entry - stop
    if risk <= 0:
        return None, warn
    tgt2 = round(entry + 2 * risk, 2)
    tgt_ema = round(e200, 2) if e200 > entry else None
    qty = int(risk_usd // risk) if risk > 0 else 0
    k = max(0, n - 20)
    return {"patterns": found, "score": score, "flags": flags, "dist200": dist,
            "plan": {"entry": entry, "stop": stop, "risk_per_share": round(risk, 2), "target_2r": tgt2,
                     "target_ema200": tgt_ema, "rr_ema200": round((tgt_ema - entry) / risk, 1) if tgt_ema else None,
                     "qty": qty, "risk_usd": risk_usd, "stop_pct": round(100 * risk / entry, 2)},
            "candles": [[round(b["o"][x], 2), round(b["h"][x], 2), round(b["l"][x], 2), round(b["c"][x], 2)] for x in range(k, n)]}, warn


def double_bottom(b, i):
    """A double bottom that is turning up on bar i, from data up to i only.
    The second low lies 2 to 8 bars back and is the lowest of the last 8 bars; the first low lies 8 to 45 bars before
    it; the two lows are within 3 % of each other; the peak between them is at least 5 % above them (the neckline);
    now the close is at least half an ATR over the second low and above the close two bars ago.
    Returns {'low1', 'low2', 'neckline', 'bars' (indexes), 'breakout'} or None."""
    if i < 60:
        return None
    l, h, c = b["l"], b["h"], b["c"]
    lo2 = min(range(i - 8, i - 1), key=lambda k: l[k])
    if l[lo2] >= min(l[i - 1], l[i]) or i - lo2 < 2:
        return None
    lo1 = min(range(max(0, lo2 - 45), lo2 - 7), key=lambda k: l[k])
    if abs(l[lo2] - l[lo1]) / l[lo1] > 0.03:
        return None
    neck = max(h[lo1:lo2 + 1])
    if neck < max(l[lo1], l[lo2]) * 1.05:
        return None
    a = atr(b, 14, i)
    if c[i] < l[lo2] + 0.5 * a or c[i] <= c[i - 2]:
        return None
    return {"low1": l[lo1], "low2": l[lo2], "neckline": neck, "bars": [lo1, lo2, i], "breakout": c[i] > neck}


def rsi_rebound(rsi_arr, i):
    """The RSI was under 20 (or under 30) within the last 10 bars and crosses back above that level on bar i.
    Returns {'level', 'low'} (the stricter level first) or None."""
    if i < 12 or rsi_arr[i] is None or rsi_arr[i - 1] is None:
        return None
    window = [x for x in rsi_arr[i - 10:i] if x is not None]
    if not window:
        return None
    for level in (20, 30):
        if min(window) < level and rsi_arr[i] > level >= rsi_arr[i - 1]:
            return {"level": level, "low": min(window)}
    return None


USER_ZONE = (-0.04, 0.03)        # "at the 200 EMA": from 4 % under to 3 % over


def user_setup(b, e200, risk_usd=50.0, end=None, rsi_arr=None):
    """The stock setup in two steps' second step: the close is AT the 200 EMA (USER_ZONE) and one of these completed
    on the last or the bar before: a double bottom turning up, a hammer (small body on top, long lower wick, after a
    fall), the RSI back above 20 (or 30) after a dip under it. A bearish pattern (evening star, hanging man, red
    marubozu) on those two bars cancels it. Score: double bottom 3, RSI above 20 3, RSI above 30 2, hammer 2, plus 1
    for a volume of 1.3 x the 20-day average on the signal bar. Returns (setup or None, warnings)."""
    n = (len(b["c"]) - 1 if end is None else end) + 1
    price, a = b["c"][n - 1], atr(b, 14, n - 1)
    dist = price / e200 - 1 if e200 else None
    if dist is None or not USER_ZONE[0] <= dist <= USER_ZONE[1] or n < 60:
        return None, []
    rsi_arr = rsi_arr if rsi_arr is not None else rsi_series(b["c"][:n])
    k0 = max(0, n - 60)
    found, warn = [], []
    for age in (0, 1):
        i = n - 1 - age
        for name, d, bars in candle_patterns(b, i, atr(b, 14, i)):
            if d == "bear":
                warn.append({"name": name, "label": PATTERN_DE[name], "age": age})
            elif name == "hammer":
                found.append({"name": "hammer", "label": "Hammer", "age": age, "bars": [x - k0 for x in bars], "pts": 2, "low": b["l"][i]})
        db = double_bottom(b, i)
        if db:
            found.append({"name": "double_bottom", "label": "Doppelter Boden" + (" (Ausbruch)" if db["breakout"] else ""), "age": age,
                          "bars": [x - k0 for x in db["bars"]], "pts": 3, "low": db["low2"]})
        rb = rsi_rebound(rsi_arr, i)
        if rb:
            found.append({"name": "rsi%d" % rb["level"], "label": "RSI wieder über %d (Tief %.0f)" % (rb["level"], rb["low"]), "age": age,
                          "bars": [i - k0], "pts": 3 if rb["level"] == 20 else 2, "low": min(b["l"][max(0, i - 4):i + 1])})
    if not found or warn:
        return None, warn
    seen = {}
    for x in sorted(found, key=lambda x: x["age"]):          # one entry per signal, the most recent one
        seen.setdefault(x["name"], x)
    found = list(seen.values())
    best = max(found, key=lambda x: (x["pts"], -x["age"]))
    sig = n - 1 - best["age"]
    score = sum({x["name"]: x["pts"] for x in found}.values())
    flags = ["%d Signale zugleich" % len({x["name"] for x in found})] if len({x["name"] for x in found}) > 1 else []
    vol20 = [x for x in b["v"][max(0, sig - 20):sig] if x]
    vol_ratio = (b["v"][sig] / (sum(vol20) / len(vol20))) if vol20 and b["v"][sig] else None
    if vol_ratio and vol_ratio >= 1.3:
        score += 1
        flags.append("Volumen \u00D7%.1f" % vol_ratio)
    entry = round(b["h"][sig] + 0.01, 2)
    stop = round(min(x["low"] for x in found) - 0.1 * a, 2)
    risk = entry - stop
    if risk <= 0:
        return None, warn
    return {"patterns": found, "score": score, "flags": flags, "dist200": dist,
            "plan": {"entry": entry, "stop": stop, "risk_per_share": round(risk, 2), "stop_pct": round(100 * risk / entry, 2),
                     "target_10": round(entry * 1.10, 2), "target_2r": round(entry + 2 * risk, 2),
                     "target_ema200": round(e200, 2) if e200 > entry else None,
                     "qty": int(risk_usd // risk), "risk_usd": risk_usd},
            "candles": [[round(b["o"][x], 2), round(b["h"][x], 2), round(b["l"][x], 2), round(b["c"][x], 2)] for x in range(k0, n)]}, warn


# ---------------------------------------------------------------- the turnaround score

def score_stock(b):
    """Facts about one stock's daily chart plus the turnaround score (0 to 8, can go lower).

      +2  within -8 % to +5 % of its 200 EMA (back at the 200)
      +2  crossed up through the 200 EMA in the last 10 days and is above it now (reclaim)
      +1  closes above its 21 EMA
      +1  turned up: closes above its 9 EMA, the 9 EMA is rising and the 5-day return is positive
      +1  at least 5 % above its lowest close of the last 30 days (a bounce)
      +1  at least 10 % under its highest close of the last 120 days (it had something to turn from)
      -2  more than 15 % under the 200 EMA (still deep in the hole)
    """
    c = b["c"]
    if len(c) < 210:
        return None
    e200, e21, e9 = ema_series(c, 200), ema_series(c, 21), ema_series(c, 9)
    price = c[-1]
    dist = price / e200[-1] - 1
    reclaim = price > e200[-1] and any(c[i - 1] <= e200[i - 1] and c[i] > e200[i] for i in range(len(c) - 10, len(c)))
    above21 = price > e21[-1]
    r5 = pct_change(c, 5)
    turned = price > e9[-1] and e9[-1] > e9[-4] and r5 is not None and r5 > 0
    bounce = price / min(c[-30:]) - 1
    dd = price / max(c[-120:]) - 1
    flags, score = [], 0
    for ok, pts, tag in ((-0.08 <= dist <= 0.05, 2, "am 200er"), (reclaim, 2, "200er zurückerobert"),
                         (above21, 1, "über EMA21"), (turned, 1, "dreht nach oben"),
                         (bounce >= 0.05, 1, "Bounce"), (dd <= -0.10, 1, "Rücksetzer")):
        if ok:
            score += pts
            flags.append(tag)
    if dist < -0.15:
        score -= 2
        flags.append("tief unter 200er")
    n = 120
    e50 = ema_series(c, 50)[-1]
    setup, warn = long_setup(b, e200[-1])
    mine, _ = user_setup(b, e200[-1])
    return {"mine": mine, "setup": setup, "warnings": [w["label"] for w in warn], "dist50": price / e50 - 1, "close": round(price, 2), "date": b["dates"][-1], "dist200": dist, "ret5": r5, "ret20": pct_change(c, 20),
            "ret60": pct_change(c, 60), "bounce30": bounce, "dd120": dd, "rsi": round(rsi(c), 1), "score": score, "flags": flags,
            "spark": [round(x, 2) for x in c[-n:]], "spark200": [round(x, 2) for x in e200[-n:]]}


def sector_stocks(data, daily, etf, universe=40, top=15):
    """The `universe` biggest holdings of the sector, scored, best `top` first."""
    h = load_holdings(data, etf)
    eb = daily.bars(etf)["c"]
    e5, e20, e60 = pct_change(eb, 5), pct_change(eb, 20), pct_change(eb, 60)
    universe = max(5, min(int(universe), 80))
    top = max(1, min(int(top), 40))
    rows, errors, weight_seen = [], [], 0.0
    for x in h["holdings"][:universe]:
        try:
            s = score_stock(daily.bars(x["ticker"]))
        except AppError as e:
            errors.append({"symbol": x["ticker"], "error": str(e)})
            continue
        if s is None:
            errors.append({"symbol": x["ticker"], "error": "less than 210 daily bars (too young for a 200 EMA)"})
            continue
        weight_seen += x["weight"]
        rel5, rel20, rel60 = s["ret5"] - e5, s["ret20"] - e20, s["ret60"] - e60
        accel = pace(rel5, 5) - pace(rel20, 20)
        s.update(rel5=rel5, rel20=rel20, rel60=rel60, accel=accel,
                 winner=rel5 > 0 and rel20 > 0 and accel > 0 and s["ret5"] > 0)
        rows.append(dict(s, ticker=x["ticker"], name=x["name"], weight=x["weight"]))
    winners = sorted((r for r in rows if r["winner"]), key=lambda r: -r["accel"])[:top]
    picks = []
    for r in rows:
        if r.get("mine"):
            e = {k: v for k, v in r.items() if k not in ("spark", "spark200", "flags", "setup")}
            e["etf"] = etf
            picks.append(e)
    picks = sorted(picks, key=lambda r: (-r["mine"]["score"], abs(r["dist200"])))[:10]
    longs = []
    for r in rows:
        if r.get("setup"):
            e = {k: v for k, v in r.items() if k not in ("spark", "spark200", "flags")}
            e["etf"] = etf
            longs.append(e)
    longs = sorted(longs, key=lambda r: (-r["setup"]["score"], abs(r["dist200"])))[:10]
    for r in rows:
        r.pop("setup", None)
        r.pop("mine", None)
    wsum = sum(r["weight"] for r in rows) or 1.0
    breadth = {"n": len(rows),
               "pct50": sum(1 for r in rows if r["dist50"] > 0) / len(rows) if rows else None,
               "pct200": sum(1 for r in rows if r["dist200"] > 0) / len(rows) if rows else None,
               "w50": sum(r["weight"] for r in rows if r["dist50"] > 0) / wsum,
               "w200": sum(r["weight"] for r in rows if r["dist200"] > 0) / wsum,
               "beat_etf5": sum(1 for r in rows if r["rel5"] > 0) / len(rows) if rows else None}
    rows.sort(key=lambda r: (-r["score"], abs(r["dist200"]), -r["weight"]))   # same score: closer to the 200 first
    return {"etf": etf, "name": NAMES[etf], "holdings_asof": h["asof"], "holdings_total": len(h["holdings"]),
            "universe": universe, "scored": len(rows), "weight_covered": round(weight_seen, 1),
            "stocks": rows[:top], "winners": winners, "longs": longs, "picks": picks, "breadth": breadth,
            "etf_ret": {"ret5": e5, "ret20": e20, "ret60": e60}, "errors": errors,
            "note": "Eigene Punkte-Regel, kein Industriestandard. Sie ordnet, was man sich ansehen kann, "
                    "und sagt nicht, dass es steigt. Kein Finanzrat."}


# ---------------------------------------------------------------- does the rule work? a test over years

def rotation_backtest(daily, risk_usd=50.0, account=10000.0, max_pos=2, min_signal="stark", cost_bps=5.0):
    """The ETF rule above, replayed day by day on daily closes (so stops are checked on closes only:
    a gap through a stop costs more than shown). Each day uses only data up to that day.
    Entry at that day's close when the ETF newly shows the signal, at most max_pos positions, same ETF
    not twice. Exits as in trade_plan. Costs: cost_bps on each side. R = profit / initial risk."""
    bench = daily.bars(BENCH)
    series = {}
    for etf, _ in SECTORS:
        try:
            b = daily.bars(etf)
        except AppError:
            continue
        series[etf] = b
    if not series:
        raise AppError("no sector data")
    spy_pos = {d: i for i, d in enumerate(bench["dates"])}
    e200 = {k: ema_series(b["c"], 200) for k, b in series.items()}
    pos_of = {k: {d: i for i, d in enumerate(b["dates"])} for k, b in series.items()}
    dates = [d for d in bench["dates"]]
    ok_signals = ("stark",) if min_signal == "stark" else ("stark", "mittel")
    open_pos, trades, equity, eq_dates = {}, [], [account], [dates[0]]
    start = 250
    pnl_total = 0.0
    spy_c = bench["c"]

    def state(k, i):
        b = series[k]
        c = b["c"][:i + 1]
        if len(c) < 210 or not e200[k][i]:
            return None
        j = spy_pos[b["dates"][i]]
        sc = spy_c[:j + 1]
        if len(sc) < 61:
            return None
        rel = lambda n: (c[-1] / c[-1 - n] - 1) - (sc[-1] / sc[-1 - n] - 1)
        r5, r20, r60 = rel(5), rel(20), rel(60)
        tail = rrg({"dates": b["dates"][:i + 1], "c": c}, {"dates": bench["dates"][:j + 1], "c": sc})
        if not tail:
            return None
        st = {"close": c[-1], "rel20": r20, "pace5": pace(r5, 5), "dist200": c[-1] / e200[k][i] - 1,
              "rsi": rsi(c), "vol14": vol14(c), "rrg": {"quadrant": quadrant(*tail[-1])},
              "ema9": ema_series(c[-40:], 9)[-1]}
        st["accel"] = st["pace5"] - pace(r20, 20)
        return st

    for t in range(start, len(dates)):
        d = dates[t]
        for k in list(open_pos):
            p, b = open_pos[k], series[k]
            i = pos_of[k].get(d)
            if i is None:
                continue
            c = b["c"][i]
            p["days"] += 1
            p["high"] = max(p["high"], c)
            if p["high"] >= p["e"] + p["risk"]:
                p["be"] = True
            stop = max(p["stop0"], p["high"] - p["risk"], p["e"] if p["be"] else 0)
            R = lambda px: (px - p["e"]) / p["risk"]
            why = None
            if c <= stop:
                why = "stop" if stop <= p["stop0"] else ("breakeven" if p["be"] and stop <= p["e"] else "trail")
            elif not p["half"] and c >= p["e"] + 2 * p["risk"]:
                p["half"], p["half_R"] = True, R(c)
            if why is None:
                st = state(k, i)
                if st and st["accel"] < 0 and st["pace5"] < 0 and p["days"] >= 3:
                    why = "tempo dreht"
                elif p["days"] >= 20 and not p["be"]:
                    why = "zeit"
            if why:
                rest = R(c)
                tot = (0.5 * p["half_R"] + 0.5 * rest) if p["half"] else rest
                tot -= 2 * cost_bps / 10000.0 * p["e"] / p["risk"]
                trades.append({"etf": k, "in": p["in"], "out": d, "days": p["days"], "entry": round(p["e"], 2),
                               "exit": round(c, 2), "why": why, "R": round(tot, 2)})
                pnl_total += tot * risk_usd
                del open_pos[k]
        cands = []
        if len(open_pos) < max_pos:
            for k in series:
                i = pos_of[k].get(d)
                if k in open_pos or i is None or d not in spy_pos:
                    continue
                st = state(k, i)
                if not st:
                    continue
                g = etf_signal(st, risk_usd)
                if g["signal"] in ok_signals:
                    cands.append((-st["accel"], k, i, g["plan"]))
        for _, k, i, plan in sorted(cands)[:max(0, max_pos - len(open_pos))]:
            open_pos[k] = {"e": plan["entry"], "risk": plan["risk_per_share"], "stop0": plan["stop"], "high": plan["entry"],
                           "be": False, "half": False, "half_R": 0.0, "days": 0, "in": d}
        mark = 0.0
        for k, p in open_pos.items():
            i = pos_of[k].get(d)
            if i is not None:
                mark += (series[k]["c"][i] - p["e"]) / p["risk"] * risk_usd
        equity.append(round(account + pnl_total + mark, 2))
        eq_dates.append(d)
    for k, p in list(open_pos.items()):       # still open at the end: marked, not counted as closed trades
        pass
    Rs = [x["R"] for x in trades]
    wins = [r for r in Rs if r > 0]
    peak, dd = equity[0], 0.0
    for v in equity:
        peak = max(peak, v)
        dd = max(dd, peak - v)
    i0 = spy_pos[dates[start]]
    spy_ret = spy_c[-1] / spy_c[i0] - 1
    return {"from": dates[start], "to": dates[-1], "trades": trades, "equity": equity, "dates": eq_dates,
            "summary": {"count": len(trades), "win_rate": len(wins) / len(Rs) if Rs else None,
                        "avg_R": sum(Rs) / len(Rs) if Rs else None, "net": round(pnl_total, 2),
                        "return": pnl_total / account, "max_drawdown": round(dd, 2),
                        "open_now": list(open_pos), "spy_return": spy_ret,
                        "exits": {w: sum(1 for x in trades if x["why"] == w) for w in
                                  ("stop", "breakeven", "trail", "tempo dreht", "zeit")}},
            "params": {"risk_usd": risk_usd, "account": account, "max_pos": max_pos, "min_signal": min_signal,
                       "cost_bps": cost_bps},
            "note": "Tägliche Schlusskurse: Stops werden nur zum Schluss geprüft, Gaps kosten real mehr. "
                    "Die Regel wurde nicht an diesen Daten optimiert, aber ein Test ist kein Beweis."}
