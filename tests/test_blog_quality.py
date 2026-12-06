"""Offline architectural fitness tests for the Hugo blog (vinhthang.dev)."""

from __future__ import annotations

import re
import struct
from pathlib import Path

import yaml

from conftest import REPO_ROOT

BLOG_DIR = REPO_ROOT / "blog"
POSTS_DIR = BLOG_DIR / "content" / "posts"
STATIC_DIR = BLOG_DIR / "static"
LAYOUTS_DIR = BLOG_DIR / "layouts"

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _read_png_dimensions(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data.startswith(PNG_SIGNATURE), f"{path.name} is not a valid PNG file"
    assert len(data) >= 24 and data[12:16] == b"IHDR", f"{path.name} missing PNG IHDR chunk"
    return struct.unpack(">II", data[16:24])


def test_blog_navigation_pages_tracked() -> None:
    archives_md = BLOG_DIR / "content" / "archives.md"
    search_md = BLOG_DIR / "content" / "search.md"

    assert archives_md.is_file(), "blog/content/archives.md must be tracked in Git"
    assert search_md.is_file(), "blog/content/search.md must be tracked in Git"

    assert "layout: archives" in archives_md.read_text(encoding="utf-8")
    assert "layout: search" in search_md.read_text(encoding="utf-8")


def test_blog_static_favicons_and_og_banner() -> None:
    favicon_ico = STATIC_DIR / "favicon.ico"
    assert favicon_ico.is_file(), "blog/static/favicon.ico must exist"
    ico_bytes = favicon_ico.read_bytes()
    assert ico_bytes.startswith(b"\x00\x00\x01\x00"), "favicon.ico must have valid ICO header"
    assert len(ico_bytes) > 500, f"favicon.ico looks unexpectedly small ({len(ico_bytes)} bytes)"

    for svg_rel in (
        "favicon.svg",
        "safari-pinned-tab.svg",
        "images/diagrams/multi-cloud-fleet.svg",
        "images/diagrams/agy-usage-monitor-architecture.svg",
        "images/diagrams/rex-webui-architecture.svg",
    ):
        svg_path = STATIC_DIR / svg_rel
        assert svg_path.is_file(), f"Missing SVG static asset: blog/static/{svg_rel}"
        svg_text = svg_path.read_text(encoding="utf-8")
        assert "<svg" in svg_text and "</svg>" in svg_text, (
            f"blog/static/{svg_rel} must be a valid SVG document"
        )

    expected_pngs = {
        "favicon-16x16.png": (16, 16),
        "favicon-32x32.png": (32, 32),
        "apple-touch-icon.png": (180, 180),
        "pipboy-master.png": (256, 256),
        "og-banner.png": (1200, 630),
    }
    for png_name, expected_dims in expected_pngs.items():
        png_path = STATIC_DIR / png_name
        assert png_path.is_file(), f"Missing PNG static asset: blog/static/{png_name}"
        dims = _read_png_dimensions(png_path)
        assert dims == expected_dims, (
            f"blog/static/{png_name} expected {expected_dims}, got {dims}"
        )

    favicon_svg_text = (STATIC_DIR / "favicon.svg").read_text(encoding="utf-8")
    assert "data:image/png;base64," in favicon_svg_text, (
        "blog/static/favicon.svg must embed crisp base64 Pip-Boy PNG icon"
    )


def test_blog_layouts_mermaid_katex_and_retention() -> None:
    mermaid_hook = LAYOUTS_DIR / "_markup" / "render-codeblock-mermaid.html"
    extend_head = LAYOUTS_DIR / "_partials" / "extend_head.html"
    extend_footer = LAYOUTS_DIR / "_partials" / "extend_footer.html"
    extend_post = LAYOUTS_DIR / "_partials" / "extend_post_content.html"
    legacy_head = LAYOUTS_DIR / "partials" / "extend_head.html"

    assert not legacy_head.exists(), (
        "Legacy blog/layouts/partials/extend_head.html must be removed in favor of _partials/"
    )

    assert mermaid_hook.is_file(), "Missing _markup/render-codeblock-mermaid.html"
    hook_text = mermaid_hook.read_text(encoding="utf-8")
    assert "hasMermaid" in hook_text and 'class="mermaid"' in hook_text

    assert extend_head.is_file(), "Missing _partials/extend_head.html"
    head_text = extend_head.read_text(encoding="utf-8")
    assert "analytics.vinhthang.dev/script.js" in head_text
    assert "katex" in head_text.lower()

    assert extend_footer.is_file(), "Missing _partials/extend_footer.html"

    assert extend_post.is_file(), "Missing _partials/extend_post_content.html"
    post_text = extend_post.read_text(encoding="utf-8")
    assert "Related" in post_text and "/index.xml" in post_text
    assert "hasMermaid" in post_text and "mermaid" in post_text.lower()


def test_all_blog_posts_frontmatter_and_seo() -> None:
    posts = sorted(POSTS_DIR.glob("*.md"))
    assert len(posts) >= 25, f"Expected at least 25 blog posts, found {len(posts)}"
    assert (POSTS_DIR / "agy-usage-monitor-clean-room-mcp-app-telemetry.md").is_file(), (
        "Missing agy-usage-monitor-clean-room-mcp-app-telemetry.md blog post"
    )
    assert (POSTS_DIR / "upgrade-oracle-always-free-arm-4-ocpu-24gb-payg-zero-cost.md").is_file(), (
        "Missing upgrade-oracle-always-free-arm-4-ocpu-24gb-payg-zero-cost.md blog post"
    )
    assert (POSTS_DIR / "rex-webui-multi-host-terminal-workbench-wasm-ssh.md").is_file(), (
        "Missing rex-webui-multi-host-terminal-workbench-wasm-ssh.md blog post"
    )

    issues: list[str] = []
    for post_path in posts:
        text = post_path.read_text(encoding="utf-8")
        match = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
        if not match:
            issues.append(f"{post_path.name}: missing YAML --- frontmatter block")
            continue

        fm_raw, body = match.group(1), match.group(2)
        fm = yaml.safe_load(fm_raw)
        if not isinstance(fm, dict):
            issues.append(f"{post_path.name}: frontmatter did not parse as YAML mapping")
            continue

        if not fm.get("title"):
            issues.append(f"{post_path.name}: missing title")
        if not fm.get("date"):
            issues.append(f"{post_path.name}: missing date")
        if fm.get("author") != "Thang Hoang":
            issues.append(f"{post_path.name}: author must be 'Thang Hoang', got {fm.get('author')!r}")

        desc = fm.get("description")
        if not isinstance(desc, str) or not (50 <= len(desc.strip()) <= 165):
            issues.append(
                f"{post_path.name}: description must be 50-165 chars (got {len(desc.strip()) if isinstance(desc, str) else 'missing'})"
            )

        summary = fm.get("summary")
        if not isinstance(summary, str) or not (60 <= len(summary.strip()) <= 240):
            issues.append(
                f"{post_path.name}: summary must be 60-240 chars (got {len(summary.strip()) if isinstance(summary, str) else 'missing'})"
            )

        tags = fm.get("tags")
        if not isinstance(tags, list) or len(tags) < 3:
            issues.append(f"{post_path.name}: tags must be a list of >= 3 items")

        categories = fm.get("categories")
        if not isinstance(categories, list) or len(categories) < 1:
            issues.append(f"{post_path.name}: categories must be a non-empty list")

        for block_idx, mermaid_body in enumerate(re.findall(r"```mermaid\n(.*?)```", body, re.S), start=1):
            for line in mermaid_body.splitlines():
                stripped = line.strip()
                if stripped.startswith("subgraph ") and "[" not in stripped and "(" in stripped:
                    issues.append(
                        f"{post_path.name} mermaid block {block_idx}: unquoted parentheses in subgraph line {stripped!r}"
                    )

    assert not issues, "Blog post frontmatter/SEO issues:\n" + "\n".join(issues)


def test_hugo_toml_configuration() -> None:
    config_text = (BLOG_DIR / "hugo.toml").read_text(encoding="utf-8")
    assert 'images = ["/og-banner.png"]' in config_text, "hugo.toml must configure og-banner.png"
    assert 'author = "Thang Hoang"' in config_text, "hugo.toml must set author = 'Thang Hoang'"
    assert "[related]" in config_text, "hugo.toml must configure [related] posts"
    assert "[outputFormats.llms]" in config_text, "hugo.toml must configure [outputFormats.llms]"
    assert '"llms"' in config_text, "hugo.toml home outputs must include 'llms'"
    assert "?v=pipboy" in config_text, "hugo.toml must cache-bust favicons with ?v=pipboy"
    head_text = (LAYOUTS_DIR / "_partials" / "extend_head.html").read_text(encoding="utf-8")
    assert "?v=pipboy" in head_text, "extend_head.html must cache-bust favicon.svg with ?v=pipboy"
