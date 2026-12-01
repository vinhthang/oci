#!/usr/bin/env python3
"""Generate static brand favicons, OpenGraph social banner, and fleet SVG diagram for vinhthang.dev."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = REPO_ROOT / "blog" / "static"
DIAGRAMS_DIR = STATIC_DIR / "images" / "diagrams"

BOLD_FONT_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/SFNS.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)
REGULAR_FONT_CANDIDATES = (
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/SFNS.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)
MONO_FONT_CANDIDATES = (
    "/System/Library/Fonts/SFNSMono.ttf",
    "/System/Library/Fonts/Menlo.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
)


def _load_font(candidates: tuple[str, ...], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path_str in candidates:
        path = Path(path_str)
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _write_favicon_svgs() -> None:
    favicon_svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" role="img" aria-label="vinhthang.dev">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#0f172a"/>
      <stop offset="100%" stop-color="#1e293b"/>
    </linearGradient>
    <linearGradient id="accent" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#38bdf8"/>
      <stop offset="100%" stop-color="#10b981"/>
    </linearGradient>
  </defs>
  <rect width="64" height="64" rx="14" fill="url(#bg)"/>
  <rect x="2" y="2" width="60" height="60" rx="12" fill="none" stroke="url(#accent)" stroke-width="2.5"/>
  <path d="M16 23 L29 32 L16 41" fill="none" stroke="#38bdf8" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>
  <line x1="33" y1="41" x2="48" y2="41" stroke="#10b981" stroke-width="5" stroke-linecap="round"/>
</svg>
"""
    safari_svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <rect width="64" height="64" rx="14" fill="#000000"/>
  <path d="M16 23 L29 32 L16 41" fill="none" stroke="#ffffff" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>
  <line x1="33" y1="41" x2="48" y2="41" stroke="#ffffff" stroke-width="5" stroke-linecap="round"/>
