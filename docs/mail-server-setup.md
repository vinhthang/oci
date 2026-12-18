# Self-Hosted Domain Mail Server Setup & Operations Guide (`vinhthang.dev`)

This guide is the step-by-step setup, cutover, and day-2 operations handbook for the **`vinhthang.dev` self-hosted mail & groupware stack** codified in [**ADR-0068**](adr/0068-deploy-stalwart-mail-server-snappymail-and-haproxy-edge.md).

---

## 1. Architecture at a Glance (Why Every Piece Exists)

```mermaid
flowchart LR
    Internet["Internet MTAs & Mail Clients"]
    Browser["Browser (Google SSO)"]
    Resend["Resend Smarthost (smtp.resend.com:465)"]

    subgraph Edge["amd10 Edge Gateway (152.70.101.162 / 10.0.0.235 • 1 GB RAM)"]
        HAProxy["HAProxy L4 TCP Passthrough (send-proxy-v2 :25/:465/:587/:993)"]
        Caddy["Caddy L7 HTTPS + Google OAuth2 SSO (:80/:443)"]
    end

    subgraph K3s["arm10 K3s Master (10.0.0.216 • 24 GB RAM • apps ns)"]
        Stalwart["Stalwart v1.3.1 (UID 2000 • RocksDB /opt/stalwart)"]
        Snappy["SnappyMail v3.3.1 (:8888 -> NodePort 30024)"]
        Apps["Forgejo / Vaultwarden / Grafana (opt-in :587)"]
    end

    Internet -->|"TCP 25, 465, 587, 993"| HAProxy
    HAProxy -->|"PROXY v2 -> 30020–30023"| Stalwart
    Browser -->|"HTTPS mail & webmail.vinhthang.dev"| Caddy
    Caddy -->|"30019 (:8090)"| Stalwart
    Caddy -->|"30024 (:8888)"| Snappy
    Snappy -->|"IMAPS :993 / SMTPS :465 via 10.0.0.235"| HAProxy
    Snappy -->|"Internal ManageSieve :4190"| Stalwart
    Apps -.->|"Opt-in STARTTLS :587 via 10.0.0.235"| HAProxy
    Stalwart -->|"Implicit TLS :465"| Resend
```

| Component | Where It Runs | Why It Is Needed |
| :--- | :--- | :--- |
| **Stalwart (`v1.3.1`)** | `arm10` (`apps` ns, ~120 MiB RAM) | Single Rust binary handling SMTP (`25/465/587`), IMAPS (`993`), JMAP, CalDAV/CardDAV, ManageSieve (`4190`), spam filtering, DKIM/DMARC/SPF, and WebAdmin (`:8090`, avoiding forbidden `:8080`). Stores state in self-contained RocksDB under `/opt/stalwart`. |
| **SnappyMail (`v3.3.1`)** | `arm10` (`apps` ns, ~40 MiB RAM) | Lightweight browser webmail UI at `https://webmail.vinhthang.dev` behind Google SSO, pre-wired to `mail.vinhthang.dev` (`993`/`465`, strict TLS) and internal `stalwart.apps.svc.cluster.local:4190` (ManageSieve `STARTTLS`). |
| **HAProxy (`3.0.x`)** | `amd10` (~10 MiB RAM) | Stock Caddy only speaks HTTP/HTTPS (L7). HAProxy forwards raw TCP mail ports (`25/465/587/993`) from your public edge IP (`152.70.101.162`) to `arm10` (`30020–30023`) with **PROXY Protocol v2**, preserving real sender IPs for SPF, DNSBL, and rate limits while Stalwart terminates Let's Encrypt TLS natively. |
| **Caddy** | `amd10` / `gce10` | Terminates HTTPS for `mail.vinhthang.dev`, `webmail.vinhthang.dev`, and the 4 mail discovery/ACME companion hosts (`autoconfig`, `autodiscover`, `mta-sts`, `ua-auto-config.vinhthang.dev`), passing `/.well-known/acme-challenge/*`, `/jmap*`, `/dav*`, `/auth/*`, `/healthz/*` straight to Stalwart while protecting `/admin` and `/account` behind Google SSO. |
| **Resend (`ap-northeast-1`)** | SaaS Relay (`$0/mo`, 3,000 emails/mo) | Bypasses OCI's default outbound port-`25` block and guarantees high Gmail/Outlook inbox deliverability. Resend isolates its bounce `MX`/SPF onto `send.vinhthang.dev`, leaving root `vinhthang.dev` free for your own inbound `MX`. |

### Port Map

