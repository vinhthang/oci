# ADR-0068: Self-Hosted Domain Mail & Groupware Server (`Stalwart` + `SnappyMail`) with `amd10` HAProxy `PROXY-v2` Ingress and `Resend` Outbound Relay

* **Status**: Accepted
* **Date**: 2026-12-18

## Context

The `vinhthang.dev` fleet requires a full custom-domain mail server (`*@vinhthang.dev`) capable of receiving inbound internet `MX` email, serving personal mailboxes over modern protocols (`IMAPS`, `JMAP`, `SMTP Submission`, `CalDAV`/`CardDAV`), providing a browser Webmail UI behind Google OAuth2 SSO, and acting as an internal SMTP submission hub for fleet workloads (`Forgejo`, `Vaultwarden`, `Grafana`).

Three hard infrastructure constraints govern the design:

1. **Private Subnet Isolation & Real Client IP Preservation (`ADR-0013`)**: `arm10` (`10.0.0.216`, 4 OCPUs / 24 GB RAM / 100 GB boot volume) resides in a private subnet with zero public IPv4 addresses, while `amd10` (`152.70.101.162` / `10.0.0.235`, strictly capped at 1 GB RAM) serves as the public edge gateway. Raw TCP mail protocols (`25`, `465`, `587`, `993`) cannot be proxied by standard L7 Caddy HTTP handlers, and naive kernel SNAT on `amd10` or `kube-proxy` would replace remote MTA source IPs with `10.0.0.235`, breaking `SPF`, `DMARC`, DNSBL, and rate-limiting checks.
2. **OCI Outbound Port `25` Egress Restriction**: `arm10` egresses through the OCI NAT Gateway (which lacks custom `PTR`/rDNS records), and OCI blocks outbound TCP `25` by default. Direct port-`25` delivery from cloud IPs also suffers poor initial inbox placement with major providers (Gmail, Microsoft).
3. **Fleet Resource, Secret & Port Governance (`ADR-0040`, `ADR-0052`)**: Heavy multi-daemon stacks (Postfix + Dovecot + ClamAV + Rspamd > 2–4 GiB RAM) waste `arm10` memory; default Helm renders must emit `0` `Secret` manifests (`createSecret: false` + `helm.sh/resource-policy: keep`); and port `8080` (Stalwart's upstream default HTTP management port) is strictly forbidden for custom fleet workloads.

## Decision

1. **Deploy Stalwart Mail Server (`v1.3.1`) on `arm10` (`apps` Namespace)**:
   * Run `docker.io/stalwartlabs/stalwart:v1.3.1` (`linux/arm64`) as non-root `UID 2000:2000` with self-contained embedded **RocksDB + filesystem blobs** persisted under `/opt/stalwart/{etc,data,logs}` (`Recreate` strategy, backed up read-only by `nightly-fleet-backup`), decoupling mail availability from `postgres-primary` maintenance or heavy `pgvector` queries.
   * Remap Stalwart's Bootstrap/Recovery and HTTP/JMAP/CalDAV/CardDAV/WebAdmin listener from `8080` to **`8090`** (`STALWART_RECOVERY_MODE_PORT=8090`, `Service/stalwart` NodePort `30019`), and keep `ManageSieve` (`4190`) strictly cluster-internal (`ClusterIP` only).
2. **Edge L4 TCP Passthrough via HAProxy (`send-proxy-v2`) on `amd10` + `externalTrafficPolicy: Local`**:
   * Open stateful TCP `25`, `465`, `587`, and `993` in `network.tf` (`main_security_list`) and run a lightweight (`<10 MiB` RAM) declarative `haproxy/haproxy.cfg` on `amd10` (validated via `haproxy -c -f` in `scripts/gitops-sync.sh`) forwarding `:25/:465/:587/:993` with `send-proxy-v2` to `arm10` (`10.0.0.216:30020–30023`).
   * Expose `Service/stalwart-mail-ingress` (`type: NodePort`, `externalTrafficPolicy: Local`) so K3s preserves `amd10`'s source IP (`10.0.0.235`), and scope `overrideProxyTrustedNetworks = ["10.0.0.235/32"]` **exclusively** to the 4 L4 mail listeners (`smtp`, `submissions`, `submission`, `imaps`). Keeping global `proxyTrustedNetworks` empty ensures Caddy L7 HTTP (`:8090`) and internal K3s pod ClusterIP connections (`10.42.0.0/16` `:4190`) never wait for a TCP `PROXY` header.
3. **Zero-Secret Let's Encrypt TLS (`Http01` Passthrough) & Dual-Path Caddy Security**:
   * Configure `mail.vinhthang.dev` in `caddy/Caddyfile` to pass `/.well-known/*` (ACME `http-01` challenges, JMAP/CalDAV/CardDAV discovery, MTA-STS), `/healthz/*`, `/jmap*`, and `/dav*` directly to `10.0.0.216:30019` with `strip_auth_headers`, enabling Stalwart to obtain and auto-renew its own native Let's Encrypt certificate for mail TLS listeners without storing a Cloudflare DNS write token in Kubernetes.
   * Gate Stalwart's default WebAdmin (`/admin`) and Account Portal (`/account`) behind Caddy Google OAuth2 Forward-Auth (`sso_auth`).
4. **Outbound Smarthost Delivery via Resend (`smtp.resend.com:465`)**:
   * Route external outbound mail through Resend over implicit TLS port `465` using credentials from retained `Secret/stalwart-secrets`. Because Resend isolates its bounce `MX` and SPF record onto `send.vinhthang.dev`, root `vinhthang.dev` retains `MX 10 mail.vinhthang.dev` with zero DNS conflict.
5. **Deploy SnappyMail (`v3.3.1`) & Opt-In Fleet SMTP Consumers**:
   * Deploy `docker.io/djmaze/snappymail:v3.3.1` (`:8888`, NodePort `30024`, `/opt/snappymail/data`) behind `webmail.vinhthang.dev` (`sso_auth`), mapping `mail.vinhthang.dev -> 10.0.0.235` via `hostAliases` (`ADR-0067` pattern) for strict Let's Encrypt TLS verification on `IMAPS :993` / `SMTPS :465` and ClusterIP `stalwart.apps.svc.cluster.local:4190` for `ManageSieve`.
   * Add opt-in `.Values.<app>.smtp.enabled` (`false` by default) blocks to `Forgejo`, `Vaultwarden`, and `Grafana` targeting `mail.vinhthang.dev:587` over internal VCN `hostAliases` (`10.0.0.235`) with `Secret/stalwart-app-smtp-secret`, and register `mail.vinhthang.dev/healthz/live` and `webmail.vinhthang.dev` in `otel-collector`.

## Consequences

* **Positive**: Full inbound/outbound `*@vinhthang.dev` domain mail, JMAP, CalDAV/CardDAV, Sieve filtering, and SSO Webmail run in ~160 MiB combined RAM on `arm10` (`<10 MiB` on `amd10`), with 100% real sender IP visibility for SPF/DMARC, zero port `8080` collisions, zero Cloudflare API tokens in K8s, and automated nightly backups.
* **Negative / Trade-offs**: `mail.vinhthang.dev` must remain `DNS Only` (grey-cloud) in Cloudflare so TCP `25/465/587/993` reach `amd10` (`152.70.101.162`), and `amd10` adds a lightweight `haproxy` systemd daemon alongside `caddy` and `AdGuardHome`.
