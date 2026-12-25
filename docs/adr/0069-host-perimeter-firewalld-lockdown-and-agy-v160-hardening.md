# ADR-0069: Host Perimeter `firewalld` Lockdown, `agy-proxy` Auth Hardening & `agy v1.6.0` Model Migration

* **Status**: 🟢 Accepted
* **Date**: 2026-12-25

## Context

A cluster and host audit on `arm10`, `amd11`, and `amd10` identified four operational and security gaps:

1. **Direct Public Exposure on `arm10` & `amd11` in `10.0.0.0/24`**: Because `compute.tf` retains `ignore_changes = [create_vnic_details[0].subnet_id]`, `arm10` (`10.0.0.216`) and `amd11` (`10.0.0.10`) still sit in the OCI Internet-Gateway-routed public subnet (`10.0.0.0/24`) with live 1:1 public IPv4 addresses (`131.186.57.227` and `161.33.135.120`). Detaching those public IPs without recreating both VMs in `10.0.1.0/24` would break outbound internet egress through OCI's Internet Gateway, while leaving `firewalld`'s `public` zone open exposed `:22` (`sshd` brute-force), `:8000`, and internal ports.
2. **Unhardened Live `agy-proxy` on `arm10`**: Although `scripts/agy_proxy.py` in Git was hardened with `bearer_auth_middleware`, `AGY_ALLOW_SKIP_PERMISSIONS=false`, and `127.0.0.1` default binding, `/opt/agy-proxy/agy_proxy.py` on `arm10` still ran an older unauthenticated `0.0.0.0:8000` build with `--dangerously-skip-permissions`, and `Secret/agy-proxy-secret` had not been bootstrapped for `apps/anythingllm`. Superseded host unit `mcp-reviewer.service` was also still active.
3. **Retired `agy` Model Slugs (`v1.6.0`)**: Upgrading `agy` CLI on `arm10` to `v1.6.0` retired `gemini-3.8-flash-medium` in favor of `gemini-helium-{low,medium,high,xhigh}` and `gemini-4-hydrogen-{low,medium,high,xhigh}`, causing daily `ai-incident-commander` fleet reports and automated incident triage to fail with `invalid model selection`.
4. **Orphaned Workloads & Host Drift**: Legacy Podman containers (`amd10` `vietcalendar.service` on `:8080`, `amd11` `oauth2-proxy.service`), an unmanaged K3s `apps/error-simulator` deployment on `amd11`, stale `amd11` WireGuard interfaces (`flannel-wg` and unrotated `wg0`), retired `10.42.2.0/24` CIDR on `amd10` `wg0.conf`, duplicate `/.swapfile` mounts on `amd10`/`amd11`, a 26-day-old headless Brave browser tree on `arm10`, and failed `kdump`/`pcp` units remained active.

## Decision

1. **Zero-Downtime Host `firewalld` Perimeter Lockdown (`arm10` & `amd11`)**:
   - On `arm10`, bind internal CIDRs (`10.0.0.0/16`, `10.10.0.0/24`, `10.42.0.0/16`, `10.43.0.0/16`) and `wg0` to `trusted` (removing dead `tailscale0`), and strip `ssh` and all open TCP/UDP ports from the `public` zone so public internet inbound traffic is dropped while preserving VCN/WireGuard/K3s/ProxyJump connectivity and IGW outbound egress.
   - On `amd11`, keep K3s CIDRs (`10.42.0.0/16`, `10.43.0.0/16`) in `trusted`, move `10.0.0.0/16` and `10.10.0.0/24` to `internal` (allowing only `ssh`, `10250/tcp`, `8472/udp`, `30000-32767/tcp`, and rich rule `10.0.0.216/32 -> 2049/tcp` for `ADR-0065` NFSv4.2 isolation), and strip `ssh` and all open ports from `public`.
2. **Harden `agy-proxy` & Add Opt-In Retained `Secret/agy-proxy-secret` (`ADR-0052`)**:
   - Sync `scripts/agy_proxy.py` (with updated `agy v1.6.0` `AGY_MODEL_IDS`) to `arm10:/opt/agy-proxy/agy_proxy.py`, configure `/opt/agy-proxy/agy-proxy.env` (`chmod 600`, `AGY_PROXY_HOST=10.0.0.216`, `AGY_ALLOW_SKIP_PERMISSIONS=false`, random 32-byte `AGY_PROXY_API_KEY`), wire `EnvironmentFile=` in `agy-proxy.service`, and disable superseded `mcp-reviewer.service`.
   - Add opt-in `anythingllm.createAgyProxySecret: false` (`helm.sh/resource-policy: keep`) to `charts/vinhthang-fleet/templates/apps/anythingllm.yaml` and bootstrap `Secret/agy-proxy-secret` in `apps` namespace.
3. **Migrate `AGY_MODEL` to `gemini-helium-medium`**:
   - Update `aiIncidentCommander.model` and `reviewServer.agyModel` in `charts/vinhthang-fleet/values.yaml` (and template defaults) from `gemini-3.8-flash-medium` to `gemini-helium-medium`.
4. **Fleet Host & K3s Hygiene Cleanup**:
   - Retire `amd10` `vietcalendar.service` (`:8080`) + stale firewall ports (`8080/tcp`, `6443/tcp`, `10250/tcp`, `8472/udp`), retire `amd11` `oauth2-proxy.service`, delete unmanaged K3s `apps/error-simulator`, tear down dead `amd11` `flannel-wg`/`wg0`, strip retired `10.42.2.0/24` from `amd10` `wg0.conf` (retaining all `ADR-0047` `pc-1` cluster peers), deduplicate `/.swapfile` on `amd10`/`amd11`, terminate the orphaned headless Brave tree on `arm10`, and disable failing `kdump`/`pcp` units.

## Consequences

- **Security**: Eliminates direct internet SSH/port brute-force on `arm10`/`amd11`, enforces `10.0.0.216/32`-only NFSv4.2 access on `amd11`, closes unauthenticated `agy-proxy` RCE surface, and maintains zero default Secrets in Git (`ADR-0052`).
- **Reliability**: Restores `ai-incident-commander` daily fleet reports and automated incident triage on `agy v1.6.0`, frees ~1.7 GiB host RAM on `arm10`, removes dead keepalive traffic on `amd11`, and brings `systemctl --state=failed` to `0` across all OCI nodes.
- **Trade-off**: `arm10` and `amd11` retain their OCI ephemeral public IPv4s solely for IGW outbound egress until a future planned VM rebuild migrates their primary VNICs to `10.0.1.0/24`.
