"""Sector momentum for the Gezeiten app. Standard library only, Python 3.8+.

What it answers: which sector ETF has the better momentum against the S&P 500, where the money is going
(relative strength, pace, money flow, breadth, offensive against defensive sectors), what the VIX says about
how far the market can move tomorrow, and which stocks inside the strong ETFs beat their ETF.

Data: Yahoo daily candles (v8 chart) for the eleven Select Sector SPDR ETFs, SPY and the VIX, and State
Street's daily holdings file for the stocks. Everything is read-only: nothing here trades. Facts, no advice.
"""

import datetime
import gzip
import importlib.util
import io
import json
import math
import os
import re
import statistics
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def _load_tool(folder, name):
    path = os.path.join(ROOT, folder, name + ".py")
    spec = importlib.util.spec_from_file_location("gezeiten_" + name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


tm = _load_tool("trader-timemachine", "timemachine")      # the pack's own Yahoo helpers (_get, HOSTS, BACKOFF, UA)


class AppError(Exception):
    """A plain message for the user."""


class Source(object):
    """Where data comes from: an offline folder with <SYM>-<range>1d.json(.gz) files, or Yahoo with a disk cache."""

    def __init__(self, offline=None, cache_dir=None):
        self.offline, self.cache_dir = offline, cache_dir


SECTORS = [
    ("XLB", "Rohstoffe"), ("XLC", "Kommunikation"), ("XLE", "Energie"), ("XLF", "Finanzen"),
    ("XLI", "Industrie"), ("XLK", "Technologie"), ("XLP", "Basiskonsum"), ("XLRE", "Immobilien"),
    ("XLU", "Versorger"), ("XLV", "Gesundheit"), ("XLY", "Zyklischer Konsum"),
]
NAMES = dict(SECTORS)
BENCH = "SPY"
VIX = "^VIX"
OFFENSIVE = ("XLK", "XLY", "XLC", "XLF", "XLI", "XLB", "XLE")
DEFENSIVE = ("XLP", "XLU", "XLV", "XLRE")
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
    """Wilder RSI of the last bar."""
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


def pct_change(values, n):
    return values[-1] / values[-1 - n] - 1 if len(values) > n and values[-1 - n] else None


def atr(b, n=14, end=None):
    """Average true range over the n bars ending at index `end` (default: the last bar)."""
    end = len(b["c"]) - 1 if end is None else end
    tr = []
    for i in range(max(1, end - n + 1), end + 1):
        tr.append(max(b["h"][i] - b["l"][i], abs(b["h"][i] - b["c"][i - 1]), abs(b["l"][i] - b["c"][i - 1])))
    return sum(tr) / len(tr) if tr else 0.0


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


# ---------------------------------------------------------------- data

class Daily(object):
    """Daily bars per symbol, from Yahoo (cached on disk) or from an offline folder
    holding <SYM>-2y1d.json(.gz)."""

    def __init__(self, source, ttl=900, pause=PAUSE, rng="2y"):
        self.offline, self.cache_dir, self.ttl, self.pause, self.rng = source.offline, source.cache_dir, ttl, pause, rng
        self.mem = {}

    def _text(self, sym):
        safe = sym.replace("^", "_")
        if self.offline:
            for name in ("%s-%s1d.json" % (safe, self.rng), "%s-%s1d.json.gz" % (safe, self.rng)):
                path = os.path.join(self.offline, name)
                if os.path.exists(path):
                    opener = gzip.open if name.endswith(".gz") else open
                    with opener(path, "rt", encoding="utf-8") as fh:
                        return fh.read()
            raise AppError("no %s-%s1d.json in %s" % (safe, self.rng, self.offline))
        hit = self.mem.get(sym)
        if hit and time.time() - hit[0] < self.ttl:
            return hit[1]
        path = os.path.join(self.cache_dir, "%s-%s1d.json.gz" % (safe, self.rng)) if self.cache_dir else None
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
                    host, urllib.parse.quote(sym.replace(".", "-"), safe=""), self.rng)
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


# ---------------------------------------------------------------- the sector ETFs against the S&P 500

def ytd_return(b):
    year = b["dates"][-1][:4]
    prev = [x for d, x in zip(b["dates"], b["c"]) if d[:4] < year]
    return b["c"][-1] / prev[-1] - 1 if prev else None


