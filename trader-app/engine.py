#!/usr/bin/env python3
"""Engine for the trader-app: backtests, parameter sweeps and a paper account.
Standard library only, Python 3.8+.

Data comes from the time machine's loader (Yahoo v8 chart, range=60d,
interval=5m), so a backtest sees the same full sessions the time machine does.

The backtest rule is the pack's opening-range breakout (orb):
  1. The opening range is the high and low of the first --or-minutes.
  2. The entry is the first 5-minute bar after the range that CLOSES beyond it
     (above for a long, below for a short; "both" takes whichever comes first),
     and only while that bar closes inside the entry window.
     fill "close" enters at that close (what trader-entry and the time machine
     use); fill "next_open" enters at the next bar's open (what a real market
     order placed after the close gets).
  3. The stop: or_mid (the range's midpoint), or_far (the far side of the
     range) or pct (a percent of the entry). The target is target_r times the
     risk. Prices round to the cent, the stop away from the entry.
  4. Then bar by bar: the stop is checked before the target, so a bar that
     touches both counts as the stop (the conservative call). With gap_fills on,
     a bar that OPENS through the stop fills at that open (worse), and one that
     opens through the target fills at that open (better), like real orders.
  5. Whatever is still open at --flat-by exits at that bar's close.
Costs: slippage in basis points goes against you on every market fill (the
entry, a stop, the flat-by exit; the target is a limit and gets none), plus a
commission per share with a minimum per order, on both sides.
Size: floor(risk_usd / risk per share), capped so the position fits the
account (no margin). R = net P&L / (qty x planned risk per share).

None of this is a prediction. A backtest on 60 days of one regime says what
the rule did, not what it will do, and the more parameters you try the more
the best one is luck. Paper trading is the only mode: nothing here can place
a real order.
"""

