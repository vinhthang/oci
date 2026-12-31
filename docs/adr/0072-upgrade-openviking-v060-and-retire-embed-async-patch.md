# ADR-0072: Upgrade OpenViking to v0.6.0 and Retire `sitecustomize.py` Embed Patch

* **Status**: 🟢 Accepted
* **Date**: 2026-12-26

## Context
OpenViking was deployed on `arm10` in [ADR-0037](0037-deploy-openviking-context-database.md) pinned to `ghcr.io/volcengine/openviking:v0.4.21` (released `2026-09-20`). To work around a cross-event-loop `GeminiDenseEmbedder.embed_async` bug in `v0.4.21`, `charts/vinhthang-fleet/templates/ai/openviking.yaml` mounted a custom `sitecustomize.py` monkey-patch into `/app/.venv/lib/python3.13/site-packages/sitecustomize.py` that wrapped synchronous `embed()` with `asyncio.to_thread`.

Upstream `volcengine/OpenViking` reached `v0.6.0` on `2026-12-24` (17 releases ahead of `v0.4.21`), bringing:
- Native per-call `genai.Client` + `async with client.aio` handling in `GeminiDenseEmbedder.embed_async` with `@model_error_boundary`, retry, and token usage accounting (fixed in `v0.4.23+`, `#5428`/`#5439`).
- Single global vector recall + unified rerank (`v0.4.23`), normalized `[0, 1]` local cosine scores (`v0.4.22`), and Rust-accelerated regex grep (`v0.5.7`).
- MCP protocol upgrade to `2026-07-28` (`v0.5.9`), trimmed 18-tool open-source MCP surface (`v0.5.10`), `viking://buckets` multimodal memory namespace (`v0.6.0`), and Context API (`/context`, `v0.6.0`).
- Multi-arch OCI image index (`linux/amd64` + `linux/arm64`) on `python:3.13-slim-trixie`.

Keeping the `sitecustomize.py` monkey-patch on `v0.6.0` would override the upstream `@model_error_boundary` and token accounting in `GeminiDenseEmbedder.embed_async`.

## Decision
1. **Pin `openviking.image.tag` to `v0.6.0`** (`ghcr.io/volcengine/openviking:v0.6.0`, multi-arch index digest `sha256:471884baf17eed8d67a9adabc0b0291a5d98437ee5ecd953c09248957f0cd318`) in `charts/vinhthang-fleet/values.yaml`.
2. **Retire the `sitecustomize.py` ConfigMap entry and `volumeMount`** in `charts/vinhthang-fleet/templates/ai/openviking.yaml` so OpenViking runs its native async Gemini embedder implementation unmodified.
3. **Preserve Storage, Auth, and Edge Ingress Invariants**: Retain `arm10` scheduling, `local` AGFS/VectorDB storage on `/opt/openviking/data` (`5Gi` PVC, `Recreate` strategy), `api_key` auth (`OPENVIKING_API_KEY`), NodePort `30013`, and transparent domain-level reverse proxying in `caddy/Caddyfile` (`openviking.vinhthang.dev`).
4. **Pre-Upgrade Backup**: Snapshot `/opt/openviking/data` on `arm10` before running `helm upgrade` so rollback to `v0.4.21` remains deterministic if any local index format migration issue surfaces.

## Consequences
- **Positive**: Removes brittle container-internal `site-packages` monkey-patching, restores upstream `@model_error_boundary` and usage telemetry on Gemini embeddings, and brings 17 releases of retrieval, MCP protocol, and stability improvements.
- **Migration Awareness**: Legacy endpoints (`POST /api/v1/search/recall`, `POST /api/v1/rules/compile`, `POST /api/v1/content/ensure_directory_index`, `GET /api/v1/stats/memories`), legacy `viking://session/...` URIs, and 10 enterprise/admin MCP tools (including `list_watches`/`cancel_watch`) are removed upstream; `viking://` root listings now include `buckets`.
