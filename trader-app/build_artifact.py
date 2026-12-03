#!/usr/bin/env python3
"""Builds the single-file hosted page (index.html) from the local app's page, styles and script.

    python3 trader-app/build_artifact.py OUT_DIR

The hosted page reads the snapshot files written by snapshot.py (OUT_DIR/data) instead of the local API.
"""
import os
import re
import sys

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


def build(out):
    css = open(os.path.join(HERE, "rot.css")).read()
    html = open(os.path.join(HERE, "rotation.html")).read()
    js = open(os.path.join(HERE, "rot.js")).read()
    m = re.search(r"@media \(prefers-color-scheme:dark\)\{:root\{(.*?)\}\}\n", css, re.S)
    dark = m.group(1)
    css = css.replace(m.group(0), '@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){' + dark
                      + ';color-scheme:dark}}\n:root[data-theme="dark"]{' + dark + ';color-scheme:dark}\n')

    def swap(text, old, new):
        assert old in text, old[:60]
        return text.replace(old, new)

    css = swap(css, "#shell{max-width:1180px;margin:0 auto;padding:0 20px 140px}",
               "#shell{max-width:1180px;margin:0 auto;padding:0 max(16px,env(safe-area-inset-right,0px)) 140px max(16px,env(safe-area-inset-left,0px))}")
    css = swap(css, ".sheet{position:fixed;top:12px;right:12px;bottom:12px;",
               ".sheet{position:fixed;top:calc(12px + env(safe-area-inset-top,0px));right:calc(12px + env(safe-area-inset-right,0px));bottom:calc(12px + env(safe-area-inset-bottom,0px));")
    css = swap(css, ".sheet{top:auto;left:8px;right:8px;bottom:8px;",
               ".sheet{top:auto;left:8px;right:8px;bottom:calc(8px + env(safe-area-inset-bottom,0px));")
    css = swap(css, "body{margin:0;", "body{margin:0;overflow-x:hidden;")
    body = re.search(r"<body>\n(.*?)<script src=\"/rot.js\"></script>", html, re.S).group(1)
    body = swap(body, ' <button class="refresh" id="refresh" type="button">Aktualisieren</button>', "")
    body = swap(body, '<footer class="foot">Kein Finanzrat.',
                '<footer class="foot">Dies ist eine gespeicherte Momentaufnahme, keine Live-Ansicht. Frischere Kurse gibt es in der lokalen App oder indem Claude die Seite neu veröffentlicht. Kein Finanzrat.')
    js = swap(js, 'const api = async (p) => { const r = await fetch(p), j = await r.json(); if (!r.ok) throw new Error(j.error || r.statusText); return j; };',
              'const FILES = p => p.startsWith("/api/sectors") ? "data/sectors.json" : p.startsWith("/api/sector?") ? "data/sector-" + new URLSearchParams(p.split("?")[1]).get("etf") + ".json" : p.startsWith("/api/odds") ? "data/odds.json" : p.startsWith("/api/rotation-backtest") ? "data/backtest-" + (p.includes("min=mittel") ? "mittel" : "stark") + ".json" : p;\n'
              'const api = async (p) => { const r = await fetch(FILES(p)); if (!r.ok) throw new Error("Datei nicht gefunden: " + FILES(p)); return r.json(); };')
    js = swap(js, '  $("#refresh").onclick = async e => { e.target.disabled = true; e.target.textContent = "Lade ..."; try { await api("/api/sectors?fresh=1"); } catch (x) {} location.reload(); };\n', "")
    js = swap(js, '"Kurse vom " + dayY(S.data.asof) + ", abgerufen "', '"Momentaufnahme: Kurse vom " + dayY(S.data.asof) + ", abgerufen "')
    js = swap(js, 'toLocaleTimeString("de-DE", {hour: "2-digit", minute: "2-digit"}) + " Uhr"',
              'toLocaleString("de-DE", {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"}) + " Uhr"')
    page = "<title>Gezeiten</title>\n<style>\n" + css + "\n</style>\n" + body + "<script>\n" + js + "\n</script>\n"
    os.makedirs(out, exist_ok=True)
    open(os.path.join(out, "index.html"), "w").write(page)
    return len(page)


if __name__ == "__main__":
    print(build(sys.argv[1]), "bytes")
