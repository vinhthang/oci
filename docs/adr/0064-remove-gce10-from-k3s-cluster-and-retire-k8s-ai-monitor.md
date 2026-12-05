# ADR-0064: Remove `gce10` from K3s Cluster and Retire `k8s-ai-monitor`

* **Status**: 🟢 Accepted
* **Date**: 2026-12-05
* **Authors**: Thang Hoang & Antigravity

---

## 1. Context

`gce10` (GCP Always Free `e2-micro` in `us-central1-a`, `947 MiB` physical RAM) was originally joined to the `oci-k3s` cluster as a cross-cloud worker node (`ADR-0014`). Over time, all production application workloads were consolidated onto `arm10` (4 OCPUs / 24 GB RAM, `ADR-0046`) and `amd11` (`945 MiB` RAM), leaving `gce10` running:

1. **Zero production application pods** — only the `observability/vector` DaemonSet pod (`87 MiB` RSS + `15 MiB` `containerd-shim`) and an unpinned `system/anythingllm-indexer-cron` job (`nodeSelector` omitted).
2. **~334 MiB RAM overhead for K3s alone** (`k3s-agent` `140 MiB` RSS, `containerd` `92 MiB` RSS, `vector` + `containerd-shim` `102 MiB` RSS), forcing `gce10` into `359 MiB` swap usage and pushing standalone host services (`web-reader` `next-server`, `caddy`, `wg0`/`wg1`, `upload-proxy`) under memory pressure.

Simultaneously, a cluster audit identified a manually deployed, out-of-chart prototype in the `k8s-ai-monitor` namespace (`python:3.12-slim` polling every 30s, `128Mi` request / `256Mi` limit on `amd11`), whose responsibilities are already handled by the Helm-managed `system/ai-incident-commander` (`v0.6.0`, `ADR-0061`).

---

## 2. Decision

1. **Remove `gce10` from the `oci-k3s` K3s Cluster**:
   * Drain and delete node `gce10` from Kubernetes, and run `/usr/local/bin/k3s-agent-uninstall.sh` on `gce10` to reclaim ~334 MiB of physical RAM.
   * **Keep the `gce10` GCP VM and all standalone host services intact**: `caddy.service` (US-Central Hugo blog edge synced by `scripts/gitops-sync.sh`, `ADR-0016`, scraped at `10.10.0.4:2019`), `wg-quick@wg0` (mesh to `amd10`), `wg-quick@wg1` (US VPN server, `ADR-0041`), `web-reader.service` (`reader.vinhthang.dev`, `ADR-0044`), and `upload-proxy` / `upload-backend` (`podman`).
   * **Topology update (`ADR-0014`, `ADR-0048`)**: Partially supersedes `ADR-0014` (K3s worker integration retired; GCP VM, OS hardening, edge Caddy, and WireGuard remain active) and updates `ADR-0048` so the `oci-k3s` Kubernetes cluster is now a **2-node OCI-only topology (`arm10` + `amd11`)**.
2. **Pin Remaining Helm Workloads Away from `gce10`**:
   * Add `nodeSelector: kubernetes.io/hostname: {{ .Values.global.armNodeHostname }}` to `charts/vinhthang-fleet/templates/system/anythingllm-indexer-cron.yaml`.
   * Change the fallback `nodeSelector` default in `charts/vinhthang-fleet/templates/data/redis.yaml` from `"gce10"` to `.Values.global.armNodeHostname`.
3. **Retire `k8s-ai-monitor` and Clean Stale Terminated Pods**:
   * Delete the manual `k8s-ai-monitor` namespace, `ClusterRole`, and `ClusterRoleBinding` (freeing `128Mi` memory request on `amd11`).
   * Remove 7 stale terminated pods on `arm10` left behind by prior API timeouts.

---

## 3. Consequences

* **Positive**: Reclaims ~334 MiB RAM on `gce10` without disturbing US-Central blog delivery, WireGuard VPN egress, `web-reader`, or `upload-proxy`; eliminates cross-cloud Flannel VXLAN traffic over WireGuard; removes a redundant out-of-chart controller from `amd11`.
* **Negative**: `gce10` host/systemd logs are no longer shipped by the Kubernetes `vector` DaemonSet (Caddy Prometheus metrics at `10.10.0.4:2019` remain scraped by `victoriametrics`).
* **Neutral**: Terraform (`infra/gcp/`) and `scripts/gitops-sync.sh` remain unchanged because `gce10` continues operating as a standalone GCP US edge & VPN host.
