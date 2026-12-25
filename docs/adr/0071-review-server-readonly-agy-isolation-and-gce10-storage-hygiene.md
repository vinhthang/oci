# ADR-0071: `review-server` Read-Only `agy` Isolation and `gce10` Storage & Podman Hygiene

* **Status**: 🟢 Accepted
* **Date**: 2026-12-25
* **Authors**: Thang Hoang & Antigravity
* **Amends**: [ADR-0059](0059-review-server-v1-cordis-and-warm-agy-supervisor.md), [ADR-0070](0070-four-tier-storage-strategy-kubelet-gc-and-offbox-backups.md)

---

## 1. Context & Problem Statement

Following `ADR-0070` (Phase 1 & Phase 2 fleet storage hardening), a targeted audit of `Deployment/review-server` on `arm10` and standalone GCP US-Central node `gce10` (`35.209.149.46`, `e2-micro`, `947 MiB` RAM, `30 GB` disk) surfaced two remaining least-privilege and storage-hygiene gaps:

1. **Read-Write Host Mounts & Unbounded `/tmp` on `Deployment/review-server`**:
   - Code inspection of `ghcr.io/vinhthang/review-server:v1.0.1` (`packages/host/llm-agy/src/index.ts`) confirmed that `AgySupervisorService.prepareIsolatedAgyWorkspace()` already creates an isolated ephemeral `HOME` under `/tmp/review-server-agy-*` per worker and symlinks only 4 host OAuth/identity files from `/home/node/.gemini` (`.gemini/jetski-standalone-oauth-token`, `.gemini/antigravity-cli/{antigravity-oauth-token,installation_id,jetski_state.pbtxt}`), while making zero references to `/home/node/.config`.
   - Despite this, `charts/vinhthang-fleet/templates/apps/review-server.yaml` still mounted `host-agy` (`/home/opc/.local/bin/agy`), `host-gemini` (`/home/opc/.gemini`), and unused `host-config` (`/home/opc/.config`, exposing host `gh/hosts.yml`) **read-write**, and left `/tmp` on unmounted container overlay storage without an `emptyDir.sizeLimit`.
2. **Storage Bloat & Floating `:latest` Podman Tags on `gce10`**:
   - `/opt/web-reader/.next/standalone/data` held a redundant `2.0 GiB` build-time copy of the mastered audio corpus alongside the live `/opt/web-reader/data` directory (verified via `web-reader.service` `EnvironmentFile`, `ReadWritePaths=/opt/web-reader/data`, and live `/proc/<pid>/fd` handles to `/opt/web-reader/data/reader.db*`), plus `86 MiB` of stale `.next/cache/webpack`.
   - Orphaned K3s logs (`/var/log/pods`, `18 MiB` post-`ADR-0064`), npm/node-gyp build caches (`258 MiB` under `/home/oracle`), uncapped `journald`, and `32 KB`-page Antigravity SQLite DBs consumed avoidable space on the `30 GB` root volume (`14G / 30G = 45%`).
   - Root Podman systemd units `upload-proxy.service` and `upload-backend.service` referenced floating `:latest` tags (`docker.io/library/caddy:latest`, `docker.io/mayth/simple-upload-server:latest`), and rootless `oracle` Podman retained an unused duplicate `simple-upload-server:latest` image.
   - External probes confirmed GCP VPC firewall rules already drop public access to `:3000` and `:2019` (`pub3000=blocked`, `pub2019=blocked`), while `gce10` runs active `wg1` road-warrior NAT masquerading via raw `iptables` and root/rootless Podman `netavark` `nftables` under a strict `1 GB` RAM ceiling.

---

## 2. Decision

1. **Harden `Deployment/review-server` Host Mounts & Bound `/tmp` (`charts/vinhthang-fleet/`)**:
   - Set `readOnly: true` on `host-agy` (`/usr/local/bin/agy`) and `host-gemini` (`/home/node/.gemini`).
   - Remove the unused `host-config` (`/home/opc/.config` -> `/home/node/.config`) volume and volumeMount.
   - Mount an `emptyDir` volume at `/tmp` with configurable `sizeLimit` (`reviewServer.tmpSizeLimit: "1Gi"` in `values.yaml`) so `prepareIsolatedAgyWorkspace` worker directories stay strictly bounded and isolated from container overlay storage.
2. **Deduplicate & Compact `gce10` Storage and Pin Root Podman Units**:
   - Replace `/opt/web-reader/.next/standalone/data` with relative symlink `../../data` (reclaiming `2.0 GiB` while preserving fallback resolution) and remove `.next/cache/webpack` (`86 MiB`).
   - Remove orphaned `/var/log/pods`, `/home/oracle/.npm/_cacache`, and `/home/oracle/.cache/node-gyp`, cap `journald` at `SystemMaxUse=32M` (`/etc/systemd/journald.conf.d/size-cap.conf`), and WAL-safe compact idle `32 KB`-page Antigravity SQLite DBs on `gce10` to `4 KB` pages without deleting conversations.
   - Pin `/etc/systemd/system/upload-proxy.service` to `docker.io/library/caddy@sha256:98eb57d882ccd5213d1688764db10c1ca2c58a1ca3a6717a3411ad798f7a423a` (`v2.11.4`) and `/etc/systemd/system/upload-backend.service` to `docker.io/mayth/simple-upload-server@sha256:4eeefa501ff64bbbd360c91bd74d03e064fdb2249ce36ee233d89809c1f5bb7b`, remove floating `:latest` tags from root Podman and the unused duplicate `simple-upload-server` image from `oracle` rootless Podman, and keep GCP VPC firewall + raw `iptables` (`wg1`) without starting `firewalld`.

---

## 3. Consequences

* **Positive**: Eliminates container write access to `arm10` host `agy` binaries, `.gemini` state, and `.config` credentials; bounds `review-server` ephemeral `agy` worker scratch space to `1Gi`; reclaims >`2.3 GiB` on `gce10` and removes floating `:latest` tags on root Podman services without adding `firewalld` RAM overhead or disrupting active `wg1` VPN NAT.
* **Operational Notes**: `review-server` relies on host-side `agy` OAuth token refreshes remaining synchronized via the read-only `/home/node/.gemini` mount; future Next.js standalone rebuilds on `gce10` should avoid duplicating `/opt/web-reader/data` inside `.next/standalone/data`.
