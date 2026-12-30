---
title: "Rex WebUI (v0.5.0): A 32 MiB Go + Pure-Go WebAssembly Terminal Workbench Over Command-Restricted SSH"
description: "How we built Rex WebUI (v0.5.0): a 32 MiB Go + WebAssembly GHOSTSNP terminal workbench over command-restricted SSH dial-stdio, WebGL2, and Zero-Trust SSO."
summary: "Inside Rex WebUI v0.5.0: a distroless Go BFF, pure-Go WebAssembly GHOSTSNP (CRC32C) snapshot validator, command-restricted SSH dial-stdio multiplexing, VT query suppression, Kitty key routing, and bilingual voice UX."
author: "Thang Hoang"
date: "2026-12-06T18:15:00+07:00"
draft: false
showToc: true
TocOpen: false
categories: ["Systems Engineering", "Cloud Architecture", "Developer Tools", "Security"]
tags: ["Rex", "Go", "WebAssembly", "xterm.js", "SSH", "WireGuard", "Kubernetes", "Zero-Trust", "Open Source"]
faq:
  - question: "How does Rex WebUI restrict SSH access if the Kubernetes pod secret is compromised?"
    answer: "Remote authorized_keys on arm10 and gce10 pin the pod's SSH public key to command=\"/usr/bin/rex __internal dial-stdio\" with no-port-forwarding, no-X11-forwarding, and no-agent-forwarding. Even if the rex-webui-secrets Secret leaks, the key cannot open an interactive shell or tunnel arbitrary TCP ports inside the VCN."
  - question: "Why did Rex WebUI build ghostsnp.wasm in pure Go instead of Clang or TinyGo?"
    answer: "Generating the W3C WebAssembly 1.0 module directly inside internal/wasmcodec/codec.go eliminates C/Emscripten/TinyGo toolchains from multi-arch linux/amd64 and linux/arm64 Docker builds while letting Go unit tests cross-verify Castagnoli CRC32C GHOSTSNP snapshot parsing byte-for-byte."
  - question: "Why does Rex WebUI intercept xterm.js VT queries and route physical Kitty keys separately?"
    answer: "Rex's server-side libghostty already answers VT probes locally on the PTY, so installPassiveQuerySinks silences duplicate browser replies like ^[[18;3R before they echo into shells. Meanwhile, mapKeyboardEventToClientKey preserves Vietnamese Telex/CJK IMEs and browser copy/paste while forwarding Shift+Enter and modifier chords via client.key."
---

