# Z OS

Z OS is a cloud-phone platform built around a real AOSP Android 17 Cuttlefish virtual device.

## Architecture

- **GitHub** stores source, runs CI, builds the control plane, and deploys it to an operator-managed Linux host.
- **Cloud host** runs Cuttlefish directly on Linux with KVM. GitHub-hosted runners are not the persistent phone runtime.
- **Control plane** verifies Google ID tokens, issues Z OS API tokens, owns Z OS user records, and starts/stops isolated Cuttlefish workspaces.
- **Cuttlefish** provides the Android guest and its WebRTC viewer.
- **Telegram storage** is an optional persistent user-file adapter, separate from Android system disks and disabled until configured.

## Current implementation scope

This repository starts with a secure-by-default single-worker MVP. A worker can host one active Cuttlefish session at a time; multiple concurrent users require a worker pool and scheduler. The API refuses to start a device if KVM or Android 17 Cuttlefish artifacts are unavailable.

The Android 17 images and matching host package must come from the same AOSP CI build. Follow the [AOSP Cuttlefish guide](https://source.android.com/docs/devices/cuttlefish/get-started) and the [Android 17 Cuttlefish source tag](https://android.googlesource.com/device/google/cuttlefish/+/refs/tags/android-17.0.0_r2/).

## Repository layout

- `backend/` — FastAPI control plane and tests
- `deploy/` — systemd and reverse-proxy examples
- `scripts/` — KVM/Cuttlefish host preparation and runtime setup
- `.github/workflows/` — CI and protected deployment workflow

## Quick start

1. Provision Ubuntu 24.04 (or compatible Linux) with hardware virtualization and `/dev/kvm`.
2. Install Cuttlefish host packages and a matching Android 17 image + host package into `/opt/zos/cuttlefish`.
3. Configure environment variables from `.env.example`.
4. Install backend dependencies and run the API behind HTTPS.
5. Add GitHub repository secrets for deployment. Never commit OAuth secrets, JWT secrets, SSH keys, Telegram bot tokens, or streaming keys.

See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Security

- Google Sign-In authenticates identity; Z OS owns its own user IDs and authorization.
- Never trust a browser-supplied user ID as proof of ownership.
- Keep Cuttlefish WebRTC ports private; publish them only through an authenticated TLS gateway.
- The included single-worker scheduler is a development foundation, not a hardened multi-tenant scheduler.
- Never expose ADB, Cuttlefish host services, or the Docker socket publicly.

## License

Z OS application code is licensed under Apache-2.0. Android/AOSP components retain their own licenses.
