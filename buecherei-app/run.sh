#!/bin/bash
# Wrapper, aufgerufen von launchd (siehe com.tim.buechereicheck.plist).
# Sorgt dafuer, dass das Skript im richtigen Ordner mit der richtigen
# virtuellen Umgebung laeuft und alles geloggt wird.

set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"

mkdir -p logs

if [ -d "venv" ]; then
  source venv/bin/activate
fi

LOG="logs/$(date +%Y-%m).log"
STATUS=0
echo "=== Lauf gestartet: $(date) ===" >> "$LOG"
python3 buecherei_check.py --notify >> "$LOG" 2>&1 || STATUS=$?
echo "=== Lauf beendet: $(date), Exit-Code $STATUS ===" >> "$LOG"

# Ein Absturz soll nicht unbemerkt bleiben.
if [ "$STATUS" -ne 0 ]; then
  osascript -e 'display notification "Die Übersicht ist nicht aktuell. Details im Ordner logs." with title "Bücherei-Check fehlgeschlagen"' >> "$LOG" 2>&1 || true
fi
exit "$STATUS"
