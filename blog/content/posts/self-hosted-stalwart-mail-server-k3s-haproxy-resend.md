---
title: "Self-Hosting a Full Domain Mail Server on Free-Tier ARM64 K3s with Stalwart, HAProxy PROXY-v2, SnappyMail, and Resend"
description: "How we deployed Stalwart v1.3.1, SnappyMail, amd10 HAProxy PROXY-v2 passthrough, and Resend SMTP relay on $0/month OCI ARM64 K3s."
summary: "Running full *@vinhthang.dev inbound MX, IMAPS, JMAP, CalDAV/CardDAV, and SSO Webmail in ~160 MiB RAM on arm10 behind a 1 GB amd10 edge gateway—plus the real ACME, JMAP, and OCI bugs we hit."
author: "Thang Hoang"
date: "2026-12-18T18:45:00+07:00"
lastmod: "2026-12-30T19:15:00+07:00"
draft: false
showToc: true
TocOpen: false
categories: ["Cloud Architecture", "DevOps", "Security", "Self-Hosting"]
tags: ["Stalwart", "Email", "Kubernetes", "K3s", "HAProxy", "Caddy", "Resend", "SnappyMail", "Oracle Cloud", "Always Free"]
faq:
  - question: "Why use HAProxy on amd10 instead of routing mail directly through Caddy?"
    answer: "Stock Caddy only speaks Layer 7 HTTP/HTTPS and cannot proxy raw TCP mail protocols (SMTP 25, SMTPS 465, Submission 587, IMAPS 993). A lightweight HAProxy daemon (~10 MiB RAM) on amd10 forwards those four ports to arm10 with PROXY Protocol v2 (send-proxy-v2), preserving real sender IPs for SPF, DNSBL, and rate limits while Stalwart terminates Let's Encrypt TLS natively."
  - question: "How do you send external email from Oracle Cloud when outbound port 25 is blocked?"
    answer: "Inbound MX (port 25) and all mailboxes are 100% self-hosted on Stalwart, while outbound mail to external domains routes over implicit TLS port 465 through Resend (smtp.resend.com, $0/month for 3,000 emails/month). Because Resend isolates its bounce MX and SPF onto send.vinhthang.dev, the apex vinhthang.dev domain keeps MX 10 mail.vinhthang.dev with zero DNS conflict."
  - question: "Why did Stalwart's Let's Encrypt HTTP-01 order initially fail with Cloudflare 525 errors?"
    answer: "Stalwart v1.3.1 automatically requests a 5-SAN certificate covering mail, autoconfig, autodiscover, mta-sts, and ua-auto-config.vinhthang.dev. Because our zone had a proxied wildcard *.vinhthang.dev, the four companion hostnames hit Caddy before it had a site block for them. Adding a discovery-only Caddy block for those four hosts let Let's Encrypt validate all five SANs immediately."
  - question: "How does non-root Stalwart (UID 2000) bind privileged mail ports like 25 and 993 in Kubernetes?"
    answer: "Setting allowPrivilegeEscalation: false enables PR_SET_NO_NEW_PRIVS in the Linux kernel, which strips file capabilities like setcap cap_net_bind_service=+ep on exec. Adding the Kubernetes safe pod sysctl net.ipv4.ip_unprivileged_port_start=0 lets UID 2000 bind ports 25, 465, 587, and 993 cleanly without root privileges."
---

Conventional wisdom says **"never self-host email"**—and on a `$0/month` Oracle Cloud Always Free K3s cluster, the obstacles look even steeper:

1. **Outbound TCP port `25` is blocked** on OCI egress, and cloud NAT Gateway IPs have no custom `PTR` (reverse DNS) records, guaranteeing instant spam-folder exile at Gmail and Outlook.
2. **Classic mail stacks eat gigabytes of RAM**: Postfix + Dovecot + Rspamd + ClamAV + Redis + webmail easily consumes 2–4 GiB RAM and half a dozen fragile config syntaxes.
3. **Our public edge gateway (`amd10`) only has 1 GB RAM**, while our 24 GB ARM64 powerhouse (`arm10`) sits behind it (`10.0.0.216`). Naive TCP port forwarding from `amd10` to `arm10` replaces every remote mail server's IP with `10.0.0.235`, breaking `SPF`, `DNSBL`, and `auto-ban`.

