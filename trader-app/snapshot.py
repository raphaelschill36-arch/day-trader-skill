#!/usr/bin/env python3
"""Writes the data files the hosted Gezeiten page reads (a snapshot of what the local app computes).

    python3 trader-app/snapshot.py OUT_DIR [CACHE_DIR]

OUT_DIR/data gets sectors.json, sector-<ETF>.json for all eleven sectors, odds.json and meta.json.
Same code, same numbers as the local app; the snapshot only freezes the day.
"""

import datetime
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sectors  # noqa: E402


def main(out, cache=None):
    data_dir = os.path.join(out, "data")
    os.makedirs(data_dir, exist_ok=True)
    src = sectors.Source(cache_dir=cache or os.path.join(out, ".cache"))
    daily, long = sectors.Daily(src, ttl=600, pause=0.2), sectors.Daily(src, ttl=600, pause=0.2, rng="10y")
    daily.drop()
    long.drop()
    write = lambda name, obj: json.dump(obj, open(os.path.join(data_dir, name), "w"), separators=(",", ":"))
    ov = sectors.overview(daily, long)
    write("sectors.json", ov)
    print("overview", ov["asof"], len(ov["sectors"]), "sectors, VIX", (ov["market"]["vix"] or {}).get("close"))
    for etf, _ in sectors.SECTORS:
        write("sector-%s.json" % etf, sectors.sector_stocks(src, daily, etf, 40))
        print(etf, "ok", flush=True)
    shutil.copy(os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "odds.json"), os.path.join(data_dir, "odds.json"))
    write("meta.json", {"built": datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"), "asof": ov["asof"]})


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: snapshot.py OUT_DIR [CACHE_DIR]")
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
