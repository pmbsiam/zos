#!/usr/bin/env bash
set -euo pipefail

if [[ $EUID -eq 0 ]]; then
  echo "Run as a sudo-capable non-root user; this script invokes sudo." >&2
  exit 1
fi

sudo apt-get update
sudo apt-get install -y git devscripts equivs config-package-dev debhelper-compat golang curl
workdir="$(mktemp -d)"
trap 'rm -rf "$workdir"' EXIT
git clone --depth=1 https://github.com/google/android-cuttlefish.git "$workdir/android-cuttlefish"
cd "$workdir/android-cuttlefish"
./tools/buildutils/build_packages.sh
sudo dpkg -i ./cuttlefish-base_*_*64.deb || sudo apt-get install -f -y
sudo dpkg -i ./cuttlefish-user_*_*64.deb || sudo apt-get install -f -y
sudo usermod -aG kvm,cvdnetwork,render "$USER"

echo
echo "Cuttlefish host tools installed. Verify /dev/kvm, then reboot to apply kernel modules and udev rules:"
echo "  sudo reboot"
