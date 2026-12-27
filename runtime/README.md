# Android 17 Cuttlefish host

## Host requirements

- Ubuntu 24.04 x86_64 (or a supported Linux distribution), KVM-enabled VM/bare metal, `/dev/kvm` available to the service user.
- Persistent SSD mounted for `/opt/zos/cuttlefish` and `/var/lib/zos/sessions`.
- Enough RAM/CPU/disk for each concurrent virtual phone; set concurrency limits conservatively.
- Firewall: expose only HTTPS API through a reverse proxy. Keep ADB, Cuttlefish control and WebRTC ports private.

## Prepare the Z OS service account

After checking out this repository on the VM, run `sudo bash runtime/prepare-host.sh`. It creates the locked `zos` service account, adds it to the KVM-related groups, prepares persistent directories and generates `/etc/zos/zos.env`. Review that file and keep it readable only by root and the `zos` group.

## Install the matching Android 17 runtime artifacts

Use the Android 17 release Cuttlefish image and host package from the **same build**. Google documents the host package + image pairing and `launch_cvd` flow. Start from the Android 17 AOSP Cuttlefish release tag `android-17.0.0_r2` / its corresponding CI build artifacts. The exact artifact build ID must match between `aosp_cf_x86_64_phone-img-*.zip` and `cvd-host_package.tar.gz`.

```bash
sudo apt-get update
sudo apt-get install -y unzip tar curl
sudo mkdir -p /opt/zos/cuttlefish /var/lib/zos/sessions
sudo chown -R "$USER":"$USER" /opt/cuttlefish /var/lib/zos/sessions
# Put the matching cvd-host_package.tar.gz and aosp_cf_x86_64_phone-img-*.zip in /tmp/cf-artifacts.
cd /opt/cuttlefish
tar -xzf /tmp/cf-artifacts/cvd-host_package.tar.gz
unzip /tmp/cf-artifacts/aosp_cf_x86_64_phone-img-*.zip
sudo usermod -aG kvm,cvdnetwork,render "$USER"
```

Install the Cuttlefish host packages/kernel modules as described in the official AOSP Cuttlefish guide, then reboot. Verify `test -e /dev/kvm` and `grep -Eoc '(vmx|svm)' /proc/cpuinfo`.

## Configure and run API

```bash
export ZOS_JWT_SECRET="$(openssl rand -hex 32)"
export ZOS_CVD_ROOT=/opt/cuttlefish
export ZOS_SESSION_ROOT=/var/lib/zos/sessions
cd backend
uvicorn app.main:app --host 127.0.0.1 --port 8080
```

Run behind Caddy/Nginx with TLS and strict authentication. Cuttlefish's WebRTC viewer is not yet proxied by this first control-plane release; the API deliberately does not publish viewer URLs.

## Operational warning

The current MVP keeps a stable writable Cuttlefish workspace per Z OS user, so Android app/data state survives stop/start. SQLite stores account and session metadata. It is still a single-worker, one-active-phone-at-a-time implementation; before public multi-user access, add a scheduler/worker pool, resource quotas, per-session network isolation, authenticated WebRTC proxying, cleanup/reconciliation and abuse controls.