def rs_state(sector, bench):
    """The relative strength line (sector close / S&P 500 close, matched by date) and what it is doing."""
    pos = {d: i for i, d in enumerate(bench["dates"])}
    idx = [(i, pos[d]) for i, d in enumerate(sector["dates"]) if d in pos]
    rs = [sector["c"][i] / bench["c"][j] for i, j in idx]
    if len(rs) < 80:
        return None
    e21 = ema_series(rs, 21)[-1]
    return {"dist21": rs[-1] / e21 - 1, "chg5": rs[-1] / rs[-6] - 1, "chg20": rs[-1] / rs[-21] - 1}


def flow_state(b):
    """Money flow facts of one ETF: Chaikin Money Flow now and ten bars ago, and the volume rise (5 against 50 days)."""
    end = len(b["c"]) - 1
    return {"cmf": cmf(b, end), "cmf10": cmf(b, end - 10), "vol_ratio": volume_ratio(b)}


def chart_state(b):
    c = b["c"]
    e200, e50 = ema_series(c, 200)[-1], ema_series(c, 50)[-1]
    return {
        "close": round(c[-1], 2), "date": b["dates"][-1],
        "ret1d": pct_change(c, 1), "ret5": pct_change(c, 5), "ret10": pct_change(c, 10), "ret20": pct_change(c, 20),
        "ret60": pct_change(c, 60), "ret120": pct_change(c, 120), "retytd": ytd_return(b), "ret250": pct_change(c, 250),
        "dist200": c[-1] / e200 - 1 if e200 else None, "dist50": c[-1] / e50 - 1 if e50 else None,
        "rsi": round(rsi(c), 1) if rsi(c) is not None else None, "flow": flow_state(b),
    }


def pace(ret, days):
    """Average change per trading day over the window, in percentage points."""
    return None if ret is None else 100.0 * ret / days


ROT_WINDOWS = (3, 5, 10)         # trading days: three days, one week, two weeks


def aligned_returns(sector, bench, n, back=0):
    """Return of the sector and of the benchmark over n trading days that END `back` days before the last bar.
    Both are read at the same dates. None when a date is missing."""
    pos = {d: i for i, d in enumerate(bench["dates"])}
    i1, i0 = len(sector["dates"]) - 1 - back, len(sector["dates"]) - 1 - back - n
    if i0 < 0:
        return None
    j1, j0 = pos.get(sector["dates"][i1]), pos.get(sector["dates"][i0])
    if j1 is None or j0 is None:
        return None
    return sector["c"][i1] / sector["c"][i0] - 1, bench["c"][j1] / bench["c"][j0] - 1


def gap_state(b, look=30, min_atr=0.5):
    """Price gaps in the last `look` bars: the day's whole range lies above the day before's high (gap up) or below
    its low (gap down), by at least `min_atr` ATR. The gap zone runs from the old high to the new low (up) or from the
    new high to the old low (down). status: "open" (price has not come back into the zone), "partial" (it came back in
    but not all the way), "closed" (it came back all the way to the old high / low). Newest gap first."""
    n = len(b["c"])
    a = atr(b)
    out = []
    if n < 3 or not a:
        return out
    for i in range(max(1, n - look), n):
        if b["l"][i] > b["h"][i - 1]:
            kind, lo, hi = "up", b["h"][i - 1], b["l"][i]
        elif b["h"][i] < b["l"][i - 1]:
            kind, lo, hi = "down", b["h"][i], b["l"][i - 1]
        else:
            continue
        if hi - lo < min_atr * a:
            continue
        status, closed = "open", None
        for j in range(i + 1, n):
            if kind == "up":
                if b["l"][j] <= lo:
                    status, closed = "closed", b["dates"][j]
                    break
                if b["l"][j] < hi:
                    status = "partial"
            else:
                if b["h"][j] >= hi:
                    status, closed = "closed", b["dates"][j]
                    break
                if b["h"][j] > lo:
                    status = "partial"
        out.append({"type": kind, "date": b["dates"][i], "lo": lo, "hi": hi, "size_pct": (hi - lo) / b["c"][i - 1], "size_atr": (hi - lo) / a,
                    "days": n - 1 - i, "status": status, "closed": closed})
    out.reverse()
    return out


