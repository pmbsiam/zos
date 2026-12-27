#!/usr/bin/env bash
set -euo pipefail
CVD_ROOT="${ZOS_CVD_ROOT:-/opt/zos/cuttlefish}"
printf 'Architecture: '; uname -m
if [[ "$(uname -m)" != "x86_64" ]]; then
  echo "This deployment profile expects x86_64 Android 17 Cuttlefish artifacts." >&2
  exit 1
fi
if [[ ! -e /dev/kvm ]]; then
  echo "ERROR: /dev/kvm is missing. Enable KVM/nested virtualization on the cloud VM." >&2
  exit 2
fi
if [[ ! -x "$CVD_ROOT/bin/launch_cvd" ]]; then
  echo "ERROR: $CVD_ROOT/bin/launch_cvd is missing." >&2
  exit 3
fi
if [[ ! -x "$CVD_ROOT/bin/stop_cvd" ]]; then
  echo "ERROR: $CVD_ROOT/bin/stop_cvd is missing." >&2
  exit 4
fi
echo "Cuttlefish host prerequisites look present."
