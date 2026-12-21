#!/usr/bin/env bash
# Rebuilds the three apps and (re)installs them on an Android TV over Wi-Fi ADB.
# Updates keep each app's data (adb install -r); nothing is ever uninstalled.
#
#   tools/tv.sh build                  build WATCHED, CINEFUSE TV and IPTV4FREE public + lab (with unit tests and leak check)
#   tools/tv.sh install TV_IP[:PORT]   build, then install the three APKs on the TV (IPTV4FREE: the lab build)
#   tools/tv.sh status  TV_IP[:PORT]   Android version, CPU, free space, installed versions, apps on the home screen
#   tools/tv.sh backup  TV_IP[:PORT] [FILE]     IPTV4FREE's favourites, history, settings and personal list, into a .tar on this computer
#   tools/tv.sh restore TV_IP[:PORT] FILE       puts such a copy back
#   tools/tv.sh rollback TV_IP[:PORT] OLD.apk   an older IPTV4FREE signed by the same key, data kept
#
# The last three install a readable build of the same version over the app (S4F_RECOVERY, same key, data kept): Android lets
# the owner read and downgrade only such a build. The normal build, or the older one, goes back over it at the end.
#
# First connection: enable network debugging on the TV. With Android 11+ "wireless debugging", pair once with
# `adb pair TV_IP:PAIRING_PORT CODE` (both shown on the TV), then use the connection port it shows as TV_IP:PORT.
set -euo pipefail
cd "$(dirname "$0")/.."
export JAVA_HOME=${JAVA_HOME:-/opt/homebrew/opt/openjdk@17}
APKS=(build/watched-1.0.apk cinefuse/build/cinefuse-tv-1.0.apk hub/build/outputs/apk/lab/release/streaming4free-hub-lab-release.apk)
PKGS=(com.local.watchedtv com.local.cinefusetv com.local.streaming4free)

build() {
  ./build.sh
  (cd cinefuse && ./build.sh)
  (cd hub && ./gradlew --no-daemon -q testPublicDebugUnitTest assemblePublicRelease assembleLabRelease)
  python3 tools/check_apk.py hub/build/outputs/apk/public/release/streaming4free-hub-public-release.apk  # the public APK carries nothing of the lab
  ls -l "${APKS[@]}"
}

connect() {
  [[ -n ${1:-} ]] || { echo "usage: $0 $CMD TV_IP[:PORT]" >&2; exit 2; }
  TV=$1
  [[ $TV == *:* || $TV == emulator-* ]] || TV=$TV:5555
  [[ $TV == emulator-* ]] || adb connect "$TV" >/dev/null || true
  if [[ $(adb -s "$TV" get-state 2>/dev/null) != device ]]; then
    echo "$TV: not connected or not authorised. Accept the prompt on the TV, or pair first: adb pair TV_IP:PORT CODE" >&2
    exit 1
  fi
}

status() {
  adb -s "$TV" shell 'echo "Android $(getprop ro.build.version.release) (API $(getprop ro.build.version.sdk)), CPU $(getprop ro.product.cpu.abilist), $(getprop ro.product.manufacturer) $(getprop ro.product.model)"; df -h /data | tail -1'
  for p in "${PKGS[@]}"; do
    printf '%-26s %s\n' "$p" "$(adb -s "$TV" shell dumpsys package "$p" | grep -m1 -o 'versionName=.*' || echo 'not installed')"
  done
  echo "Apps on the TV home screen:"
  adb -s "$TV" shell cmd package query-activities --brief -a android.intent.action.MAIN -c android.intent.category.LEANBACK_LAUNCHER \
    | grep / | sed 's,/.*,,; s/^ *//' | sort -u | tr '\n' ' '
  echo
}

PKG=com.local.streaming4free

lab_build() { (cd hub && env "$@" ./gradlew --no-daemon -q assembleLabRelease); }

# Installs the readable build; the APK never stays where a release is taken from.
recovery() {
  local out=hub/build/outputs/apk/lab/release/streaming4free-hub-lab-release.apk
  mkdir -p build
  lab_build S4F_RECOVERY=1
  mv "$out" build/recovery.apk
  adb -s "$TV" install -r build/recovery.apk
  adb -s "$TV" shell am force-stop $PKG
}

# The normal build of the same version, once the data is copied or put back.
normal() {
  lab_build S4F_RECOVERY=0
  adb -s "$TV" install -r hub/build/outputs/apk/lab/release/streaming4free-hub-lab-release.apk
  rm -f build/recovery.apk
}

copy_data() {
  (umask 077 && adb -s "$TV" exec-out run-as $PKG tar -cf - -C /data/data/$PKG shared_prefs files > "$1")
  tar -tf "$1" | grep -q shared_prefs/hub.xml || { echo "$1: no settings in the copy, nothing else done" >&2; exit 1; }
  echo "copied: $1 ($(tar -tf "$1" | wc -l | tr -d ' ') files). It holds your personal list's address: keep it private."
}

CMD=${1:-}
case $CMD in
  backup) connect "${2:-}"; F=${3:-$HOME/.local/state/iptv4free/backups/tv-$(date +%Y%m%d-%H%M%S).tar}; mkdir -p "$(dirname "$F")"; recovery; copy_data "$F"; normal; status ;;
  restore)
    [[ -f ${3:-} ]] || { echo "usage: $0 restore TV_IP[:PORT] FILE" >&2; exit 2; }
    tar -tf "$3" | grep -q shared_prefs/hub.xml || { echo "$3 is not a copy made by $0 backup" >&2; exit 1; }
    connect "$2"; recovery
    adb -s "$TV" exec-in run-as $PKG tar -xf - -C /data/data/$PKG < "$3"
    normal; status ;;
  rollback)
    [[ -f ${3:-} ]] || { echo "usage: $0 rollback TV_IP[:PORT] OLD.apk" >&2; exit 2; }
    connect "$2"; recovery
    copy_data "$HOME/.local/state/iptv4free/backups/tv-$(date +%Y%m%d-%H%M%S)-before-rollback.tar"
    adb -s "$TV" install -r -d "$3"; rm -f build/recovery.apk; status ;;
  build) build ;;
  install) connect "${2:-}"; build; for a in "${APKS[@]}"; do adb -s "$TV" install -r "$a"; done; status ;;
  status) connect "${2:-}"; status ;;
  *) sed -n '2,19p' "$0"; exit 2 ;;
esac