</svg>
"""
    (STATIC_DIR / "favicon.svg").write_text(favicon_svg, encoding="utf-8")
    (STATIC_DIR / "safari-pinned-tab.svg").write_text(safari_svg, encoding="utf-8")


def _render_icon_master(size: int = 512) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    margin = int(size * 0.03)
    radius = int(size * 0.22)
    draw.rounded_rectangle(
        (margin, margin, size - margin, size - margin),
        radius=radius,
        fill=(15, 23, 42, 255),
        outline=(56, 189, 248, 255),
        width=max(2, int(size * 0.04)),
    )

    # Prompt chevron ">_"
    stroke = max(3, int(size * 0.085))
    x1, x2 = int(size * 0.25), int(size * 0.46)
    y_top, y_mid, y_bot = int(size * 0.34), int(size * 0.50), int(size * 0.66)
    draw.line([(x1, y_top), (x2, y_mid), (x1, y_bot)], fill=(56, 189, 248, 255), width=stroke, joint="curve")

    ux1, ux2 = int(size * 0.52), int(size * 0.76)
    draw.line([(ux1, y_bot), (ux2, y_bot)], fill=(16, 185, 129, 255), width=stroke)
    return img


def _write_favicon_pngs_and_ico() -> None:
    master = _render_icon_master(512)
    for filename, dim in (
        ("favicon-16x16.png", 16),
        ("favicon-32x32.png", 32),
        ("apple-touch-icon.png", 180),
    ):
        resized = master.resize((dim, dim), Image.Resampling.LANCZOS)
        resized.save(STATIC_DIR / filename, format="PNG")

    master.save(
        STATIC_DIR / "favicon.ico",
        format="ICO",
        sizes=[(16, 16), (32, 32), (48, 48)],
    )


def _write_og_banner() -> None:
    width, height = 1200, 630
    img = Image.new("RGB", (width, height), (11, 17, 32))
    draw = ImageDraw.Draw(img)

    # Subtle blueprint grid
    grid_color = (22, 33, 56)
    for x in range(0, width, 40):
        draw.line([(x, 0), (x, height)], fill=grid_color, width=1)
    for y in range(0, height, 40):
        draw.line([(0, y), (width, y)], fill=grid_color, width=1)

    # Top cyan-to-emerald accent bar
    for x in range(width):
        ratio = x / width
        r = int(56 + (16 - 56) * ratio)
        g = int(189 + (185 - 189) * ratio)
        b = int(248 + (129 - 248) * ratio)
        draw.line([(x, 0), (x, 10)], fill=(r, g, b))

    # Outer card panel
    draw.rounded_rectangle(
        (56, 56, width - 56, height - 56),
        radius=24,
        fill=(15, 23, 42),
        outline=(51, 65, 85),
        width=2,
    )

    # Brand badge ">_" on top-left inside card
    badge_x, badge_y, badge_s = 104, 104, 56
    draw.rounded_rectangle(
        (badge_x, badge_y, badge_x + badge_s, badge_y + badge_s),
        radius=12,
        fill=(15, 23, 42),
        outline=(56, 189, 248),
        width=3,
    )
    draw.line(
        [(badge_x + 15, badge_y + 18), (badge_x + 28, badge_y + 28), (badge_x + 15, badge_y + 38)],
        fill=(56, 189, 248),
        width=4,
    )
    draw.line([(badge_x + 31, badge_y + 38), (badge_x + 43, badge_y + 38)], fill=(16, 185, 129), width=4)

    font_mono = _load_font(MONO_FONT_CANDIDATES, 28)
    font_title = _load_font(BOLD_FONT_CANDIDATES, 54)
    font_sub = _load_font(REGULAR_FONT_CANDIDATES, 28)
    font_pill = _load_font(MONO_FONT_CANDIDATES, 21)

    draw.text((180, 114), "vinhthang.dev", font=font_mono, fill=(56, 189, 248))

    draw.text((104, 200), "Thang Hoang", font=font_title, fill=(248, 250, 252))
    draw.text((104, 268), "Systems & AI Engineering", font=font_title, fill=(16, 185, 129))

    draw.text(
        (104, 360),
        "Multi-Cloud K3s  •  Autonomous SRE  •  Multi-Agent Systems  •  $0/mo Cloud",
        font=font_sub,
        fill=(148, 163, 184),
    )

    # Bottom architecture pills
    pills = [
        ("4 OCPU / 24 GB ARM64", (56, 189, 248)),
        ("Tokyo + US Dual-Edge", (16, 185, 129)),
        ("Zero-Trust Caddy SSO", (167, 139, 250)),
    ]
    px = 104
    py = 456
    for label, color in pills:
        bbox = draw.textbbox((0, 0), label, font=font_pill)
        tw = bbox[2] - bbox[0]
        pw = tw + 40
        ph = 48
        draw.rounded_rectangle(
            (px, py, px + pw, py + ph),
            radius=10,
            fill=(30, 41, 59),
            outline=color,
            width=2,
        )
        draw.text((px + 20, py + 12), label, font=font_pill, fill=(226, 232, 240))
        px += pw + 20

    img.save(STATIC_DIR / "og-banner.png", format="PNG", optimize=True)


def _write_fleet_diagram_svg() -> None:
    svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 420" role="img" aria-label="vinhthang.dev Multi-Cloud K3s and Dual-Edge Fleet Architecture">
  <defs>
    <linearGradient id="panel" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#0f172a"/>
      <stop offset="100%" stop-color="#1e293b"/>
    </linearGradient>
    <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#38bdf8"/>
    </marker>
    <marker id="arrow-green" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#10b981"/>
    </marker>
  </defs>

  <rect width="920" height="420" rx="16" fill="#0b1120" stroke="#334155" stroke-width="1.5"/>
  <text x="28" y="38" fill="#f8fafc" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="16" font-weight="700">vinhthang.dev — Active-Active Dual-Edge &amp; Hybrid K3s Fleet ($0/mo)</text>
  <text x="28" y="58" fill="#94a3b8" font-family="system-ui, -apple-system, sans-serif" font-size="12">OCI Always Free PAYG (Tokyo) + GCP Always Free Standard Tier (Iowa) connected over VCN &amp; WireGuard</text>

  <!-- Edge Gateways -->
  <rect x="28" y="84" width="260" height="132" rx="12" fill="url(#panel)" stroke="#38bdf8" stroke-width="2"/>
  <text x="46" y="112" fill="#38bdf8" font-family="ui-monospace, monospace" font-size="14" font-weight="700">amd10 — Tokyo Edge Gateway</text>
  <text x="46" y="134" fill="#cbd5e1" font-family="system-ui, sans-serif" font-size="12">1 GB RAM • 152.70.101.162</text>
  <text x="46" y="156" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="12">• Caddy TLS + OAuth2 SSO</text>
  <text x="46" y="176" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="12">• Hugo Blog + AdGuard DoH/DoT</text>
  <text x="46" y="196" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="12">• WireGuard Hub (10.10.0.1)</text>

  <rect x="28" y="244" width="260" height="144" rx="12" fill="url(#panel)" stroke="#10b981" stroke-width="2"/>
  <text x="46" y="272" fill="#10b981" font-family="ui-monospace, monospace" font-size="14" font-weight="700">gce10 — US-Central Edge</text>
  <text x="46" y="294" fill="#cbd5e1" font-family="system-ui, sans-serif" font-size="12">1 GB RAM • 35.209.149.46 (Standard)</text>
  <text x="46" y="316" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="12">• Caddy US Mirror + Hugo Public</text>
  <text x="46" y="336" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="12">• WireGuard Outpost (wg0 / wg1)</text>
  <text x="46" y="356" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="12">• K3s Worker + Vector Log Shipper</text>

  <!-- Private Subnet Container -->
  <rect x="356" y="84" width="536" height="304" rx="12" fill="#0f172a" stroke="#475569" stroke-dasharray="6 4" stroke-width="1.5"/>
  <text x="374" y="108" fill="#cbd5e1" font-family="ui-monospace, monospace" font-size="12" font-weight="700">OCI Private Subnet (10.0.1.0/24 — Zero Public IPs)</text>

  <!-- arm10 Control Plane -->
  <rect x="374" y="124" width="500" height="148" rx="10" fill="url(#panel)" stroke="#a78bfa" stroke-width="2"/>
  <text x="392" y="150" fill="#c4b5fd" font-family="ui-monospace, monospace" font-size="14" font-weight="700">arm10 — K3s Control Plane (4 OCPUs, 24 GB RAM, 100 GB)</text>
  <text x="392" y="174" fill="#e2e8f0" font-family="system-ui, sans-serif" font-size="12">Data &amp; AI: PostgreSQL 18 (pgvector), Redis, Pulsar, Weaviate, OpenViking</text>
  <text x="392" y="196" fill="#cbd5e1" font-family="system-ui, sans-serif" font-size="12">Apps &amp; Ops: review-server v1.0, collab-mcp, Forgejo, Memos, Umami, Vaultwarden</text>
  <text x="392" y="218" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="12">Observability &amp; SRE: VictoriaMetrics, VictoriaLogs, Grafana 11, AI Incident Commander</text>
  <text x="392" y="242" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="12">NodePorts 30001–30017 exposed strictly to edge reverse proxies</text>

  <!-- amd11 Worker -->
  <rect x="374" y="290" width="500" height="80" rx="10" fill="url(#panel)" stroke="#f59e0b" stroke-width="2"/>
  <text x="392" y="316" fill="#fcd34d" font-family="ui-monospace, monospace" font-size="14" font-weight="700">amd11 — Lightweight K3s Worker (1 GB RAM)</text>
  <text x="392" y="338" fill="#cbd5e1" font-family="system-ui, sans-serif" font-size="12">Stateless &amp; low-memory services: VietCalendar (Rust), Navidrome, FileBrowser, Vector</text>

  <!-- Links -->
  <line x1="288" y1="150" x2="370" y2="178" stroke="#38bdf8" stroke-width="2" marker-end="url(#arrow)"/>
  <text x="296" y="144" fill="#38bdf8" font-family="system-ui, sans-serif" font-size="11">VCN</text>

  <line x1="288" y1="190" x2="370" y2="322" stroke="#38bdf8" stroke-width="1.8" marker-end="url(#arrow)"/>

  <line x1="158" y1="216" x2="158" y2="240" stroke="#10b981" stroke-width="2" marker-start="url(#arrow-green)" marker-end="url(#arrow-green)"/>
  <text x="166" y="233" fill="#10b981" font-family="system-ui, sans-serif" font-size="11">wg0</text>

  <line x1="288" y1="298" x2="370" y2="218" stroke="#10b981" stroke-width="2" stroke-dasharray="4 3" marker-end="url(#arrow-green)"/>
  <text x="294" y="286" fill="#10b981" font-family="system-ui, sans-serif" font-size="11">Flannel</text>
</svg>
"""
    (DIAGRAMS_DIR / "multi-cloud-fleet.svg").write_text(svg, encoding="utf-8")