In **`ADR-0068`**, we solved all three cleanly—running a full `*@vinhthang.dev` mail, JMAP, CalDAV/CardDAV, and SSO Webmail stack in **~160 MiB combined RAM on `arm10`** and **`<10 MiB` on `amd10`**, with verified **TLSv1.3** across ports `25`, `465`, `587`, `993`, and `443`.

---

## 1. Architecture: Split Edge (`amd10`) + Rust Mail Core (`arm10`) + Resend Outbound

Instead of fighting OCI port-25 blocks or cramming a mail server onto a 1 GB edge VM, we separated **L4/L7 ingress**, **mail storage/protocols**, and **outbound IP reputation**:

```mermaid
flowchart TD
    Internet["Internet MTAs & Mail Clients"]
    Browser["User Browser (Google SSO)"]
    Resend["Resend Smarthost (smtp.resend.com:465)"]

    subgraph Edge["amd10 Edge Gateway (152.70.101.162 / 10.0.0.235 • 1 GB RAM)"]
        HAProxy["HAProxy L4 TCP Passthrough (send-proxy-v2 :25/:465/:587/:993)"]
        Caddy["Caddy L7 HTTPS + Google OAuth2 SSO (:80/:443)"]
    end

    subgraph K3s["arm10 K3s Control Plane (10.0.0.216 • 24 GB RAM • apps ns)"]
        SvcL4["Service/stalwart-mail-ingress (externalTrafficPolicy: Local :30020-30023)"]
        SvcHTTP["Service/stalwart (:30019 -> :8090 + ClusterIP :4190)"]
        Stalwart["Stalwart v1.3.1 (UID 2000 • RocksDB /opt/stalwart)"]
        Snappy["SnappyMail v3.3.1 (:30024 -> :8888)"]
        Fleet["Forgejo / Vaultwarden / Grafana (opt-in :587)"]
    end

    Internet -->|"TCP 25, 465, 587, 993"| HAProxy
    HAProxy -->|"PROXY v2 over VCN"| SvcL4
    SvcL4 --> Stalwart

    Browser -->|"HTTPS mail & webmail.vinhthang.dev"| Caddy
    Caddy -->|"ACME / JMAP / DAV / SSO WebAdmin"| SvcHTTP
    SvcHTTP --> Stalwart
    Caddy -->|"SSO Webmail"| Snappy

    Snappy -->|"IMAPS :993 & SMTPS :465 via 10.0.0.235"| HAProxy
    Snappy -->|"ClusterIP ManageSieve STARTTLS :4190"| SvcHTTP
    Fleet -.->|"Opt-in STARTTLS :587 via 10.0.0.235"| HAProxy
    Stalwart -->|"Implicit TLS :465"| Resend
```

### Why These Four Choices Fit Together

* **Stalwart Mail Server (`v1.3.1`, Rust, `linux/arm64`)**: One statically-linked binary gives us SMTP (`25/465/587`), IMAPS (`993`), JMAP, CalDAV/CardDAV, ManageSieve (`4190`), built-in spam filtering, DKIM/DMARC/ARC signing, and a Leptos WebAdmin UI in ~120 MiB RAM. We chose embedded **RocksDB + filesystem blobs** on `/opt/stalwart`—backed up nightly by `CronJob/nightly-fleet-backup` into our **3-2-1 off-box DR pipeline** (`ADR-0070`: `arm10` primary → `amd11` NFSv4.2 7-day hot retention → OCI Always Free Object Storage 14-day retention via write-only PAR, excluding regenerable `stalwart/logs`)—so mail delivery stays up even if PostgreSQL 18 restarts during heavy `pgvector` indexing.
* **HAProxy (`3.0.5`) on `amd10` with `PROXY Protocol v2`**: Stock Caddy only proxies HTTP/HTTPS (Layer 7). HAProxy sits beside Caddy on `amd10` (`maxconn 512`, `<10 MiB` RSS) and forwards TCP `25`, `465`, `587`, and `993` to `Service/stalwart-mail-ingress` (`externalTrafficPolicy: Local`, NodePorts `30020–30023`) with **`send-proxy-v2 check check-send-proxy`**. Stalwart trusts `overrideProxyTrustedNetworks = {"10.0.0.235/32": true}` *exclusively* on those 4 mail listeners, so it sees every remote MTA's real IP for SPF/DNSBL checks while terminating TLS natively on `arm10`.
* **Resend (`ap-northeast-1`) as Outbound Smarthost (`$0/month`)**: Resend's free tier gives 3,000 emails/month over implicit TLS port `465` (`smtp.resend.com`), completely bypassing OCI's outbound port-`25` restriction. Crucially, Resend places its bounce `MX` and SPF record on **`send.vinhthang.dev`**—leaving root `vinhthang.dev` free for `MX 10 mail.vinhthang.dev`.
* **SnappyMail (`v3.3.1`) behind Google SSO**: Gives us a snappy ~40 MiB browser webmail UI at `webmail.vinhthang.dev` protected by our central `(sso_auth)` forward-auth portal (`auth.vinhthang.dev`), using `hostAliases` (`10.0.0.235 → mail.vinhthang.dev`, the same zero-hairpin VCN pattern from `ADR-0067`) for strict Let's Encrypt TLS verification on `IMAPS :993` and `SMTPS :465`.