def candles_of(b, k=40):
    """The last k bars with the 50 and 200 EMA, for a small candle chart."""
    e50, e200 = ema_series(b["c"], 50), ema_series(b["c"], 200)
    o = b.get("o") or b["c"]
    return [{"d": b["dates"][i], "o": o[i], "h": b["h"][i], "l": b["l"][i], "c": b["c"][i], "e50": e50[i], "e200": e200[i]} for i in range(max(0, len(b["c"]) - k), len(b["c"]))]


def turn_state(b, bench, look=15):
    """The turning point: the lowest low of the last `look` bars, if the price fell clearly into it (at least
    2.5 ATR from the 20-bar high before it) and has turned up since. Reports how far it has bounced (in percent and in
    ATR), whether volume came back (up-day volume against down-day volume since the low, and the last three days
    against the 20 before them) and whether the sector beat the index since the low.
    status: "turn" (bounce of at least 1 ATR, more volume on up days than on down days, ahead of the index), "first" (bounce of at least 1 ATR only),
    None otherwise. stage: "early" (up to 2.5 ATR over the low), "running" (up to 5), "late" (more): late means the move
    is already largely made."""
    n = len(b["c"])
    if n < look + 25:
        return None
    a = atr(b)
    if not a:
        return None
    li = min(range(n - look, n), key=lambda i: b["l"][i])
    if li >= n - 1:
        return {"status": None, "reason": "am Tief"}
    drop = max(b["h"][max(0, li - 20):li + 1]) - b["l"][li]
    if drop < 2.5 * a:
        return {"status": None, "reason": "kein klarer Rücksetzer"}
    last, low = b["c"][-1], b["l"][li]
    bounce = last - low
    up_v = sum(b["v"][i] or 0 for i in range(li + 1, n) if b["c"][i] > b["c"][i - 1])
    dn_v = sum(b["v"][i] or 0 for i in range(li + 1, n) if b["c"][i] < b["c"][i - 1])
    rec, base = [x for x in b["v"][-3:] if x], [x for x in b["v"][-23:-3] if x]
    ratio = (sum(rec) / len(rec)) / (sum(base) / len(base)) if rec and len(base) >= 10 else None
    updown = up_v / dn_v if dn_v else (None if not up_v else 9.9)
    vol_ok = updown is not None and updown >= 1.15
    pos = {d: i for i, d in enumerate(bench["dates"])}
    j = pos.get(b["dates"][li])
    rel = None if j is None else (last / b["c"][li]) / (bench["c"][-1] / bench["c"][j]) - 1
    ahead = rel is not None and rel > 0
    stage = "early" if bounce <= 2.5 * a else "running" if bounce <= 5 * a else "late"
    status = None
    if bounce >= a:
        status = "turn" if vol_ok and ahead else "first"
    return {"status": status, "stage": stage, "level": low, "date": b["dates"][li], "days": n - 1 - li, "drop_atr": drop / a,
            "bounce_pct": last / low - 1, "bounce_atr": bounce / a, "vol_ratio": ratio, "updown": updown, "vol_ok": vol_ok,
            "rel_since": rel, "stop_pct": 1 - low / last}


