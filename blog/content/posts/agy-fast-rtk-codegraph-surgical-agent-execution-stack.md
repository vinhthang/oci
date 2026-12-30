---
title: "The Surgical Agent Execution Stack: Combining agy-fast, RTK, and CodeGraph to Cut Turns by 31.6% and Boost Throughput 46.8%"
description: "How we unified a 3-tool agy-fast MCP profile, RTK shell compression, CodeGraph, and an in-process hook multiplexer across 418 sessions and 117k commands."
summary: "Benchmarks from 418 Antigravity sessions and 117,167 commands: trimming agy-fast to 3 eager MCP tools, healing RTK 0%-fallback traps via agy_hook_mux, and gating CodeGraph v0.9.3 to indexed repos."
author: "Thang Hoang"
date: "2026-12-20T16:00:00+07:00"
lastmod: "2026-12-30T19:15:00+07:00"
draft: false
showToc: true
TocOpen: false
math: true
categories: ["AI Engineering", "Developer Tools", "Performance", "Architecture"]
tags: ["Antigravity", "MCP", "agy-fast", "RTK", "CodeGraph", "ast-grep", "KV-Cache", "Developer Productivity"]
faq:
  - question: "Why trim agy-fast from 5 MCP tools down to a 3-tool surgical profile?"
    answer: "Built-in read_file is locally allowlisted at Antigravity's safety Tier 1 (13-17 us, zero cloud safety reviews, 46 KB / 800 lines per call), while ast_outline.py (stdlib ast plus Tree-sitter ast-grep) and CodeGraph provide true syntax and call-graph precision. Passing --tools batch_search,apply_edits,run_checks removes quick_outline and read_slices (0 calls across 2,518 eager invocations) and permanently eliminates two eager JSON schemas from every turn."
  - question: "How does batching in agy-fast accelerate Antigravity without bypassing official safety monitors?"
    answer: "Antigravity runs a 3-tier serial safety pipeline: local agy_tool_safety allowlist (13-17 us), cloud sir_flash_lite screen (~1.0-1.7 s serial), and deep severe_internal_risks_agy review (~5.0-6.3 s). Native edit_file and chained run_command calls escalate to Tier 2 just like MCP tools, so packing 4.21x logical operations into one apply_edits (with inline verify), batch_search, or run_checks call collapses N serial cloud reviews and N LLM TTFT cycles into 1 while staying under the 60s-90s Prompt Cache TTL."
  - question: "What causes 0%-fallback leaks in RTK, and how does the PreToolUse hook heal them?"
    answer: "Stock RTK falls back to raw uncompressed output when given unsupported binary prefixes (rtk python3, rtk codegraph) or kubectl global flags before the subcommand (kubectl --context prod -n apps get pods). Inside agy_hook_mux.py, rtk_antigravity_hook.py strips unsupported prefixes, routes oasdiff/buf to rtk err and swift test to rtk test, hoists kubectl subcommands ahead of global flags, bypasses heredocs safely, and auto-pipes bare gh/glab api calls through rtk json -."
  - question: "When should an agent query CodeGraph versus agy-fast batch_search or ast-grep?"
    answer: "CodeGraph (originally benchmarked on v0.9.3 and now upgraded to v1.6.7+) is gated strictly to indexed repositories containing .codegraph/ via a model_decision rule: call the single Read-equivalent codegraph_explore MCP tool (plus direct CLI callers/callees/impact/implementations/cycles/affected) and trust its built-in 2000ms staleness banners. Use ast_outline.py or rtk ast-grep for single >500-line AST outlines, structural rewrites, and zero-caller cross-checks, and use agy-fast batch_search (symbol, related, enclosing: true) everywhere else with zero global MCP bloat."
---

Most coding-agent performance discussions obsess over raw LLM decode speed (`tok/s`). Across **418 real Google Antigravity sessions** (**26,687 LLM turns**, **47,692 tool calls**, **55,768 logical operations**, and **128.2 hours** of active engineering time) plus **117,167 shell executions** on our workstation, raw decode speed was rarely what made an agent feel slow.

