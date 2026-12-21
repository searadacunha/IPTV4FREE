#!/usr/bin/env bash
# Installs, removes or shows the IPTV4FREE maintenance (tools/maintain.py all) as a LaunchAgent of this user: every six
# hours, at HH:MM and 6, 12 and 18 hours later. A run missed while the Mac slept starts when it wakes.
#   bash tools/schedule.sh install [HH:MM]   default 05:30; runs it once right away to prove it works
#   bash tools/schedule.sh remove
#   bash tools/schedule.sh status
# Options read at install time: IPTV4FREE_TV=<ip>:5555 (install the new lab APK when the TV is idle), IPTV4FREE_PUBLISH=1
# (push the catalog to GitHub for the app to download; without it nothing leaves this computer).
# launchd's /bin/bash cannot read ~/Documents: the job runs the python.org Python 3.13, which can (see maintain.py).
set -euo pipefail
LABEL=com.local.iptv4free-maintain
PLIST=$HOME/Library/LaunchAgents/$LABEL.plist
PY=/Library/Frameworks/Python.framework/Versions/3.13/bin/python3.13
REPO=$(cd "$(dirname "$0")/.." && pwd)
LOGS=$HOME/.local/state/iptv4free/logs
case ${1:-status} in
  install)
    [[ -x $PY ]] || { echo "missing $PY (python.org installer)" >&2; exit 1; }
    AT=${2:-05:30}; H=$((10#${AT%%:*})); M=$((10#${AT##*:}))
    (( H < 24 && M < 60 )) || { echo "not a time: $AT" >&2; exit 2; }
    TIMES=$(for i in 0 6 12 18; do printf '<dict><key>Hour</key><integer>%d</integer><key>Minute</key><integer>%d</integer></dict>' $(( (H + i) % 24 )) "$M"; done)
    mkdir -p "$LOGS" "$(dirname "$PLIST")"
    cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>$PY</string><string>$REPO/tools/maintain.py</string><string>all</string></array>
  <key>StartCalendarInterval</key><array>$TIMES</array>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
    <key>IPTV4FREE_TV</key><string>${IPTV4FREE_TV:-}</string><key>IPTV4FREE_PUBLISH</key><string>${IPTV4FREE_PUBLISH:-}</string></dict>
  <key>StandardOutPath</key><string>$LOGS/launchd.out</string>
  <key>StandardErrorPath</key><string>$LOGS/launchd.err</string>
  <key>Nice</key><integer>10</integer>
</dict></plist>
PL
    plutil -lint -s "$PLIST"
    launchctl bootout "gui/$UID/$LABEL" 2>/dev/null || true
    launchctl bootstrap "gui/$UID" "$PLIST"
    launchctl kickstart "gui/$UID/$LABEL"
    echo "installed, every six hours from $AT; first run started: watch $LOGS/launchd.err and ~/.local/state/iptv4free/maintain.json" ;;
  remove)
    launchctl bootout "gui/$UID/$LABEL" 2>/dev/null || true
    rm -f "$PLIST"; echo "removed" ;;
  status)
    launchctl print "gui/$UID/$LABEL" 2>/dev/null | grep -E "state =|runs =|last exit code" || echo "not installed"
    [[ -f $HOME/.local/state/iptv4free/maintain.json ]] && cat "$HOME/.local/state/iptv4free/maintain.json" ;;
  *) sed -n 2,9p "$0"; exit 2 ;;
esac