| Port | Layer / Protocol | Public Exposure | Internal Target (`arm10`) |
| :---: | :--- | :--- | :--- |
| `25` | Inbound `MX` SMTP + STARTTLS | `amd10` HAProxy (`PROXY-v2`) | `Service/stalwart-mail-ingress` `NodePort 30020` (`Local`) |
| `465` | Authenticated `SMTPS` (Implicit TLS) | `amd10` HAProxy (`PROXY-v2`) | `Service/stalwart-mail-ingress` `NodePort 30021` (`Local`) |
| `587` | Authenticated `Submission` (STARTTLS) | `amd10` HAProxy (`PROXY-v2`) | `Service/stalwart-mail-ingress` `NodePort 30022` (`Local`) |
| `993` | Authenticated `IMAPS` (Implicit TLS) | `amd10` HAProxy (`PROXY-v2`) | `Service/stalwart-mail-ingress` `NodePort 30023` (`Local`) |
| `443` | HTTPS WebAdmin, JMAP, CalDAV/CardDAV, ACME | `amd10` Caddy (`mail.vinhthang.dev`) | `Service/stalwart` `NodePort 30019` → `:8090` |
| `443` | HTTPS Browser Webmail (SSO) | `amd10` Caddy (`webmail.vinhthang.dev`) | `Service/snappymail` `NodePort 30024` → `:8888` |
| `4190` | `ManageSieve` (STARTTLS) | **Cluster-internal only** | `stalwart.apps.svc.cluster.local:4190` |

---

## 2. Step-by-Step Setup (Fresh Install or Disaster Recovery)

### Step 1: Configure Cloudflare Base DNS (`vinhthang.dev`)
If you have a proxied wildcard `*.vinhthang.dev`, **`mail.vinhthang.dev` MUST have an explicit DNS-Only (Grey Cloud) `A` record** so raw TCP `25/465/587/993` bypasses Cloudflare's HTTP proxy and reaches `amd10` directly.

| Type | Name | Content / Target | Priority | Proxy |
| :--- | :--- | :--- | :---: | :--- |
| `A` | `mail` | `152.70.101.162` | — | **DNS Only (Grey Cloud)** |
| `MX` | `@` | `mail.vinhthang.dev` | `10` | DNS Only |
| `TXT` | `@` | `v=spf1 mx ip4:152.70.101.162 include:amazonses.com -all` | — | DNS Only |
| `TXT` | `_dmarc` | `v=DMARC1; p=quarantine; rua=mailto:postmaster@vinhthang.dev; adkim=r; aspf=r` | — | DNS Only |

*(Note: `webmail`, `autoconfig`, `autodiscover`, `mta-sts`, and `ua-auto-config` are already covered by `*.vinhthang.dev` → `152.70.101.162`.)*

Verify on `1.1.1.1`:
```bash
dig +short @1.1.1.1 A mail.vinhthang.dev   # Expect: 152.70.101.162
dig +short @1.1.1.1 MX vinhthang.dev       # Expect: 10 mail.vinhthang.dev.
```

---

### Step 2: Configure Resend Outbound Relay (`ap-northeast-1`)
1. Authenticate once with Resend CLI (opens browser OAuth — no raw key in shell history):
   ```bash
   npx resend-cli@latest login
   ```
2. Create the domain with **sending enabled** and **receiving disabled** (Stalwart owns inbound `MX`):
   ```bash
   npx --yes resend-cli@latest domains create \
     --name vinhthang.dev \
     --region ap-northeast-1 \
     --sending \
     --json
   ```
3. Add the 4 DNS-only records returned by Resend (`resend._domainkey` `TXT`, `send` `MX 10`, `send` `TXT`, and `rsend` `CNAME` with **Proxy OFF**) into Cloudflare, then verify:
   ```bash
   npx --yes resend-cli@latest domains verify <DOMAIN_ID> --json
   npx --yes resend-cli@latest domains get <DOMAIN_ID> --json
   # Wait until status == "verified"
   ```
4. Create a **domain-scoped sending-only** API key (save the one-time `token` for Step 4):
   ```bash
   npx --yes resend-cli@latest api-keys create \
     --name "stalwart-vinhthang-dev-smtp" \
     --permission sending_access \
     --domain-id "<DOMAIN_ID>" \
     --json
   ```

---