Four structural bottlenecks dominated wall-clock time and token burn instead:

1. **Per-turn TTFT plus serial Tier-2 cloud safety reviews**: Antigravity evaluates every tool call through a 3-tier safety pipeline (`agy_tool_safety` local microsecond allowlist → `sir_flash_lite` cloud screen at `~1.0–1.7 s` serial → `severe_internal_risks_agy` deep review at `~5.0–6.3 s`). Issuing `10` separate `edit_file` calls and `3` chained `run_command` checks incurs **13 serial cloud reviews (`~14–22 s` of pure approval wait)** on top of per-turn TTFT (`~6.1 s` median), pushing turns past the **`60s–90s` Prompt Cache TTL** that [AGY Usage Monitor](/posts/agy-usage-monitor-clean-room-mcp-app-telemetry/) tracks live.
2. **Unfiltered CLI stdout cascades**: Raw `rg`, `grep`, `kubectl get pods`, `go test ./...`, and REST API JSON dumps flood tens of thousands of tokens into context, triggering [Attention Dilution](/posts/attention-dilution-context-windows-agents/) and pushing sessions across the **`200k` `2x` long-context pricing cliff**.
3. **Redundant global MCP schemas & regex outline drift**: Loading five generic MCP tools or heavy code-index servers globally taxes every unrelated conversation's Turn-1 baseline context (`24,318` median tokens), while heuristic regex outliners miss nested AST scopes and transitive call graphs in large polyglot monorepos.
4. **Fragmented hook process churn**: Spawning seven independent Python and shell `PreToolUse` / `Stop` hooks on every tool call adds hidden latency and drops routing discipline the moment a parent orchestrator delegates to a subagent or `/swarm` worker.

Rather than installing three speed tools at their defaults and hoping they cooperate, we composed **`agy-fast`** (benchmarked on `v0.4.0`, now `v0.4.1`), **`rtk`** (benchmarked on `v1.2.1`, now `v1.4.0`), **`codegraph`** (benchmarked on `v0.9.3`, now **`v1.6.7+`**), and **`ast-grep`** into a single **4-Layer Surgical Agent Execution Stack**, orchestrated by an in-process Python lifecycle multiplexer (`agy_hook_mux.py`).

![Surgical Agent Execution Stack Architecture](/images/diagrams/agy-fast-rtk-codegraph-architecture.svg)

---

## 1. The 4-Layer Routing Matrix: Zero Overlap, Lowest-Cost Tier First

The core engineering principle behind this stack is **strict territory separation**: no two tools compete for the same operation, and every action routes to the lowest-latency tier that satisfies its precision invariant.

```mermaid
flowchart TD
    Agent["Antigravity Agent / Subagent"] --> Mux["agy_hook_mux.py (In-Process PreToolUse)"]

    subgraph Tier0["Tier 0: Local Allowlist (13-17 us, 0 Cloud Reviews)"]
        ReadFile["Built-in read_file<br/>Whole &lt;=800L or 4-8 known slices<br/>46 KB inline cap"]
    end

    subgraph Tier1["Tier 1: Semantic Graph &amp; Structural AST"]
        CG["CodeGraph v1.6.7+ (.codegraph/ gated)<br/>codegraph_explore MCP + CLI callers/impact"]
        AST["ast_outline.py + rtk ast-grep<br/>Tree-sitter AST (&gt;500L) &amp; rewrites"]
    end

    subgraph Tier2["Tier 2: Batched Multi-Op MCP (agy-fast 3-Tool)"]
        Batch["batch_search (4-12 discovery / 2-5 content)<br/>apply_edits (2-6 files + inline verify)<br/>run_checks (2-6 concurrent checks)<br/>&lt;=8.8 KB UTF-8 cap + 0o600 spills"]
    end

    subgraph Tier3["Tier 3: Compressed Single-Command Shell (RTK)"]
        RTK["rtk v1.2.1 via run_command (46 KB cap)<br/>rtk_antigravity_hook.py normalizer<br/>kubectl hoist + | rtk json -"]
    end

    Mux -->|"1-2 files &lt;=800L / known ranges"| ReadFile
    Mux -->|"Indexed monorepo / &gt;500L AST"| CG
    Mux -->|"Unindexed AST / refactor"| AST
    Mux -->|"N&gt;=2 searches, edits, or checks"| Batch
    Mux -->|"Single CLI / &gt;8 KB diagnostic script"| RTK
```