def rotation_state(sector, bench):
    """Where the money moved over the last days, measured against the S&P 500, for 3, 5 and 10 trading days:
    now = the sector's return minus the index's over the last n days, prev = the same over the n days before
    (so the two windows do not overlap), delta = now - prev (the change of leadership), and the money flow
    (Chaikin, over at least 5 days) and the volume rise of the sector minus the index. Also the last 12
    daily returns minus the index's, for the day-by-day table."""
    out = {}
    end_s, end_b = len(sector["c"]) - 1, len(bench["c"]) - 1
    for n in ROT_WINDOWS:
        now, prev = aligned_returns(sector, bench, n), aligned_returns(sector, bench, n, back=n)
        if now is None or prev is None:
            out[str(n)] = None
            continue
        k = max(n, 5)
        cs, cb = cmf(sector, end_s, k), cmf(bench, end_b, k)
        vs, vb = volume_window(sector, n), volume_window(bench, n)
        out[str(n)] = {"ret": now[0], "now": now[0] - now[1], "prev": prev[0] - prev[1], "delta": (now[0] - now[1]) - (prev[0] - prev[1]),
                       "cmf_rel": None if cs is None or cb is None else cs - cb, "vol_rel": None if not vs or not vb else vs / vb}
    pos = {d: i for i, d in enumerate(bench["dates"])}
    daily = []
    for i in range(len(sector["dates"]) - 12, len(sector["dates"])):
        d = sector["dates"][i]
        j = pos.get(d)
        if i < 1 or j is None or j < 1:
            continue
        r, rb = sector["c"][i] / sector["c"][i - 1] - 1, bench["c"][j] / bench["c"][j - 1] - 1
        daily.append({"date": d, "ret": r, "rel": r - rb})
    # the last 30 bars as candles, and the sector and the index side by side (both set to 100 at the first bar)
    pos = {d: i for i, d in enumerate(bench["dates"])}
    candles, line = [], []
    e50, e200 = ema_series(sector["c"], 50), ema_series(sector["c"], 200)
    for i in range(max(0, len(sector["dates"]) - 30), len(sector["dates"])):
        d = sector["dates"][i]
        j = pos.get(d)
        if j is None:
            continue
        candles.append({"d": d, "o": (sector.get("o") or sector["c"])[i], "h": sector["h"][i], "l": sector["l"][i], "c": sector["c"][i], "e50": e50[i], "e200": e200[i]})
        line.append((sector["c"][i], bench["c"][j]))
    rel = [{"d": c["d"], "etf": 100 * a / line[0][0], "spy": 100 * b / line[0][1]} for c, (a, b) in zip(candles, line)]
    # how far the price has run from its 50 and 200 EMA, in percent and in daily ranges (ATR)
    a, last = atr(sector), sector["c"][-1]
    ext = {"close": last, "atr": a, "ema50": e50[-1], "ema200": e200[-1]}
    for k, e in (("50", e50[-1]), ("200", e200[-1])):
        ext["dist" + k] = None if not e else last / e - 1
        ext["atr" + k] = None if not e or not a else (last - e) / a
    return {"windows": out, "daily": daily, "candles": candles, "rel": rel, "ext": ext, "turn": turn_state(sector, bench), "gaps": gap_state(sector)}


def volume_window(b, n):
    """Average volume of the last n days over the average of the 20 days before them (bars without volume left out)."""
    v = b["v"]
    recent = [x for x in v[-n:] if x]
    base = [x for x in v[-n - 20:-n] if x]
    if len(recent) < max(1, n - 1) or len(base) < 10:
        return None
    return (sum(recent) / len(recent)) / (sum(base) / len(base))


def momentum_points(st):
    """Five plain checks on one sector ETF (st = sector_row), all against the S&P 500 and all on the last days:
    ahead over 10, 5 and 3 trading days, last week better than the week before, and the money flow above the
    index's. 4 or 5 = 'stark', 3 = 'mittel', else 'schwach'."""
    w = (st.get("rot") or {}).get("windows") or {}
    r3, r5, r10 = w.get("3"), w.get("5"), w.get("10")
    checks = [
        ("2 Wochen (10 Tage) gegen den S&P 500 vorn", bool(r10 and r10["now"] > 0)),
        ("1 Woche (5 Tage) vorn", bool(r5 and r5["now"] > 0)),
        ("3 Tage vorn", bool(r3 and r3["now"] > 0)),
        ("Diese Woche besser als die Woche davor", bool(r5 and r5["delta"] > 0)),
        ("Geld fließt zu: Money Flow über dem des S&P 500", bool(r5 and r5["cmf_rel"] is not None and r5["cmf_rel"] > 0)),
    ]
    n = sum(1 for _, ok in checks if ok)
    return {"score": n, "label": "stark" if n >= 4 else "mittel" if n == 3 else "schwach",
            "checks": [{"check": t, "ok": ok} for t, ok in checks]}


