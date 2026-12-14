# ADR-0067: Internal VCN Routing for `otel-collector` `httpcheck` Probes & Target Deduplication

* **Status**: 🟢 Accepted
* **Date**: 2026-12-14
* **Authors**: Thang Hoang & Antigravity

---

## 1. Context

`otel-collector` (`charts/vinhthang-fleet/templates/observability/otel-collector.yaml`) previously polled 22 `https://*.vinhthang.dev` targets every `15s` without Pod `hostAliases`. Because CoreDNS resolved those hostnames against public DNS, every synthetic health check left `arm10` through the OCI NAT Gateway, traversed Cloudflare's public edge, and looped back into `amd10` (`152.70.101.162`)—generating **`~109k` synthetic requests/day** (`~4.5k/hr`) in Cloudflare Zone Analytics, adding WAN latency jitter, and polluting real traffic visibility.

Additionally:
1. Grafana's `EndpointDown` rule (`charts/vinhthang-fleet/templates/observability/grafana-alert-rules.yaml`) evaluates on `interval: 1m` (`for: 1m`, `reducer: last`), making `15s` probing redundant.
2. Three alias hostnames (`blog.vinhthang.dev`, `vietcalendar.vinhthang.dev`, `attention.vinhthang.dev/api/health`) duplicated already-probed upstreams.
3. Newer fleet endpoints (`git.vinhthang.dev/api/healthz` from `ADR-0058` and `rex.vinhthang.dev/api/health` from `ADR-0066`) were missing from synthetic monitoring, and `Deployment/otel-collector` lacked a `checksum/config` pod annotation to trigger automatic rollouts on `ConfigMap/otel-collector-config` edits.

---

## 2. Decision

1. **Pin `*.vinhthang.dev` `httpcheck` Probes Internally to `amd10` (`10.0.0.235:443`)**:
   * Configure `otelCollector.edgeGatewayInternalIp: "10.0.0.235"` in `charts/vinhthang-fleet/values.yaml` and inject Pod `hostAliases` on `Deployment/otel-collector` from a single `$vcnTargets` list covering all 21 `vinhthang.dev` hostnames.
   * Probes continue dialing `https://<host>:443` with full TLS SNI and Let's Encrypt certificate verification against `amd10` Caddy over the OCI VCN (`10.0.0.0/16`), eliminating Cloudflare hair-pin traffic (`0` synthetic Cloudflare requests).
2. **Align Probe Cadence & Deduplicate Targets**:
   * Set `otelCollector.httpcheckInterval: "60s"` and `otelCollector.httpcheckTimeout: "10s"` (matching Grafana's `1m` evaluation interval and accommodating cross-cloud `reader.vinhthang.dev` WireGuard hops).
   * Remove redundant alias endpoints (`blog.vinhthang.dev`, `vietcalendar.vinhthang.dev`, `attention.vinhthang.dev/api/health`) and register `https://git.vinhthang.dev/api/healthz` and `https://rex.vinhthang.dev/api/health`.
3. **Deterministic Config Rollout Annotation**:
   * Compute `checksum/config: {{ $otelConfig | sha256sum | quote }}` from the shared `$otelConfig` string in `Deployment/otel-collector` so Helm upgrades automatically roll the pod whenever `otel-collector-config` changes.

---

## 3. Consequences

* **Positive**: Eliminates `~109k/day` synthetic NAT/Cloudflare hair-pin traffic (`~4.5k/hr` -> `0` external requests); preserves full Caddy TLS + NodePort/WireGuard path testing; adds Forgejo and Rex WebUI to `status.vinhthang.dev`; eliminates duplicate alias probes and guarantees automatic config reload on future Helm upgrades.
* **Negative**: Internal VCN `hostAliases` test `amd10` Caddy + K3s/WireGuard origins directly rather than Cloudflare DNS/Anycast availability (mitigated by Cloudflare's edge monitoring and external browsers/crawlers).
* **Neutral**: Existing `httpcheck_status` PromQL queries in `grafana.yaml`, `grafana-alert-rules.yaml`, and `daily-briefing-cronjob.yaml` remain 100% compatible without modification.
