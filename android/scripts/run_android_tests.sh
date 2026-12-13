#!/usr/bin/env bash
# Run the whole Android suite against a throwaway daemon, on the EMULATOR ONLY (never a real phone), at the emulator's size and again at a small one.
#   bash android/scripts/run_android_tests.sh [--avd ptorrent_test]
# Needs: the emulator running (or it starts the AVD headless), the repo .venv, JDK 17+, the Android SDK (ANDROID_HOME).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; ROOT="$(cd "$HERE/../.." && pwd)"; APP="$ROOT/android/PTorrentApp"
PORT="${PTQ_PORT:-18801}"; AVD="${1:-ptorrent_test}"; TOKEN="$(python3 -c 'import secrets;print(secrets.token_urlsafe(32))')"
export ANDROID_SERIAL="${ANDROID_SERIAL:-emulator-5554}"
case "$ANDROID_SERIAL" in emulator-*) ;; *) echo "refusing to run on $ANDROID_SERIAL: tests run on an emulator only"; exit 2;; esac
adb get-state >/dev/null 2>&1 || { echo "no emulator: starting $AVD"; (nohup emulator -avd "$AVD" -no-window -no-audio -gpu swiftshader_indirect -no-snapshot >/dev/null 2>&1 &); adb wait-for-device; until [ "$(adb shell getprop sys.boot_completed | tr -d '\r')" = 1 ]; do sleep 3; done; }
LOG="$(mktemp -t ptq-daemon.XXXXXX)"
"$ROOT/.venv/bin/python" "$ROOT/android/tools/test_daemon.py" --port "$PORT" --token "$TOKEN" --jobs 60 > "$LOG" 2>&1 & DPID=$!
trap 'kill $DPID 2>/dev/null || true; adb shell wm size reset >/dev/null 2>&1 || true; adb shell wm density reset >/dev/null 2>&1 || true' EXIT
until grep -q READY "$LOG"; do sleep 1; done
cd "$APP"
./gradlew --no-daemon -q testDebugUnitTest
for SIZE in "" "720x1280"; do
  if [ -n "$SIZE" ]; then adb shell wm size "$SIZE"; adb shell wm density 320; else adb shell wm size reset; adb shell wm density reset; fi
  echo "== instrumented tests at ${SIZE:-the device size}"
  ./gradlew --no-daemon -q connectedDebugAndroidTest -Pandroid.testInstrumentationRunnerArguments.daemon="http://10.0.2.2:$PORT" -Pandroid.testInstrumentationRunnerArguments.token="$TOKEN"
done
echo "ALL ANDROID TESTS PASSED"