def sector_row(etf, name, b, bench, spy0):
    """Everything the page knows about one sector ETF on the last bar of b, measured against the benchmark."""
    spy_flow = spy0["flow"]
    st = chart_state(b)
    for k, sk in (("rel5", "ret5"), ("rel10", "ret10"), ("rel20", "ret20"), ("rel60", "ret60"), ("rel120", "ret120")):
        st[k] = st[sk] - spy0[sk] if st[sk] is not None and spy0[sk] is not None else None
    st.update(etf=etf, name=name, rs=rs_state(b, bench), rot=rotation_state(b, bench))
    f = st["flow"]
    f["cmf_rel"] = None if f["cmf"] is None or spy_flow["cmf"] is None else f["cmf"] - spy_flow["cmf"]
    f["cmf_rel10"] = None if f["cmf10"] is None or spy_flow["cmf10"] is None else f["cmf10"] - spy_flow["cmf10"]
    f["vol_rel"] = None if not f["vol_ratio"] or not spy_flow["vol_ratio"] else f["vol_ratio"] / spy_flow["vol_ratio"]
    st["mom"] = momentum_points(st)
    return st


# ---------------------------------------------------------------- the market: S&P 500 and the VIX

def realized_vol(closes, n=20):
    """Annualised standard deviation of the last n daily log returns, in percent (the VIX's unit)."""
    r = [math.log(closes[i] / closes[i - 1]) for i in range(len(closes) - n, len(closes))]
    return statistics.stdev(r) * math.sqrt(252) * 100


def vix_level(v):
    return "ruhig" if v < 15 else "normal" if v < 20 else "nervös" if v < 30 else "Angst"


def market_state(bench, rows, vix=None):
    """The S&P 500 and the VIX in numbers, and whether the money sits in offensive or defensive sectors.
    The VIX is the volatility the options market expects for the next 30 days, in percent a year.
    Divided by 16 (the square root of 252 trading days) it is the typical move of one day; by the square root
    of 52 the typical week; by the square root of 12 the typical month (one standard deviation, about 68 %)."""
    c = bench["c"]
    spy = chart_state(bench)
    out = {"spy": {"close": spy["close"], "date": spy["date"], "ret5": spy["ret5"], "ret20": spy["ret20"], "ret60": spy["ret60"],
                   "dist200": spy["dist200"], "dist50": spy["dist50"]}, "vix": None}
    if vix:
        v = vix["c"]
        now = v[-1]
        out["vix"] = {
            "close": round(now, 2), "date": vix["dates"][-1], "chg1d": now - v[-2], "chg5": now - v[-6],
            "level": vix_level(now), "percentile": sum(1 for x in v if x <= now) / len(v), "years": len(v) / 252.0,
            "daily": now / 16.0, "weekly": now / math.sqrt(52), "monthly": now / math.sqrt(12),
            "avg20": sum(v[-20:]) / 20.0, "high1y": max(v[-252:]), "low1y": min(v[-252:]),
            "realized20": realized_vol(c), "spark": [round(x, 2) for x in v[-90:]]}
        out["vix"]["premium"] = now - out["vix"]["realized20"]
    off = [r for r in rows if r["etf"] in OFFENSIVE and r.get("rel20") is not None]
    dfn = [r for r in rows if r["etf"] in DEFENSIVE and r.get("rel20") is not None]
    if off and dfn:
        avg = lambda xs, k: sum(x[k] for x in xs) / len(xs)
        s20 = avg(off, "rel20") - avg(dfn, "rel20")
        out["risk"] = {"offensive20": avg(off, "rel20"), "defensive20": avg(dfn, "rel20"), "spread20": s20,
                       "spread5": avg(off, "rel5") - avg(dfn, "rel5"),
                       "label": "offensiv vorn" if s20 > 0.01 else "defensiv vorn" if s20 < -0.01 else "ausgeglichen"}
    return out


def overview(daily, vix_daily=None):
    bench = daily.bars(BENCH)
    spy0 = chart_state(bench)
    rows, errors = [], []
    for etf, name in SECTORS:
        try:
            b = daily.bars(etf)
        except AppError as e:
            errors.append({"symbol": etf, "error": str(e)})
            continue
        rows.append(sector_row(etf, name, b, bench, spy0))
    vix = None
    if vix_daily is not None:
        try:
            vix = vix_daily.bars(VIX)
        except AppError as e:
            errors.append({"symbol": VIX, "error": str(e)})
    return {"asof": bench["dates"][-1], "fetched": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
            "benchmark": dict(spy0, etf=BENCH), "sectors": rows, "market": dict(market_state(bench, rows, vix), turn=turn_state(bench, bench)), "errors": errors}


