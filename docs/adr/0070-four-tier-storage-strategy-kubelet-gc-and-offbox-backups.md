# ADR-0070: Four-Tier Storage Strategy, Kubelet GC/Log Caps, and 3-2-1 Off-Box Backups

* **Status**: 🟢 Accepted
* **Date**: 2026-12-25
* **Authors**: Thang Hoang & Antigravity

---

## 1. Context & Problem Statement

A fleet-wide storage review of the OCI Kubernetes cluster (`arm10`, `amd11`) and edge gateway (`amd10`) exposed six structural risks under the locked **200 GB** OCI Always Free Block Storage quota (`194 / 200 GB` allocated across `arm10` 100 GB, `amd11` 47 GB, `amd10` 47 GB via `always-free-payg-guardrail`):

1. **Same-Disk Backup Single Point of Failure**: `CronJob/nightly-fleet-backup` wrote `2.07 GiB` (`8 × 258 MiB`) to `arm10:/opt/backups` — the exact same XFS root volume holding primary databases — while omitting `mongodb` and `collab-mcp` and re-archiving `159 MiB` of regenerable `anythingllm/vector-cache`, `anythingllm/models`, and `stalwart/logs` every night.
2. **Uncapped Kubelet GC & Host Logs**: `/etc/rancher/k3s/config.yaml` left Kubelet at its `85%` image-GC threshold (`25 GB` containerd store on `arm10`) and `5 × 10 MiB` per-container logs (`228 MiB` `/var/log/pods`, including `41 MiB` of CoreDNS missing-glob warnings every 15s); `journald` lacked `SystemMaxUse` (`447 MiB` on `arm10`); `amd11:/opt/nfs/mongodb/mongod-data/logs/mongodb-healthcheck.log` grew unrotated to `62 MiB`; and `amd10:/opt/hugo-blog/repo/.git/logs/HEAD` grew to `45.3 MiB`.
3. **Unbounded `emptyDir` Volumes & High-Cardinality TSDB Bloat**: Workloads lacked `emptyDir.sizeLimit`, and `vmagent` ingested ~52,000 unused `apiserver_*_bucket` and `etcd_request_duration_seconds_bucket` histogram series (`4.8 GiB` in `/opt/victoriametrics`).
4. **Control-Plane & `agy` SQLite Fragmentation**: K3s `kine` `state.db` + `-wal` occupied `124 MiB` (`43.4%` freelist + `50.7 MiB` WAL) for `17 MiB` of live state, and `778 / 794` Antigravity SQLite conversation DBs on `arm10` used uncompacted `32 KB` pages.
5. **Untapped Free Off-Box Tiers**: `amd11` had `31 GB` free disk (already serving NFSv4.2 to `arm10` per `ADR-0065`) and OCI Always Free Standard Object Storage (`20 GB`) was unused.

---

## 2. Decision

Adopt a **Four-Tier \$0/mo Storage Strategy**:

1. **Tier 1 — Local XFS on `arm10` (`/opt/*`)**: Reserved strictly for `fsync`/`mmap`/byte-lock engines (`postgres`, `stalwart`, `weaviate`, `openviking`, `victoriametrics`, `victorialogs`, `pulsar`, `vaultwarden`, `forgejo`, K3s `kine`). Enforce Kubelet guardrails via `/etc/rancher/k3s/config.yaml` (`image-gc-high-threshold=70`, `image-gc-low-threshold=55`, `container-log-max-size=5Mi`, `container-log-max-files=2`), `journald` caps (`100M` `arm10`, `32M` 1 GB nodes), `ConfigMap/coredns-custom` in `kube-system`, `amd11` `logrotate` for `mongodb-healthcheck.log`, `amd10` `core.logAllRefUpdates=false` + reflog GC, offline K3s `kine` `wal_checkpoint(TRUNCATE)` + `VACUUM`, and WAL-safe `32 KB -> 4 KB` compaction of idle `agy` SQLite DBs (`--no-prune-chats`).
2. **Tier 2 — Intra-VCN NFSv4.2 on `amd11` (`10.0.0.10:/opt/nfs/backups`)**: Export `/opt/nfs/backups` (`0700`, `root:root`, restricted to `10.0.0.216`) and bind static `PersistentVolume/fleet-backups-nfs-pv` + `PersistentVolumeClaim/fleet-backups-nfs-pvc` (`nfs-storage`, `Retain`, `nfsvers=4.2`) to `CronJob/nightly-fleet-backup` (7-day hot retention), reclaiming `2.07 GiB` from `arm10`.
3. **Tier 3 — Off-Host OCI Always Free Object Storage (`storage.tf`)**: Provision `oci_objectstorage_bucket.fleet_backups` (`vinhthang-fleet-backups`, `NoPublicAccess`, `Standard`, `versioning = "Disabled"`, `prevent_destroy = true`), a 14-day `DELETE` lifecycle policy (`oci_objectstorage_object_lifecycle_policy.fleet_backups_retention`), and a write-only `AnyObjectWrite` Pre-Authenticated Request (`oci_objectstorage_preauthrequest.fleet_backups_write_par`) stored in retained `Secret/fleet-backup-secret` (`createSecret: false`, `helm.sh/resource-policy: keep`).
4. **Tier 4 — Bounded Ephemeral Storage & TSDB Hygiene**:
   - Upgrade `CronJob/nightly-fleet-backup` to a 3-stage pipeline: `pg-dump` (`pgvector:pg18`), `mongo-dump` (`percona-server-mongodb:8.0.26-11`, `--oplog --gzip`), and `backup` (`alpine/k8s:1.31.0`, `umask 077`, Python `tarfile` excluding `anythingllm/vector-cache`, `anythingllm/models`, and `stalwart/logs`, adding `collab-mcp`, uploading via write-only `OCI_BACKUP_PAR_URL`).
   - Add `emptyDir.sizeLimit` to `ai-incident-commander` (`1Gi`), `rex-webui` (`128Mi`), `daily-ai-briefing` (`128Mi`), and `nightly-fleet-backup` (`1Gi`).
   - Drop unused `apiserver_*_bucket` and `etcd_request_duration_seconds_bucket` series in `victoria-metrics-agent.remoteWrite[0].urlRelabelConfig`.
   - Sync `values.yaml` to live GHCR rollout baselines (`collab-mcp:v0.12.0`, `ai-incident-commander@sha256:e6885b9...`).

---

## 3. Consequences

* **Positive**: Achieves true 3-2-1 off-box disaster recovery (`arm10` primary -> `amd11` NFS 7d -> OCI Object Storage 14d) at **\$0/mo**, includes consistent MongoDB `--oplog` and `collab-mcp` backups, reclaims >`5 GiB` across OCI nodes, eliminates `25 GB` runaway image retention and CoreDNS/MongoDB/Hugo log leaks, and slashes VictoriaMetrics histogram series cardinality.
* **Negative / Operational Notes**: Write-only OCI PAR expires per `var.backup_par_expiration` (`2028-12-31T00:00:00Z`) and must be rotated via Terraform + `Secret/fleet-backup-secret` prior to expiry; `nightly-fleet-backup` NFS writes depend on `amd11` availability (`hard` NFSv4.2 mount).