| Layer | Tool & Cap | Exact Scope | Why This Tier Wins |
| :--- | :--- | :--- | :--- |
| **Tier 0** | Built-in `read_file` (`46 KB` / `800` lines) | `1–2` unknown files `<=800` lines (whole file, omit `StartLine`/`EndLine`) or `4–8` known pinpointed ranges | Locally allowlisted by `agy_tool_safety` (`13–17 µs`, **0** cloud safety reviews, ~7 ms total read) |
| **Tier 1** | `codegraph v1.6.7+` + `ast_outline.py` / `rtk ast-grep` | Single-tool `codegraph_explore` MCP + CLI (`callers`, `callees`, `impact`, `implementations`, `cycles`, `affected`) when `.codegraph/` exists; Tree-sitter AST outlines for `>500`-line files and syntax-safe rewrites | Exact compiler/Tree-sitter structure without dumping full files or paying global MCP schema tax on unindexed repos |
| **Tier 2** | `agy-fast v0.4.1` (**3-Tool Surgical Profile**, `<=8.8 KB` UTF-8) | `>=2` `batch_search` queries (`text`/`regex`/`symbol`/`related`/`glob`/`fuzzy`/read-only `git`), `>=2` hunks/files or edit + `<=45s` `verify` via `apply_edits`, `2–6` concurrent `run_checks` | Compresses `N` LLM turns and `N` serial Tier-2 cloud safety reviews down to **`1/N`** with **0** host `output.txt` disk spills |
| **Tier 3** | `rtk v1.4.0` via `run_command` (`46 KB` inline) | Single CLI/VCS/K8s/test commands (`rtk git`, `rtk rg`, `rtk pytest`, `rtk go test`, `rtk kubectl`) or verbose `>8 KB` diagnostic scripts | Eliminates `batch=1` MCP overhead and `8.8 KB` spill turns while compressing noisy stdout by `25.7%–99.9%` |

---

## 2. The `agy-fast` 3-Tool Surgical Profile & 418-Session Production Benchmark