# ---------------------------------------------------------------- the stocks inside an ETF

def stock_row(b, etf_closes):
    """One holding against its ETF: relative performance, distance to the 50 and 200 EMA, RSI, ATR, the 10-day low
    and the 20-day high (the raw material for a stop and a target), and the last 60 closes. None when the stock
    has fewer than 210 daily bars (too young for a 200 EMA)."""
    c = b["c"]
    if len(c) < 210:
        return None
    price = c[-1]
    e200, e50 = ema_series(c, 200)[-1], ema_series(c, 50)[-1]
    a = atr(b)
    r5, r20, r60 = pct_change(c, 5), pct_change(c, 20), pct_change(c, 60)
    e5, e20, e60 = pct_change(etf_closes, 5), pct_change(etf_closes, 20), pct_change(etf_closes, 60)
    rel5, rel20, rel60 = r5 - e5, r20 - e20, r60 - e60
    return {"close": round(price, 2), "date": b["dates"][-1], "ret5": r5, "ret20": r20, "ret60": r60,
            "rel5": rel5, "rel20": rel20, "rel60": rel60, "accel": pace(rel5, 5) - pace(rel20, 20),
            "dist50": price / e50 - 1, "dist200": price / e200 - 1, "rsi": round(rsi(c), 1),
            "atr": round(a, 4), "atr_pct": a / price, "low10": round(min(b["l"][-10:]), 2), "high20": round(max(b["h"][-20:]), 2),
            "vol_ratio": volume_ratio(b), "spark": [round(x, 2) for x in c[-60:]], "gaps": gap_state(b)[:3],
            "candles": candles_of(b) if gap_state(b) else None}


def sector_stocks(source, daily, etf, universe=40):
    """The `universe` biggest holdings of the sector ETF, each against the ETF, best 1-month relative strength first."""
    h = load_holdings(source, etf)
    eb = daily.bars(etf)["c"]
    universe = max(5, min(int(universe), 80))
    rows, errors, covered = [], [], 0.0
    for x in h["holdings"][:universe]:
        try:
            s = stock_row(daily.bars(x["ticker"]), eb)
        except AppError as e:
            errors.append({"symbol": x["ticker"], "error": str(e)})
            continue
        if s is None:
            errors.append({"symbol": x["ticker"], "error": "less than 210 daily bars (too young for a 200 EMA)"})
            continue
        covered += x["weight"]
        rows.append(dict(s, ticker=x["ticker"], name=x["name"], weight=x["weight"]))
    rows.sort(key=lambda r: -r["rel20"])
    wsum = sum(r["weight"] for r in rows) or 1.0
    breadth = {"n": len(rows),
               "pct50": sum(1 for r in rows if r["dist50"] > 0) / len(rows) if rows else None,
               "pct200": sum(1 for r in rows if r["dist200"] > 0) / len(rows) if rows else None,
               "w50": sum(r["weight"] for r in rows if r["dist50"] > 0) / wsum,
               "w200": sum(r["weight"] for r in rows if r["dist200"] > 0) / wsum,
               "beat_etf20": sum(1 for r in rows if r["rel20"] > 0) / len(rows) if rows else None}
    return {"etf": etf, "name": NAMES[etf], "holdings_asof": h["asof"], "holdings_total": len(h["holdings"]), "universe": universe,
            "scored": len(rows), "weight_covered": round(covered, 1), "stocks": rows, "breadth": breadth,
            "etf_ret": {"ret5": pct_change(eb, 5), "ret20": pct_change(eb, 20), "ret60": pct_change(eb, 60)}, "errors": errors}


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


def load_holdings(source, etf, ttl=86400):
    if etf not in NAMES:
        raise AppError("unknown sector ETF %r" % etf)
    if source.offline:
        path = os.path.join(source.offline, "%s-holdings.xlsx" % etf)
        if not os.path.exists(path):
            raise AppError("no %s-holdings.xlsx in %s" % (etf, source.offline))
        with open(path, "rb") as fh:
            return parse_holdings(fh.read())
    path = os.path.join(source.cache_dir, "%s-holdings.xlsx" % etf) if source.cache_dir else None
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
        os.makedirs(source.cache_dir, exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(raw)
    return parsed


