#!/usr/bin/env bash
set -euo pipefail

: "${CVD_IMAGE_ZIP:?Set CVD_IMAGE_ZIP to the Android 17 Cuttlefish image ZIP}"
: "${CVD_HOST_PACKAGE:?Set CVD_HOST_PACKAGE to the matching cvd-host_package.tar.gz}"

for file in "$CVD_IMAGE_ZIP" "$CVD_HOST_PACKAGE"; do
  [[ -f "$file" ]] || { echo "Artifact not found: $file" >&2; exit 1; }
done

dest="${ZOS_CVD_ROOT:-/opt/zos/cuttlefish}"
sudo install -d -m 0755 "$dest"
sudo tar -xzf "$CVD_HOST_PACKAGE" -C "$dest"
sudo unzip -oq "$CVD_IMAGE_ZIP" -d "$dest"
sudo chown -R root:root "$dest"
sudo chmod -R a+rX "$dest"

if [[ ! -x "$dest/bin/launch_cvd" || ! -x "$dest/bin/stop_cvd" ]]; then
  echo "Expected bin/launch_cvd and bin/stop_cvd were not found in extracted artifacts." >&2
  echo "Check that both files came from the same Android 17 Cuttlefish build." >&2
  exit 1
fi

echo "Android 17 Cuttlefish artifacts installed in $dest"
echo "KVM check: $(test -e /dev/kvm && echo available || echo MISSING)"
