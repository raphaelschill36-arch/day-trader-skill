#!/bin/bash
# Doppelklick auf dem Mac startet die App und öffnet den Browser. Fenster schließen oder Ctrl+C beendet sie.
cd "$(dirname "$0")" || exit 1
git pull --ff-only 2>/dev/null || true
exec python3 trader-app/server.py --open