import datetime
import gzip
import importlib.util
import json
import math
import os
import statistics
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def _load_tool(folder, name):
    path = os.path.join(ROOT, folder, name + ".py")
    spec = importlib.util.spec_from_file_location("trader_app_" + name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


tm = _load_tool("trader-timemachine", "timemachine")

SESSION_BARS = tm.SESSION_BARS
OPEN_MIN = tm.OPEN_MIN
STOP_RULES = ("or_mid", "or_far", "pct", "bar")
SETUPS = ("orb", "vwap", "ema9", "vwap_ema", "vol_vwap")
EMA_N = 9
SIDES = ("long", "short", "both")
FILLS = ("close", "next_open")

DEFAULTS = {
    "symbols": ["TSLA"],
    "setup": "orb",
    "vol_mult": 2.0,
    "vol_lookback": 20,
    "vwap_cross": True,
    "side": "long",
    "or_minutes": 15,
    "stop_rule": "or_mid",
    "stop_pct": 1.0,
    "target_r": 1.0,
    "entry_until": "11:30",
    "flat_by": "15:55",
    "fill": "close",
    "gap_fills": True,
    "account": 10000.0,
    "risk_usd": 50.0,
    "slippage_bps": 2.0,
    "commission_per_share": 0.0,
    "commission_min": 0.0,
}

# the paper account's limits use trader-budget's config names
PAPER_LIMITS = {
    "budget": 10000.0,
    "max_loss_per_trade_usd": 50.0,
    "max_daily_loss_usd": 150.0,
    "max_trades_per_day": 3,
    "min_reward_risk": 1.0,
    "no_entries_before": "09:45",
    "no_entries_after": "15:30",
    "flat_by": "15:55",
    "allow_short": False,
    "slippage_bps": 2.0,
    "commission_per_share": 0.0,
    "commission_min": 0.0,
}


class AppError(Exception):
    """A plain message for the user."""


# ---------------------------------------------------------------- data

class Data(object):
    """Loads and caches 60 days of 5-minute bars per symbol.

    offline: a folder with <SYM>-60d5m.json(.gz) files, or None for Yahoo.
    cache_dir: where fetched charts are kept, ttl seconds before a refetch.
    now: a fixed New York time ("2026-10-19 10:50") or None for the clock."""

    def __init__(self, offline=None, cache_dir=None, ttl=120, now=None):
        self.offline = offline
        self.cache_dir = cache_dir
        self.ttl = ttl
        self.fixed_now = tm.parse_now(now) if now else None
        self.mem = {}

    def now_utc(self):
        return self.fixed_now or datetime.datetime.utcnow().replace(microsecond=0)

    def text(self, sym):
        sym = clean_symbol(sym)
        if self.offline:
            try:
                return tm.read_offline(self.offline, sym)
            except tm.TMError as e:
                raise AppError(str(e))
        hit = self.mem.get(sym)
        if hit and time.time() - hit[0] < self.ttl:
            return hit[1]
        path = os.path.join(self.cache_dir, "%s-60d5m.json.gz" % sym) if self.cache_dir else None
        if path and os.path.exists(path) and time.time() - os.path.getmtime(path) < self.ttl:
            with gzip.open(path, "rt", encoding="utf-8") as fh:
                txt = fh.read()
        else:
            try:
                txt = tm.fetch_chart(sym)
            except tm.TMError as e:
                raise AppError(str(e))
            if path:
                os.makedirs(self.cache_dir, exist_ok=True)
                with gzip.open(path, "wt", encoding="utf-8") as fh:
                    fh.write(txt)
        self.mem[sym] = (time.time(), txt)
        return txt

    def bars(self, sym):
        """(meta, bars oldest first, {date: {slot: bar}})."""
        sym = clean_symbol(sym)
        try:
            result = tm.chart_result(self.text(sym), sym)
        except tm.TMError as e:
            raise AppError(str(e))
        meta, bars, _ = tm.parse_bars(result, self.now_utc())
        if not bars:
            raise AppError("no complete 5-minute bars for %s in the data" % sym)
        return meta, bars, tm.split_sessions(bars)

    def sessions(self, sym):
        """Full sessions (78 bars), oldest first, as (date, [bar...])."""
        _, _, days = self.bars(sym)
        full, _ = tm.full_sessions(days, "9999-12-31")
        return full


def clean_symbol(sym):
    s = str(sym or "").strip().upper()
    if not s or len(s) > 10 or not all(c.isalnum() or c in ".-" for c in s) or not s[0].isalpha():
        raise AppError("not a ticker symbol: %r" % sym)
    return s


# ---------------------------------------------------------------- helpers

def clock_min(text, what):
    try:
        return tm.parse_clock(text, what)
    except tm.TMError as e:
        raise AppError(str(e))


def slot_closing_by(minutes):
    """The last bar index whose close is at or before the clock time."""
    return (minutes - OPEN_MIN) // 5 - 1


def bar_close_time(i):
    return tm.clock24(OPEN_MIN + 5 * (i + 1))


def cents(x):
    return round(x + 0.0, 2)


def commission(qty, p):
    c = qty * float(p["commission_per_share"])
    return max(c, float(p["commission_min"])) if qty else 0.0


def slip(price, bps, worse_up):
    """Move a market fill against you by bps."""
    d = price * bps / 10000.0
    return price + d if worse_up else price - d


def _num(p, key, lo, hi):
    try:
        x = float(p[key])
    except (TypeError, ValueError, KeyError):
        raise AppError("%s must be a number" % key)
    if math.isnan(x) or not lo <= x <= hi:
        raise AppError("%s must be between %s and %s" % (key, lo, hi))
    return x


def normalize_params(raw):
    p = dict(DEFAULTS)
    if raw and "symbols" in raw and not raw["symbols"]:
        raise AppError("give at least one ticker")
    p.update({k: v for k, v in (raw or {}).items() if v is not None and v != ""})
    syms = p["symbols"]
    if isinstance(syms, str):
        syms = [s for s in syms.replace(";", ",").replace(" ", ",").split(",") if s]
    syms = list(dict.fromkeys(clean_symbol(s) for s in syms))
    if not syms:
        raise AppError("give at least one ticker")
    if len(syms) > 40:
        raise AppError("40 tickers at most per backtest (one Yahoo request each)")
    p["symbols"] = syms
    if p["side"] not in SIDES:
        raise AppError("side must be long, short or both")
    if p["setup"] not in SETUPS:
        raise AppError("setup must be one of %s" % ", ".join(SETUPS))
    if p["stop_rule"] not in STOP_RULES:
        raise AppError("stop_rule must be or_mid, or_far, bar or pct")
    if p["fill"] not in FILLS:
        raise AppError("fill must be close or next_open")
    p["or_minutes"] = int(_num(p, "or_minutes", 5, 120))
    if p["or_minutes"] % 5:
        raise AppError("or_minutes must be a multiple of 5")
    p["stop_pct"] = _num(p, "stop_pct", 0.05, 20)
    p["target_r"] = _num(p, "target_r", 0.1, 20)
    p["account"] = _num(p, "account", 100, 1e9)
    p["risk_usd"] = _num(p, "risk_usd", 1, 1e7)
    p["slippage_bps"] = _num(p, "slippage_bps", 0, 500)
    p["commission_per_share"] = _num(p, "commission_per_share", 0, 10)
    p["commission_min"] = _num(p, "commission_min", 0, 1000)
    p["gap_fills"] = p["gap_fills"] in (True, "true", "1", 1, "on")
    p["vwap_cross"] = p["vwap_cross"] in (True, "true", "1", 1, "on")
    p["vol_mult"] = _num(p, "vol_mult", 0.5, 50)
    p["vol_lookback"] = int(_num(p, "vol_lookback", 3, 77))
    if p["setup"] == "vol_vwap":
        p["side"] = "long"          # the rule buys; it has no short side
    until = clock_min(p["entry_until"], "entry_until")
    flat = clock_min(p["flat_by"], "flat_by")
    first_close = OPEN_MIN + (p["or_minutes"] + 5 if p["setup"] == "orb" else 30)
    if (flat - OPEN_MIN) % 5 or (until - OPEN_MIN) % 5:
        raise AppError("entry_until and flat_by must be on the 5-minute grid")
    if not first_close <= until < flat <= tm.CLOSE_MIN:
        raise AppError("the times must run: range end < entry_until < flat_by <= 16:00")
    p["entry_until"] = tm.clock24(until)
    p["flat_by"] = tm.clock24(flat)
    return p


# ---------------------------------------------------------------- one session

def stop_for(rule, oh, ol, entry, long, stop_pct):
    if rule == "or_mid":
        return tm.cents_away((oh + ol) / 2.0, long)
    if rule in ("or_far", "bar"):
        return tm.cents_away(ol if long else oh, long)
    f = stop_pct / 100.0
    return tm.cents_away(entry * (1 - f) if long else entry * (1 + f), long)


def indicators(sessions):
    """{date: [15-minute bars with h, l, c, vwap, ema9, end]} for one symbol's full sessions.

    The 15-minute bars are three 5-minute bars each (26 per session). VWAP is the session's
    running sum of typical price x volume over volume, read at each 15-minute bar's end (it
    resets every day). The 9 EMA runs over the 15-minute closes and carries across days, like
    on a chart; the first session only warms it up and gives no signals."""
    out, ema, alpha = {}, None, 2.0 / (EMA_N + 1)
    for n, (d, D) in enumerate(sessions):
        pv = vol = 0.0
        vw = []
        for b in D:
            v = b["v"] or 0
            pv += (b["h"] + b["l"] + b["c"]) / 3.0 * v
            vol += v
            vw.append(pv / vol if vol else b["c"])
        bars = []
        for j in range(SESSION_BARS // 3):
            tri = D[3 * j:3 * j + 3]
            c = tri[-1]["c"]
            ema = c if ema is None else ema + alpha * (c - ema)
            bars.append({"h": max(x["h"] for x in tri), "l": min(x["l"] for x in tri), "c": c,
                         "vwap": vw[3 * j + 2], "ema": ema, "end": 3 * j + 2, "warm": n >= 1})
        out[d] = bars
    return out


def indicators5(sessions):
    """{date: [78 five-minute bars with vwap and ema9]}. Same VWAP as indicators(); the 9 EMA runs
    over the 5-minute closes and carries across days. The first session only warms it up."""
    out, ema, alpha = {}, None, 2.0 / (EMA_N + 1)
    for n, (d, D) in enumerate(sessions):
        pv = vol = 0.0
        bars = []
        for b in D:
            v = b["v"] or 0
            pv += (b["h"] + b["l"] + b["c"]) / 3.0 * v
            vol += v
            ema = b["c"] if ema is None else ema + alpha * (b["c"] - ema)
            bars.append({"vwap": pv / vol if vol else b["c"], "ema": ema, "warm": n >= 1})
        out[d] = bars
    return out


def build_ind(sessions, setup):
    if setup == "orb":
        return None
    return indicators5(sessions) if setup == "vol_vwap" else indicators(sessions)


def find_vol_signal(D, ind, p, last_entry):
    """First big-volume 5-minute candle that closes above VWAP (a fresh cross when vwap_cross is on).
    Big = volume at least vol_mult times the average of the previous vol_lookback candles of the day
    (at least 6). Returns the candle index or None."""
    for i in range(6, min(last_entry, SESSION_BARS - 1) + 1):
        if not ind[i]["warm"]:
            return None
        prior = [D[x]["v"] or 0 for x in range(max(0, i - p["vol_lookback"]), i)]
        avg = sum(prior) / len(prior)
        if avg <= 0 or (D[i]["v"] or 0) < p["vol_mult"] * avg:
            continue
        if D[i]["c"] <= ind[i]["vwap"]:
            continue
        if p["vwap_cross"] and D[i - 1]["c"] > ind[i - 1]["vwap"]:
            continue
        return i
    return None


def _above(b, setup, long):
    """Is the 15-minute bar's close on the long (or short) side of the indicator(s)?"""
    tests = []
    if setup in ("vwap", "vwap_ema"):
        tests.append(b["c"] > b["vwap"] if long else b["c"] < b["vwap"])
    if setup in ("ema9", "vwap_ema"):
        tests.append(b["c"] > b["ema"] if long else b["c"] < b["ema"])
    return all(tests)


def find_signal(bars, setup, side, last_entry):
    """First fresh cross: this 15-minute bar is on the side, the one before it was not.
    Returns (end slot, long, bar high, bar low) or None."""
    for j in range(1, len(bars)):
        b, prev = bars[j], bars[j - 1]
        if not b["warm"] or b["end"] > last_entry:
            continue
        for long in (True, False):
            if side == ("short" if long else "long"):
                continue
            if _above(b, setup, long) and not _above(prev, setup, long):
                return b["end"], long, b["h"], b["l"]
    return None


def run_session(sym, date, D, p, ind=None):
    """The rule on one full session -> a trade dict or None. ind: indicators() of the symbol,
    needed for every setup but orb."""
    last_entry = slot_closing_by(clock_min(p["entry_until"], "entry_until"))
    flat = slot_closing_by(clock_min(p["flat_by"], "flat_by"))
    k, long = None, None
    if p["setup"] == "orb":
        n = p["or_minutes"] // 5
        oh, ol = tm.opening_range(D, n)
        for i in range(n, min(last_entry, SESSION_BARS - 1) + 1):
            c = D[i]["c"]
            if p["side"] in ("long", "both") and c > oh:
                k, long = i, True
                break
            if p["side"] in ("short", "both") and c < ol:
                k, long = i, False
                break
    elif p["setup"] == "vol_vwap":
        k = find_vol_signal(D, ind[date], p, last_entry)
        if k is not None:
            long, oh, ol = True, D[k]["h"], D[k]["l"]
    else:
        sig = find_signal(ind[date], p["setup"], p["side"], last_entry)
        if sig:
            k, long, oh, ol = sig
    if k is None:
        return None
    if p["fill"] == "next_open":
        if k + 1 > flat:
            return None
        raw_entry, first = D[k + 1]["o"], k + 1
        entry_time = D[k + 1]["start"]
    else:
        raw_entry, first = D[k]["c"], k + 1
        entry_time = bar_close_time(k)
    plan_entry = cents(raw_entry)
    stop = stop_for(p["stop_rule"], oh, ol, plan_entry, long, p["stop_pct"])
    risk = (plan_entry - stop) if long else (stop - plan_entry)
    if risk <= 0.0049:
        return None
    ema_exit = p["setup"] == "vol_vwap"       # no target: out at the first candle that closes under the 9 EMA
    target = None if ema_exit else cents(plan_entry + p["target_r"] * risk if long else plan_entry - p["target_r"] * risk)
    fill_entry = slip(plan_entry, p["slippage_bps"], long)
    qty = int(p["risk_usd"] // risk)
    qty = min(qty, int(p["account"] // fill_entry))
    if qty < 1:
        return {"symbol": sym, "date": date, "skipped": "risk_usd %.2f buys no share at %.2f risk per share"
                % (p["risk_usd"], risk)}
    outcome, exit_px, exit_i = None, None, flat
    gap = p["gap_fills"]
    # with a next_open fill the entry bar itself can hit the stop or the target
    for i in range(first, flat + 1):
        b = D[i]
        o = b["o"]
        if long:
            if b["l"] <= stop:
                outcome = "stop"
                px = o if gap and o < stop and not (p["fill"] == "next_open" and i == k + 1) else stop
                exit_px = slip(px, p["slippage_bps"], False)
            elif target is not None and b["h"] >= target:
                outcome = "target"
                exit_px = o if gap and o > target and not (p["fill"] == "next_open" and i == k + 1) else target
            elif ema_exit and b["c"] < ind[date][i]["ema"]:
                outcome = "ema"
                exit_px = slip(b["c"], p["slippage_bps"], False)
        else:
            if b["h"] >= stop:
                outcome = "stop"
                px = o if gap and o > stop and not (p["fill"] == "next_open" and i == k + 1) else stop
                exit_px = slip(px, p["slippage_bps"], True)
            elif b["l"] <= target:
                outcome = "target"
                exit_px = o if gap and o < target and not (p["fill"] == "next_open" and i == k + 1) else target
        if outcome:
            exit_i = i
            break
    if outcome is None:
        outcome = "flat"
        exit_px = slip(D[flat]["c"], p["slippage_bps"], not long)
    gross_ps = (exit_px - fill_entry) if long else (fill_entry - exit_px)
    ideal_exit = {"stop": stop, "target": target}.get(outcome, D[exit_i]["c"] if outcome == "ema" else D[flat]["c"])
    ideal_ps = (ideal_exit - plan_entry) if long else (plan_entry - ideal_exit)
    fees = commission(qty, p) * 2
    gross = gross_ps * qty
    net = gross - fees
    return {
        "symbol": sym, "date": date, "side": "long" if long else "short",
        "or_high": cents(oh), "or_low": cents(ol),
        "entry_time": entry_time, "entry": plan_entry, "fill_entry": round(fill_entry, 4),
        "stop": stop, "target": target, "risk_per_share": round(risk, 2), "qty": qty,
        "exit_time": bar_close_time(exit_i) if outcome in ("flat", "ema") else D[exit_i]["start"],
        "exit": round(exit_px, 4), "outcome": outcome,
        "R_ideal": round(ideal_ps / risk, 3),
        "R": round(net / (qty * risk), 3),
        "gross": round(gross, 2), "costs": round(fees + (ideal_ps - gross_ps) * qty, 2),
        "net": round(net, 2),
    }


# ---------------------------------------------------------------- backtest

def max_drawdown(curve):
    peak, dd, dd_pct = None, 0.0, 0.0
    for x in curve:
        peak = x if peak is None or x > peak else peak
        if peak - x > dd:
            dd = peak - x
            dd_pct = (peak - x) / peak if peak > 0 else 0.0
    return dd, dd_pct


def summarize(trades, account):
    if not trades:
        return {"trades": 0}
    Rs = [t["R"] for t in trades]
    nets = [t["net"] for t in trades]
    wins = [x for x in nets if x > 0]
    losses = [x for x in nets if x <= 0]
    equity, curve = account, [account]
    for x in nets:
        equity += x
        curve.append(round(equity, 2))
    dd, dd_pct = max_drawdown(curve)
    streak = worst = 0
    for x in nets:
        streak = streak + 1 if x <= 0 else 0
        worst = max(worst, streak)
    sd = statistics.pstdev(Rs) if len(Rs) > 1 else 0.0
    gross_loss = -sum(losses)
    return {
        "trades": len(trades),
        "win_rate": round(len(wins) / len(trades), 4),
        "target": sum(1 for t in trades if t["outcome"] == "target"),
        "stop": sum(1 for t in trades if t["outcome"] == "stop"),
        "flat": sum(1 for t in trades if t["outcome"] == "flat"),
        "ema": sum(1 for t in trades if t["outcome"] == "ema"),
        "avg_R": round(statistics.mean(Rs), 3),
        "avg_R_ideal": round(statistics.mean(t["R_ideal"] for t in trades), 3),
        "median_R": round(statistics.median(Rs), 3),
        "net": round(sum(nets), 2),
        "costs": round(sum(t["costs"] for t in trades), 2),
        "expectancy_usd": round(statistics.mean(nets), 2),
        "profit_factor": round(sum(wins) / gross_loss, 2) if gross_loss > 0 else None,
        "max_drawdown_usd": round(dd, 2), "max_drawdown_pct": round(dd_pct, 4),
        "worst_losing_streak": worst,
        "best_R": max(Rs), "worst_R": min(Rs),
        "sqn": round(math.sqrt(len(Rs)) * statistics.mean(Rs) / sd, 2) if sd > 0 else None,
        "return_pct": round(sum(nets) / account, 4),
        "equity": curve,
    }


def r_histogram(trades, lo=-3.0, hi=5.0, width=0.5):
    n = int(round((hi - lo) / width))
    bins = [0] * n
    for t in trades:
        b = int(math.floor((min(max(t["R"], lo), hi - 1e-9) - lo) / width))
        bins[b] += 1
    return {"lo": lo, "hi": hi, "width": width, "bins": bins}


def backtest(data, raw_params):
    p = normalize_params(raw_params)
    trades, skipped, errors, coverage = [], [], [], {}
    for sym in p["symbols"]:
        try:
            sessions = data.sessions(sym)
        except AppError as e:
            errors.append({"symbol": sym, "error": str(e)})
            continue
        coverage[sym] = {"sessions": len(sessions),
                         "from": sessions[0][0] if sessions else None,
                         "to": sessions[-1][0] if sessions else None}
        ind = build_ind(sessions, p["setup"])
        for d, D in sessions:
            t = run_session(sym, d, D, p, ind)
            if t is None:
                continue
            (skipped if "skipped" in t else trades).append(t)
    trades.sort(key=lambda t: (t["date"], t["exit_time"], t["symbol"]))
    by_sym = {}
    for t in trades:
        by_sym.setdefault(t["symbol"], []).append(t)
    per_symbol = []
    for s in p["symbols"]:
        ts = by_sym.get(s, [])
        if ts:
            sm = summarize(ts, p["account"])
            sm.pop("equity")
            per_symbol.append(dict(sm, symbol=s))
    sessions_total = sum(c["sessions"] for c in coverage.values())
    summary = summarize(trades, p["account"])
    summary["sessions"] = sessions_total
    summary["trigger_rate"] = round(len(trades) / sessions_total, 4) if sessions_total else 0
    return {
        "params": p, "summary": summary, "per_symbol": per_symbol, "trades": trades,
        "histogram": r_histogram(trades), "coverage": coverage, "skipped": skipped, "errors": errors,
        "warnings": warnings_for(summary),
        "note": "What the rule did on these sessions, not what it will do. Not financial advice.",
    }


def warnings_for(s):
    w = []
    n = s.get("trades", 0)
    if n == 0:
        w.append("No trades: the rule never fired with these settings.")
        return w
    if n < 30:
        w.append("Only %d trades: too few to tell skill from luck (aim for 100+)." % n)
    if s.get("avg_R_ideal", 0) > 0 >= s.get("avg_R", 0):
        w.append("Positive before costs, negative after: the edge is smaller than the costs.")
    return w


def sweep(data, raw_params, target_rs=None, stop_rules=None):
    """Every combination of target_r x stop_rule on the same data."""
    target_rs = [float(x) for x in (target_rs or [0.5, 1, 1.5, 2, 3])]
    stop_rules = list(stop_rules or STOP_RULES)
    if len(target_rs) * len(stop_rules) > 60:
        raise AppError("60 combinations at most")
    for r in stop_rules:
        if r not in STOP_RULES:
            raise AppError("unknown stop rule %r" % r)
    base = normalize_params(raw_params)
    sessions = {}
    for sym in base["symbols"]:
        try:
            sessions[sym] = data.sessions(sym)
        except AppError:
            sessions[sym] = []
    inds = {sym: build_ind(ss, base["setup"]) for sym, ss in sessions.items()}
    cells = []
    for rule in stop_rules:
        for tr in target_rs:
            p = dict(base, stop_rule=rule, target_r=tr)
            ts = [t for sym in base["symbols"] for d, D in sessions[sym]
                  for t in [run_session(sym, d, D, p, inds[sym])] if t and "skipped" not in t]
            s = summarize(ts, base["account"])
            s.pop("equity", None)
            cells.append(dict(s, stop_rule=rule, target_r=tr))
    return {"params": base, "target_rs": target_rs, "stop_rules": stop_rules, "cells": cells,
            "note": ("You tried %d combinations. The best one looks better than it is: pick a rule for a "
                     "reason, then check it on data it has not seen." % len(cells))}


def compare(data, raw_params, setups=None):
    """The same settings, one run per setup, on the same data."""
    setups = list(setups or SETUPS)
    for x in setups:
        if x not in SETUPS:
            raise AppError("unknown setup %r" % x)
    rows, errors = [], []
    for st in setups:
        p = dict(raw_params or {}, setup=st)
        if st != "orb" and p.get("stop_rule") in (None, "", "or_mid", "or_far"):
            p["stop_rule"] = "bar"
        r = backtest(data, p)
        errors = errors or r["errors"]
        s = r["summary"]
        rows.append({"setup": st, "summary": {k: v for k, v in s.items() if k != "equity"},
                     "equity": s.get("equity", [r["params"]["account"]]), "params": r["params"]})
    return {"rows": rows, "errors": errors,
            "note": ("Same tickers, same days, same stop distance logic, target, costs and size. "
                     "Tied results on few trades mean nothing. Not financial advice.")}


# ---------------------------------------------------------------- time machine

def time_machine(data, plan, replays=10000, seed=19, until=None):
    raw = dict(plan)
    raw.setdefault("setup", "orb")
    raw.setdefault("interval", "5m")
    try:
        norm = tm.normalize_plan(raw, "app")
        sym = norm["symbol"]
        return tm.time_machine(data.text(sym), norm, data.now_utc(), replays=int(replays), seed=int(seed),
                               until=until or None, source="offline" if data.offline else "yahoo")
    except tm.TMError as e:
        raise AppError(str(e))


def day_bars(data, sym, date=None):
    meta, bars, days = data.bars(sym)
    date = date or bars[-1]["date"]
    D = days.get(date) or {}
    return {"symbol": clean_symbol(sym), "date": date, "dates": sorted(days),
            "bars": [dict(D[i], i=i) for i in sorted(D)], "price": meta.get("regularMarketPrice")}


# ---------------------------------------------------------------- paper account

class Paper(object):
    """A paper account kept in a JSON file. Bracket orders only: an entry
    (market or limit), a stop and a target, flat by a clock time. Fills come
    from the same 5-minute bars, walked from the order's time forward."""

    def __init__(self, path, data):
        self.path = path
        self.data = data

    # -- storage
    def load(self):
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as fh:
                doc = json.load(fh)
        else:
            doc = {}
        doc.setdefault("created_by", "trader-app")
        doc.setdefault("paper", True)
        doc.setdefault("limits", dict(PAPER_LIMITS))
        doc.setdefault("orders", [])
        for k, v in PAPER_LIMITS.items():
            doc["limits"].setdefault(k, v)
        return doc

    def save(self, doc):
        d = os.path.dirname(self.path)
        if d:
            os.makedirs(d, exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
        os.replace(tmp, self.path)

    # -- time
    def now_et(self):
        return tm.to_eastern(self.data.now_utc())

    # -- checks, in the spirit of trader-risk
    def checks(self, doc, o, account=None):
        """account: optional {cash_free, today_realized} from the broker, used instead of the journal."""
        L = doc["limits"]
        res = []

        def add(name, ok, why):
            res.append({"check": name, "ok": bool(ok), "why": why})

        long = o["side"] == "buy"
        add("stop", (o["stop"] < o["entry"] < o["target"]) if long else (o["target"] < o["entry"] < o["stop"]),
            "stop and target on the right sides of the entry")
        add("short", long or L.get("allow_short"), "shorts allowed in the limits" if not long else "a buy")
        risk = abs(o["entry"] - o["stop"])
        rr = abs(o["target"] - o["entry"]) / risk if risk else 0
        add("reward_risk", rr + 1e-9 >= float(L["min_reward_risk"]),
            "reward:risk %.2f vs minimum %.2f" % (rr, float(L["min_reward_risk"])))
        loss = risk * o["qty"]
        add("max_loss", loss <= float(L["max_loss_per_trade_usd"]) + 1e-9,
            "loss at the stop $%.2f vs limit $%.2f" % (loss, float(L["max_loss_per_trade_usd"])))
        today = self.now_et().date().isoformat()
        st = account or self.state(doc, refresh=False)
        n_today = sum(1 for x in doc["orders"] if x["created_et"][:10] == today and x["status"] != "rejected")
        add("trades_per_day", n_today < int(L["max_trades_per_day"]),
            "%d of %d trades today" % (n_today, int(L["max_trades_per_day"])))
        day_pl = st["today_realized"]
        add("daily_loss", -day_pl < float(L["max_daily_loss_usd"]),
            "today's realized P&L $%.2f vs daily limit -$%.2f" % (day_pl, float(L["max_daily_loss_usd"])))
        cost = o["entry"] * o["qty"]
        add("cash", cost <= st["cash_free"] + 1e-6, "order $%.2f vs free cash $%.2f (no margin)"
            % (cost, st["cash_free"]))
        now = self.now_et()
        mins = now.hour * 60 + now.minute
        lo, hi = clock_min(L["no_entries_before"], "no_entries_before"), clock_min(L["no_entries_after"],
                                                                                   "no_entries_after")
        if o["type"] == "market":
            open_day = now.weekday() < 5
            add("window", open_day and lo <= mins <= hi,
                "market orders only between %s and %s ET on a trading day (now %s)"
                % (tm.clock24(lo), tm.clock24(hi), now.strftime("%a %H:%M")))
        return res

    def order_from(self, raw, doc):
        try:
            sym = clean_symbol(raw.get("symbol"))
            side = str(raw.get("side") or "buy").lower()
            if side not in ("buy", "sell"):
                raise AppError("side must be buy or sell")
            typ = str(raw.get("type") or "market").lower()
            if typ not in ("market", "limit"):
                raise AppError("type must be market or limit")
            qty = int(float(raw.get("qty")))
            stop, target = float(raw.get("stop")), float(raw.get("target"))
        except (TypeError, ValueError):
            raise AppError("the order needs qty, stop and target as numbers")
        if qty < 1 or qty > 1000000:
            raise AppError("qty must be at least 1")
        meta, bars, _ = self.data.bars(sym)
        last = bars[-1]["c"]
        price = meta.get("regularMarketPrice") or last
        if typ == "limit":
            try:
                entry = float(raw.get("limit"))
            except (TypeError, ValueError):
                raise AppError("a limit order needs a limit price")
        else:
            entry = float(price)
        now_utc = self.data.now_utc()
        return {
            "id": uuid.uuid4().hex[:10], "symbol": sym, "side": side, "type": typ, "qty": qty,
            "entry": cents(entry), "stop": cents(stop), "target": cents(target),
            "flat_by": str(raw.get("flat_by") or doc["limits"]["flat_by"]),
            "created_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "created_et": tm.to_eastern(now_utc).strftime("%Y-%m-%d %H:%M"),
            "note": str(raw.get("note") or "")[:200],
        }

    def place(self, raw, confirm=False, account=None, send=None):
        """send(order) -> broker order dict, called only for a passing, confirmed order."""
        doc = self.load()
        o = self.order_from(raw, doc)
        checks = self.checks(doc, o, account)
        ok = all(c["ok"] for c in checks)
        if not confirm or not ok:
            return {"order": o, "checks": checks, "pass": ok, "placed": False}
        L = doc["limits"]
        if send:
            b = send(o)
            o.update(status="broker", broker="alpaca-paper", broker_id=b.get("id"), broker_status=b.get("status"))
            o["checks"] = checks
            doc["orders"].append(o)
            self.save(doc)
            return {"order": o, "checks": checks, "pass": True, "placed": True}
        o["status"] = "pending"
        if o["type"] == "market":
            long = o["side"] == "buy"
            fill = slip(o["entry"], float(L["slippage_bps"]), long)
            o.update(status="open", fill_price=round(fill, 4), fill_et=o["created_et"],
                     fees=round(commission(o["qty"], L), 2))
        o["checks"] = checks
        doc["orders"].append(o)
        self.save(doc)
        return {"order": o, "checks": checks, "pass": True, "placed": True}

    def cancel(self, oid):
        doc = self.load()
        for o in doc["orders"]:
            if o["id"] == oid and o["status"] == "pending":
                o["status"] = "cancelled"
                self.save(doc)
                return o
        raise AppError("no pending order %s" % oid)

    def close(self, oid):
        doc = self.load()
        self.update_all(doc)
        for o in doc["orders"]:
            if o["id"] == oid and o["status"] == "open":
                meta, bars, _ = self.data.bars(o["symbol"])
                px = float(meta.get("regularMarketPrice") or bars[-1]["c"])
                self._exit(o, doc["limits"], px, "manual", self.now_et().strftime("%Y-%m-%d %H:%M"), market=True)
                self.save(doc)
                return o
        raise AppError("no open position %s" % oid)

    def set_limits(self, raw):
        doc = self.load()
        for k, v in (raw or {}).items():
            if k not in PAPER_LIMITS:
                continue
            base = PAPER_LIMITS[k]
            try:
                if isinstance(base, bool):
                    v = v in (True, "true", "1", 1, "on")
                elif isinstance(base, int):
                    v = int(v)
                elif isinstance(base, float):
                    v = float(v)
                else:
                    clock_min(v, k)
            except (TypeError, ValueError):
                raise AppError("%s has the wrong type" % k)
            doc["limits"][k] = v
        self.save(doc)
        return doc["limits"]

    def reset(self):
        doc = self.load()
        doc["orders"] = []
        self.save(doc)
        return doc

    # -- fills
    def _exit(self, o, L, px, why, when, market):
        long = o["side"] == "buy"
        if market:
            px = slip(px, float(L["slippage_bps"]), not long)
        o["status"] = "closed"
        o["exit_price"] = round(px, 4)
        o["exit_reason"] = why
        o["exit_et"] = when
        o["fees"] = round(o.get("fees", 0) + commission(o["qty"], L), 2)
        per = (px - o["fill_price"]) if long else (o["fill_price"] - px)
        o["pnl"] = round(per * o["qty"] - o["fees"], 2)
        o["R"] = round(o["pnl"] / (abs(o["entry"] - o["stop"]) * o["qty"]), 3)

    def update(self, o, L):
        """Walk the 5-minute bars after the order (or its fill) and fill what they touched."""
        if o["status"] not in ("pending", "open"):
            return False
        _, bars, _ = self.data.bars(o["symbol"])
        long = o["side"] == "buy"
        since = o.get("fill_et") if o["status"] == "open" else o["created_et"]
        changed = False
        for b in bars:
            start = "%s %s" % (b["date"], b["start"])
            if start < since:
                continue
            day = b["date"]
            flat_min = clock_min(o["flat_by"], "flat_by")
            bar_end = OPEN_MIN + 5 * (b["slot"] + 1)
            if o["status"] == "pending":
                if day != o["created_et"][:10] or bar_end > clock_min(L["no_entries_after"], "x") + 5:
                    o["status"] = "expired"
                    return True
                if (b["l"] <= o["entry"]) if long else (b["h"] >= o["entry"]):
                    px = min(b["o"], o["entry"]) if long else max(b["o"], o["entry"])
                    o.update(status="open", fill_price=round(px, 4), fill_et=start,
                             fees=round(commission(o["qty"], L), 2))
                    changed = True
                continue
            if day != o["fill_et"][:10] or bar_end > flat_min:
                # the position was not closed by flat_by: out at the last bar that closed by then
                prev = [x for x in bars if x["date"] == o["fill_et"][:10]
                        and OPEN_MIN + 5 * (x["slot"] + 1) <= flat_min]
                px = prev[-1]["c"] if prev else b["o"]
                self._exit(o, L, px, "flat_by", "%s %s" % (o["fill_et"][:10], o["flat_by"]), market=True)
                return True
            if (b["l"] <= o["stop"]) if long else (b["h"] >= o["stop"]):
                px = min(b["o"], o["stop"]) if long else max(b["o"], o["stop"])
                self._exit(o, L, px, "stop", start, market=True)
                return True
            if (b["h"] >= o["target"]) if long else (b["l"] <= o["target"]):
                px = max(b["o"], o["target"]) if long else min(b["o"], o["target"])
                self._exit(o, L, px, "target", start, market=False)
                return True
        # flat_by reached on the clock even though no later bar exists yet
        if o["status"] == "open":
            now = self.now_et()
            fd = o["fill_et"][:10]
            if now.strftime("%Y-%m-%d") > fd or (now.strftime("%Y-%m-%d") == fd and
                                                 now.hour * 60 + now.minute >= clock_min(o["flat_by"], "f")):
                day_bars_ = [x for x in bars if x["date"] == fd]
                if day_bars_:
                    self._exit(o, L, day_bars_[-1]["c"], "flat_by", "%s %s" % (fd, o["flat_by"]), market=True)
                    return True
        return changed

    def update_all(self, doc):
        changed = False
        errors = []
        for o in doc["orders"]:
            try:
                changed = self.update(o, doc["limits"]) or changed
            except AppError as e:
                errors.append("%s: %s" % (o["symbol"], e))
        return changed, errors

    def state(self, doc=None, refresh=True):
        doc = doc or self.load()
        errors = []
        if refresh:
            changed, errors = self.update_all(doc)
            if changed:
                self.save(doc)
        L = doc["limits"]
        closed = [o for o in doc["orders"] if o["status"] == "closed"]
        realized = sum(o["pnl"] for o in closed)
        today = self.now_et().date().isoformat()
        today_realized = sum(o["pnl"] for o in closed if o.get("exit_et", "")[:10] == today)
        positions = []
        tied = 0.0
        for o in doc["orders"]:
            if o["status"] == "open":
                tied += o["fill_price"] * o["qty"]
                mark = None
                if refresh:
                    try:
                        meta, bars, _ = self.data.bars(o["symbol"])
                        mark = float(meta.get("regularMarketPrice") or bars[-1]["c"])
                    except AppError:
                        pass
                long = o["side"] == "buy"
                upl = None if mark is None else round(((mark - o["fill_price"]) if long else
                                                       (o["fill_price"] - mark)) * o["qty"], 2)
                positions.append(dict(o, mark=mark, unrealized=upl))
            elif o["status"] == "pending":
                tied += o["entry"] * o["qty"]
        cash = float(L["budget"]) + realized
        Rs = [o["R"] for o in closed]
        return {
            "paper": True, "limits": L, "orders": doc["orders"], "positions": positions,
            "realized": round(realized, 2), "today_realized": round(today_realized, 2),
            "cash": round(cash, 2), "cash_free": round(cash - tied, 2),
            "closed": len(closed), "win_rate": round(sum(1 for r in Rs if r > 0) / len(Rs), 4) if Rs else None,
            "avg_R": round(statistics.mean(Rs), 3) if Rs else None,
            "now_et": self.now_et().strftime("%Y-%m-%d %H:%M"), "errors": errors,
        }


def import_pipeline(trader_dir):
    """The latest plan and order proposals the skills wrote, for the order form."""
    out = {}
    for name in ("plan.json", "orders.json"):
        path = os.path.join(trader_dir, name)
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as fh:
                    out[name.split(".")[0]] = json.load(fh)
            except ValueError:
                out[name.split(".")[0]] = {"error": "%s is not valid JSON" % path}
    return out
