---
title: "Zero-Port Agent Observability: Building AGY Usage Monitor as a Clean-Room Read-Only MCP App"
description: "How we built an open-source, read-only Antigravity MCP App for live TPS/TTFT, 5h/weekly quota pacing, KV-cache TTL countdowns, and compaction math."
summary: "Inside AGY Usage Monitor: a zero-port, zero-monkey-patch MCP App and CLI statusline using node:sqlite, loopback RPC, KV-cache TTL tracking, and deterministic /compact break-even math."
author: "Thang Hoang"
date: "2026-12-01T23:00:00+07:00"
lastmod: "2026-12-30T19:15:00+07:00"
draft: false
showToc: true
TocOpen: false
math: true
categories: ["AI Engineering", "Observability", "Developer Tools", "Open Source"]
tags: ["Antigravity", "MCP", "MCP Apps", "Observability", "TypeScript", "SQLite", "KV-Cache", "Open Source"]
faq:
  - question: "How does AGY Usage Monitor run a live telemetry UI without opening a localhost port?"
    answer: "Antigravity renders ui://agy-usage-monitor/app.html directly inside the IDE side pane or Remote Web over postMessage JSON-RPC. Only open_usage_monitor has visibility [model, app], while polling and export tools declare visibility [app] so they add zero schema bloat to model context."
  - question: "How does AGY Usage Monitor read SQLite WAL databases and detect 0% Proto3 quotas safely?"
    answer: "It opens conversation_summaries.db via Node 22.18+ node:sqlite in read-only mode (PRAGMA query_only = ON), falling back to ?mode=ro&immutable=1 when WAL directories disallow sidecar creation. For Connect RPC quotas, parseSummaryBucket treats omitted remainingFraction with an active future resetTime as 0.0 instead of null."
  - question: "How does /compact break-even math decide when compacting context saves cost?"
    answer: "computeCompactionAdvice models the one-time rebuild cost (reading the full window, writing the summary, and a cold post-compact write) divided by per-turn savings across the 200k 2x pricing cliff, recommending compaction or Copy Handoff when break-even falls under 6 turns or near auto-compact limits."
---

If you spend hours every day orchestrating coding agents in **Google Antigravity** (Desktop IDE, **Antigravity Remote Web**, or the `agy` terminal CLI), you hit three invisible walls fast:

1. **The `200k` context pricing cliff**: Crossing `200,000` tokens in a session quietly doubles per-token API-equivalent input, cache-read, and output rates.
2. **Silent KV-cache TTL expiration**: Pausing for three minutes to read a diff lets your prompt cache expire—turning your next turn from a `10%` cache-read hit into a `100%` cold uncached input bill.
3. **Opaque dual-window quotas**: You rarely know whether you are burning faster than your rolling **5-hour window** or your **7-day weekly pool**, or which subagent tree ate your session budget.

The standard industry hack for IDE telemetry plugins is ugly: monkey-patch `app.asar`, inject `--remote-debugging-port` Electron CDP scripts, or bind a background `localhost` HTTP/CORS server and pray another process does not collide on that port.