---

## 2. Deterministic Pre-Start Bootstrap (`init-registry`) Instead of Fragile `postStart` Races

In Stalwart `v1.3.1`, configuration lives inside RocksDB and is managed through its JMAP registry API (`urn:stalwart:jmap` with `x:`-prefixed methods like `x:Bootstrap/set` and `x:NetworkListener/set`).

A naive `lifecycle.postStart` script hits three brutal traps on Kubernetes:
1. **Default port `8080` collision**: Stalwart's initial setup binds HTTP on `8080`—which violates our fleet port-`8080` ban (`ADR-0040`) and causes `livenessProbe` on `:8090` to crash-loop the pod before `postStart` can remap listeners.
2. **Port `587` (`submission`) does not exist by default**: Upstream Stalwart `v1.3.1` creates 7 default listeners (`25`, `465`, `993`, `995`, `4190`, `443`, `8080`), omitting STARTTLS port `587`—which breaks `Forgejo`, `Vaultwarden`, and `Grafana` SMTP clients unless explicitly created.
3. **Listener changes require a restart**, and leaving `STALWART_RECOVERY_ADMIN` set in steady state bypasses 2FA.

Our solution in `charts/vinhthang-fleet/templates/apps/stalwart.yaml` runs a clean, ephemeral **`initContainer` (`init-registry`)** bound strictly to `127.0.0.1:18090` before the main container ever starts:

```yaml
# Excerpt from charts/vinhthang-fleet/templates/apps/stalwart.yaml
securityContext:
  runAsNonRoot: true
  runAsUser: 2000
  runAsGroup: 2000
  fsGroup: 2000
  sysctls:
    - name: net.ipv4.ip_unprivileged_port_start
      value: "0"
```

