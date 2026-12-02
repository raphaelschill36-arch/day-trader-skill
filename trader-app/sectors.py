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


def pct_change(values, n):
    return values[-1] / values[-1 - n] - 1 if len(values) > n and values[-1 - n] else None


# ---------------------------------------------------------------- data

class Daily(object):
    """Daily bars per symbol, from Yahoo (cached on disk) or from an offline folder
    holding <SYM>-2y1d.json(.gz)."""

    def __init__(self, data, ttl=900, pause=PAUSE):
        self.offline, self.cache_dir, self.ttl, self.pause = data.offline, data.cache_dir, ttl, pause
        self.mem = {}

    def _text(self, sym):
        if self.offline:
            for name in ("%s-2y1d.json" % sym, "%s-2y1d.json.gz" % sym):
                path = os.path.join(self.offline, name)
                if os.path.exists(path):
                    opener = gzip.open if name.endswith(".gz") else open
                    with opener(path, "rt", encoding="utf-8") as fh:
                        return fh.read()
            raise AppError("no %s-2y1d.json in %s" % (sym, self.offline))
        hit = self.mem.get(sym)
        if hit and time.time() - hit[0] < self.ttl:
            return hit[1]
        path = os.path.join(self.cache_dir, "%s-2y1d.json.gz" % sym) if self.cache_dir else None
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
                url = "https://%s.finance.yahoo.com/v8/finance/chart/%s?range=2y&interval=1d" % (
                    host, sym.replace(".", "-"))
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

    def bars(self, sym):
        """{'dates': [...], 'c': [...]} oldest first, no gaps in the series (None closes dropped)."""
        try:
            res = json.loads(self._text(sym))["chart"]["result"][0]
            stamps = res["timestamp"]
            closes = res["indicators"]["quote"][0]["close"]
        except (KeyError, IndexError, TypeError, ValueError):
            raise AppError("no daily chart for %s" % sym)
        dates, c = [], []
        for ts, x in zip(stamps, closes):
            if x is None:
                continue
            d = datetime.datetime.utcfromtimestamp(ts).date().isoformat()
            if dates and dates[-1] == d:
                c[-1] = x       # a live tick on the same day replaces the earlier value
            else:
                dates.append(d)
                c.append(float(x))
        if len(c) < 60:
            raise AppError("only %d daily bars for %s" % (len(c), sym))
        return {"dates": dates, "c": c}


# ---------------------------------------------------------------- the sector overview

def weekly(b):
    """{iso week: (date, close)} using each week's last bar."""
    out = {}
    for d, c in zip(b["dates"], b["c"]):
        y, w, _ = datetime.date.fromisoformat(d).isocalendar()
        out[(y, w)] = (d, c)
    return out


def rrg(sector, bench, n=10, m=5, tail=5):
    """Simplified relative rotation: RS = sector / benchmark on weekly closes.
    ratio = 100 * RS / average(RS, n weeks); momentum = 100 * ratio / average(ratio, m weeks).
    Returns [(ratio, momentum), ...] for the last `tail` weeks, or None."""
    ws, wb = weekly(sector), weekly(bench)
    keys = sorted(k for k in ws if k in wb)
    rs = [ws[k][1] / wb[k][1] for k in keys]
    if len(rs) < n + m + tail:
        return None
    ratio = [100.0 * rs[i] / (sum(rs[i - n + 1:i + 1]) / n) for i in range(n - 1, len(rs))]
    mom = [100.0 * ratio[i] / (sum(ratio[i - m + 1:i + 1]) / m) for i in range(m - 1, len(ratio))]
    ratio = ratio[m - 1:]
    return [(round(r, 2), round(x, 2)) for r, x in zip(ratio[-tail:], mom[-tail:])]


def quadrant(r, m):
    return ("Leading" if m >= 100 else "Weakening") if r >= 100 else ("Improving" if m >= 100 else "Lagging")


def ytd_return(b):
    year = b["dates"][-1][:4]
    prev = [x for d, x in zip(b["dates"], b["c"]) if d[:4] < year]
    return b["c"][-1] / prev[-1] - 1 if prev else None


def chart_state(b):
    c = b["c"]
    e200, e50 = ema_series(c, 200)[-1], ema_series(c, 50)[-1]
    return {
        "close": round(c[-1], 2), "date": b["dates"][-1],
        "ret1d": pct_change(c, 1), "ret5": pct_change(c, 5), "ret20": pct_change(c, 20), "ret60": pct_change(c, 60),
        "ret120": pct_change(c, 120), "retytd": ytd_return(b), "ret250": pct_change(c, 250),
        "dist200": c[-1] / e200 - 1 if e200 else None, "dist50": c[-1] / e50 - 1 if e50 else None,
        "rsi": round(rsi(c), 1) if rsi(c) is not None else None,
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


def overview(daily):
    bench = daily.bars(BENCH)
    spy0 = chart_state(bench)
    rows, errors = [], []
    for etf, name in SECTORS:
        try:
            b = daily.bars(etf)
        except AppError as e:
            errors.append({"symbol": etf, "error": str(e)})
            continue
        st = chart_state(b)
        tail = rrg(b, bench)
        for k, sk in (("rel5", "ret5"), ("rel20", "ret20"), ("rel60", "ret60")):
            st[k] = st[sk] - spy0[sk] if st[sk] is not None and spy0[sk] is not None else None
        st["tendency"] = tendency(st["rel5"], st["rel20"], st["rel60"])
        st["pace5"], st["pace20"], st["pace60"] = (pace(st[k], d) for k, d in (("rel5", 5), ("rel20", 20), ("rel60", 60)))
        st["accel"] = None if st["pace5"] is None or st["pace20"] is None else st["pace5"] - st["pace20"]
        st["momentum"] = momentum_trend(st["pace5"], st["pace20"], st["pace60"])
        st.update(etf=etf, name=name, near200=st["dist200"] is not None and abs(st["dist200"]) <= 0.03,
                  rrg=tail and {"tail": tail, "ratio": tail[-1][0], "mom": tail[-1][1],
                                "quadrant": quadrant(*tail[-1])})
        rows.append(st)
    spy = chart_state(bench)
    return {"asof": bench["dates"][-1], "benchmark": dict(spy, etf=BENCH), "sectors": rows, "errors": errors,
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
    return {"close": round(price, 2), "date": b["dates"][-1], "dist200": dist, "ret5": r5, "ret20": pct_change(c, 20),
            "ret60": pct_change(c, 60), "bounce30": bounce, "dd120": dd, "rsi": round(rsi(c), 1), "score": score, "flags": flags,
            "spark": [round(x, 2) for x in c[-n:]], "spark200": [round(x, 2) for x in e200[-n:]]}


def sector_stocks(data, daily, etf, universe=40, top=15):
    """The `universe` biggest holdings of the sector, scored, best `top` first."""
    h = load_holdings(data, etf)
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
        rows.append(dict(s, ticker=x["ticker"], name=x["name"], weight=x["weight"]))
    rows.sort(key=lambda r: (-r["score"], abs(r["dist200"]), -r["weight"]))   # same score: closer to the 200 first
    return {"etf": etf, "name": NAMES[etf], "holdings_asof": h["asof"], "holdings_total": len(h["holdings"]),
            "universe": universe, "scored": len(rows), "weight_covered": round(weight_seen, 1),
            "stocks": rows[:top], "errors": errors,
            "note": "Eigene Punkte-Regel, kein Industriestandard. Sie ordnet, was man sich ansehen kann, "
                    "und sagt nicht, dass es steigt. Kein Finanzrat."}
