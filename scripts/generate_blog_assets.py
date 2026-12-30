#!/usr/bin/env python3
"""Generate static brand favicons, OpenGraph social banner, and fleet SVG diagram for vinhthang.dev."""

from __future__ import annotations

import argparse
import base64
import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFont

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


def _load_pipboy_master() -> Image.Image:
    master_path = STATIC_DIR / "pipboy-master.png"
    if not master_path.is_file():
        raise FileNotFoundError(f"Missing Pip-Boy master icon: {master_path}")
    return Image.open(master_path).convert("RGBA")


def _write_favicon_svgs(master: Image.Image) -> None:
    icon_64 = master.resize((64, 64), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    icon_64.save(buf, format="PNG", optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    favicon_svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" role="img" aria-label="vinhthang.dev Pip-Boy">
  <defs>
    <clipPath id="r">
      <rect width="64" height="64" rx="12" ry="12"/>
    </clipPath>
  </defs>
  <image width="64" height="64" clip-path="url(#r)" href="data:image/png;base64,{b64}"/>
</svg>
"""
    safari_svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <rect width="64" height="64" rx="14" fill="#000000"/>
  <circle cx="32" cy="26" r="11" fill="none" stroke="#ffffff" stroke-width="3.5"/>
  <path d="M16 50 C18 40, 46 40, 48 50" fill="none" stroke="#ffffff" stroke-width="3.5" stroke-linecap="round"/>
  <path d="M13 38 L13 28 M13 33 L18 33" fill="none" stroke="#ffffff" stroke-width="3.5" stroke-linecap="round"/>
</svg>
"""
    (STATIC_DIR / "favicon.svg").write_text(favicon_svg, encoding="utf-8")
    (STATIC_DIR / "safari-pinned-tab.svg").write_text(safari_svg, encoding="utf-8")


def _write_favicon_pngs_and_ico(master: Image.Image) -> None:
    for filename, dim, sharpen in (
        ("favicon-16x16.png", 16, True),
        ("favicon-32x32.png", 32, True),
        ("apple-touch-icon.png", 180, False),
    ):
        resized = master.resize((dim, dim), Image.Resampling.LANCZOS)
        if sharpen:
            resized = ImageEnhance.Sharpness(resized).enhance(1.35)
        resized.save(STATIC_DIR / filename, format="PNG")

    master.save(
        STATIC_DIR / "favicon.ico",
        format="ICO",
        sizes=[(16, 16), (32, 32), (48, 48)],
    )


def _write_og_banner(master: Image.Image) -> None:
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

    # Brand badge (Pip-Boy) on top-left inside card
    badge_x, badge_y, badge_s = 104, 104, 56
    badge_img = master.resize((badge_s, badge_s), Image.Resampling.LANCZOS)
    img.paste(badge_img, (badge_x, badge_y), badge_img)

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


def _write_rex_webui_svg() -> None:
    svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 430" role="img" aria-label="Rex WebUI Multi-Host Terminal Workbench and Zero-Trust Gateway Architecture">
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
    <marker id="arr-violet" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#a78bfa"/>
    </marker>
  </defs>

  <rect width="920" height="430" rx="16" fill="#0b1120" stroke="#334155" stroke-width="1.5"/>
  <text x="28" y="38" fill="#f8fafc" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="16" font-weight="700">Rex WebUI (v0.5.0) — Multi-Host Terminal Workbench &amp; Zero-Trust Gateway</text>
  <text x="28" y="58" fill="#94a3b8" font-family="system-ui, -apple-system, sans-serif" font-size="12">Distroless Go BFF (32 MiB) • Pure-Go WebAssembly GHOSTSNP (CRC32C) • Command-Restricted SSH dial-stdio</text>

  <!-- Left Column: Browser & Mobile Workbench -->
  <rect x="24" y="82" width="272" height="320" rx="12" fill="#0f172a" stroke="#475569" stroke-dasharray="6 4" stroke-width="1.5"/>
  <text x="40" y="106" fill="#cbd5e1" font-family="ui-monospace, monospace" font-size="12" font-weight="700">Browser &amp; Mobile Workbench</text>

  <rect x="38" y="120" width="244" height="58" rx="8" fill="url(#card)" stroke="#38bdf8" stroke-width="1.5"/>
  <text x="50" y="142" fill="#38bdf8" font-family="ui-monospace, monospace" font-size="12" font-weight="700">@xterm/xterm WebGL2 + Fit/Search</text>
  <text x="50" y="160" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">Passive VT query sinks + 3-way Kitty keyMapper</text>

  <rect x="38" y="188" width="244" height="62" rx="8" fill="url(#card)" stroke="#38bdf8" stroke-width="1.5"/>
  <text x="50" y="210" fill="#38bdf8" font-family="ui-monospace, monospace" font-size="12" font-weight="700">ghostsnp.wasm (Pure-Go WASM 1.0)</text>
  <text x="50" y="227" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">Castagnoli CRC32C snapshot scan + 0x02 resume</text>
  <text x="50" y="241" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">64 MiB frame guard &amp; trailing byte handoff</text>

  <rect x="38" y="260" width="244" height="58" rx="8" fill="url(#card)" stroke="#38bdf8" stroke-width="1.5"/>
  <text x="50" y="282" fill="#38bdf8" font-family="ui-monospace, monospace" font-size="12" font-weight="700">RexApcDemuxer &amp; Bytes v1</text>
  <text x="50" y="300" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">Nonce-checked rex1 APC + 0-byte EOF transfers</text>

  <rect x="38" y="328" width="244" height="60" rx="8" fill="url(#card)" stroke="#f59e0b" stroke-width="1.5"/>
  <text x="50" y="350" fill="#fcd34d" font-family="ui-monospace, monospace" font-size="12" font-weight="700">Mobile &amp; Floating Composer</text>
  <text x="50" y="368" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">View-Only lock, Reader View, en-US/vi-VN voice</text>

  <!-- Center Column: Caddy SSO + Go BFF (arm10 :8767) -->
  <rect x="330" y="82" width="280" height="320" rx="12" fill="url(#card)" stroke="#a78bfa" stroke-width="2"/>
  <text x="346" y="108" fill="#c4b5fd" font-family="ui-monospace, monospace" font-size="12.5" font-weight="700">Caddy SSO + Go BFF (arm10 :8767)</text>

  <rect x="346" y="124" width="248" height="84" rx="8" fill="#0b1120" stroke="#475569" stroke-width="1"/>
  <text x="358" y="145" fill="#e2e8f0" font-family="system-ui, sans-serif" font-size="12" font-weight="700">Zero-Trust Ingress Guard</text>
  <text x="358" y="164" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• Caddy Google OAuth2 SSO + X-Proxy-Auth-Secret</text>
  <text x="358" y="180" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• AllowedEmails + WebSocket Origin check</text>
  <text x="358" y="196" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• UID 1000 distroless, readOnlyRootFilesystem</text>

  <rect x="346" y="218" width="248" height="82" rx="8" fill="#0b1120" stroke="#475569" stroke-width="1"/>
  <text x="358" y="239" fill="#e2e8f0" font-family="system-ui, sans-serif" font-size="12" font-weight="700">Single-Use WS Stdio Bridge</text>
  <text x="358" y="258" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• coder/websocket 16 MiB frames, 0-byte binary</text>
  <text x="358" y="274" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• rex.control.v1, terminal.v1, bytes.v1</text>
  <text x="358" y="290" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• Per-host pooled SSH client multiplexing</text>

  <rect x="346" y="310" width="248" height="76" rx="8" fill="#0b1120" stroke="#475569" stroke-width="1"/>
  <text x="358" y="331" fill="#e2e8f0" font-family="system-ui, sans-serif" font-size="12" font-weight="700">Cross-Host OSC 7501 Fleet Hub</text>
  <text x="358" y="350" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• session.attach_all -&gt; /api/fleet/events SSE</text>
  <text x="358" y="366" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• /metrics Prometheus gauges + no-store index</text>

  <!-- Right Column: Remote Rex Hosts (WireGuard wg0) -->
  <rect x="644" y="82" width="252" height="320" rx="12" fill="#0f172a" stroke="#475569" stroke-dasharray="6 4" stroke-width="1.5"/>
  <text x="658" y="106" fill="#cbd5e1" font-family="ui-monospace, monospace" font-size="11.5" font-weight="700">Remote Rex Hosts (WireGuard wg0)</text>

  <rect x="656" y="122" width="228" height="128" rx="10" fill="url(#card)" stroke="#10b981" stroke-width="2"/>
  <text x="668" y="146" fill="#10b981" font-family="ui-monospace, monospace" font-size="12.5" font-weight="700">arm10 (10.10.0.5 • arm64)</text>
  <text x="668" y="166" fill="#cbd5e1" font-family="system-ui, sans-serif" font-size="11">OCI Private Subnet (4 OCPU / 24 GB)</text>
  <text x="668" y="186" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• golang.org/x/crypto/ssh + known_hosts</text>
  <text x="668" y="204" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• authorized_keys restricted command:</text>
  <text x="668" y="220" fill="#34d399" font-family="ui-monospace, monospace" font-size="10.5">  /usr/bin/rex __internal dial-stdio</text>
  <text x="668" y="238" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• libghostty PTYs + Kitty keyboard</text>

  <rect x="656" y="264" width="228" height="124" rx="10" fill="url(#card)" stroke="#10b981" stroke-width="2"/>
  <text x="668" y="288" fill="#10b981" font-family="ui-monospace, monospace" font-size="12.5" font-weight="700">gce10 (10.10.0.4 • amd64)</text>
  <text x="668" y="308" fill="#cbd5e1" font-family="system-ui, sans-serif" font-size="11">GCP US-Central Outpost over wg0</text>
  <text x="668" y="328" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• Persistent sessions, splits &amp; layers</text>
  <text x="668" y="346" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• Trusted agent resume records</text>
  <text x="668" y="364" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• Cross-host OSC 7501 attention events</text>

  <!-- Connecting Arrows -->
  <line x1="296" y1="150" x2="326" y2="150" stroke="#38bdf8" stroke-width="2" marker-end="url(#arr-blue)" marker-start="url(#arr-blue)"/>
  <line x1="296" y1="220" x2="326" y2="255" stroke="#38bdf8" stroke-width="2" marker-end="url(#arr-blue)" marker-start="url(#arr-blue)"/>
  <line x1="296" y1="290" x2="326" y2="265" stroke="#38bdf8" stroke-width="2" marker-end="url(#arr-blue)" marker-start="url(#arr-blue)"/>
  <line x1="296" y1="358" x2="326" y2="348" stroke="#a78bfa" stroke-width="2" marker-end="url(#arr-violet)"/>

  <line x1="610" y1="252" x2="652" y2="186" stroke="#10b981" stroke-width="2" marker-end="url(#arr-green)" marker-start="url(#arr-green)"/>
  <line x1="610" y1="264" x2="652" y2="326" stroke="#10b981" stroke-width="2" marker-end="url(#arr-green)" marker-start="url(#arr-green)"/>
</svg>
"""
    (DIAGRAMS_DIR / "rex-webui-architecture.svg").write_text(svg, encoding="utf-8")


def _write_spec_driven_v3_svg() -> None:
    svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 430" role="img" aria-label="Spec-Driven Plugin v3.2 Five-Document Lifecycle and Parallel Agent Governance Architecture">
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
  <text x="28" y="38" fill="#f8fafc" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="16" font-weight="700">Spec-Driven Plugin (v3.2) — Five-Document Lifecycle &amp; Parallel Agent Governance</text>
  <text x="28" y="58" fill="#94a3b8" font-family="system-ui, -apple-system, sans-serif" font-size="12">Zero Lifecycle Hooks • Progressive model_decision Routing • Frozen Tested History • Stdlib DAG &amp; Write-Set Linter</text>

  <!-- Left Column: Normative Tier -> Gate 1 -->
  <rect x="24" y="82" width="272" height="320" rx="12" fill="#0f172a" stroke="#475569" stroke-dasharray="6 4" stroke-width="1.5"/>
  <text x="40" y="106" fill="#cbd5e1" font-family="ui-monospace, monospace" font-size="12" font-weight="700">Normative Tier -&gt; Gate 1</text>

  <rect x="38" y="120" width="244" height="58" rx="8" fill="url(#card)" stroke="#38bdf8" stroke-width="1.5"/>
  <text x="50" y="142" fill="#38bdf8" font-family="ui-monospace, monospace" font-size="12" font-weight="700">docs/specs/INDEX.md</text>
  <text x="50" y="160" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">Repo-wide REQ-NNN &amp; ADR-NNN catalog</text>

  <rect x="38" y="188" width="244" height="62" rx="8" fill="url(#card)" stroke="#38bdf8" stroke-width="1.5"/>
  <text x="50" y="210" fill="#38bdf8" font-family="ui-monospace, monospace" font-size="12" font-weight="700">spec.md (Governing Contract)</text>
  <text x="50" y="227" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">Source intent, EARS ACs, [PROVISIONAL]</text>
  <text x="50" y="241" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">Non-goals &amp; lifecycle approval log</text>

  <rect x="38" y="260" width="244" height="58" rx="8" fill="url(#card)" stroke="#38bdf8" stroke-width="1.5"/>
  <text x="50" y="282" fill="#38bdf8" font-family="ui-monospace, monospace" font-size="12" font-weight="700">decisions.md (Gate 1 Review)</text>
  <text x="50" y="300" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">6 checks + ADR Inversion Bounds</text>

  <rect x="38" y="328" width="244" height="60" rx="8" fill="url(#card)" stroke="#f59e0b" stroke-width="1.5"/>
  <text x="50" y="350" fill="#fcd34d" font-family="ui-monospace, monospace" font-size="12" font-weight="700">First entered In-Testing</text>
  <text x="50" y="368" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">Freezes REQ/AC bodies -&gt; 1-hop deltas</text>

  <!-- Center Column: Derived Tier -> Gate 2 & Linter -->
  <rect x="330" y="82" width="280" height="320" rx="12" fill="url(#card)" stroke="#a78bfa" stroke-width="2"/>
  <text x="346" y="108" fill="#c4b5fd" font-family="ui-monospace, monospace" font-size="12.5" font-weight="700">Derived Tier -&gt; Gate 2 &amp; Linter</text>

  <rect x="346" y="122" width="248" height="62" rx="8" fill="#0b1120" stroke="#475569" stroke-width="1"/>
  <text x="358" y="143" fill="#e2e8f0" font-family="system-ui, sans-serif" font-size="12" font-weight="700">design.md + Algebraic Matrix</text>
  <text x="358" y="161" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">Components, boundaries &amp; gated State x Event</text>
  <text x="358" y="176" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">INV-1..N invariants for stateful/concurrent scope</text>

  <rect x="346" y="192" width="248" height="62" rx="8" fill="#0b1120" stroke="#475569" stroke-width="1"/>
  <text x="358" y="213" fill="#e2e8f0" font-family="system-ui, sans-serif" font-size="12" font-weight="700">tasks.md + Gate 2 Matrix</text>
  <text x="358" y="231" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">7-col AC traceability &amp; owned - Files: sets</text>
  <text x="358" y="246" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">Case 1 bugfix in-place vs Case 3 deltas</text>

  <rect x="346" y="262" width="248" height="60" rx="8" fill="#0b1120" stroke="#475569" stroke-width="1"/>
  <text x="358" y="283" fill="#e2e8f0" font-family="system-ui, sans-serif" font-size="12" font-weight="700">verification.md (Honest Runs)</text>
  <text x="358" y="301" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">Planned checks vs append-only Run N logs</text>
  <text x="358" y="315" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">In-Testing vs human-confirmed Verified</text>

  <rect x="346" y="330" width="248" height="58" rx="8" fill="#0b1120" stroke="#a78bfa" stroke-width="1"/>
  <text x="358" y="351" fill="#c4b5fd" font-family="ui-monospace, monospace" font-size="12" font-weight="700">validate_specs.py (Stdlib CLI)</text>
  <text x="358" y="369" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">GFM anchors, transitive DAG &amp; --check-paths</text>

  <!-- Right Column: Portable Execution Surfaces -->
  <rect x="644" y="82" width="252" height="320" rx="12" fill="#0f172a" stroke="#475569" stroke-dasharray="6 4" stroke-width="1.5"/>
  <text x="658" y="106" fill="#cbd5e1" font-family="ui-monospace, monospace" font-size="11.5" font-weight="700">Portable Execution Surfaces</text>

  <rect x="656" y="122" width="228" height="134" rx="10" fill="url(#card)" stroke="#10b981" stroke-width="2"/>
  <text x="668" y="146" fill="#10b981" font-family="ui-monospace, monospace" font-size="12.5" font-weight="700">Antigravity 2.0 Orchestration</text>
  <text x="668" y="166" fill="#cbd5e1" font-family="system-ui, sans-serif" font-size="11">• model_decision rule (zero hooks)</text>
  <text x="668" y="185" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• Primary Agent, share subagents,</text>
  <text x="668" y="201" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">  run_workflow (inherit model default)</text>
  <text x="668" y="220" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• Explicit /swarm + Brain pointer brief</text>
  <text x="668" y="239" fill="#34d399" font-family="ui-monospace, monospace" font-size="10.5">• spec-review &amp; design-review optional</text>

  <rect x="656" y="268" width="228" height="120" rx="10" fill="url(#card)" stroke="#10b981" stroke-width="2"/>
  <text x="668" y="292" fill="#10b981" font-family="ui-monospace, monospace" font-size="12" font-weight="700">Codex CLI &amp; Gemini Web (c4-*)</text>
  <text x="668" y="313" fill="#cbd5e1" font-family="system-ui, sans-serif" font-size="11">• ~/.codex/skills/spec-driven</text>
  <text x="668" y="331" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">  (agents/openai.yaml, zero hooks)</text>
  <text x="668" y="350" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• Single-file c4-spec-driven.md</text>
  <text x="668" y="368" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">  paired with c4-spec/design-review</text>

  <!-- Connecting Arrows -->
  <line x1="296" y1="150" x2="326" y2="150" stroke="#38bdf8" stroke-width="2" marker-end="url(#arr-blue)"/>
  <line x1="296" y1="219" x2="326" y2="219" stroke="#38bdf8" stroke-width="2" marker-end="url(#arr-blue)"/>
  <line x1="296" y1="289" x2="326" y2="289" stroke="#38bdf8" stroke-width="2" marker-end="url(#arr-blue)"/>
  <line x1="296" y1="358" x2="326" y2="358" stroke="#38bdf8" stroke-width="2" marker-end="url(#arr-blue)"/>

  <line x1="610" y1="190" x2="652" y2="190" stroke="#10b981" stroke-width="2" marker-end="url(#arr-green)"/>
  <line x1="610" y1="328" x2="652" y2="328" stroke="#10b981" stroke-width="2" marker-end="url(#arr-green)"/>
</svg>
"""
    (DIAGRAMS_DIR / "spec-driven-v3-architecture.svg").write_text(svg, encoding="utf-8")


def _write_agy_fast_rtk_codegraph_svg() -> None:
    svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 430" role="img" aria-label="Surgical Agent Execution Stack combining agy-fast 3-Tool Profile, RTK, CodeGraph, and agy_hook_mux">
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
  <text x="28" y="38" fill="#f8fafc" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="15.5" font-weight="700">Surgical Agent Execution Stack — agy-fast (3-Tool) • RTK • CodeGraph • agy_hook_mux</text>
  <text x="28" y="58" fill="#94a3b8" font-family="system-ui, -apple-system, sans-serif" font-size="11.5">Zero Client Patching • 13–17 µs Safety-Tier-1 Reads • 4.21x MCP Op Packing • 117,167 RTK Shell Runs • .codegraph/ Gating</text>

  <!-- Left Column: agy_hook_mux.py (In-Process Gate) -->
  <rect x="24" y="82" width="272" height="320" rx="12" fill="#0f172a" stroke="#475569" stroke-dasharray="6 4" stroke-width="1.5"/>
  <text x="40" y="106" fill="#cbd5e1" font-family="ui-monospace, monospace" font-size="12" font-weight="700">agy_hook_mux.py (In-Process Gate)</text>

  <rect x="38" y="120" width="244" height="58" rx="8" fill="url(#card)" stroke="#38bdf8" stroke-width="1.5"/>
  <text x="50" y="142" fill="#38bdf8" font-family="ui-monospace, monospace" font-size="12" font-weight="700">SessionStart (&lt;50 ms)</text>
  <text x="50" y="160" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">&lt;=1.5 KB repo snapshot + 24 KB rule check</text>

  <rect x="38" y="188" width="244" height="62" rx="8" fill="url(#card)" stroke="#38bdf8" stroke-width="1.5"/>
  <text x="50" y="210" fill="#38bdf8" font-family="ui-monospace, monospace" font-size="12" font-weight="700">PreToolUse Multiplexer</text>
  <text x="50" y="227" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">gitleaks + rtk normalizer + batch_search</text>
  <text x="50" y="241" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">content clamp (maxResults: 12 on &gt;=6)</text>

  <rect x="38" y="260" width="244" height="58" rx="8" fill="url(#card)" stroke="#38bdf8" stroke-width="1.5"/>
  <text x="50" y="282" fill="#38bdf8" font-family="ui-monospace, monospace" font-size="12" font-weight="700">Subagent &amp; Swarm Brief</text>
  <text x="50" y="300" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">Auto-injects agy-fast MCP/--cli + 180s cap</text>

  <rect x="38" y="328" width="244" height="60" rx="8" fill="url(#card)" stroke="#f59e0b" stroke-width="1.5"/>
  <text x="50" y="350" fill="#fcd34d" font-family="ui-monospace, monospace" font-size="12" font-weight="700">150k Cliff &amp; 240s Watchdog</text>
  <text x="50" y="368" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">Transcript tail check + stateless Stop gate</text>

  <!-- Center Column: 4-Tier Surgical Routing Engine -->
  <rect x="330" y="82" width="280" height="320" rx="12" fill="url(#card)" stroke="#a78bfa" stroke-width="2"/>
  <text x="346" y="108" fill="#c4b5fd" font-family="ui-monospace, monospace" font-size="12.5" font-weight="700">4-Tier Surgical Routing Engine</text>

  <rect x="346" y="122" width="248" height="60" rx="8" fill="#0b1120" stroke="#475569" stroke-width="1"/>
  <text x="358" y="143" fill="#e2e8f0" font-family="system-ui, sans-serif" font-size="12" font-weight="700">Tier 0: Native read_file (13–17 µs)</text>
  <text x="358" y="161" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">Whole &lt;=800L &amp; ranged slices • 0 cloud calls</text>

  <rect x="346" y="190" width="248" height="62" rx="8" fill="#0b1120" stroke="#475569" stroke-width="1"/>
  <text x="358" y="211" fill="#e2e8f0" font-family="system-ui, sans-serif" font-size="12" font-weight="700">Tier 1: CodeGraph v0.9.3 + ast-grep</text>
  <text x="358" y="229" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">.codegraph/ call/impact graph (197 queries)</text>
  <text x="358" y="244" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">+ ast_outline.py Tree-sitter AST (&gt;500L)</text>

  <rect x="346" y="260" width="248" height="62" rx="8" fill="#0b1120" stroke="#a78bfa" stroke-width="1"/>
  <text x="358" y="281" fill="#c4b5fd" font-family="system-ui, sans-serif" font-size="12" font-weight="700">Tier 2: agy-fast v0.4.0 (3 Eager Tools)</text>
  <text x="358" y="299" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">batch_search, apply_edits (+verify), run_checks</text>
  <text x="358" y="314" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">&lt;=8.8 KB UTF-8 cap • 1/N Tier-2 cloud reviews</text>

  <rect x="346" y="330" width="248" height="58" rx="8" fill="#0b1120" stroke="#475569" stroke-width="1"/>
  <text x="358" y="351" fill="#e2e8f0" font-family="system-ui, sans-serif" font-size="12" font-weight="700">Tier 3: RTK v1.2.1 Shell Filter</text>
  <text x="358" y="369" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">Single CLI/K8s/test • kubectl hoist &amp; rtk json</text>

  <!-- Right Column: Measured Impact (418 Sessions) -->
  <rect x="644" y="82" width="252" height="320" rx="12" fill="#0f172a" stroke="#475569" stroke-dasharray="6 4" stroke-width="1.5"/>
  <text x="658" y="106" fill="#cbd5e1" font-family="ui-monospace, monospace" font-size="11.5" font-weight="700">Measured Impact (418 Sessions)</text>

  <rect x="656" y="122" width="228" height="128" rx="10" fill="url(#card)" stroke="#10b981" stroke-width="2"/>
  <text x="668" y="146" fill="#10b981" font-family="ui-monospace, monospace" font-size="12" font-weight="700">Turn &amp; Throughput Gains</text>
  <text x="668" y="168" fill="#cbd5e1" font-family="system-ui, sans-serif" font-size="11">• -31.6% turns / 10 logical ops</text>
  <text x="668" y="186" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">  (-28.0% main • -56.3% subagents)</text>
  <text x="668" y="206" fill="#cbd5e1" font-family="system-ui, sans-serif" font-size="11">• +46.8% effective tok/s (49.5 -&gt; 72.6)</text>
  <text x="668" y="224" fill="#cbd5e1" font-family="system-ui, sans-serif" font-size="11">• -85.4% redundant edit_file ratio</text>
  <text x="668" y="241" fill="#34d399" font-family="ui-monospace, monospace" font-size="10.5">  (45.7% -&gt; 6.7% • 4.21x packing)</text>

  <rect x="656" y="264" width="228" height="124" rx="10" fill="url(#card)" stroke="#10b981" stroke-width="2"/>
  <text x="668" y="288" fill="#10b981" font-family="ui-monospace, monospace" font-size="12" font-weight="700">Cache, Spill &amp; Shell Hygiene</text>
  <text x="668" y="310" fill="#cbd5e1" font-family="system-ui, sans-serif" font-size="11">• 0 output.txt spills (2,518 calls)</text>
  <text x="668" y="328" fill="#cbd5e1" font-family="system-ui, sans-serif" font-size="11">• -89.5% cache-collapse turns (86 -&gt; 9)</text>
  <text x="668" y="346" fill="#cbd5e1" font-family="system-ui, sans-serif" font-size="11">• 11.1M RTK tokens saved (25.7%)</text>
  <text x="668" y="364" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">  + 4,889 oversized outputs blocked</text>
  <text x="668" y="381" fill="#34d399" font-family="ui-monospace, monospace" font-size="10">• 0.8% run_checks batch=1 leaks</text>

  <!-- Connecting Arrows -->
  <line x1="296" y1="149" x2="326" y2="149" stroke="#38bdf8" stroke-width="2" marker-end="url(#arr-blue)"/>
  <line x1="296" y1="219" x2="326" y2="219" stroke="#38bdf8" stroke-width="2" marker-end="url(#arr-blue)"/>
  <line x1="296" y1="289" x2="326" y2="289" stroke="#38bdf8" stroke-width="2" marker-end="url(#arr-blue)"/>
  <line x1="296" y1="358" x2="326" y2="358" stroke="#38bdf8" stroke-width="2" marker-end="url(#arr-blue)"/>

  <line x1="610" y1="186" x2="652" y2="186" stroke="#10b981" stroke-width="2" marker-end="url(#arr-green)"/>
  <line x1="610" y1="326" x2="652" y2="326" stroke="#10b981" stroke-width="2" marker-end="url(#arr-green)"/>
</svg>
"""
    (DIAGRAMS_DIR / "agy-fast-rtk-codegraph-architecture.svg").write_text(svg, encoding="utf-8")


def _write_t3_rex_svg() -> None:
    svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 430" role="img" aria-label="t3-rex Stateless Go Worktree Bridge and Linux WireGuard Hub Architecture">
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
  <text x="28" y="38" fill="#f8fafc" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="16" font-weight="700">t3-rex (v0.1.1) — Stateless T3 Code Worktree &lt;-&gt; Rex Server 1.0.1 Bridge</text>
  <text x="28" y="58" fill="#94a3b8" font-family="system-ui, -apple-system, sans-serif" font-size="12">Pure Go 1.24 (CGO_ENABLED=0, 0 deps) • Live CWD-Verified Inspection • Advisory flock • Oracle UEK PT_NOTE Patcher</text>

  <!-- Left Column: Mac Thin Client & Repo Hooks -->
  <rect x="24" y="82" width="272" height="320" rx="12" fill="#0f172a" stroke="#475569" stroke-dasharray="6 4" stroke-width="1.5"/>
  <text x="40" y="106" fill="#cbd5e1" font-family="ui-monospace, monospace" font-size="12" font-weight="700">Mac Thin Client &amp; Repo Hooks</text>

  <rect x="38" y="120" width="244" height="58" rx="8" fill="url(#card)" stroke="#38bdf8" stroke-width="1.5"/>
  <text x="50" y="142" fill="#38bdf8" font-family="ui-monospace, monospace" font-size="12" font-weight="700">T3 Desktop + templates/t3.json</text>
  <text x="50" y="160" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">Open in Rex, 70/30 Split &amp; runOnSettle</text>

  <rect x="38" y="188" width="244" height="62" rx="8" fill="url(#card)" stroke="#38bdf8" stroke-width="1.5"/>
  <text x="50" y="210" fill="#38bdf8" font-family="ui-monospace, monospace" font-size="12" font-weight="700">Rex.app (Remote Control)</text>
  <text x="50" y="227" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">rex hosts add hub ssh://10.10.0.5</text>
  <text x="50" y="241" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">Auto-focuses tabs via session.select</text>

  <rect x="38" y="260" width="244" height="58" rx="8" fill="url(#card)" stroke="#38bdf8" stroke-width="1.5"/>
  <text x="50" y="282" fill="#38bdf8" font-family="ui-monospace, monospace" font-size="12" font-weight="700">t3-hub-tunnel.sh (launchd)</text>
  <text x="50" y="300" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">127.0.0.1:13773 -&gt; 10.10.0.5:3773</text>

  <rect x="38" y="328" width="244" height="60" rx="8" fill="url(#card)" stroke="#f59e0b" stroke-width="1.5"/>
  <text x="50" y="350" fill="#fcd34d" font-family="ui-monospace, monospace" font-size="12" font-weight="700">Zero-WireGuard or Direct wg0</text>
  <text x="50" y="368" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">plutil-verified plist or direct wg0 pair</text>

  <!-- Center Column: t3-rex Stateless Core (Go Stdlib) -->
  <rect x="330" y="82" width="280" height="320" rx="12" fill="url(#card)" stroke="#a78bfa" stroke-width="2"/>
  <text x="346" y="108" fill="#c4b5fd" font-family="ui-monospace, monospace" font-size="12.5" font-weight="700">t3-rex Stateless Core (Go Stdlib)</text>

  <rect x="346" y="122" width="248" height="60" rx="8" fill="#0b1120" stroke="#475569" stroke-width="1"/>
  <text x="358" y="143" fill="#e2e8f0" font-family="system-ui, sans-serif" font-size="12" font-weight="700">Git Topology &amp; Disambiguation</text>
  <text x="358" y="161" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">--git-common-dir • &lt;parent&gt;/&lt;repo&gt;#&lt;hash6&gt;</text>

  <rect x="346" y="190" width="248" height="62" rx="8" fill="#0b1120" stroke="#a78bfa" stroke-width="1"/>
  <text x="358" y="211" fill="#c4b5fd" font-family="system-ui, sans-serif" font-size="12" font-weight="700">3-Pass Live Inspection &amp; Guards</text>
  <text x="358" y="229" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">4-way modes/process • CWD-verified settle</text>
  <text x="358" y="244" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">Alternate-screen &amp; unknown-fg protection</text>

  <rect x="346" y="260" width="248" height="62" rx="8" fill="#0b1120" stroke="#475569" stroke-width="1"/>
  <text x="358" y="281" fill="#e2e8f0" font-family="system-ui, sans-serif" font-size="12" font-weight="700">Per-Repo flock &amp; WaitDelay</text>
  <text x="358" y="299" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">&lt;common-dir&gt;/t3-rex.lock (open vs kill)</text>
  <text x="358" y="314" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">1s pipe-drain grace + stripped PATH fallback</text>

  <rect x="346" y="330" width="248" height="58" rx="8" fill="#0b1120" stroke="#475569" stroke-width="1"/>
  <text x="358" y="351" fill="#e2e8f0" font-family="system-ui, sans-serif" font-size="12" font-weight="700">Oracle UEK ELF64 PT_NOTE Patch</text>
  <text x="358" y="369" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">p_filesz &lt;= 4 MiB • keep p_memsz • atomic swap</text>

  <!-- Right Column: Linux WireGuard Hub (arm10 / wg0) -->
  <rect x="644" y="82" width="252" height="320" rx="12" fill="#0f172a" stroke="#475569" stroke-dasharray="6 4" stroke-width="1.5"/>
  <text x="658" y="106" fill="#cbd5e1" font-family="ui-monospace, monospace" font-size="11.5" font-weight="700">Linux WireGuard Hub (10.10.0.5)</text>

  <rect x="656" y="122" width="228" height="128" rx="10" fill="url(#card)" stroke="#10b981" stroke-width="2"/>
  <text x="668" y="146" fill="#10b981" font-family="ui-monospace, monospace" font-size="12" font-weight="700">t3code.service (:3773 wg0)</text>
  <text x="668" y="166" fill="#cbd5e1" font-family="system-ui, sans-serif" font-size="11">~/.t3/service.env (0600, no eth0 bind)</text>
  <text x="668" y="185" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• T3CODE_HOST=10.10.0.5 + DO_NOT_TRACK</text>
  <text x="668" y="203" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• systemd drop-in path.conf + linger</text>
  <text x="668" y="221" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• Linked worktrees in ~/.t3/worktrees/</text>
  <text x="668" y="239" fill="#34d399" font-family="ui-monospace, monospace" font-size="10.5">• UEK-patched Node SEA t3 runtime</text>

  <rect x="656" y="264" width="228" height="124" rx="10" fill="url(#card)" stroke="#10b981" stroke-width="2"/>
  <text x="668" y="288" fill="#10b981" font-family="ui-monospace, monospace" font-size="12" font-weight="700">Rex Server 1.0.1 (API rev 31)</text>
  <text x="668" y="308" fill="#cbd5e1" font-family="system-ui, sans-serif" font-size="11">1 session/repo -&gt; 1 tab/worktree</text>
  <text x="668" y="328" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• T3_REX_WORKTREE exported per pane</text>
  <text x="668" y="346" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• LIFO rex kill on 0-window / 0-block</text>
  <text x="668" y="364" fill="#94a3b8" font-family="system-ui, sans-serif" font-size="11">• rex -S &lt;worker&gt; fleet fan-out</text>
  <text x="668" y="381" fill="#34d399" font-family="ui-monospace, monospace" font-size="10">• 86 race tests • 15/15 mutants killed</text>

  <!-- Connecting Arrows -->
  <line x1="296" y1="149" x2="326" y2="149" stroke="#38bdf8" stroke-width="2" marker-end="url(#arr-blue)"/>
  <line x1="296" y1="219" x2="326" y2="219" stroke="#38bdf8" stroke-width="2" marker-end="url(#arr-blue)" marker-start="url(#arr-blue)"/>
  <line x1="296" y1="289" x2="326" y2="289" stroke="#38bdf8" stroke-width="2" marker-end="url(#arr-blue)"/>
  <line x1="296" y1="358" x2="326" y2="358" stroke="#38bdf8" stroke-width="2" marker-end="url(#arr-blue)"/>

  <line x1="610" y1="186" x2="652" y2="186" stroke="#10b981" stroke-width="2" marker-end="url(#arr-green)" marker-start="url(#arr-green)"/>
  <line x1="610" y1="326" x2="652" y2="326" stroke="#10b981" stroke-width="2" marker-end="url(#arr-green)" marker-start="url(#arr-green)"/>
</svg>
"""
    (DIAGRAMS_DIR / "t3-rex-architecture.svg").write_text(svg, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--diagrams-only",
        action="store_true",
        help="Regenerate SVG architecture diagrams without modifying binary PNG/ICO brand assets.",
    )
    args = parser.parse_args()

    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    DIAGRAMS_DIR.mkdir(parents=True, exist_ok=True)
    if not args.diagrams_only:
        master = _load_pipboy_master()
        _write_favicon_svgs(master)
        _write_favicon_pngs_and_ico(master)
        _write_og_banner(master)
    _write_fleet_diagram_svg()
    _write_agy_usage_monitor_svg()
    _write_rex_webui_svg()
    _write_spec_driven_v3_svg()
    _write_agy_fast_rtk_codegraph_svg()
    _write_t3_rex_svg()
    print(f"Generated blog static assets in {STATIC_DIR}")


if __name__ == "__main__":
    main()