### Step 3: Open OCI Firewall & Install HAProxy on `amd10` (One-Time)
1. Ensure stateful TCP `25`, `465`, `587`, and `993` (`0.0.0.0/0`) are open on `amd10`'s live OCI Security List (codified in `network.tf`):
   ```bash
   terraform plan -target=oci_core_security_list.main_security_list
   terraform apply -target=oci_core_security_list.main_security_list
   ```
   *(If your live VCN security list differs from `terraform.tfstate`, verify with `oci network subnet get` on `amd10`'s VNIC subnet and ensure TCP `25/465/587/993` are present on that security list.)*
2. Install HAProxy on `amd10`, enable SELinux port forwarding, and open `firewalld`:
   ```bash
   ssh amd10 '
     set -e
     sudo dnf install -y haproxy
     if command -v getenforce >/dev/null 2>&1 && [ "$(getenforce)" != "Disabled" ]; then
       sudo setsebool -P haproxy_connect_any 1
     fi
     if systemctl is-active --quiet firewalld; then
       sudo firewall-cmd --permanent --add-port={25,465,587,993}/tcp
       sudo firewall-cmd --reload
     fi
     sudo systemctl enable haproxy
   '
   ```

---

### Step 4: Bootstrap `Secret/stalwart-secrets`, Deploy Helm Fleet & Sync Edge
1. Open the local SSH tunnel for `--kube-context oci-k3s`:
   ```bash
   ssh -fNT -L 6443:127.0.0.1:6443 arm10
   ```
2. Sync `caddy/Caddyfile`, `haproxy/haproxy.cfg`, blog, and baseline Helm chart:
   ```bash
   ./scripts/gitops-sync.sh
   ```
3. Bootstrap the retained `Secret/stalwart-secrets` (`helm.sh/resource-policy: keep`) and temporarily enable `enableRecoveryAdmin=true` for your first WebAdmin sign-in:
   ```bash
   helm upgrade --install fleet ./charts/vinhthang-fleet -n default --kube-context oci-k3s --no-hooks \
     --set stalwart.createSecret=true \
     --set stalwart.enableRecoveryAdmin=true \
     --set-string "stalwart.adminPassword=<STRONG_ADMIN_PASSWORD>" \
     --set-string "stalwart.relayPassword=<RESEND_RE_API_KEY>"
   ```
4. Wait for both pods to become `1/1 Running`:
   ```bash
   kubectl --context oci-k3s -n apps rollout status deployment/stalwart --timeout=180s
   kubectl --context oci-k3s -n apps rollout status deployment/snappymail --timeout=120s
   ```
   On first boot, `initContainer/init-registry` automatically:
   - Bootstraps RocksDB & `/etc/stalwart/config.json` (`x:Bootstrap/set`),
   - Sets `Http.clientIpSource=xForwardedFor` (`forwardedHops: 1`) so Caddy's IP is never auto-banned,
   - Switches ACME to `Http01` so Stalwart obtains a 5-SAN Let's Encrypt cert via Caddy passthrough,
   - Binds `http:8090`, `smtp:25`, `submissions:465`, `submission:587`, `imaps:993`, `sieve:4190` with `overrideProxyTrustedNetworks: {"10.0.0.235/32": true}` strictly on the 4 L4 mail ports,
   - Creates the `resend` relay route (`smtp.resend.com:465`, implicit TLS) and updates `MtaOutboundStrategy` to route all non-local domains through `resend`.

---

### Step 5: First WebAdmin Sign-In, Mailbox Creation & DKIM Publishing
1. Retrieve your initial `STALWART_ADMIN_PASSWORD` if it was auto-generated:
   ```bash
   ssh arm10 'kubectl -n apps get secret stalwart-secrets -o jsonpath="{.data.STALWART_ADMIN_PASSWORD}" | base64 -d; echo'
   ```
2. Open **`https://mail.vinhthang.dev/admin`**:
   - Pass Google OAuth2 SSO (`auth.vinhthang.dev`), then sign in with username **`admin`** and the password above.
   - Set a permanent password (and optional passkey/TOTP) on **`admin@vinhthang.dev`**.
   - Create your personal mailbox (e.g. **`thang@vinhthang.dev`** with `postmaster@vinhthang.dev` alias).
3. Publish Stalwart's generated DKIM `TXT` records (`v1-ed25519-*._domainkey` and `v1-rsa-*._domainkey`) from **Management → Directory → Domains → `vinhthang.dev` → DNS Records** into Cloudflare (DNS Only).
4. **Retire temporary recovery admin** once `admin@vinhthang.dev` has a permanent password:
   ```bash
   helm upgrade --install fleet ./charts/vinhthang-fleet -n default --kube-context oci-k3s --no-hooks
   ```
   *(Because `stalwart.enableRecoveryAdmin` defaults to `false` and `stalwart-secrets` carries `helm.sh/resource-policy: keep`, the Secret stays intact while `STALWART_RECOVERY_ADMIN` is removed from the pod environment.)*

---

### Step 6 (Optional): Enable Outbound SMTP on `Forgejo`, `Vaultwarden`, and `Grafana`
1. In Stalwart WebAdmin, create **`noreply@vinhthang.dev`** and add aliases `git@vinhthang.dev`, `vault@vinhthang.dev`, and `alerts@vinhthang.dev`.
2. Bootstrap the retained `Secret/stalwart-app-smtp-secret` in both `apps` and `observability` namespaces:
   ```bash
   helm upgrade --install fleet ./charts/vinhthang-fleet -n default --kube-context oci-k3s --no-hooks \
     --set stalwart.createAppSmtpSecret=true \
     --set-string "stalwart.appSmtpPassword=<NOREPLY_MAILBOX_PASSWORD>"
   ```
3. Flip `smtp.enabled: true` under `forgejo:`, `vaultwarden:`, and/or `grafana:` in [`charts/vinhthang-fleet/values.yaml`](../charts/vinhthang-fleet/values.yaml) and redeploy. Each pod resolves `mail.vinhthang.dev → 10.0.0.235` over the internal VCN via `hostAliases` and connects using mandatory `STARTTLS` on port `587`.

---

## 3. Mail Client & Webmail Settings

* **Browser Webmail**: Open **`https://webmail.vinhthang.dev`** (Google SSO → log in with `you@vinhthang.dev` and your Stalwart mailbox password).
* **Apple Mail / Thunderbird / Mobile Clients**:
  * **Incoming (IMAP)**: `mail.vinhthang.dev`, port **`993`**, **SSL/TLS**, username `you@vinhthang.dev`
  * **Outgoing (SMTP)**: `mail.vinhthang.dev`, port **`465`** (**SSL/TLS**) or port **`587`** (**STARTTLS**), username `you@vinhthang.dev`
  * **JMAP**: `https://mail.vinhthang.dev/.well-known/jmap`
  * **CalDAV / CardDAV**: `https://mail.vinhthang.dev/.well-known/caldav` and `/.well-known/carddav`

---

## 4. Day-2 Operations & Troubleshooting Cheat Sheet

### Quick Health Verification
```bash
# 1. HTTPS & SSO checks
curl -fsS -I https://mail.vinhthang.dev/healthz/live
curl -sS -o /dev/null -w "%{http_code} -> %{redirect_url}\n" https://mail.vinhthang.dev/admin
curl -sS -o /dev/null -w "%{http_code} -> %{redirect_url}\n" https://webmail.vinhthang.dev/

# 2. L4 TLS handshakes (25, 465, 587, 993)
openssl s_client -connect mail.vinhthang.dev:993 -servername mail.vinhthang.dev </dev/null 2>&1 | grep -E "subject=|issuer=|Verify return code:"
openssl s_client -starttls smtp -connect mail.vinhthang.dev:587 -servername mail.vinhthang.dev </dev/null 2>&1 | grep -E "subject=|issuer=|Verify return code:"

# 3. Inspect Stalwart logs & HAProxy status
ssh arm10 "tail -n 50 /opt/stalwart/logs/stalwart.log*"
ssh amd10 "systemctl status haproxy --no-pager && sudo journalctl -u haproxy -n 20 --no-pager"
```

### Common Issues & Instant Fixes
| Symptom | Root Cause | Fix |
| :--- | :--- | :--- |
| Cloudflare **`525`** on `mail.vinhthang.dev` | `mail.vinhthang.dev` fell back to proxied `*.vinhthang.dev`, or `caddy/Caddyfile` was not synced to `amd10`. | Set `A mail` to **DNS Only (Grey Cloud)** in Cloudflare and run `./scripts/gitops-sync.sh`. |
| Ports `25/465/587/993` time out externally but work locally on `amd10` | OCI Security List attached to `amd10`'s live subnet is missing TCP `25/465/587/993`, or `firewalld` on `amd10` blocks them. | Check `oci network vnic get` → live `security-list-ids` and `ssh amd10 "sudo firewall-cmd --list-ports"`. |
| Stalwart ACME order fails with `525` on `autoconfig` / `ua-auto-config` | Stalwart bundles `mail`, `autoconfig`, `autodiscover`, `mta-sts`, and `ua-auto-config.vinhthang.dev` into one HTTP-01 SAN order. | Ensure the companion discovery block exists in `caddy/Caddyfile` and is synced to `amd10`. |
| Outbound mail bounces or times out | Resend domain not `verified`, or `SMTP_RELAY_PASSWORD` missing in `Secret/stalwart-secrets`. | Check `npx resend-cli@latest domains list` and `kubectl -n apps get secret stalwart-secrets`. |
| Backups & Restore | Nightly backups archive `/opt/stalwart` and `/opt/snappymail` into `/opt/backups/daily/fleet-backup-*.tar.gz` at `02:00 ICT`. | Restore by scaling `stalwart` to `0`, extracting `/opt/stalwart`, and scaling back to `1`. |
