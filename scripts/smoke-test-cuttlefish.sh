#!/usr/bin/env bash
set -euo pipefail
CVD_ROOT="${ZOS_CVD_ROOT:-/opt/zos/cuttlefish}"
cd "$CVD_ROOT"
[[ -e /dev/kvm ]] || { echo "/dev/kvm is missing" >&2; exit 2; }
[[ -x ./bin/launch_cvd && -x ./bin/stop_cvd ]] || { echo "Cuttlefish host tools are missing" >&2; exit 3; }

cleanup() {
  HOME="$PWD" ./bin/stop_cvd || true
}
trap cleanup EXIT

echo "Launching Android 17 Cuttlefish smoke-test device..."
HOME="$PWD" ./bin/launch_cvd --daemon --start_webrtc --num_instances=1
echo "Checking ADB device visibility..."
for attempt in $(seq 1 30); do
  if HOME="$PWD" ./bin/adb devices | grep -qE '0\.0\.0\.0:[0-9]+[[:space:]]+device|emulator-[0-9]+[[:space:]]+device'; then
    HOME="$PWD" ./bin/adb devices
    echo "Cuttlefish smoke test passed."
    exit 0
  fi
  sleep 2
done
HOME="$PWD" ./bin/adb devices || true
echo "Cuttlefish did not become visible to ADB in 60 seconds." >&2
exit 1
