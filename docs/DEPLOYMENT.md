# Z OS hybrid deployment

## 1. Cloud host requirements

Use a dedicated Ubuntu 24.04 x86_64 VM with nested virtualization/KVM enabled. Start with at least 8 vCPU, 16 GB RAM, and 100 GB SSD for a single test phone; production sizing depends on Android memory, storage, video, and concurrency. Confirm:

```bash
grep -Eoc '(vmx|svm)' /proc/cpuinfo
ls -l /dev/kvm
```

The first command must return a non-zero value and `/dev/kvm` must exist. A cloud VM without KVM cannot run Cuttlefish. The GitHub-hosted runner is for CI only, not the always-on phone.

## 2. Install Cuttlefish host packages

Run `scripts/install-cuttlefish-host.sh` as a sudo-capable user, then reboot:

```bash
chmod +x scripts/install-cuttlefish-host.sh
./scripts/install-cuttlefish-host.sh
sudo reboot
```

After reconnecting, check `groups` includes `kvm`, `cvdnetwork`, and `render`.

## 3. Install Android 17 guest artifacts

Open the Android CI dashboard at https://ci.android.com/ and select the Android 17 Cuttlefish phone target and `userdebug` build. Download the Cuttlefish image ZIP and `cvd-host_package.tar.gz` from the **same build ID**. The Android 17 Cuttlefish source tag is `android-17.0.0_r2`; the exact downloadable build must be selected from Android CI.

```bash
export CVD_IMAGE_ZIP=/path/to/aosp_cf_x86_64_phone-img-BUILD_ID.zip
export CVD_HOST_PACKAGE=/path/to/cvd-host_package.tar.gz
sudo -E scripts/install-android17-artifacts.sh
```

Check that `/opt/zos/cuttlefish/bin/launch_cvd` and `stop_cvd` exist. Do not mix a host package and image ZIP from different build IDs. Then run `ZOS_CVD_ROOT=/opt/zos/cuttlefish scripts/smoke-test-cuttlefish.sh` to verify the guest boots and appears in ADB; this requires the KVM host to be ready.

## 4. Install the API

Create the service account and directories:

```bash
sudo useradd --system --create-home --home-dir /var/lib/zos --shell /usr/sbin/nologin zos || true
sudo install -d -o zos -g zos /var/lib/zos /var/lib/zos/sessions
sudo install -d -o root -g zos -m 0750 /etc/zos
sudo install -d -o "$USER" -g "$USER" /opt/zos/app
```

Clone this repository into `/opt/zos/app`, create the virtual environment, and install dependencies:

```bash
git clone https://github.com/pmbsiam/zos.git /opt/zos/app
sudo python3 -m venv /opt/zos/venv
sudo /opt/zos/venv/bin/pip install -r /opt/zos/app/backend/requirements.txt
```

Create `/etc/zos/zos.env` with mode 0600:

```bash
sudo install -m 0600 /dev/null /etc/zos/zos.env
sudo nano /etc/zos/zos.env
```

Required values:

- `ZOS_JWT_SECRET`: random secret, at least 32 characters (use `openssl rand -hex 32`)
- `GOOGLE_CLIENT_ID`: OAuth 2.0 Web client ID configured for your frontend origin
- `ZOS_DB_PATH=/var/lib/zos/zos.db`
- `ZOS_CVD_ROOT=/opt/zos/cuttlefish`
- `ZOS_SESSION_ROOT=/var/lib/zos/sessions`
- `ZOS_CVD_VIEWER_BASE_URL`: HTTPS URL on an authenticated gateway that routes to this worker's Cuttlefish viewer

The systemd service runs as `zos`; ensure this account can access the Cuttlefish host tools and KVM device. Install `deploy/zos-api.service` into `/etc/systemd/system/zos-api.service`, then enable it:

```bash
sudo cp /opt/zos/app/deploy/zos-api.service /etc/systemd/system/zos-api.service
sudo systemctl daemon-reload
sudo systemctl enable --now zos-api
sudo systemctl status zos-api
```

## 5. Google Sign-In

Create a Google OAuth 2.0 Web application client. Configure the frontend JavaScript origin and use its client ID as `GOOGLE_CLIENT_ID`. The frontend sends the Google ID token to `POST /auth/google`; the API validates issuer, audience, expiry, and verified email, then creates/loads a Z OS-owned UUID account and issues a Z OS JWT. Google is the identity provider; it is not the Z OS user database.

## 6. GitHub Actions deployment

Configure a GitHub Environment named `production` and these repository/environment secrets:

- `DEPLOY_HOST`
- `DEPLOY_USER`
- `DEPLOY_SSH_KEY` (private key)
- `DEPLOY_KNOWN_HOSTS` (pre-verified host key line; do not generate trust with unauthenticated ssh-keyscan during deploy)

The remote host must have the repository checked out at `/opt/zos/app`, Python 3, sudo permission for restarting `zos-api`, and the service installed. Run **Actions → Deploy Z OS control plane → Run workflow**.

## 7. Important runtime limitations

This first runtime is deliberately a **single-worker MVP**: one active phone at a time on a host. The API persists users and session metadata in SQLite and allocates a separate Cuttlefish workspace. For production multi-user concurrency, add a PostgreSQL-backed worker scheduler, per-worker capacity controls, authenticated per-session WebRTC proxying, quotas, cleanup/reconciliation, and stronger sandboxing before opening access publicly.

Do not expose port 8443, ADB, Cuttlefish host services, or the API directly to the public internet. Put the API and WebRTC viewer behind TLS and authentication. Telegram storage and RTMP streaming are not enabled in this first commit; add them as separate, permission-scoped services after the runtime is stable.
