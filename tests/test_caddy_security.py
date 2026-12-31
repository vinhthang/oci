"""Architectural fitness tests for declarative Caddy edge ingress security."""

from __future__ import annotations

import re

from conftest import REPO_ROOT

CADDYFILE_PATH = REPO_ROOT / "caddy" / "Caddyfile"


def _parse_caddy_blocks(text: str) -> dict[str, str]:
    """Extract top-level Caddyfile site/snippet blocks keyed by header line."""
    blocks: dict[str, str] = {}
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        if stripped.endswith("{") and not stripped.startswith("{"):
            header = stripped[:-1].strip()
            depth = 1
            body_lines: list[str] = []
            i += 1
            while i < len(lines) and depth > 0:
                line = lines[i]
                code_part = line.split("#", 1)[0]
                depth += code_part.count("{") - code_part.count("}")
                if depth > 0:
                    body_lines.append(line)
                i += 1
            blocks[header] = "\n".join(body_lines)
        else:
            i += 1
    return blocks


def test_caddy_security_snippets_and_routes() -> None:
    content = CADDYFILE_PATH.read_text(encoding="utf-8")
    blocks = _parse_caddy_blocks(content)

    # 1. Required reusable snippets
    assert "(strip_auth_headers)" in blocks, "Caddyfile must define (strip_auth_headers) snippet"
    assert "(sso_auth)" in blocks, "Caddyfile must define (sso_auth) snippet"
    assert "header_up -X-Proxy-Auth-Secret" in blocks["(strip_auth_headers)"], (
        "(strip_auth_headers) must strip spoofed X-Proxy-Auth-Secret"
    )

    # 2. status.vinhthang.dev imports strip_auth_headers and blocks /login* & /admin*
    status_block = blocks.get("status.vinhthang.dev", "")
    assert status_block, "Missing status.vinhthang.dev site block"
    assert "import strip_auth_headers" in status_block, (
        "status.vinhthang.dev must import strip_auth_headers"
    )
    assert "/login*" in status_block and "/admin*" in status_block, (
        "status.vinhthang.dev must block /login* and /admin*"
    )

    # 3. AdGuard dashboard imports sso_auth
    adguard_block = blocks.get("adguard.vinhthang.dev, dns.vinhthang.dev", "")
    assert adguard_block, "Missing 'adguard.vinhthang.dev, dns.vinhthang.dev' site block"
    assert "import sso_auth" in adguard_block, (
        "adguard.vinhthang.dev, dns.vinhthang.dev must import sso_auth"
    )

    # 4. FileBrowser proxies to arm10/K3s NodePort 10.0.0.216:30002
    files_block = blocks.get("files.vinhthang.dev", "")
    assert files_block, "Missing files.vinhthang.dev site block"
    assert "10.0.0.216:30002" in files_block, (
        "files.vinhthang.dev must reverse_proxy to 10.0.0.216:30002"
    )

    # 5. No self-signed 'tls internal' anywhere in Caddyfile
    assert "tls internal" not in content, "Caddyfile must not contain 'tls internal'"

    # 6. weaviate.vinhthang.dev imports security_headers
    weaviate_block = blocks.get("weaviate.vinhthang.dev", "")
    assert weaviate_block, "Missing weaviate.vinhthang.dev site block"
    assert "import security_headers" in weaviate_block, (
        "weaviate.vinhthang.dev must import security_headers"
    )

    # 7. git.vinhthang.dev routes Forgejo with security_headers + strip_auth_headers (no SSO redirect)
    git_block = blocks.get("git.vinhthang.dev", "")
    assert git_block, "Missing git.vinhthang.dev site block"
    assert "import security_headers" in git_block, (
        "git.vinhthang.dev must import security_headers"
    )
    assert "import strip_auth_headers" in git_block, (
        "git.vinhthang.dev must import strip_auth_headers"
    )
    assert "import sso_auth" not in git_block, (
        "git.vinhthang.dev must not use cookie sso_auth so Git CLI and /api/v1 tokens never get 302-redirected"
    )
    assert "max_size 500MB" in git_block, (
        "git.vinhthang.dev must set request_body max_size 500MB"
    )
    assert "10.0.0.216:30017" in git_block, (
        "git.vinhthang.dev must reverse_proxy to 10.0.0.216:30017"
    )

    # 9. rex.vinhthang.dev enforces sso_auth, X-Proxy-Auth-Secret, strip_auth_headers on /api/health, and proxies to 10.0.0.216:30018
    rex_block = blocks.get("rex.vinhthang.dev", "")
    assert rex_block, "Missing rex.vinhthang.dev site block"
    assert "import security_headers" in rex_block, "rex.vinhthang.dev must import security_headers"
    assert "import strip_auth_headers" in rex_block and "/api/health" in rex_block, (
        "rex.vinhthang.dev must handle /api/health with import strip_auth_headers"
    )
    assert "import sso_auth" in rex_block, "rex.vinhthang.dev must protect UI/WS with import sso_auth"
    assert "header_up X-Proxy-Auth-Secret {$PROXY_AUTH_SECRET}" in rex_block, (
        "rex.vinhthang.dev SSO handle must inject X-Proxy-Auth-Secret {$PROXY_AUTH_SECRET}"
    )
    assert "10.0.0.216:30018" in rex_block, (
        "rex.vinhthang.dev must reverse_proxy to 10.0.0.216:30018"
    )

    # 8. review.vinhthang.dev allows GitHub, GitLab, and Forgejo webhooks without SSO redirect
    #    and injects X-Proxy-Auth-Secret on the SSO reverse_proxy path
    review_block = blocks.get("review.vinhthang.dev", "")
    assert review_block, "Missing review.vinhthang.dev site block"
    for wh_path in ("/api/v1/webhook/github", "/api/v1/webhook/gitlab", "/api/v1/webhook/forgejo"):
        assert wh_path in review_block, f"review.vinhthang.dev missing webhook route {wh_path}"
    assert "header_up X-Proxy-Auth-Secret {$PROXY_AUTH_SECRET}" in review_block, (
        "review.vinhthang.dev SSO handle must inject X-Proxy-Auth-Secret {$PROXY_AUTH_SECRET}"
    )

    # 10. mail.vinhthang.dev allows ACME HTTP-01, healthz, JMAP, and CalDAV/CardDAV without SSO redirect,
    #     while protecting WebAdmin & Account Manager with Google SSO -> 10.0.0.216:30019
    mail_block = blocks.get("mail.vinhthang.dev", "")
    assert mail_block, "Missing mail.vinhthang.dev site block"
    assert "import security_headers" in mail_block, "mail.vinhthang.dev must import security_headers"
    for public_proto_path in ("/.well-known/*", "/healthz/*", "/jmap*", "/dav*", "/auth/*", "/ui-*", "/branding*", "/admin/assets/*"):
        assert public_proto_path in mail_block, (
            f"mail.vinhthang.dev must pass through {public_proto_path} without SSO redirect"
        )
    assert "import strip_auth_headers" in mail_block, (
        "mail.vinhthang.dev public protocol routes must import strip_auth_headers"
    )
    assert "import sso_auth" in mail_block, (
        "mail.vinhthang.dev default WebAdmin handle must enforce import sso_auth"
    )
    assert "10.0.0.216:30019" in mail_block, (
        "mail.vinhthang.dev must reverse_proxy to 10.0.0.216:30019"
    )

    companion_key = "autoconfig.vinhthang.dev, autodiscover.vinhthang.dev, mta-sts.vinhthang.dev, ua-auto-config.vinhthang.dev"
    companion_block = blocks.get(companion_key, "")
    assert companion_block, f"Missing Stalwart discovery companion site block {companion_key!r}"
    assert "/.well-known/*" in companion_block and "10.0.0.216:30019" in companion_block
    assert "respond 404" in companion_block, "Companion discovery hosts must return 404 outside discovery paths"

    # 11. webmail.vinhthang.dev enforces Google SSO and proxies SnappyMail to 10.0.0.216:30024
    webmail_block = blocks.get("webmail.vinhthang.dev", "")
    assert webmail_block, "Missing webmail.vinhthang.dev site block"
    assert "import security_headers" in webmail_block, "webmail.vinhthang.dev must import security_headers"
    assert "import sso_auth" in webmail_block, "webmail.vinhthang.dev must import sso_auth"
    assert "max_size 50MB" in webmail_block, "webmail.vinhthang.dev must set request_body max_size 50MB"
    assert "10.0.0.216:30024" in webmail_block, (
        "webmail.vinhthang.dev must reverse_proxy to 10.0.0.216:30024"
    )

    # 12. bot.vinhthang.dev proxies VietCalendar Bot without SSO: Telegram and agents cannot sign in,
    #     and the service checks a Bearer token or webhook secret itself
    bot_block = blocks.get("bot.vinhthang.dev", "")
    assert bot_block, "Missing bot.vinhthang.dev site block"
    assert "import security_headers" in bot_block, "bot.vinhthang.dev must import security_headers"
    assert "import strip_auth_headers" in bot_block, "bot.vinhthang.dev must import strip_auth_headers"
    assert "import sso_auth" not in bot_block, "bot.vinhthang.dev must not use cookie sso_auth"
    assert "10.0.0.216:30025" in bot_block, "bot.vinhthang.dev must reverse_proxy to 10.0.0.216:30025"


