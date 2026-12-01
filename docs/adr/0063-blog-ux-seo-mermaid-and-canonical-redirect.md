# ADR-0063: Blog UX, SEO, Conditional Mermaid/KaTeX Rendering, and Canonical Domain Redirect

* **Status**: Accepted
* **Date**: 2026-12-01
* **Category**: Edge Ingress / Static Blog & Developer Experience

---

## Context

An audit of `vinhthang.dev` (Hugo `0.165.0` + PaperMod) and its live edge deployment across `amd10` (Tokyo) and `gce10` (US-Central) identified multiple concrete rendering, SEO, and operational gaps:

1. **Broken Diagram & Math Rendering**: Posts containing ```` ```mermaid ```` fenced blocks rendered as raw `<code class="language-mermaid">` text instead of diagrams, and `hugo.toml` enabled Goldmark math passthrough without loading KaTeX assets.
2. **Missing Social & Search Metadata**: All 22 posts lacked `description` and `summary` frontmatter, and zero posts or site defaults exposed a `1200x630` PNG OpenGraph/Twitter card (`summary_large_image`).
3. **404 Favicons & Untracked Navigation Pages**: `/favicon.ico`, `/favicon-16x16.png`, `/favicon-32x32.png`, and `/apple-touch-icon.png` returned `404 Not Found`, while `archives.md` and `search.md` existed only on `amd10` outside Git.
4. **Duplicate Domain Indexing**: `caddy/Caddyfile` served duplicate `200 OK` content on both `vinhthang.dev` and `blog.vinhthang.dev` instead of issuing a permanent canonical redirect.
5. **Partial GitOps Sync Coverage**: `scripts/gitops-sync.sh` and `amd10`'s `/opt/hugo-blog/sync_daemon.py` copied only `blog/content/posts/`, `blog/layouts/`, and `blog/hugo.toml`, omitting root pages (`archives.md`, `search.md`) and `blog/static/`.

---

## Decision

1. **Canonical Domain Redirect (`caddy/Caddyfile`)**:
   - Split the blog Caddy site block so `blog.vinhthang.dev` issues `redir https://vinhthang.dev{uri} permanent` (`308`) with `security_headers`, while `vinhthang.dev` serves `/opt/hugo-blog/public` exclusively.
2. **Zero-Bloat Conditional Mermaid v11 ESM & KaTeX**:
   - Add `blog/layouts/_markup/render-codeblock-mermaid.html` setting `.Page.Store.Set "hasMermaid" true`.
   - Load `mermaid@11` ESM only on pages with Mermaid blocks via `blog/layouts/_partials/extend_footer.html`, syncing dark/light themes on `#theme-toggle`.
   - Load KaTeX `0.16.11` conditionally when `.Params.math` is enabled in `blog/layouts/_partials/extend_head.html`, and remove legacy `blog/layouts/partials/extend_head.html`.
3. **Reader Retention, `llms.txt` Discovery & Brand Identity**:
   - Enable `[related]` matching and `[outputFormats.llms]` in `blog/hugo.toml`, add `blog/layouts/_partials/extend_post_content.html` for Related Engineering Deep-Dives + RSS/GitHub/Status follow links, and standardize `author = "Thang Hoang"`.
   - Commit `blog/content/archives.md` and `blog/content/search.md` into Git.
4. **Static Favicons, OpenGraph Banner & Architecture SVG**:
   - Generate deterministic PNG/ICO/SVG assets (`favicon.ico`, `favicon.svg`, `safari-pinned-tab.svg`, `favicon-16x16.png`, `favicon-32x32.png`, `apple-touch-icon.png`, `1200x630` `og-banner.png`, and `images/diagrams/multi-cloud-fleet.svg`) into `blog/static/` via `scripts/generate_blog_assets.py`.
5. **Post Frontmatter & Sync Pipeline Governance**:
   - Standardize all 22 posts to YAML `---` frontmatter with tailored `description` (50–165 chars) and `summary` (60–240 chars), search-intent titles on unread November flagship articles (preserving URL slugs), and valid Mermaid v11 syntax.
   - Update `scripts/gitops-sync.sh` (and `amd10` `sync_daemon.py`) to sync `blog/content/`, `blog/layouts/`, `blog/static/`, and `blog/hugo.toml`, using `gce10` static IP `35.209.149.46` ([ADR-0062](0062-gcp-standard-network-tier-and-billing-iam-hardening.md)).

---

## Consequences

### Positive
* Every article with Mermaid diagrams renders interactive theme-aware SVGs on desktop and mobile.
* Social link previews on LinkedIn, Slack, Discord, and X display `1200x630` `summary_large_image` cards with tailored descriptions, and favicons/JSON-LD logos resolve with `200 OK`.
* Search engines consolidate link equity onto `https://vinhthang.dev/` via `308` redirects from `blog.vinhthang.dev`.
* Offline CI tests (`tests/test_blog_quality.py`, `tests/test_caddy_security.py`, `tests/test_terraform_and_scripts.py`) prevent regression of frontmatter SEO fields, asset dimensions, and sync coverage.

### Negative / Trade-offs
* Mermaid v11 ESM and KaTeX assets are loaded from `cdn.jsdelivr.net` only on pages that use diagrams or math (`0` extra network requests on standard prose posts).