Inside `init-registry`:
1. If `/etc/stalwart/config.json` does not exist yet, it starts Stalwart briefly on `127.0.0.1:18090`, calls `x:Bootstrap/set` for `mail.vinhthang.dev` / `vinhthang.dev`, and cleanly shuts it down (`SIGTERM`).
2. In Phase 2, it starts Stalwart in loopback-only recovery mode and reconciles:
   - `x:Http/set` → `clientIpSource: "xForwardedFor"`, `forwardedHops: 1` (preventing internet scanners from triggering Stalwart `auto-ban` against Caddy's internal IP!),
   - `x:AcmeProvider/set` → `challengeType: "Http01"` (zero Cloudflare DNS write token stored in K8s Secrets!),
   - `x:NetworkListener/set` → upserts `http :8090`, `smtp :25`, `submissions :465`, `submission :587`, `imaps :993`, `sieve :4190` (with `10.0.0.235/32` PROXY-v2 trust strictly on the 4 L4 mail ports) and destroys unused `https`/`pop3s`/`imap` listeners,
   - `x:MtaRoute/set` + `x:MtaOutboundStrategy/set` → wires the `resend` relay (`smtp.resend.com:465`, implicit TLS, reading `SMTP_RELAY_PASSWORD` from `EnvironmentVariable`) for all non-local recipient domains.
3. Finally, `init-registry` exits `0`, and the main `stalwart` container boots straight into its final ports with zero restarts and zero `STALWART_RECOVERY_ADMIN` active in steady state.

---

## 3. Five Real Production Gotchas We Caught Live (and How We Fixed Each)

Even after passing 51 offline `pytest` fitness checks and an independent code review, real-world mail infrastructure surfaced five crisp lessons worth keeping in your pocket:

### Gotcha 1: `allowPrivilegeEscalation: false` Strips `setcap cap_net_bind_service`
Upstream `stalwartlabs/stalwart:v1.3.1` runs as `UID 2000` and relies on `setcap 'cap_net_bind_service=+ep' /usr/local/bin/stalwart` to bind ports `< 1024`. Under Kubernetes `allowPrivilegeEscalation: false` (`PR_SET_NO_NEW_PRIVS`), the Linux kernel ignores file capabilities on `execve`—causing `Permission denied` on ports `25`, `465`, `587`, and `993`. Adding the safe pod sysctl **`net.ipv4.ip_unprivileged_port_start: "0"`** lets `UID 2000` bind all four privileged mail ports cleanly while keeping `runAsNonRoot: true` and `allowPrivilegeEscalation: false`.

### Gotcha 2: Cloudflare's Proxied Wildcard `*.vinhthang.dev` + Stalwart's 5-SAN ACME Order
When Stalwart launched its very first Let's Encrypt `http-01` order, it didn't ask only for `mail.vinhthang.dev`—it requested a unified 5-SAN certificate:

```text
["autoconfig.vinhthang.dev", "autodiscover.vinhthang.dev", "mail.vinhthang.dev", "mta-sts.vinhthang.dev", "ua-auto-config.vinhthang.dev"]
```

Because `mail.vinhthang.dev` was explicitly set to **DNS Only (Grey Cloud)** while `*.vinhthang.dev` remained **Proxied (Orange Cloud)**, the four discovery subdomains hit Caddy on `amd10` before Caddy knew about them—causing Cloudflare `525` errors during ACME validation!

Adding a dedicated discovery-only block in `caddy/Caddyfile` fixed ACME validation in under 30 seconds and gave us automatic Thunderbird/Apple/Outlook client discovery and MTA-STS for free:

```caddy
# 22b. Stalwart Autoconfig, Autodiscover & MTA-STS Companion Hosts (ACME HTTP-01 + Discovery Only)
autoconfig.vinhthang.dev, autodiscover.vinhthang.dev, mta-sts.vinhthang.dev, ua-auto-config.vinhthang.dev {
    import security_headers

    @discovery path /.well-known/* /autodiscover/* /mail/config-v1.1.xml
    handle @discovery {
        reverse_proxy 10.0.0.216:30019 {
            import strip_auth_headers
        }
    }

    handle {
        respond 404
    }
}
```

### Gotcha 3: OAuth `/auth/*` Must Bypass Google SSO on `mail.vinhthang.dev`
Stalwart's `/.well-known/oauth-authorization-server` advertises `/auth/token` for native JMAP and CalDAV/CardDAV clients. If Caddy's Google OAuth2 `(sso_auth)` gate catches `/auth/*`, native mail apps get a `302` redirect to `auth.vinhthang.dev` instead of an OAuth token. Passing `/.well-known/*`, `/healthz/*`, `/jmap*`, `/dav*`, `/auth/*`, `/autodiscover/*`, and `/mail/config-v1.1.xml` with `(strip_auth_headers)` keeps native apps working while `/admin` and `/account` remain strictly behind Google SSO.

### Gotcha 4: HAProxy Health Checks Need `check-send-proxy`
Because Stalwart expects a PROXY Protocol v2 header on every TCP connection arriving from `10.0.0.235`, a plain HAProxy `check` probe opens a raw TCP socket *without* a PROXY header—flooding Stalwart logs with `ProxyError` warnings every 15 seconds. Adding **`check check-send-proxy`** on each backend server in `haproxy/haproxy.cfg` keeps health probes 100% protocol-clean.

### Gotcha 5: ManageSieve (`4190`) Requires `STARTTLS` (`type: 2`) in SnappyMail
Stalwart disables plaintext auth on ManageSieve by default (`NO (ENCRYPT-NEEDED)`). Seeding SnappyMail's `vinhthang.dev.json` with `"type": 2` (`STARTTLS`) for internal `stalwart.apps.svc.cluster.local:4190`—and explicitly setting `"verify_peer": true, "verify_peer_name": true` on `IMAP :993` and `SMTP :465`—gives SnappyMail working Sieve filter management and strict Let's Encrypt verification.

---

## 4. End-to-End Verification & Opt-In Fleet SMTP

Once deployed and verified with our offline architectural fitness suite (`51/51` `pytest` checks covering Helm policies, Caddy SSO rules, HAProxy `send-proxy-v2`, OCI `network.tf` ports, and `ADR-0068`), every public endpoint checked out green on the first live probe:

```text
mail /healthz/live -> HTTP 200 (TLS 0)
mail /admin        -> HTTP 302 -> https://auth.vinhthang.dev/oauth2/start?rd=https://mail.vinhthang.dev/admin
webmail /          -> HTTP 302 -> https://auth.vinhthang.dev/oauth2/start?rd=https://webmail.vinhthang.dev/
port 25  (MX)      -> VERIFIED TLSv1.3 | issuer=Let's Encrypt | mail.vinhthang.dev in SANs=True
port 465 (SMTPS)   -> VERIFIED TLSv1.3 | issuer=Let's Encrypt | mail.vinhthang.dev in SANs=True
port 587 (STARTTLS)-> VERIFIED TLSv1.3 | issuer=Let's Encrypt | mail.vinhthang.dev in SANs=True
port 993 (IMAPS)   -> VERIFIED TLSv1.3 | issuer=Let's Encrypt | mail.vinhthang.dev in SANs=True
```

And because we wired opt-in `smtp.enabled: false` blocks into `Forgejo`, `Vaultwarden`, and `Grafana` (all targeting `mail.vinhthang.dev:587` over internal VCN `hostAliases` with retained `Secret/stalwart-app-smtp-secret`), turning on notifications across the entire cluster is now a single boolean flip in `values.yaml`.

For the full copy-pasteable setup commands, DNS table, and day-2 troubleshooting runbook, see `docs/mail-server-setup.md` in the OCI repository.

---

## Frequently Asked Questions

### Why use HAProxy on amd10 instead of routing mail directly through Caddy?
Stock Caddy only speaks Layer 7 HTTP/HTTPS and cannot proxy raw TCP mail protocols (SMTP `25`, SMTPS `465`, Submission `587`, IMAPS `993`). A lightweight HAProxy daemon (~10 MiB RAM) on `amd10` forwards those four ports to `arm10` with PROXY Protocol v2 (`send-proxy-v2`), preserving real sender IPs for SPF, DNSBL, and rate limits while Stalwart terminates Let's Encrypt TLS natively.

### How do you send external email from Oracle Cloud when outbound port 25 is blocked?
Inbound MX (port `25`) and all mailboxes are 100% self-hosted on Stalwart, while outbound mail to external domains routes over implicit TLS port `465` through Resend (`smtp.resend.com`, `$0/month` for 3,000 emails/month). Because Resend isolates its bounce MX and SPF onto `send.vinhthang.dev`, the apex `vinhthang.dev` domain keeps `MX 10 mail.vinhthang.dev` with zero DNS conflict.

### Why did Stalwart's Let's Encrypt HTTP-01 order initially fail with Cloudflare 525 errors?
Stalwart `v1.3.1` automatically requests a 5-SAN certificate covering `mail`, `autoconfig`, `autodiscover`, `mta-sts`, and `ua-auto-config.vinhthang.dev`. Because our zone had a proxied wildcard `*.vinhthang.dev`, the four companion hostnames hit Caddy before it had a site block for them. Adding a discovery-only Caddy block for those four hosts let Let's Encrypt validate all five SANs immediately.

### How does non-root Stalwart (UID 2000) bind privileged mail ports like 25 and 993 in Kubernetes?
Setting `allowPrivilegeEscalation: false` enables `PR_SET_NO_NEW_PRIVS` in the Linux kernel, which strips file capabilities like `setcap cap_net_bind_service=+ep` on `exec`. Adding the Kubernetes safe pod sysctl `net.ipv4.ip_unprivileged_port_start=0` lets `UID 2000` bind ports `25`, `465`, `587`, and `993` cleanly without root privileges.

---

> **Related in the Series:** [Upgrade Oracle Always Free ARM64 to 4 OCPU / 24 GB at $0/mo](/posts/upgrade-oracle-always-free-arm-4-ocpu-24gb-payg-zero-cost/) · [Building My Always-Free Multi-Cloud Fleet](/posts/building-my-always-free-cloud/) · [Forgejo Multi-Agent Git Control Plane](/posts/forgejo-git-control-plane-multi-agent-fleet/) · [Rex WebUI Multi-Host Terminal Workbench](/posts/rex-webui-multi-host-terminal-workbench-wasm-ssh/)
