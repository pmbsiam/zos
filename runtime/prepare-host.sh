#!/usr/bin/env bash
set -euo pipefail
if [[ $EUID -ne 0 ]]; then echo "Run with sudo: sudo bash runtime/prepare-host.sh"; exit 1; fi
id zos >/dev/null 2>&1 || useradd --system --create-home --shell /usr/sbin/nologin zos
for group in kvm cvdnetwork render; do
  getent group "$group" >/dev/null 2>&1 || groupadd "$group"
  usermod -aG "$group" zos
done
install -d -o zos -g zos -m 0750 /var/lib/zos /var/lib/zos/sessions
install -d -o root -g zos -m 0750 /etc/zos
install -d -o root -g zos -m 0750 /opt/zos
install -d -o root -g zos -m 0750 /opt/zos/cuttlefish
install -d -o root -g zos -m 0750 /opt/zos/cuttlefish
if [[ ! -f /etc/zos/zos.env ]]; then
  install -o root -g zos -m 0640 /dev/null /etc/zos/zos.env
  echo "ZOS_JWT_SECRET=$(openssl rand -hex 32)" >> /etc/zos/zos.env
  echo "ZOS_CVD_ROOT=/opt/cuttlefish" >> /etc/zos/zos.env
  echo "ZOS_SESSION_ROOT=/var/lib/zos/sessions" >> /etc/zos/zos.env
  echo "ZOS_MAX_SESSIONS_PER_USER=1" >> /etc/zos/zos.env
fi
echo "Host user and directories prepared. Install Cuttlefish packages/images, then reboot and verify /dev/kvm."