If you run long-lived AI coding agents (`agy`, Claude, Codex) inside [Superlogical Rex](https://github.com/superlogical-ai) (`rex 1.0.1`, `api_revision: 31`) across multiple Linux hosts, native `Rex.app` or local SSH works great at your desk—until you need to inspect a stalled build from a phone, transfer a file across subnets, or monitor `OSC 7501` agent attention alerts across **both** our OCI Tokyo node (`arm10`, `4 OCPU / 24 GB ARM64`, `10.10.0.5`) and our GCP US-Central node (`gce10`, `1 GB AMD64`, `10.10.0.4`).

Exposing raw Rex daemon sockets directly to the internet was never an option, and spinning up a heavyweight Node/Electron browser gateway would waste scarce memory on our `$0/month` K3s cluster.

So in **`ADR-0066`**, we built [**Rex WebUI**](https://github.com/vinhthang/rex-webui) (now at **`v0.5.0`**, live behind Google OAuth2 SSO at `rex.vinhthang.dev`)—a stateless, distroless **Go BFF + embedded React/`@xterm/xterm` WebGL2 workbench** paired with a **pure-Go WebAssembly `GHOSTSNP` validator**, **command-restricted SSH `dial-stdio` multiplexing**, and **non-destructive mobile ergonomics** running inside **`32 MiB` RAM requested** (`96 MiB` limit).

![Rex WebUI Multi-Host Architecture](/images/diagrams/rex-webui-architecture.svg)

---

## 1. Command-Restricted SSH `dial-stdio` & Zero-Byte-Safe WebSocket Bridging

Rex speaks three WebSocket subprotocols over its control and data endpoints:
* `rex.control.v1` (`/api/control`) — JSON RPC for sessions, tiled splits, floating layers, process/port metadata, and `client.key` / `client.paste` input.
* `rex.data.terminal.v1` (`/api/data`) — Binary PTY stream carrying `DATA_WELCOME` handshakes, `GHOSTSNP` snapshots, live VT bytes, and `rex1` APC frames.
* `rex.data.bytes.v1` (`/api/data`) — Binary file upload/download channels using **0-byte binary WebSocket frames** as explicit EOF half-close signals.

Instead of running an HTTP daemon on every target host or opening SSH tunnels manually, `internal/rexconn/transport.go` unifies three dial schemes (`ssh://`, `ssh-exec://` for local `ProxyJump` development, and `unix://`) behind one `DialFunc` interface:

```mermaid
flowchart TD
    subgraph Browser["Browser Client"]
        Term["@xterm/xterm + Bytes v1"]
    end

    subgraph Edge["amd10 Edge + arm10 Pod (:8767)"]
        Caddy["Caddy sso_auth + X-Proxy-Auth-Secret"]
        WS["wsproxy.ServeHTTP<br/>(coder/websocket, 16 MiB)"]
        Pool["rexconn.Manager<br/>(Pooled *ssh.Client)"]
    end

    subgraph Targets["WireGuard wg0 Hosts"]
        Arm["arm10 (10.10.0.5)<br/>command='/usr/bin/rex __internal dial-stdio'"]
        Gce["gce10 (10.10.0.4)<br/>command='/usr/bin/rex __internal dial-stdio'"]
    end

    Term -->|"WSS + Origin Check"| Caddy --> WS -->|"singleUseHTTPClient"| Pool
    Pool -->|"SSH Session Stdio"| Arm
    Pool -->|"SSH Session Stdio"| Gce
```

Two details make this transport both secure and fast:

1. **Blast-Radius Containment via `authorized_keys`**: Inside the pod, `rexconn.Manager` authenticates via `golang.org/x/crypto/ssh` with pinned `known_hosts` (`knownhosts.New`) and reuses a single pooled `*ssh.Client` per host (reconnecting once if `client.NewSession()` hits a stale socket). Each WebSocket opens a lightweight SSH channel running `/usr/bin/rex __internal dial-stdio`. On `arm10` and `gce10`, the pod's SSH public key is locked in `authorized_keys`:
   ```text
   command="/usr/bin/rex __internal dial-stdio",no-port-forwarding,no-X11-forwarding,no-agent-forwarding ssh-ed25519 ...
   ```
   Even if the Kubernetes Secret were compromised, the key cannot spawn an interactive shell or forward arbitrary TCP ports across the VCN.
2. **Single-Use HTTP-over-Stdio & 0-Byte Frame Preservation (`internal/wsproxy/proxy.go`)**: `wsproxy.ServeHTTP` wraps the `stdioConn` inside a `singleUseHTTPClient` (`sync.Once` dialer), dials `ws://rex.local/api/{control,data}` via `github.com/coder/websocket` with `CompressionDisabled`, preserves exact `Sec-WebSocket-Protocol` negotiation, raises `SetReadLimit` to **`16 MiB`**, and explicitly guards empty binary frames:
   ```go
   // Ensure zero-length slices remain valid binary/text frames cleanly
   if data == nil {
       data = []byte{}
   }
   ```
   Without that guard, Go's WebSocket read loop or naive `bytesTransfer.ts` chunkers can confuse an empty binary EOF frame (`new Uint8Array(0)`) with a dropped socket—breaking `64 KiB` chunked uploads (`uploadRexFileBatch`) and downloads (`downloadRexFile`) that wait for `sawEof` before closing with `1000`.

---

## 2. Zero-C-Toolchain WebAssembly (`ghostsnp.wasm`) & Nonce-Checked APC Demuxing

When a terminal pane connects to `rex.data.terminal.v1`, the server does not immediately dump raw escape sequences. First, it sends a 32-byte `DATA_WELCOME` frame (`0x81`, 16-byte `reconnectToken`, `windowMs`, and a 64-bit channel `nonce`), followed by a binary **`GHOSTSNP` (`version 1`)** snapshot composed of checksummed records:

```text
[ "GHOSTSNP" (8B) ][ version=1 (u16 LE) ]
   └─► Record: [ tag (u16 LE) ][ payload_len (u32 LE) ][ crc32c (u32 LE) ][ payload ... ]
               (tag 1 = Terminal cols/rows, tag 6 = Finish; 64 MiB max payload guard)
```

We wanted deterministic, native-speed Castagnoli `CRC32C` header and record scanning in the browser without dragging Clang, Emscripten, or TinyGo into a multi-arch (`amd64` + `arm64`) Docker build.

Instead, **`internal/wasmcodec/codec.go`** (`cmd/genwasm/main.go`) emits **`ghostsnp.wasm` directly in pure Go**—a self-contained W3C WebAssembly 1.0 binary (`\x00asm\x01\x00\x00\x00`) built with Go LEB128/opcode helpers. It exports linear `memory` (`2` initial / `2048` max pages), `wasm_alloc`, `wasm_free`, `active_allocs`, `crc32c`, and `ghostsnp_scan`, and is unit-tested in Go against a pure-Go reference scanner (`ScanGHOSTSNPGo`) before Vite bundles it.

On the TypeScript side, `RexTerminalDataStream` (`web/src/protocol/dataStream.ts`) orchestrates a strict three-phase state machine so live PTY output never scrambles initial screen hydration:

1. **`snapshot`**: Buffers incoming binary chunks and calls `wasm.scan(joined)`. While `status === 'incomplete'`, it keeps accumulating without writing snapshot bytes into `@xterm/xterm`.
2. **`hydrating`**: Once `ghostsnp_scan` hits `tagFinish = 6`, any trailing bytes after `snapshotLen` are staged in `postSnapQueue`, while `fetchInitialVt()` (`terminal.format_vt`) paints the clean initial viewport.
3. **`streaming`**: Flushes `postSnapQueue` through `RexApcDemuxer` and switches to live streaming—tracking `receivedBytes` (`bigint`) so transient WebSocket drops resume cleanly with a `0x02` frame (`[reconnectToken:16][receivedBytes:u64]`).

### Nonce-Authenticated `RexApcDemuxer`
Live Rex streams interleave out-of-band control metadata (`resize`, `theme`, `child_exited`) inside VT output using Application Program Command sequences: `ESC _ rex1;<nonce>;<json> ESC \`.

`RexApcDemuxer` (`web/src/protocol/apcDemuxer.ts`) runs a four-state byte scanner (`ground` → `esc` → `apc` → `apc_esc`) that safely handles arbitrary WebSocket chunk splits without splitting multi-byte UTF-8 characters. Crucially, if an untrusted program inside the PTY prints a forged `ESC _ rex1;...` sequence whose nonce does not match `DATA_WELCOME.nonce`, the demuxer drops it silently rather than letting shell output spoof resize or theme events—while passing non-`rex1` application APCs through untouched to `@xterm/xterm`.

---

## 3. Silencing Split-Emulator VT Query Echoes (`v0.2.0`) & Physical Kitty Keys (`v0.5.0`)

Two real-world terminal bugs forced significant protocol polish between `v0.1.0` and `v0.5.0`:

### Bug 1: Late `^[[18;3R` & `;3` Garbage After TUI Exits (`v0.2.0`)
Because Rex already runs `libghostty` on the remote host, **the server answers every VT query locally on the PTY**. When `@xterm/xterm` in the browser rendered the same stream, it *also* answered `DA1`/`DA2`, `DSR` cursor position (`CSI 6 n`), `DECRQM`, Kitty keyboard queries, `XTVERSION`, and `OSC 10/11/12` color probes—and shipped those synthetic replies back over `term.onData` just as `vim`, `htop`, or an agent TUI closed, echoing `^[[18;3R` or `;3` straight into your bash prompt.

In `v0.2.0`, `installPassiveQuerySinks` (`web/src/protocol/vtInputFilter.ts`) solved this cleanly at the parser boundary:
* Registers silent no-op CSI/DCS/OSC handlers on `@xterm/xterm` for all device-attribute, cursor-report, `DECRQM`, Kitty `?u`, and `OSC 4/10/11/12 ?` queries.
* Intercepts `CSI ? 1004 h` (focus reporting) with a microtask-scoped `suppressFocus` counter so xterm's immediate synthetic `\x1b[I` / `\x1b[O` burst is dropped without disabling focus mode.
* Runs `stripTerminalReplies` inside `term.onData` as defense-in-depth.

### Bug 2: `Shift+Enter`, Physical Kitty Keys & Paste Sanitization (`v0.5.0`)
Plain VT bytes cannot express modern chords like `Shift+Enter` cleanly across TUI coding agents, yet blindly intercepting `keydown` breaks Vietnamese Telex / CJK IMEs and browser copy/paste/DevTools shortcuts.

In `v0.5.0`, `mapKeyboardEventToClientKey` (`web/src/protocol/keyMapper.ts`) introduced a deterministic three-way router inside `term.attachCustomKeyEventHandler`:
1. **`'xterm'`**: Modifier-only presses, IME composition (`isComposing`, `keyCode === 229`, `Dead`, `Process`), and unmodified single printable characters stay with `@xterm/xterm` so Telex/IME input works natively.
2. **`'browser'`**: Clipboard shortcuts (`Cmd/Ctrl+V`, `Cmd/Ctrl+C` with selection, `Cmd/Ctrl+Shift+C`), find (`Cmd/Ctrl+F`), zoom, and `F5`/`F12`/DevTools fall through to the browser.
3. **`'client_key'`**: Non-printable keys and `Ctrl`/`Alt`/`Meta` combos convert `KeyboardEvent.code` into Rex's snake_case key names (`codeToRexKey`), attach `unshifted_codepoint` and `press`/`repeat`/`release` actions, and dispatch over `control.sendClientKey` (`client.key`).

In parallel, a capture-phase `paste` listener normalizes CRLF to LF and strips unsafe C0/C1/DEL and Unicode bidirectional override characters (`U+202A`–`U+202E`, `U+2066`–`U+2069`) via `cleanPasteText` before dispatching `client.paste`.

---

## 4. Cross-Host `OSC 7501` Agent Inbox & What Real Phone Usage Changed (`v0.1.0` → `v0.5.0`)

One of the highest-leverage features of Rex WebUI lives in **`internal/hub/hub.go`**: the Go backend maintains a persistent `session.attach_all` (`event_scope: "all"`) control watcher per configured host (`arm10` and `gce10`), tracks live sessions, and aggregates `program_status_changed` / `program_status_removed` (`OSC 7501`) events into a unified **`/api/fleet/events` SSE stream** and Prometheus **`/metrics`** gauges (`rex_webui_hosts_total`, `rex_webui_hosts_online`, `rex_webui_attention_items`).

Clicking any alert in the **Agent Attention Inbox** switches hosts, attaches to the session, and focuses the exact pane—while `paneMetadata.ts` surfaces the current `cwd`, listening TCP ports, and a one-click **`selectTrustedResumeCommand`** button whenever an agent drops back to a shell.

Equally important was being honest about what **didn't** work on a phone in `v0.1.0`:
* **`v0.1.0` assumption**: Default `< 900px` mobile viewports to passive Observer Mode (`session.disown_block`) so phones never shrink desktop PTYs. In real daily use, reading wrapped 160-column desktop lines on a 390px phone screen was exhausting.
* **`v0.3.0` → `v0.5.0` reality**: We rebuilt mobile around an Antigravity-style two-screen flow (`MobileHomeScreen` → `#terminal` with `popstate` Back button support), **`visualViewport` keyboard sync** (`--vvh`, `--vvo`, `scrollTo(0, 0)`), an auto-fit `OwnershipCoordinator` with an explicit **View-Only Lock** toggle (for when you *do* want to peek without resizing a desktop pane), an unwrapped **Reader View** (`terminal.format_text`), and a **floating multi-line prompt composer**—expanded to desktop in `v0.5.0`—with **`en-US` / `vi-VN` Web Speech voice dictation** (`speechInput.ts`).

---

## 5. Zero-Trust Deployment on `arm10` Inside `32 MiB` RAM

In `charts/vinhthang-fleet/templates/apps/rex-webui.yaml` and `caddy/Caddyfile`, Rex WebUI follows every fleet governance rule from `ADR-0052`, `ADR-0053`, `ADR-0060`, and `ADR-0066`:

* **Distroless Non-Root Pod**: Built multi-arch (`linux/amd64`, `linux/arm64`) onto `gcr.io/distroless/static-debian12:nonroot` (`UID/GID 1000:1000`), `readOnlyRootFilesystem: true`, `allowPrivilegeEscalation: false`, `capabilities.drop: [ALL]`, pinned by SHA-256 digest (`ghcr.io/vinhthang/rex-webui:v0.5.0`), listening on dedicated port **`8767`** (`NodePort 30018`, avoiding `8080`), with **`20m / 32Mi`** requests and `250m / 96Mi` limits.
* **Two-Layer Zero-Trust Edge**: Caddy terminates TLS for `rex.vinhthang.dev`, routes `/api/health` through `(strip_auth_headers)`, and gates everything else with `(sso_auth)` (`auth.vinhthang.dev` Google OAuth2 Forward-Auth) injecting `X-Proxy-Auth-Secret` and `X-Auth-Request-Email`. Inside the pod, `internal/auth/middleware.go` verifies `X-Proxy-Auth-Secret` with `subtle.ConstantTimeCompare`, checks `REX_WEBUI_ALLOWED_EMAILS`, and enforces WebSocket `Origin` against `PUBLIC_BASE_URL`—returning `401`/`403` to any intra-VCN bypass attempt.
* **No-Stale-SPA Cache Headers (`v0.4.0`)**: Hashed `/assets/*` bundles serve `public, max-age=31536000, immutable`, while `index.html`, `/api/me`, `/api/hosts`, and `ghostsnp.wasm` enforce `no-cache, no-store, must-revalidate` so phones never boot a stale bundle against an upgraded Go BFF.
* **Automated GHCR Rollouts (`ADR-0060`)**: Pushing a version tag to `vinhthang/rex-webui` builds the multi-arch distroless image and triggers `gitops-webhook` (`webhook.vinhthang.dev`) to roll out the new pinned digest on `arm10` automatically, while `rex-webui-secrets` (`id_ed25519` + `known_hosts`) stays safely retained via `"helm.sh/resource-policy": "keep"`.

With `rex-webui`, a single `32 MiB` pod gives us zero-trust browser and mobile access to every persistent Rex session, agent notification, and file transfer across both OCI Tokyo and GCP Iowa—without opening a single daemon port to the public internet.

---

## Frequently Asked Questions

### How does Rex WebUI restrict SSH access if the Kubernetes pod secret is compromised?
Remote `authorized_keys` on `arm10` and `gce10` pin the pod's SSH public key to `command="/usr/bin/rex __internal dial-stdio"` with `no-port-forwarding`, `no-X11-forwarding`, and `no-agent-forwarding`. Even if the `rex-webui-secrets` Secret leaks, the key cannot open an interactive shell or tunnel arbitrary TCP ports inside the VCN.

### Why did Rex WebUI build ghostsnp.wasm in pure Go instead of Clang or TinyGo?
Generating the W3C WebAssembly 1.0 module directly inside `internal/wasmcodec/codec.go` eliminates C/Emscripten/TinyGo toolchains from multi-arch `linux/amd64` and `linux/arm64` Docker builds while letting Go unit tests cross-verify Castagnoli `CRC32C` `GHOSTSNP` snapshot parsing byte-for-byte.

### Why does Rex WebUI intercept xterm.js VT queries and route physical Kitty keys separately?
Rex's server-side `libghostty` already answers VT probes locally on the PTY, so `installPassiveQuerySinks` silences duplicate browser replies like `^[[18;3R` before they echo into shells. Meanwhile, `mapKeyboardEventToClientKey` preserves Vietnamese Telex/CJK IMEs and browser copy/paste while forwarding `Shift+Enter` and modifier chords via `client.key`.

---

* **Source & Tests**: [github.com/vinhthang/rex-webui](https://github.com/vinhthang/rex-webui) — verified with `go test -race ./...` and `pnpm --dir web test` (`vitest`).

> **Related in the Series:** [t3-rex Stateless T3 Code ↔ Rex Worktree Bridge](/posts/t3-rex-stateless-go-worktree-bridge-rex-server/) · [GCP `gce10` Cross-Cloud Outpost](/posts/gcp-always-free-oracle-linux-10-cross-cloud/) · [WireGuard `wg0` Dual-Edge Streaming](/posts/web-reader-bilingual-audio-streaming-wireguard-edge/) · [AGY Usage Monitor MCP Telemetry](/posts/agy-usage-monitor-clean-room-mcp-app-telemetry/) · [Forgejo Multi-Agent Git Control Plane](/posts/forgejo-git-control-plane-multi-agent-fleet/) · [Self-Hosted Stalwart Mail Server on ARM64 K3s](/posts/self-hosted-stalwart-mail-server-k3s-haproxy-resend/)
