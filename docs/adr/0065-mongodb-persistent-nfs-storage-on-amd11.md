# ADR-0065: Persistent NFSv4.2 Storage on `amd11` for MongoDB (`mongodb-rs0`)

* **Status**: 🟢 Accepted
* **Date**: 2026-12-05
* **Authors**: Thang Hoang & Antigravity

---

## 1. Context

The single-node Percona Server for MongoDB instance (`data/mongodb-rs0-0`, `psmdb/mongodb` in `charts/vinhthang-fleet/templates/data/mongodb.yaml`) was previously configured with `volumeSpec: emptyDir: {}`. When the pod was recreated, `/data/db` came back empty (missing `local.oplog.rs` and auth users) while the `PerconaServerMongoDB` CR still held `status.replsets.rs0.initialized: true`. This caused `psmdb-operator` to fail authentication (`SCRAM-SHA-1 AuthenticationFailed`) on every reconcile and kubelet's liveness probe (`/opt/percona/mongodb-healthcheck k8s liveness`) to restart `mongodb-rs0-0` every ~3 minutes (1,887+ restarts).

MongoDB must remain available as a shared datastore (`qa-fed-datastore-proxy`, `ADR-0047`), with persistent data stored **outside `arm10`** while keeping `mongod` compute on `arm10` (`24 GB` RAM).

---

## 2. Decision

1. **Host Persistent NFSv4.2 Storage on `amd11` (`10.0.0.10`)**:
   * Export `/opt/nfs/mongodb` (owned by `1001:1001`, mode `0750`, from `amd11`'s `31 GB` free `/` disk) via the in-kernel NFSv4.2 server (`nfs-server.service`), configured with `threads=2`, TCP-only, NFSv3 disabled (`/etc/nfs.conf.d/10-local-nfsv4.conf`).
   * Restrict NFS access strictly to `arm10` (`10.0.0.216`) in both `/etc/exports.d/mongodb.exports` (`rw,sync,no_subtree_check,no_root_squash`) and `amd11`'s `firewalld` rich rule (TCP `2049` from `10.0.0.216/32` only).
2. **Wire `nfs-storage` StorageClass & Static PV in `vinhthang-fleet`**:
   * Add `mongodb.persistence` settings in `charts/vinhthang-fleet/values.yaml` (`enabled: true`, `storageClass: nfs-storage`, `size: 5Gi`, `nfsServer: "10.0.0.10"`, `nfsPath: "/opt/nfs/mongodb"`).
   * Emit `StorageClass/nfs-storage` (`Retain`, `WaitForFirstConsumer`), `PersistentVolume/mongodb-rs0-0-nfs-pv` (`nfsvers=4.2,hard,timeo=600,retrans=2,noatime`), and update `PerconaServerMongoDB/mongodb` `spec.replsets[0].volumeSpec.persistentVolumeClaim` to bind via `matchLabels: app: mongodb-rs0-data` in `charts/vinhthang-fleet/templates/data/mongodb.yaml`.
3. **Reset `psmdb/mongodb` CR Once**:
   * Delete the stuck `psmdb/mongodb` CR and re-deploy via Helm so `psmdb-operator` cleanly initializes the replica set and auth users onto the persistent NFSv4.2 volume.

---

## 3. Consequences

* **Positive**: Eliminates the 1,887-restart `emptyDir`/auth deadlock permanently; keeps `arm10`'s local disk untouched for existing databases; adds only minimal kernel `nfsd` memory overhead (~3–5 MiB) on `amd11` over `0.63 ms` intra-VCN RTT.
* **Negative**: MongoDB persistence depends on `amd11` availability; if `amd11` reboots, `hard` NFSv4.2 mount pauses `mongod` I/O until `amd11` returns rather than corrupting WiredTiger state.
* **Neutral**: `mongod` compute remains pinned to `arm10` (`24 GB` RAM).