def test_caddy_per_host_metrics_enabled() -> None:
    content = CADDYFILE_PATH.read_text(encoding="utf-8")
    assert re.search(r"metrics\s*\{\s*per_host\s*\}", content), (
        "caddy/Caddyfile must enable 'metrics { per_host }' so 5xx alerts include host labels"
    )
    assert not re.search(r"servers\s*\{\s*metrics\s*\}", content), (
        "caddy/Caddyfile must not use deprecated nested 'servers { metrics }' block"
    )
    assert ":2019 {" in content, "caddy/Caddyfile must preserve :2019 metrics listener"


def test_caddy_blog_canonical_redirect() -> None:
    content = CADDYFILE_PATH.read_text(encoding="utf-8")
    blocks = _parse_caddy_blocks(content)

    assert "vinhthang.dev, blog.vinhthang.dev" not in blocks, (
        "blog.vinhthang.dev must redirect to canonical vinhthang.dev rather than serving duplicate 200 content"
    )

    blog_redirect_block = blocks.get("blog.vinhthang.dev", "")
    assert blog_redirect_block, "Missing dedicated blog.vinhthang.dev redirect block"
    assert "import security_headers" in blog_redirect_block, (
        "blog.vinhthang.dev must import security_headers"
    )
    assert "redir https://vinhthang.dev{uri} permanent" in blog_redirect_block, (
        "blog.vinhthang.dev must permanently redirect to https://vinhthang.dev{uri}"
    )

    primary_blog_block = blocks.get("vinhthang.dev", "")
    assert primary_blog_block, "Missing dedicated vinhthang.dev site block"
    assert "import security_headers" in primary_blog_block, (
        "vinhthang.dev must import security_headers"
    )
    assert "root * /opt/hugo-blog/public" in primary_blog_block, (
        "vinhthang.dev must serve /opt/hugo-blog/public"
    )
    assert "file_server" in primary_blog_block, "vinhthang.dev must enable file_server"
    assert "encode gzip zstd" in primary_blog_block, (
        "vinhthang.dev must enable gzip/zstd compression"
    )
    assert "handle_errors" in primary_blog_block, (
        "vinhthang.dev must define handle_errors to prevent Cloudflare caching transient 404s"
    )
    assert 'Cache-Control "no-store"' in primary_blog_block, (
        "vinhthang.dev handle_errors must send Cache-Control \"no-store\" on error responses"
    )
    assert "/404.html" in primary_blog_block, (
        "vinhthang.dev handle_errors must serve Hugo /404.html on 404"
    )
