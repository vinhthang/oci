"""Offline architectural fitness tests for the Hugo blog (vinhthang.dev)."""

from __future__ import annotations

import re
import struct
import tomllib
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
        "images/diagrams/spec-driven-v3-architecture.svg",
        "images/diagrams/agy-fast-rtk-codegraph-architecture.svg",
        "images/diagrams/t3-rex-architecture.svg",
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
    assert len(posts) >= 29, f"Expected at least 29 blog posts, found {len(posts)}"
    assert (POSTS_DIR / "agy-usage-monitor-clean-room-mcp-app-telemetry.md").is_file(), (
        "Missing agy-usage-monitor-clean-room-mcp-app-telemetry.md blog post"
    )
    assert (POSTS_DIR / "upgrade-oracle-always-free-arm-4-ocpu-24gb-payg-zero-cost.md").is_file(), (
        "Missing upgrade-oracle-always-free-arm-4-ocpu-24gb-payg-zero-cost.md blog post"
    )
    assert (POSTS_DIR / "rex-webui-multi-host-terminal-workbench-wasm-ssh.md").is_file(), (
        "Missing rex-webui-multi-host-terminal-workbench-wasm-ssh.md blog post"
    )
    assert (POSTS_DIR / "spec-driven-v3-five-document-lifecycle-parallel-agent-governance.md").is_file(), (
        "Missing spec-driven-v3-five-document-lifecycle-parallel-agent-governance.md blog post"
    )
    assert (POSTS_DIR / "agy-fast-rtk-codegraph-surgical-agent-execution-stack.md").is_file(), (
        "Missing agy-fast-rtk-codegraph-surgical-agent-execution-stack.md blog post"
    )
    assert (POSTS_DIR / "t3-rex-stateless-go-worktree-bridge-rex-server.md").is_file(), (
        "Missing t3-rex-stateless-go-worktree-bridge-rex-server.md blog post"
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


def _read_frontmatter(path: Path) -> tuple[dict, str]:
    assert path.is_file(), f"Missing {path.relative_to(REPO_ROOT)}"
    match = re.match(r"^---\n(.*?)\n---\n(.*)$", path.read_text(encoding="utf-8"), re.S)
    assert match, f"{path.name}: missing YAML --- frontmatter block"
    fm = yaml.safe_load(match.group(1))
    assert isinstance(fm, dict), f"{path.name}: frontmatter must be a YAML mapping"
    return fm, match.group(2)


def test_blog_agent_markdown_and_llms_templates() -> None:
    config = tomllib.loads((BLOG_DIR / "hugo.toml").read_text(encoding="utf-8"))
    formats = config["outputFormats"]
    assert {"llms", "llmsfull", "markdown"} <= formats.keys()
    assert formats["llmsfull"]["baseName"] == "llms-full"
    markdown = formats["markdown"]
    assert markdown["mediaType"] == "text/markdown"
    assert markdown["baseName"] == "index"
    assert markdown["isPlainText"] is True
    assert markdown["rel"] == "alternate"
    assert {"llms", "llmsfull"} <= set(config["outputs"]["home"])
    assert config["outputs"]["page"] == ["HTML", "markdown"]

    for page in ("archives", "search"):
        fm, _ = _read_frontmatter(BLOG_DIR / "content" / f"{page}.md")
        assert fm.get("outputs") == ["HTML"], f"{page}.md should emit HTML only"

    index_path = LAYOUTS_DIR / "home.llms.txt"
    corpus_path = LAYOUTS_DIR / "home.llmsfull.txt"
    article_path = LAYOUTS_DIR / "single.md"
    for path in (index_path, corpus_path, article_path):
        assert path.is_file(), f"Missing {path.relative_to(REPO_ROOT)}"

    index = index_path.read_text(encoding="utf-8")
    assert "# {{ site.Title }}" in index
    assert re.search(r"^> .*llms-full\.txt", index, re.M)
    assert 'where site.RegularPages "Section" "posts"' in index
    assert re.search(r'^- .*printf "%sindex\.md" .*\.Permalink.*\.Description', index, re.M)

    corpus = corpus_path.read_text(encoding="utf-8")
    assert 'where site.RegularPages "Section" "posts"' in corpus
    assert "$p.RawContent" in corpus
    assert '(Updated: {{ $p.Lastmod.Format "2006-01-02" }})' in corpus
    assert "with $p.Description" in corpus
    assert "with $p.Params.tags" in corpus

    article = article_path.read_text(encoding="utf-8")
    assert "# {{ .Title }}" in article
    assert "{{ .Permalink }}" in article
    assert "{{ .RawContent" in article
    assert "llms.txt" in article

    robots_path = LAYOUTS_DIR / "robots.txt"
    assert robots_path.is_file(), "Missing blog/layouts/robots.txt"
    robots = robots_path.read_text(encoding="utf-8")
    assert "Sitemap:" in robots and "llms.txt" in robots and "llms-full.txt" in robots

    head_text = (LAYOUTS_DIR / "_partials" / "extend_head.html").read_text(encoding="utf-8")
    assert 'href="/llms.txt"' in head_text and 'href="/llms-full.txt"' in head_text

    post_footer = (LAYOUTS_DIR / "_partials" / "extend_post_content.html").read_text(encoding="utf-8")
    assert "/llms.txt" in post_footer and "index.md" in post_footer


def test_blog_taxonomy_noindex_and_schema_json() -> None:
    for taxonomy in ("tags", "categories"):
        fm, _ = _read_frontmatter(BLOG_DIR / "content" / taxonomy / "_index.md")
        assert fm["params"]["robotsNoIndex"] is True
        assert fm["sitemap"]["disable"] is True
        assert fm["cascade"]["params"]["robotsNoIndex"] is True
        assert fm["cascade"]["sitemap"]["disable"] is True

    fm, _ = _read_frontmatter(BLOG_DIR / "content" / "search.md")
    assert fm["params"]["robotsNoIndex"] is True
    assert fm["sitemap"]["disable"] is True

    config_text = (BLOG_DIR / "hugo.toml").read_text(encoding="utf-8")
    assert "[params.schema]" in config_text
    assert 'logo = "/pipboy-master.png"' in config_text
    assert 'sameAs = ["https://github.com/vinhthang"]' in config_text

    schema_path = LAYOUTS_DIR / "_partials" / "templates" / "schema_json.html"
    assert schema_path.is_file(), "Missing PaperMod JSON-LD override"
    schema = schema_path.read_text(encoding="utf-8")
    assert "site.Params.schema.logo" in schema
    assert '"width": 256' in schema
    assert '"height": 256' in schema
    assert '"@type": "FAQPage"' in schema

    for post in sorted(POSTS_DIR.glob("*.md")):
        fm, _ = _read_frontmatter(post)
        assert fm.get("weight", 0) in (None, 0), f"{post.name}: weight overrides chronological order"


def _assert_visible_faq(faq: object, body: str, minimum: int) -> None:
    assert isinstance(faq, list) and len(faq) >= minimum
    section = re.search(r"^## Frequently Asked Questions[ \t]*\n(.*?)(?=^#{1,2} |\Z)", body, re.M | re.S)
    assert section, "Missing visible Frequently Asked Questions section"
    for item in faq:
        assert isinstance(item, dict)
        question, answer = item.get("question"), item.get("answer")
        assert isinstance(question, str) and question.strip()
        assert isinstance(answer, str) and answer.strip()
        assert question in section.group(1), f"FAQ question missing from body: {question}"


def test_oci_cluster_seo_and_crosslinks() -> None:
    capacity = "snagging-oracle-always-free-arm-ampere"
    upgrade = "upgrade-oracle-always-free-arm-4-ocpu-24gb-payg-zero-cost"
    fleet = "building-my-always-free-cloud"
    hybrid = "hybrid-k3s-kubernetes-architecture-2026"

    fm, body = _read_frontmatter(POSTS_DIR / f"{capacity}.md")
    assert "Oracle Cloud Always Free ARM64" in fm["title"]
    assert "out of host capacity" in fm["title"].lower()
    assert str(fm.get("lastmod", "")).startswith("2026-12-")
    assert f"](/posts/{upgrade}/)" in "\n".join(body.splitlines()[:45])
    _assert_visible_faq(fm.get("faq"), body, minimum=3)

    fm, body = _read_frontmatter(POSTS_DIR / f"{upgrade}.md")
    assert str(fm.get("lastmod", "")).startswith("2026-12-")
    for term in ("idle", "20%", "growpart", "resize2fs", "$100"):
        assert term in body.lower(), f"Upgrade post is missing {term!r}"
    for slug in (capacity, fleet, hybrid):
        assert f"](/posts/{slug}/)" in body, f"Upgrade post is missing a link to {slug}"
    _assert_visible_faq(fm.get("faq"), body, minimum=4)

    for slug in (fleet, hybrid):
        _, body = _read_frontmatter(POSTS_DIR / f"{slug}.md")
        assert f"](/posts/{upgrade}/)" in body, f"{slug} is missing a link to the upgrade post"


def test_spec_driven_v3_post_faq_and_crosslinks() -> None:
    v3_slug = "spec-driven-v3-five-document-lifecycle-parallel-agent-governance"
    sep_slug = "two-stage-spec-driven-development-ai-review"

    fm, body = _read_frontmatter(POSTS_DIR / f"{v3_slug}.md")
    assert f"](/posts/{sep_slug}/)" in body, f"{v3_slug} is missing a link to {sep_slug}"
    _assert_visible_faq(fm.get("faq"), body, minimum=3)

    _, sep_body = _read_frontmatter(POSTS_DIR / f"{sep_slug}.md")
    assert f"](/posts/{v3_slug}/)" in sep_body, f"{sep_slug} is missing a link to {v3_slug}"


def test_agy_fast_rtk_codegraph_post_faq_and_crosslinks() -> None:
    slug = "agy-fast-rtk-codegraph-surgical-agent-execution-stack"
    fm, body = _read_frontmatter(POSTS_DIR / f"{slug}.md")
    _assert_visible_faq(fm.get("faq"), body, minimum=4)

    assert "3-Tool Surgical Profile" in body or "batch_search,apply_edits,run_checks" in body
    for token in ("4.21x", "117,167", ".codegraph/", "agy_hook_mux"):
        assert token in body, f"{slug} is missing expected invariant {token!r}"

    for target in (
        "agy-usage-monitor-clean-room-mcp-app-telemetry",
        "attention-dilution-context-windows-agents",
        "attention-guard-adaptive-workflows-and-lifecycle-evolution",
        "spec-driven-v3-five-document-lifecycle-parallel-agent-governance",
    ):
        assert f"](/posts/{target}/)" in body, f"{slug} is missing outbound link to {target}"

    for source in (
        "agy-usage-monitor-clean-room-mcp-app-telemetry",
        "attention-dilution-context-windows-agents",
    ):
        _, src_body = _read_frontmatter(POSTS_DIR / f"{source}.md")
        assert f"](/posts/{slug}/)" in src_body, f"{source} is missing inbound link to {slug}"


def test_t3_rex_post_faq_and_crosslinks() -> None:
    slug = "t3-rex-stateless-go-worktree-bridge-rex-server"
    fm, body = _read_frontmatter(POSTS_DIR / f"{slug}.md")
    _assert_visible_faq(fm.get("faq"), body, minimum=4)

    for token in ("CGO_ENABLED=0", "PT_NOTE", "t3-rex.lock", "WaitDelay", "com.superlogical.terminal"):
        assert token in body, f"{slug} is missing expected invariant {token!r}"

    for target in (
        "rex-webui-multi-host-terminal-workbench-wasm-ssh",
        "spec-driven-v3-five-document-lifecycle-parallel-agent-governance",
        "agy-fast-rtk-codegraph-surgical-agent-execution-stack",
        "gcp-always-free-oracle-linux-10-cross-cloud",
    ):
        assert f"](/posts/{target}/)" in body, f"{slug} is missing outbound link to {target}"

    for source in (
        "rex-webui-multi-host-terminal-workbench-wasm-ssh",
        "spec-driven-v3-five-document-lifecycle-parallel-agent-governance",
    ):
        _, src_body = _read_frontmatter(POSTS_DIR / f"{source}.md")
        assert f"](/posts/{slug}/)" in src_body, f"{source} is missing inbound link to {slug}"


def test_all_blog_posts_connected_graph_and_faq_coverage() -> None:
    posts = sorted(POSTS_DIR.glob("*.md"))
    all_slugs = {p.stem for p in posts}
    outbound: dict[str, set[str]] = {s: set() for s in all_slugs}
    inbound: dict[str, int] = {s: 0 for s in all_slugs}
    broken: list[str] = []
    faq_count = 0

    for post in posts:
        fm, body = _read_frontmatter(post)
        slug = post.stem
        targets = {t for t in re.findall(r"\]\(/posts/([^/)\s#]+)/?", body) if t != slug}
        for target in sorted(targets):
            if target not in all_slugs:
                broken.append(f"{post.name} -> /posts/{target}/")
            else:
                outbound[slug].add(target)
                inbound[target] += 1

        if fm.get("faq") is not None:
            _assert_visible_faq(fm.get("faq"), body, minimum=3)
            faq_count += 1

    assert not broken, f"Broken internal /posts/ links: {broken}"
    no_outbound = sorted(s for s, outs in outbound.items() if not outs)
    no_inbound = sorted(s for s, cnt in inbound.items() if cnt == 0)
    assert not no_outbound, f"Posts missing outbound internal /posts/ links: {no_outbound}"
    assert not no_inbound, f"Orphan posts with 0 inbound internal /posts/ links: {no_inbound}"
    assert faq_count >= 10, f"Expected >= 10 posts with FAQPage frontmatter, found {faq_count}"


def test_blog_reading_ux_guardrails() -> None:
    config_text = (BLOG_DIR / "hugo.toml").read_text(encoding="utf-8")
    assert "tocopen = false" in config_text, "hugo.toml must keep TOC collapsed by default"

    head_text = (LAYOUTS_DIR / "_partials" / "extend_head.html").read_text(encoding="utf-8")
    assert "left:'$'" not in head_text, "KaTeX auto-render must not bind single-$ delimiter"
    assert ".post-content table" in head_text and "overflow-x: auto" in head_text
    assert ".mermaid-lightbox" in head_text
    assert ".reading-progress-bar" in head_text

    post_text = (LAYOUTS_DIR / "_partials" / "extend_post_content.html").read_text(encoding="utf-8")
    assert "mermaid-lightbox" in post_text and "reading-progress-bar" in post_text

    issues: list[str] = []
    for post in sorted(POSTS_DIR.glob("*.md")):
        fm, body = _read_frontmatter(post)
        if fm.get("TocOpen") is True or fm.get("tocopen") is True:
            issues.append(f"{post.name}: TocOpen must be false so Paragraph 1 stays above the fold")
        for block in re.findall(r"```mermaid\n(.*?)```", body, re.S):
            if re.search(r"(?m)^\s*flowchart\s+LR\b", block):
                issues.append(f"{post.name}: avoid wide 'flowchart LR' Mermaid diagrams; use 'flowchart TD'")
        has_h3 = bool(re.search(r"(?m)^### ", body))
        has_h2 = bool(re.search(r"(?m)^## ", body))
        if has_h3 and not has_h2:
            issues.append(f"{post.name}: uses ### headings without any ## heading")

    assert not issues, "Blog reading UX issues:\n" + "\n".join(issues)