Upstream [**`INK-Q/agy-fast`**](https://github.com/INK-Q/agy-fast) (`v0.4.0`) ships **5** eager MCP tools (`batch_search`, `quick_outline`, `read_slices`, `apply_edits`, `run_checks`) plus a sub-50 ms `SessionStart` snapshot hook (`<=1.5 KB` git state + 2-level layout).

Applying a strict **subtraction razor**, we trimmed `mcp_config.json` from **5 tools down to 3** and disabled background auto-updates:

```json
{
  "mcpServers": {
    "fast": {
      "command": "/opt/homebrew/bin/node",
      "args": [
        "${PLUGIN_ROOT}/dist/mcp-server.mjs",
        "--tools",
        "batch_search,apply_edits,run_checks"
      ],
      "tools": {
        "batch_search": { "eager": true },
        "apply_edits": { "eager": true },
        "run_checks": { "eager": true }
      },
      "env": {
        "AGY_FAST_CACHE_DIR": "~/.gemini/antigravity/plugin_data/agy-fast",
        "AGY_FAST_AUTO_UPDATE": "off"
      }
    }
  }
}
```

### Why Drop `quick_outline` and `read_slices`?
`quick_outline` and `read_slices` are zero-dependency lexical/regex outliners—great as a standalone fallback, but redundant once you combine:
1. **Native Tier-0 `read_file`** (`13–17 µs`, `0` cloud reviews, `<=800` lines whole-file reads), and
2. **True AST / Graph intelligence** (`ast_outline.py` using Python stdlib `ast` + Tree-sitter `ast-grep`, plus `codegraph` for indexed repos).

Exposing only `batch_search`, `apply_edits`, and `run_checks` removes two eager JSON schemas from every conversation's system prompt permanently. Our local transcript audit confirms the profile held cleanly: **`2,518` eager calls (`1,141` `batch_search`, `1,001` `apply_edits`, `376` `run_checks`, `0` `slice`, `0` `outline`)**.

### The Batch Amortization Math
Because Antigravity's Tier-2 cloud safety review (`sir_flash_lite`, `T_T2 ≈ 1.1–1.5 s`) runs serially on every mutating tool call and chained shell command—and each extra LLM round trip pays a median TTFT floor (`T_TTFT ≈ 6.1 s`)—packing `k` logical operations (`4.21x` measured average) into a single batched MCP call compresses total wall-clock wait across `N` operations:

$$ T_{\text{wall}}(N) = N \cdot (T_{\text{TTFT}} + T_{\text{T2}}) + \sum_{i=1}^{N} t_i \quad \longrightarrow \quad \left\lceil \frac{N}{k} \right\rceil \cdot (T_{\text{TTFT}} + T_{\text{T2}}) + \max_{1 \le i \le N} t_i $$

Crucially, `apply_edits` bundles `bestEffort: true` (for `>=2` files), Git-free `+-2`-line unified diffs, `<=50`-line unique drift auto-recovery, workspace `cwd` write-boundary guards, and an **inline `verify` command** (`<=45s` `pytest` / `go test` / `tsc --noEmit`). Editing 4 files and running unit tests collapses from 5 serial turns and 5 cloud reviews into **1 single call**.

### Real-World Local Split Benchmark (`418` Sessions, `26,687` Turns)
Running `node ~/.gemini/config/plugins/agy-fast/dist/benchmark.mjs analyze --local --split-usage` across our workstation's entire local history (**418 sessions**, **26,687 LLM turns**, **55,768 logical ops**, **128.2 hours** active time) shows the exact before/after delta:

| Metric *(418 local sessions: 261 Without vs. 157 With `agy-fast`)* | Without `agy-fast` | With `agy-fast` | Delta |
| :--- | ---: | ---: | ---: |
| **Logical ops (`agy-fast` avg packing)** | 22,294 | **33,474** (`4.21x` avg) | `10,594` ops in `2,518` calls |
| **LLM turns / 10 logical ops (Overall)** | 5.91 | **4.04** | **-31.6%** |
| **LLM turns / 10 logical ops (Main sessions, `n=361`)** | 5.90 | **4.25** | **-28.0%** |
| **LLM turns / 10 logical ops (Subagents, `n=57`, `4.70x` packing)** | 6.22 | **2.72** | **-56.3%** |
| **Effective throughput (`tok/s`, Overall / Main)** | 49.5 / 48.9 | **72.6 / 70.0** | **+46.8% / +43.3%** |
| **Redundant same-turn `edit_file` ratio** | 45.7% | **6.7%** | **-85.4%** |
| **Single-tool turn ratio** | 66.9% | **51.8%** | **-22.7%** |
| **Sustained cache collapse (`>=3` consecutive misses)** | 13 runs (86 turns) | **3 runs (9 turns)** | **-89.5%** collapse turns |
| **Host `output.txt` disk spills / `run_checks` `batch=1` leaks** | — | **0 spills / 3 of 376 (`0.8%`)** | Zero spill re-read turns |

Two details stand out in that dataset:
* **Higher throughput despite deeper context**: The `With agy-fast` cohort ran at **`+35.6%` deeper average context** (`259,888` vs. `191,651` tokens, with `>=300k` turns at `39.9%` vs. `18.6%`), yet still delivered **`+46.8%` higher effective throughput (`72.6 tok/s`)** and **89.5% fewer sustained cache-collapse turns** because batching kept turn durations inside the Prompt Cache TTL window.
* **Subagents win the hardest (`-56.3%` turns)**: Delegated workers averaged **`4.70x` op packing** (`2.72` turns per 10 logical ops) thanks to automatic routing-brief injection in `agy_hook_mux.py`.

---

## 3. RTK (`v1.2.1`) Across 117,167 Commands — Healing Silent `0%`-Fallback Traps

While `agy-fast` batches multi-operation MCP calls under an `8.8 KB` inline cap, **single CLI commands** and **verbose `>8 KB` diagnostic scripts** belong on `run_command` (which carries a `46 KB` inline cap) filtered through **RTK (`v1.2.1`)**.

Global telemetry from `rtk gain` on our workstation demonstrates the scale of shell-output compression in daily engineering:

| RTK Global Telemetry (`rtk 1.2.1`) | Measured Value |
| :--- | :--- |
| **Total commands filtered** | **117,167** (`4,508m 55s` cumulative runtime) |
| **Standard-window token reduction** *(within `~30k`-char agent cap)* | **43.3M → 32.2M tokens** (**11.1M saved, `25.7%`**) |
| **Oversized raw outputs intercepted** *(past `~30k`-char cap)* | **4,889** mega-dumps blocked from flooding context |
| **Top high-impact native filters** | `rtk rg` (`9,658` runs, **`92.2%`**), `rtk grep` (`4,268` runs, **`95.6%`**), `rtk find` (`829` runs, **`97.6%`**), `rtk go test ./...` (`139` runs, **`99.9%`**), `rtk kubectl get pods` (`75` runs, **`100.0%`**) |

### The Four `0%`-Fallback Traps We Fixed in `rtk_antigravity_hook.py`
Running stock `rtk hook antigravity` in production quickly revealed four deterministic failure modes where RTK silently fell back to raw output (`0%` savings) or mangled commands. We wrapped `rtk hook antigravity` inside `~/.gemini/config/plugins/rtk/scripts/rtk_antigravity_hook.py` (invoked in-process by `agy_hook_mux.py`, always failing open with `{"decision": "allow"}`):

1. **Unsupported bare `rtk <cli>` prefixes**: LLMs routinely hallucinate `rtk python3`, `rtk codegraph`, or custom CLI prefixes. `_fix_rtk_prefix()` validates against the exact `RTK_SUBCOMMANDS` allowlist—stripping unsupported prefixes so they don't pay fallback overhead, while rerouting `oasdiff`/`buf` to `rtk err` and healing `rtk swift test` into `rtk test swift test`.
2. **`kubectl` global-flag ordering**: Agents naturally write `kubectl --context prod -n apps get pods`. Because RTK's `kubectl` filter expects the subcommand immediately after `kubectl`, leading flags cause a `0%` raw fallback. `_hoist_kubectl()` tokenizes shell spans (preserving quotes and leading `ENV=val` assignments) and reorders the command deterministically:
   ```text
   rtk kubectl --context prod -n apps get pods
   ──► rtk kubectl get pods --context prod -n apps
   ```
3. **Multiline & heredoc protection**: Any command containing `\n` or `<<` (such as inline `python3 - <<'PY'` diagnostic scripts) cleans only line 1 and bypasses `rtk hook antigravity` completely so heredoc bodies are never corrupted.
4. **Anti-spill JSON & review-diff piping (`_rewrite_anti_spill_command`)**: Bare `gh api` / `glab api` calls lacking `--jq` or mutation flags are automatically piped through `| rtk json -`, and `prepare_code_review.py` automatically receives `--max-diff-chars 28000` so giant REST payloads never trigger host `output.txt` disk spills.

Pairing that hook with a 16-line `model_decision` rule (`~/.gemini/config/rules/rtk.md`) closes the remaining edge cases: use `rtk read <file> --tail-lines N` instead of `rtk tail` / `rtk cat`, wrap unsupported test runners in `rtk test <cmd>` or `rtk err <cmd>`, and escape with `rtk bypass <cmd>` whenever raw stdout is strictly required for debugging.

---

## 4. Workspace-Gated CodeGraph (`v0.9.3` → `v1.6.7+`) & Tree-sitter `ast-grep`

If `agy-fast` optimizes *tool-call batching* and `rtk` optimizes *shell stdout*, **CodeGraph** and **`ast-grep`** optimize *code comprehension*—preventing agents from sequentially crawling 15 files just to trace one interface caller.

> **December 2026 Upgrade (`CodeGraph v1.6.7+`, `rtk v1.4.0`, `agy-fast v0.4.1`):** After collecting the `v0.9.3` telemetry below, we upgraded CodeGraph to **`v1.6.7`**, which collapses its default MCP surface down to **one single Read-equivalent tool (`codegraph_explore`)**. It returns verbatim line-numbered source (`<n>\t<line>`) grouped by file—safe to edit directly without re-reading—alongside inline call paths (including dynamic-dispatch hops) and blast radius, while moving narrower queries (`callers`, `callees`, `impact`, `implementations`, `cycles`, `affected`) to the direct `codegraph` CLI and emitting built-in `2000ms` staleness banners whenever files change on disk.

### Why We Never Mount Heavy Code-Index MCP Servers Globally
Early in our setup, mounting domain-specific MCP servers globally bloated every session's system prompt—even when editing a 30-line Helm template or a Hugo blog post. Using workspace-scoped `.agents/{plugins,skills}.json` profile packs (`agy-workspace-profile`), we keep global `mcp_config.json` lean and gate CodeGraph strictly behind a **`trigger: model_decision` rule** (`rules/codegraph.md` + `skills/codegraph/SKILL.md`):

* **Unindexed / declarative infrastructure repos (zero tax)**: When `.codegraph/` is absent (as in Terraform, Helm, or Hugo repositories), CodeGraph stays completely dormant—zero watcher CPU, zero schema bloat—and exploration routes directly to `agy-fast` `batch_search` (`symbol`, `related`, `enclosing: true`) and parallel `read_file`.
* **Indexed polyglot microservice monorepos (graph-first)**: When `.codegraph/` is present, agents query the knowledge graph *before* grepping. Across **23 active indexed sessions**, our transcripts recorded **197 exact CodeGraph invocations**:

| CodeGraph Operation | Exact Invocations (`23` indexed sessions) | Role in Workflow |
| :--- | ---: | :--- |
| **`codegraph_search`** | **126** (`64.0%`) | Instant symbol location & signature lookup without `rg`/`find` sweeps |
| **`codegraph_callers`** | **19** (`9.6%`) | Exact call-site enumeration before modifying or renaming signatures |
| **`codegraph_context` & CLI (`codegraph ...`)** | **16 + 16** (`16.2%`) | Single-call feature subgraph & CLI `query`/`context`/`affected` lookups |
| **`codegraph_files`** | **10** (`5.1%`) | Indexed repository structure without recursive directory crawls |
| **`codegraph_explore` / `status` / `impact`** | **6 / 3 / 1** (`5.1%`) | Batch multi-symbol source reads, pre-flight freshness checks & transitive blast radius |

### Three Guardrails That Prevent Stale-Graph Bugs + `ast_outline.py`
Code graphs are fast, but trusting an index blindly during active edits causes silent regressions. Our skill enforces three operational guardrails:
1. **Pre-Flight Index Gate**: Before trusting an empty `codegraph_callers` or `codegraph_impact` result, confirm `.codegraph/` exists and call `codegraph_status` to verify the index is live and non-stale.
2. **`~1s` Watcher Debounce**: CodeGraph's file watcher debounces edits with ~1-second latency—never query CodeGraph in the immediate turn after mutating a file; let it settle for the next turn.
3. **AST Cross-Check & `>500`-Line Outlining (`ast_outline.py`)**: For critical refactors, cross-check zero-caller results with `rtk ast-grep`. For any `>500`-line file in an unindexed repository, `ast_outline.py` generates exact `L<start>-L<end>` declaration trees via Python stdlib `ast` (`.py`/`.pyi`), fence-aware Markdown parsing, and Tree-sitter `ast-grep` rules across TypeScript/JavaScript, Go, Rust, Java, C/C++, Kotlin, and C#—returning explicit exit code **`2`** whenever a `SyntaxError` or Tree-sitter `ERROR` node is present, followed by a single targeted `read_file(StartLine, EndLine)`.

---

## 5. The Glue: `agy_hook_mux.py` In-Process Multiplexing & Context-Cliff Hygiene

Running `attention-guard`, `gitleaks-guard`, `rtk-rewrite`, `openviking-guard`, terminal bridges, and stop guards as separate hook scripts meant paying Python interpreter startup on every tool call.

We consolidated all global hooks in `~/.gemini/config/hooks.json` into a **single in-process multiplexer (`agy_hook_mux.py`)** backed by `importlib.util` (`_MODULE_CACHE`), while setting `"enabled": false` on the individual plugin `hooks.json` files so nothing executes twice. Beyond eliminating process-fork overhead, the multiplexer enforces four high-leverage behaviors across the entire stack:

```python
# Excerpt from agy_hook_mux.py — automatic subagent brief & batch_search guardrails
BATCH_SEARCH_CLAMP_THRESHOLD = 6
BATCH_SEARCH_CLAMP_MAX_RESULTS = 12
DEFAULT_CMD_TIMEOUT_SEC = 180
DEFAULT_CONTEXT_CLIFF_TOKENS = 150_000
```

1. **Automatic Subagent & `/swarm` Routing Propagation (`_resolve_subagent_prompt_injection`)**: Delegated subagents and `/swarm` workers often lose parent routing habits—or run in isolated contexts where MCP servers are unmounted. Intercepting `invoke_subagent` in `PreToolUse` automatically appends a compact `[agy-fast routing]` brief covering both `mcp_agy-fast_fast_{batch_search,apply_edits,run_checks}` and the zero-MCP CLI fallback (`node ".../dist/mcp-server.mjs" --cli <search|edit|check>`). That single injection is why our subagent sessions hit **`4.70x` op packing** and **`-56.3%` fewer turns**.
2. **`batch_search` Content Auto-Clamping (`_resolve_batch_search_clamp`)**: When an agent packs `>=6` `content`-mode queries without `maxResults`, `agy_hook_mux.py` automatically clamps each unbounded query to `maxResults: 12` so `8.8 KB / N` water-filling never starves later queries.
3. **Stateless Command & Subagent Watchdogs**: Every non-daemon `run_command` without an explicit timeout receives `NotificationTimeoutSeconds: 180`, and a stateless 2-tier `Stop` watchdog ensures primary orchestrators arm a `240s` `schedule` backstop whenever subagents or `run_workflow` jobs are in flight—pairing cleanly with [Attention Guard Adaptive Workflows](/posts/attention-guard-adaptive-workflows-and-lifecycle-evolution/) and [Spec-Driven Development v3.2](/posts/spec-driven-v3-five-document-lifecycle-parallel-agent-governance/).
4. **Once-Per-Session `150k` Context Cliff Banner (`_check_context_cliff_banner`)**: On `PreInvocation`, the multiplexer tails the last `64 KB` of `transcript.jsonl`. The moment active context crosses `150,000` tokens—safely ahead of the `200k` `2x` pricing cliff—it emits a one-time UI tip recommending `/compact` or Fork Conversation and instructs the model to offload `>=4`-file reviews, mutation runs, and screenshot audits to specialized `diff-auditor` / `mutation-verifier` subagents, complementing [AGY Usage Monitor](/posts/agy-usage-monitor-clean-room-mcp-app-telemetry/) and [Rex WebUI](/posts/rex-webui-multi-host-terminal-workbench-wasm-ssh/).

---

## Frequently Asked Questions

### Why trim agy-fast from 5 MCP tools down to a 3-tool surgical profile?
Built-in `read_file` is locally allowlisted at Antigravity's safety Tier 1 (`13–17 µs`, zero cloud safety reviews, `46 KB / 800 lines` per call), while `ast_outline.py` (stdlib `ast` plus Tree-sitter `ast-grep`) and CodeGraph provide true syntax and call-graph precision. Passing `--tools batch_search,apply_edits,run_checks` removes `quick_outline` and `read_slices` (`0` calls across `2,518` eager invocations) and permanently eliminates two eager JSON schemas from every turn.

### How does batching in agy-fast accelerate Antigravity without bypassing official safety monitors?
Antigravity runs a 3-tier serial safety pipeline: local `agy_tool_safety` allowlist (`13–17 µs`), cloud `sir_flash_lite` screen (`~1.0–1.7 s` serial), and deep `severe_internal_risks_agy` review (`~5.0–6.3 s`). Native `edit_file` and chained `run_command` calls escalate to Tier 2 just like MCP tools, so packing `4.21x` logical operations into one `apply_edits` (with inline `verify`), `batch_search`, or `run_checks` call collapses `N` serial cloud reviews and `N` LLM TTFT cycles into `1` while staying under the `60s–90s` Prompt Cache TTL.

### What causes 0%-fallback leaks in RTK, and how does the PreToolUse hook heal them?
Stock RTK falls back to raw uncompressed output when given unsupported binary prefixes (`rtk python3`, `rtk codegraph`) or `kubectl` global flags before the subcommand (`kubectl --context prod -n apps get pods`). Inside `agy_hook_mux.py`, `rtk_antigravity_hook.py` strips unsupported prefixes, routes `oasdiff`/`buf` to `rtk err` and `swift test` to `rtk test`, hoists `kubectl` subcommands ahead of global flags, bypasses heredocs safely, and auto-pipes bare `gh`/`glab api` calls through `rtk json -`.

### When should an agent query CodeGraph versus agy-fast batch_search or ast-grep?
CodeGraph (originally benchmarked on `v0.9.3` and now upgraded to **`v1.6.7+`**) is gated strictly to indexed repositories containing `.codegraph/` via a `model_decision` rule: call the single Read-equivalent `codegraph_explore` MCP tool (plus direct CLI `callers`/`callees`/`impact`/`implementations`/`cycles`/`affected`) and trust its built-in `2000ms` staleness banners. Use `ast_outline.py` or `rtk ast-grep` for single `>500`-line AST outlines, structural rewrites, and zero-caller cross-checks, and use `agy-fast` `batch_search` (`symbol`, `related`, `enclosing: true`) everywhere else with zero global MCP bloat.

---

> **Related in the Series:** [Zero-Port Agent Observability: AGY Usage Monitor](/posts/agy-usage-monitor-clean-room-mcp-app-telemetry/) · [Attention Dilution: Why 1M-Token Context Windows Kill Strict Agent Behavior](/posts/attention-dilution-context-windows-agents/) · [Attention Guard Adaptive Workflows & Flash Tiering](/posts/attention-guard-adaptive-workflows-and-lifecycle-evolution/) · [Spec-Driven Development v3.2](/posts/spec-driven-v3-five-document-lifecycle-parallel-agent-governance/) · [Rex WebUI Multi-Host Terminal Workbench](/posts/rex-webui-multi-host-terminal-workbench-wasm-ssh/)