def _write_agy_usage_monitor_svg() -> None:
    svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 430" role="img" aria-label="AGY Usage Monitor Read-Only MCP App Telemetry Architecture">
  <defs>
    <linearGradient id="card" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#0f172a"/>
      <stop offset="100%" stop-color="#1e293b"/>
    </linearGradient>
    <marker id="arr-blue" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#38bdf8"/>
    </marker>
    <marker id="arr-green" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#10b981"/>
    </marker>
  </defs>

  <rect width="920" height="430" rx="16" fill="#0b1120" stroke="#334155" stroke-width="1.5"/>
  <text x="28" y="38" fill="#f8fafc" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="16" font-weight="700">AGY Usage Monitor — Read-Only Local Telemetry &amp; MCP App Architecture</text>
  <text x="28" y="58" fill="#94a3b8" font-family="system-ui, -apple-system, sans-serif" font-size="12">Zero app.asar patching • Zero localhost HTTP ports • Zero Electron CDP injection • Pure Node.js &gt;= 22.18</text>

  <!-- Left Column: Read-Only Local Telemetry Sources -->
  <rect x="24" y="82" width="272" height="320" rx="12" fill="#0f172a" stroke="#475569" stroke-dasharray="6 4" stroke-width="1.5"/>
  <text x="40" y="106" fill="#cbd5e1" font-family="ui-monospace, monospace" font-size="12" font-weight="700">Read-Only Local Sources</text>

  <rect x="38" y="120" width="244" height="58" rx="8" fill="url(#card)" stroke="#38bdf8" stroke-width="1.5"/>
  <text x="50" y="142" fill="#38bdf8" font-family="ui-monospace, monospace" font-size="12" font-weight="700">conversation_summaries.db</text>
  <text x="50" y="160" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">node:sqlite readOnly + PRAGMA query_only</text>

  <rect x="38" y="188" width="244" height="62" rx="8" fill="url(#card)" stroke="#38bdf8" stroke-width="1.5"/>
  <text x="50" y="210" fill="#38bdf8" font-family="ui-monospace, monospace" font-size="12" font-weight="700">hub_*.json Loopback RPC</text>
  <text x="50" y="227" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">127.0.0.1 RetrieveUserQuotaSummary</text>
  <text x="50" y="241" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">&amp; GetCascadeTrajectory (non-loopback refused)</text>

  <rect x="38" y="260" width="244" height="58" rx="8" fill="url(#card)" stroke="#38bdf8" stroke-width="1.5"/>
  <text x="50" y="282" fill="#38bdf8" font-family="ui-monospace, monospace" font-size="12" font-weight="700">transcript.jsonl Fallback</text>
  <text x="50" y="300" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">16 MB tail-capped JSONL step parser</text>

  <rect x="38" y="328" width="244" height="60" rx="8" fill="url(#card)" stroke="#f59e0b" stroke-width="1.5"/>
  <text x="50" y="350" fill="#fcd34d" font-family="ui-monospace, monospace" font-size="12" font-weight="700">language_server &amp; cli-*.log</text>
  <text x="50" y="368" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">Incremental byte-offset Safety &amp; 429 tailer</text>

  <!-- Center Column: Clean-Room Core Engine -->
  <rect x="330" y="82" width="280" height="320" rx="12" fill="url(#card)" stroke="#a78bfa" stroke-width="2"/>
  <text x="348" y="108" fill="#c4b5fd" font-family="ui-monospace, monospace" font-size="13" font-weight="700">Clean-Room Core Engine</text>

  <rect x="346" y="124" width="248" height="80" rx="8" fill="#0b1120" stroke="#475569" stroke-width="1"/>
  <text x="358" y="145" fill="#e2e8f0" font-family="system-ui, sans-serif" font-size="12" font-weight="700">Dual-Window Quota Pacing</text>
  <text x="358" y="164" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• 5h &amp; Weekly pools (Gemini 4 / Claude / GPT)</text>
  <text x="358" y="180" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• Proto3 0.0 guard + burn runway</text>
  <text x="358" y="195" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• Stale offline fallback: quota-cache.json</text>

  <rect x="346" y="214" width="248" height="86" rx="8" fill="#0b1120" stroke="#475569" stroke-width="1"/>
  <text x="358" y="235" fill="#e2e8f0" font-family="system-ui, sans-serif" font-size="12" font-weight="700">5-Bucket Context X-Ray</text>
  <text x="358" y="254" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• 200k long-context 2x cliff watermark</text>
  <text x="358" y="270" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• KV-Cache TTL countdown (90s / 120s / 180s)</text>
  <text x="358" y="286" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• Deterministic /compact break-even turns</text>

  <rect x="346" y="310" width="248" height="76" rx="8" fill="#0b1120" stroke="#475569" stroke-width="1"/>
  <text x="358" y="331" fill="#e2e8f0" font-family="system-ui, sans-serif" font-size="12" font-weight="700">Multi-Model Cost &amp; Cache Rollup</text>
  <text x="358" y="350" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• ledger-cache.json v4 (last 500 sessions)</text>
  <text x="358" y="366" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• Optional pricing.json overrides</text>

  <!-- Right Column: Zero-Context-Bloat Surfaces -->
  <rect x="644" y="82" width="252" height="170" rx="12" fill="url(#card)" stroke="#10b981" stroke-width="2"/>
  <text x="660" y="108" fill="#10b981" font-family="ui-monospace, monospace" font-size="13" font-weight="700">Native MCP App (postMessage)</text>
  <text x="660" y="130" fill="#cbd5e1" font-family="system-ui, sans-serif" font-size="11">ui://agy-usage-monitor/app.html</text>
  <text x="660" y="150" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• aux_pane, global &amp; Remote Web</text>
  <text x="660" y="168" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• 1 model tool: open_usage_monitor</text>
  <text x="660" y="186" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• App-only RPC: visibility: ["app"]</text>
  <text x="660" y="204" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">  (app_get_snapshot, export_handoff)</text>
  <text x="660" y="226" fill="#34d399" font-family="ui-monospace, monospace" font-size="11">Live title: 4h 15m 92% · Wk 50%</text>

  <rect x="644" y="268" width="252" height="134" rx="12" fill="url(#card)" stroke="#10b981" stroke-width="2"/>
  <text x="660" y="294" fill="#10b981" font-family="ui-monospace, monospace" font-size="13" font-weight="700">Opt-In agy CLI &amp; --audit</text>
  <text x="660" y="315" fill="#cbd5e1" font-family="ui-monospace, monospace" font-size="11">dist/cli-statusline.mjs</text>
  <text x="660" y="335" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• --print-config (manual merge only)</text>
  <text x="660" y="353" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• Active-family quota routing</text>
  <text x="660" y="371" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• --audit: P50/P90 first-edit context</text>
  <text x="660" y="388" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">  &amp; cold-cache USD penalty</text>

  <!-- Connecting Arrows -->
  <line x1="296" y1="149" x2="326" y2="149" stroke="#38bdf8" stroke-width="2" marker-end="url(#arr-blue)"/>
  <line x1="296" y1="219" x2="326" y2="219" stroke="#38bdf8" stroke-width="2" marker-end="url(#arr-blue)"/>
  <line x1="296" y1="289" x2="326" y2="289" stroke="#38bdf8" stroke-width="2" marker-end="url(#arr-blue)"/>
  <line x1="296" y1="358" x2="326" y2="358" stroke="#38bdf8" stroke-width="2" marker-end="url(#arr-blue)"/>

  <line x1="610" y1="168" x2="640" y2="168" stroke="#10b981" stroke-width="2" marker-end="url(#arr-green)"/>
  <line x1="610" y1="336" x2="640" y2="336" stroke="#10b981" stroke-width="2" marker-end="url(#arr-green)"/>
</svg>
"""
    (DIAGRAMS_DIR / "agy-usage-monitor-architecture.svg").write_text(svg, encoding="utf-8")


def main() -> None:
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    DIAGRAMS_DIR.mkdir(parents=True, exist_ok=True)
    _write_favicon_svgs()
    _write_favicon_pngs_and_ico()
    _write_og_banner()
    _write_fleet_diagram_svg()
    _write_agy_usage_monitor_svg()
    print(f"Generated blog static assets in {STATIC_DIR}")


if __name__ == "__main__":
    main()
