# ADR-0066: Deploy Multi-Host Rex WebUI (`rex.vinhthang.dev`) on `arm10`

* **Status**: 🟢 Accepted
* **Date**: 2026-12-06
* **Authors**: Thang Hoang & Antigravity

---

## 1. Context

Superlogical Rex (`rex 1.0.1`, `api_revision: 31`) manages persistent terminal sessions on `arm10` and `gce10` (`10.10.0.5` and `10.10.0.4` over WireGuard), but requires either native desktop `Rex.app` or local CLI access over SSH. Accessing and driving multi-pane Rex terminals, `OSC 7501` agent status notifications, and file transfers from any browser or mobile device requires a lightweight web gateway deployed cleanly on `arm10` K3s (`24 GB` RAM, `arm64`) behind the fleet's Google OAuth2 SSO edge perimeter.

Mobile browsers introduce an additional risk: auto-fitting a narrow phone viewport (`< 900px`) into an active desktop pane shrinks shared remote PTYs via `session.own_block`.

---

## 2. Decision

1. **Deploy Standalone Go + Ghostty-VT WASM Workbench (`vinhthang/rex-webui:v0.1.0`) on `arm10`**:
   * Package the Go BFF + embedded React/`xterm.js` WebGL2 + WebAssembly `GHOSTSNP` (`CRC32C`) snapshot validator as a pinned multi-arch image (`ghcr.io/vinhthang/rex-webui@sha256:c58c6a0e1d58230836be4e2ea366c6d7fd33dcff751a6df1a426ad5f10c739e2`) on `arm10` in namespace `apps`, listening on dedicated non-`8080` port `8767` (`NodePort 30018`, `20m/32Mi` requests, `250m/96Mi` limits).
   * Enforce `runAsNonRoot: true` (`UID 1000`), `readOnlyRootFilesystem: true`, `allowPrivilegeEscalation: false`, and `capabilities.drop: [ALL]`.
   * Register `rex-webui` in `charts/vinhthang-fleet/files/receiver.py` (`ALLOWED_CUSTOM_SERVICES`) for automated GHCR rollouts (`ADR-0060`).
2. **Unified Command-Restricted SSH `dial-stdio` Transport**:
   * Connect from inside the unprivileged pod to `opc@10.10.0.5:22` (`arm10`) and `oracle@10.10.0.4:22` (`gce10`) using `golang.org/x/crypto/ssh` executing `/usr/bin/rex __internal dial-stdio`, verified against pinned `known_hosts` (`rex-webui-secrets`, annotated with `helm.sh/resource-policy: keep`).
   * Restrict the SSH public key in remote `authorized_keys` via `command="/usr/bin/rex __internal dial-stdio",no-port-forwarding,no-X11-forwarding,no-agent-forwarding` so compromise of the key cannot execute arbitrary shell commands outside Rex's protocol daemon.
3. **Zero-Trust Edge Ingress & Non-Destructive Mobile Observer Mode**:
   * Route `rex.vinhthang.dev` in `caddy/Caddyfile` through `import sso_auth` (`auth.vinhthang.dev`), injecting `X-Proxy-Auth-Secret` (`review-proxy-auth-secret`) and `X-Auth-Request-Email` while keeping `/api/health` unauthenticated with `import strip_auth_headers`.
   * Enforce constant-time `X-Proxy-Auth-Secret`, `REX_WEBUI_ALLOWED_EMAILS`, and WebSocket `Origin` checks inside the Go BFF (`401`/`403` on direct intra-VCN bypass attempts).
   * Default mobile viewports (`< 900px`) to non-destructive Observer Mode (never claiming `session.own_block` unless `"Claim Size"` is explicitly toggled), paired with a touch modifier keybar, cross-host `OSC 7501` Inbox, and `rex.data.bytes.v1` file transfers.

---

## 3. Consequences

* **Positive**: Stateless server pass-through keeps `arm10` pod memory under `~25–32 MiB`; mobile access never clobbers desktop PTY widths; SSH command restriction limits blast radius if pod credentials leak; full automated GHCR + Helm GitOps parity.
* **Negative**: Initial SSH secret `rex-webui-secrets` must be seeded once per `ADR-0052` before first pod schedule; Edge DNS `rex.vinhthang.dev` + `scripts/gitops-sync.sh` sync exposes the external domain.
* **Neutral**: Local dev `--dev-local` continues supporting `ssh-exec://` ProxyJump aliases and local `unix://` sockets without proxy secrets.