We refused to do any of that. Instead, we built [**AGY Usage Monitor**](https://github.com/vinhthang/agy-usage-monitor) (launched at `v0.1.1`, now **`v0.1.2`**, MIT-licensed)—a **clean-room, strictly read-only telemetry plugin and native MCP App** (`ui://agy-usage-monitor/app.html`) built exclusively on `@modelcontextprotocol/ext-apps` and Node.js `>= 22.18` built-in modules (`node:sqlite`, `node:fs`, `node:test`).

![AGY Usage Monitor Architecture](/images/diagrams/agy-usage-monitor-architecture.svg)

---

## 1. Native MCP App Architecture & Zero-Bloat Tool Visibility

Most IDE extensions fail at **context hygiene**: if you register five diagnostic MCP tools with rich JSON schemas, every conversation pays that schema tax in its system prompt—even when the dashboard isn't open.

`AGY Usage Monitor` splits its MCP surface (`src/server/tool-defs.ts`) into two strict visibility tiers:

```mermaid
flowchart TD
    subgraph ModelVisible["Model-Visible Surface (1 Tool)"]
        OpenTool["open_usage_monitor<br/>visibility: model + app"]
    end

    subgraph HostTransport["Antigravity Host (postMessage JSON-RPC)"]
        Pane["aux_pane / global / Remote Web<br/>ui://agy-usage-monitor/app.html"]
        Notify["notifications/tools/list_changed<br/>Title: Usage Monitor · 4h 15m 92% · Wk 50%"]
    end

    subgraph AppOnly["Hidden From LLM Context (visibility: app)"]
        Snap["app_get_snapshot"]
        ExportMd["app_export_markdown"]
        Handoff["app_export_handoff"]
    end

    OpenTool -->|"Mounts UI"| Pane
    Notify -->|"Updates sidebar label"| OpenTool
    Pane -->|"Polls telemetry"| Snap
    Pane -->|"Sanitized report"| ExportMd
    Pane -->|"Zero-LLM brief"| Handoff
```

* **Zero Open TCP Ports**: Antigravity hosts `ui://agy-usage-monitor/app.html` (`text/html;profile=mcp-app`) directly inside the Right Auxiliary Pane (`aux_pane`), Left Sidebar (`global`), or **Antigravity Remote Web** over `postMessage` RPC. There is no local HTTP server, no CORS surface, and zero CDP injection.
* **Single Model-Visible Entrypoint**: Only `open_usage_monitor` (`visibility: ["model", "app"]`) is exposed to the LLM. Polling (`app_get_snapshot`) and exports (`app_export_markdown`, `app_export_handoff`) declare `visibility: ["app"]`, keeping them completely invisible to model context.
* **Live Topbar & Sidebar Quota Capsule**: The server emits `notifications/tools/list_changed` whenever quota telemetry refreshes, dynamically rewriting the entrypoint label (`Usage Monitor · 4h 15m 92% · Wk 50%`) so you see your rolling countdown and weekly ceiling before even opening the panel.

---

## 2. WAL-Safe Read-Only SQLite & The Proto3 Zero-Fraction Trap

Every telemetry surface in `AGY Usage Monitor` is engineered around a single security rule: **read-only inspection, zero host mutations**.

| Telemetry Surface | Local Source | Read-Only Safeguard |
| :--- | :--- | :--- |
| **Session & Subagent Index** | `~/.gemini/antigravity/conversation_summaries.db` | Opened via `node:sqlite` `DatabaseSync` with `{ open: true, readOnly: true }`, `PRAGMA query_only = ON`, and `PRAGMA busy_timeout = 250` |
| **Live Quotas & Trajectories** | `hub_*.json` + Loopback Connect RPC | Strictly pinned to `127.0.0.1` / `localhost` / `::1`; refuses non-loopback addresses |
| **Fallback Step Metrics** | `brain/<id>/.system_generated/logs/transcript.jsonl` | Read-only JSONL parser capped at `16 MB` tail per file; ignores partial appends |
| **Safety & `429` Tailer** | Desktop `language_server.log` + `cli-*.log` | Incremental byte-offset reader (`8 MB` initial tail); handles rotation cleanly |

### Solving the SQLite Read-Only WAL Edge Case
Using Node 22.18+'s built-in `node:sqlite` eliminates native C++ `better-sqlite3` ABI mismatches across macOS, Linux, and Windows. One subtle SQLite trap in sandboxed environments is opening a WAL-mode database inside a read-only directory where `-shm` / `-wal` sidecars cannot be created:

```ts
try {
  rows = runQuery(this.dbPath);
} catch {
  // Fallback when WAL-mode DB lacks -shm/-wal in a read-only directory
  rows = runQuery(`${pathToFileURL(this.dbPath).href}?mode=ro&immutable=1`);
}
```

To keep polling sub-millisecond across the latest `500` root sessions, `SqliteTrajectoryLedger` (`src/core/sqlite-ledger.ts`) memoizes snapshots against a composite stamp (`dbMtime:walMtime:mapSize`) and stores parsed rollups in `plugin_data/agy-usage-monitor/ledger-cache.json` (`version: 4`), attributing multi-model turns (`byModel`) and calendar days (`byDate`) without double-counting.

### Catching the Proto3 Scalar `0.0` Quota Omission Bug
Live quota pools come from the Language Server's `RetrieveUserQuotaSummary` Connect RPC (`src/core/quota-pools.ts`), covering both the **5-Hour Limit** and **Weekly Limit** across **Gemini 4** (`Neon`, `Carbon`, `Hydrogen`, `Orchestrator`) and **Claude & GPT** pools.

In Protobuf v3, scalar `0.0` is the default float value—meaning when an active quota pool hits `0%` remaining (`remainingFraction = 0.0`) with a future `resetTime`, **the wire JSON omits `remainingFraction` entirely**. A naive parser treats missing `remainingFraction` as unavailable (`null`) right when you need the warning most. `parseSummaryBucket` catches that explicitly:

```ts
if (typeof raw?.remainingFraction === 'number' && Number.isFinite(raw.remainingFraction)) {
  remainingFraction = raw.remainingFraction;
} else if (!disabled && Number.isFinite(resetMs) && resetMs > nowMs) {
  // Proto3 omits default 0.0 when a bucket is exhausted with an active resetTime
  remainingFraction = 0;
} else if (disabled) {
  remainingFraction = 1;
}
```

On top of raw percentages, the monitor computes a linear **even-pace target** and pace delta (`Under pace`, `On pace`, `Burning fast`) for each window:

$$ \text{ExpectedRemaining\%} = \frac{t_{\text{reset}}}{T_{\text{window}}} \times 100, \qquad \Delta_{\text{pace}} = \text{Remaining\%} - \text{ExpectedRemaining\%} $$

It also tracks rolling **burn runway** (`Depletes ~...`), marks 5-hour buckets as **paused** when the weekly ceiling is exhausted, and falls back to `quota-cache.json` whenever the Language Server is offline.

---

## 3. Context X-Ray, KV-Cache TTL Countdowns & `/compact` Break-Even Math

Knowing your total token count is useless if you don't know *what* filled the window or *when* compacting actually saves money.

### 5-Bucket Context X-Ray & The `200k` Pricing Cliff
`buildContextInsights` (`src/core/context-insights.ts`) splits active context into five concrete buckets—`System, Rules & Tools`, `Tool & File Outputs`, `Assistant & Thinking`, `Subagents & Swarm`, and `User Prompts`—and plots both the **`200k` long-context tier** (`above200k`, where reference rates double—for example, Gemini 4 Carbon moves from `$4.00 / $0.40 / $20.00` to `$8.00 / $0.80 / $40.00` per 1M tokens) and the model's **Auto-Compact** threshold (`512k` for Gemini 1M windows, `170k` for 200k Claude/GPT windows).

### Live Per-Model KV-Cache TTL Countdown
Every model family expires idle KV caches on a different cadence (`90s` for Carbon, `120s` for Opus, `180s` for Neon/Hydrogen). `computeCacheTtlStatus` anchors a live countdown (`hot` → `cooling` → `expired`) to the latest step's `finishedAtMs` so you immediately see when pausing too long will trigger a cold-cache penalty on your next prompt.

### Deterministic `/compact` Break-Even Turns
Compacting a session isn't free: summarizing `N_ctx` tokens burns a cache-read pass, summary output tokens, and a fresh post-compact cold input write (`N_post = min(round(0.28 * N_ctx), 65000)`). Rather than guessing when `/compact` pays off, `computeCompactionAdvice` calculates the exact rebuild cost and per-turn savings:

$$ C_{\text{rebuild}} = \frac{N_{\text{ctx}}}{10^6} r_{\text{cache}}(N_{\text{ctx}}) + \frac{N_{\text{sum}}}{10^6} r_{\text{out}}(N_{\text{ctx}}) + \frac{N_{\text{post}}}{10^6} r_{\text{in}}(N_{\text{post}}) $$

$$ N_{\text{turns}} = \left\lceil \frac{C_{\text{rebuild}}}{\Delta C_{\text{turn}}} \right\rceil $$

When `N_ctx >= 50k` and you are either near the auto-compact limit or sitting above the `200k` cliff with a cold cache or break-even under `6` turns, the UI recommends compacting—or clicking **Copy Handoff** (`app_export_handoff`), which generates a concise zero-LLM Markdown brief (recent user goals, touched files, active subagents, and cache headroom) to start a fresh chat cleanly.

---

## 4. Incremental Byte-Offset Safety & `429` Log Tailer

In multi-agent sessions, safety filters and upstream `429 RESOURCE_EXHAUSTED` throttling often happen inside background Language Server or subagent calls without obvious UI banners.

`SafetyLogScanner` (`src/core/safety-scanner.ts`) monitors both desktop logs (`~/Library/Logs/Antigravity/language_server.log` on macOS, `~/.config/Antigravity/logs/` on Linux, `%APPDATA%` on Windows) and the newest `8` `~/.gemini/antigravity/log/cli-*.log` files (explicitly skipping the top-level `cli.log` symlink to avoid double-counting):

* **Incremental Byte Offsets**: Tracks per-file read offsets and line remainders across polls, capping initial cold tails at `8 MB` and resetting cleanly on log rotation (`size < offset`).
* **Multi-Line Deduplication**: Correlates `agy_tool_safety`, `sir_flash_lite`, `severe_internal_risks_agy`, and HTTP `429` events into the **Safety** tab without re-parsing gigabytes of historical logs.

---

## 5. Opt-In `agy` CLI Statusline & 10-Second Offline Burn Audit

Terminal users running `agy` get two standalone tools inside `dist/cli-statusline.mjs`—designed with the same strict **no automatic config mutation** contract:

```bash
# 1. Print an opt-in statusLine snippet to merge manually into ~/.gemini/antigravity-cli/settings.json
node ~/.gemini/config/plugins/agy-usage-monitor/dist/cli-statusline.mjs --print-config

# 2. Run a 10-second offline burn audit across local SQLite & transcript history
node ~/.gemini/config/plugins/agy-usage-monitor/dist/cli-statusline.mjs --audit
```

* **Active-Family Quota Routing**: The CLI capsule (`● working · Gemini 4 Neon (High) · ctx 42% · 4h 15m 92% · wk 50% · $0.123`) reads `agy` statusLine JSON from `stdin` and automatically prioritizes the quota pool of whichever model family you are currently running (`--preset compact|balanced|full`, `--json`).
* **Offline Burn Audit (`--audit`)**: Scans local session history to report overall cache hit rate, estimated API-equivalent spend, **uncached cold-cache USD overhead**, and **`P50` / `P90` first-edit context sizes** (`firstEditP50`, `firstEditP90`)—making it easy to spot workflows that dump too much context before writing their first line of code.

---

## Quick Start

Committed `dist/` bundles ship in the repository, so installation requires only **Node.js `>= 22.18`**:

```bash
mkdir -p ~/.gemini/config/plugins
git clone https://github.com/vinhthang/agy-usage-monitor.git ~/.gemini/config/plugins/agy-usage-monitor
```

Enable **AGY Usage Monitor** in Antigravity's Plugins Manager, then open **Usage Monitor** from the side pane `+` menu or left sidebar (keyboard shortcuts: `Ctrl+K` / `⌘K` to fuzzy-switch sessions, `1`–`4` across `Overview`, `Steps`, `Analytics`, and `Safety`, `/` to filter steps).

---

## Frequently Asked Questions

### How does AGY Usage Monitor run a live telemetry UI without opening a localhost port?
Antigravity renders `ui://agy-usage-monitor/app.html` directly inside the IDE side pane or Remote Web over `postMessage` JSON-RPC. Only `open_usage_monitor` has visibility `[model, app]`, while polling and export tools declare visibility `[app]` so they add zero schema bloat to model context.

### How does AGY Usage Monitor read SQLite WAL databases and detect 0% Proto3 quotas safely?
It opens `conversation_summaries.db` via Node 22.18+ `node:sqlite` in read-only mode (`PRAGMA query_only = ON`), falling back to `?mode=ro&immutable=1` when WAL directories disallow sidecar creation. For Connect RPC quotas, `parseSummaryBucket` treats omitted `remainingFraction` with an active future `resetTime` as `0.0` instead of `null`.

### How does /compact break-even math decide when compacting context saves cost?
`computeCompactionAdvice` models the one-time rebuild cost (reading the full window, writing the summary, and a cold post-compact write) divided by per-turn savings across the `200k` `2x` pricing cliff, recommending compaction or **Copy Handoff** when break-even falls under `6` turns or near auto-compact limits.

---

* **Source & CI**: [github.com/vinhthang/agy-usage-monitor](https://github.com/vinhthang/agy-usage-monitor) — verified with `tsc --noEmit`, `verify:dist`, and `node --test` across Linux, macOS, and Windows.

> **Related in the Series:** [Why 1M-Token Context Windows Cause Attention Dilution](/posts/attention-dilution-context-windows-agents/) · [Attention Guard Adaptive Workflows & Flash Tiering](/posts/attention-guard-adaptive-workflows-and-lifecycle-evolution/) · [Rex WebUI Multi-Host Terminal Workbench](/posts/rex-webui-multi-host-terminal-workbench-wasm-ssh/) · [The Surgical Agent Execution Stack (agy-fast, RTK & CodeGraph)](/posts/agy-fast-rtk-codegraph-surgical-agent-execution-stack/)
