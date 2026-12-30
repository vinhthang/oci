---
title: "Spec-Driven Development v3.2: Five-Document Packages, Frozen Tested History & Parallel Agent Write-Set Governance"
description: "How Spec-Driven Plugin v3.2 evolved into zero-hook 5-document packages with frozen tested history, ADR Inversion Bounds, and parallel write-set linting."
summary: "Inside Spec-Driven Plugin v3.2: evolving from PreToolUse hook policing to portable 5-file docs/specs packages, First entered In-Testing delta routing, State × Event projections, and a stdlib parallel Files DAG validator."
author: "Thang Hoang"
date: "2026-12-14T13:45:00+07:00"
draft: false
showToc: true
TocOpen: false
categories: ["AI Engineering", "Software Engineering", "Architecture", "Open Source"]
tags: ["Spec-Driven Development", "Antigravity", "Codex", "Agent Governance", "ADR", "Multi-Agent", "Python", "Open Source"]
faq:
  - question: "Why did Spec-Driven Plugin v3.2 remove PreToolUse hooks and always-on AGENTS.md rules?"
    answer: "Always-on rules and PreToolUse write blockers taxed routine edits and *.spec.* test files with spec ceremony. Replacing them with a 22-line model_decision rule and an optional zero-dependency validate_specs.py CLI keeps routine work zero-friction while making docs/specs governance portable across Antigravity 2.0, OpenAI Codex, and Gemini Web."
  - question: "How does First entered In-Testing protect specification history without blocking bugfixes?"
    answer: "Once a package reaches In-Testing, First entered In-Testing locks existing REQ-NNN and AC-NNN-M bodies byte-for-byte. Implementation bugs (Case 1) still update tasks.md and verification.md in place with zero new files or REQ IDs, while actual contract changes (Case 3) open a linked delta package and cascade 1-hop Current contract pointers."
  - question: "What does validate_specs.py check before parallel multi-agent execution starts?"
    answer: "The 1,079-line Python stdlib linter validates Gate 1 and Gate 2 evidence, GFM #heading-anchors, cross-package REQ/ADR uniqueness, cited disk paths (--check-paths), and a transitive dependency DAG proving that concurrently runnable tasks in tasks.md declare strictly disjoint - Files: write-sets."
---

Back in September 2026, we wrote about [Two-Stage Spec-Driven Development](/posts/two-stage-spec-driven-development-ai-review/) inside `ai-review-plugin`—separating `spec-review` (**WHAT & WHY**) from `design-review` (**HOW**) before dispatching subagents.

What followed across `spec-driven-plugin` `v1.x`, `v2.x`, and now **`v3.2.0`** (plus the latest `State × Event` and `Inversion Bound` upgrades on `main`) was a hard lesson in what survives daily production use with autonomous coding agents—and what collapses under its own ceremony.

Four real failure modes surfaced as we ran spec-driven workflows across dozens of repositories:
1. **Hook & always-on rule friction (`v1.x`–`v2.x`)**: Policing `write_file`/`edit_file` via `PreToolUse` hooks and an always-on `rules/AGENTS.md` taxed trivial 5-line fixes and unit-test `*.spec.*` files with spec bureaucracy.
2. **Ceremonial bloat & strawman ADRs**: Agents forced to fill heavy templates padded one-requirement fixes into 400 lines of prose and invented fake two-option ADRs when existing codebase constraints left only one viable path.
3. **Mutable tested history vs. bugfix churn**: Without a hard watermark, contract edits rewrote already-tested requirements in place—or conversely, simple implementation bugs triggered unnecessary multi-file spec rewrites.
4. **Parallel worker collisions & Brain duplication**: Multi-agent orchestrators (`Workspace="share"`, `run_workflow`, `/swarm`) collided on shared files when `tasks.md` lacked machine-checked write-sets, while agents copy-pasted entire specs into `<artifact-dir>/implementation_plan.md`.

[**Spec-Driven Plugin `v3.2`**](https://github.com/vinhthang/spec-driven-plugin) resolves all four by trading runtime hook policing for **zero-hook cross-runtime portability**, **proportionate five-document packages**, **frozen tested history**, and a **zero-dependency Python stdlib DAG & write-set validator**.

![Spec-Driven Plugin v3.2 Architecture](/images/diagrams/spec-driven-v3-architecture.svg)

---

## 1. Zero Lifecycle Hooks, Progressive `model_decision` Routing & Cross-Agent Portability

Early `spec-gate` releases relied on `hooks.json` matchers intercepting `write_file` and `edit_file` alongside 28 sprawling reference documents. In `v3.0`–`v3.2`, we deleted all 28 obsolete docs and removed every lifecycle hook.

Instead, Antigravity governance lives in a single **22-line `trigger: model_decision` rule** ([`rules/spec-driven.md`](https://github.com/vinhthang/spec-driven-plugin/blob/main/rules/spec-driven.md)):
* **Silent on routine work**: Stays completely inactive for normal code edits, bugfixes outside `docs/specs/`, and unit-test `*.spec.*` files.
* **Strict authorization firewall**: Requesting a spec or review never authorizes implementation, and implementation authorization never authorizes publishing or deployment.

Because `skills/spec-driven/` carries zero platform-specific hooks, one repository powers three distinct agent runtimes cleanly:

| Surface | Install / Entrypoint | Capabilities & Guardrails |
| :--- | :--- | :--- |
| **Google Antigravity 2.0** | Clone/symlink into `~/.gemini/config/plugins/spec-driven-plugin` (or standalone `skills/spec-driven`) | Loads `model_decision` rule + `references/antigravity.md` (`Workspace="share"`, `run_workflow`, `/swarm`, Brain pointer brief) |
| **OpenAI Codex CLI** | Copy `skills/spec-driven` to `$CODEX_HOME/skills/spec-driven` (`agents/openai.yaml`) | Zero global rules or hooks; runs `validate_specs.py` directly via `$spec-driven` |
| **Gemini Web / Gems (`c4-*`)** | Single-file [`c4-spec-driven.md`](https://github.com/vinhthang/spec-driven-plugin/blob/main/c4-spec-driven.md) | Chat-only safeguards: asks for `INDEX.md`/target files instead of guessing IDs, keeps `Status: In-Progress` (`Execution: Not run.`), pairs with `c4-spec-review.md` & `c4-design-review.md` |

---

## 2. The Five-Document Package, ADR Inversion Bounds & Gated `State × Event` Matrices

Rather than scattering `docs/specs/<feature>/spec.md` and `docs/plans/<feature>/plan.md` across separate trees, `v3.2` unifies every governed feature under **`docs/specs/<YYYY-MM-DD-feature-slug>/`** alongside a synchronized repo-wide catalog in `docs/specs/INDEX.md`:

```mermaid
flowchart TD
    subgraph Normative["Normative Tier (spec.md + decisions.md)"]
        Spec["spec.md<br/>EARS REQ/AC + Non-goals"]
        Dec["decisions.md<br/>Rationale or ADR + Inversion Bound"]
        G1["Gate 1<br/>--stage gate1 + optional spec-review"]
        Spec --> G1
        Dec --> G1
    end

    subgraph Derived["Derived Tier (design.md + tasks.md + verification.md)"]
        Des["design.md<br/>Paths, Boundaries + Gated State x Event"]
        Tasks["tasks.md<br/>Owned - Files: DAG + Gate 2 Matrix"]
        Verif["verification.md<br/>Planned Checks vs Run N Evidence"]
        G2["Gate 2<br/>validate_specs.py + optional design-review"]
        Des --> G2
        Tasks --> G2
        Verif --> G2
    end

    subgraph Execution["Authorized Execution"]
        Exec["Primary Agent / share / run_workflow"]
        Test["In-Testing (First entered In-Testing)"]
        Human["Verified (Real-world + Human Sign-Off)"]
        Exec --> Test --> Human
    end

    G1 -->|"PASS"| Des
    G2 -->|"PASS + Auth"| Exec
```

Four normative upgrades keep packages sharp without turning into bloat:

1. **The One-Sitting Rule & Zero Strawman ADRs**: Calibrated by `references/example.md`, a single-requirement enhancement takes **~15–30 lines per file** with one-line design bullets. Whenever codebase constraints leave only one viable implementation path, you **omit `## ADR-NNN` completely** and record constraints under `## Architectural rationale` (`- Governs: REQ-NNN`).
2. **Mandatory ADR Inversion Bounds**: When an `ADR-NNN` genuinely compares `>= 2` viable options, it must declare an **Inversion bound**—the concrete scale, latency, or failure threshold at which a rejected simpler option would win. That forces tradeoffs to stay falsifiable instead of hand-wavy prose.
3. **Gated `State × Event` Algebraic Projection**: On stateless CRUD or CLI features, formal state tables are skipped entirely. When—and *only* when—a feature mutates lifecycle state, concurrency/locks, retries, queues, or rollback order, `design.md` defines explicit invariants (`INV-1..N`) and a `State × Event -> NextState, Effect` matrix covering duplicate delivery, out-of-order events, boundary inputs, and mid-transition crashes, mapping each `INV-k` to a planned check.
4. **Honest `[PROVISIONAL]` Owner Deferrals**: Unowned `TODO`/`TBD`/`FIXME` strings and `<angle-bracket>` placeholders fail Gate 1 immediately. If the owner explicitly defers an open question, the requirement is tagged `### REQ-NNN: <Title> [PROVISIONAL]` with `Open question`, `Owner deferral`, `Blocked scope`, and `Deferred [PROVISIONAL]` AC stubs—allowing settled requirements to pass Gate 1 and ship while keeping deferred Gate 2 rows and tasks strictly `BLOCKED` (or cleanly descoped later without reusing the retired `REQ-NNN` ID).

---

## 3. `First entered In-Testing`: Frozen Tested History & Three-Case Defect Triage

Once automated tests pass, a spec enters `In-Testing`—never jumping straight to `Verified` without real-world observations and explicit human confirmation (even in autonomous `/goal` runs).

Upon first entering `In-Testing`, `spec.md` stamps **`First entered In-Testing: YYYY-MM-DD`** permanently. That single date drives how future changes behave across three defect routes in `references/lifecycle.md`:

| Route | Root Cause | `REQ`/`AC` Bodies & IDs | Files & Artifacts Touched |
| :--- | :--- | :--- | :--- |
| **Case 1: Implementation Defect** | Spec and design remain right; code/tests failed | Unchanged; **mint zero `REQ-NNN` IDs** | Reopen existing package (`In-Progress`) in place, add `- [ ]` reproducer task in `tasks.md`, append `### Run N` in `verification.md` (**zero new files**) |
| **Case 2: Architecture / Design Defect** | `REQ`/`AC` remain achievable, but chosen approach failed | Unchanged; **mint zero `REQ-NNN` IDs** | Return to `Planning`, supersede old `ADR-NNN` (`State: Superseded by ADR-NNN`), update `design.md`/`tasks.md`/`verification.md`, re-run Gates 1 & 2 |
| **Case 3: Contract Change (or Coupled `Case 2 + 3`)** | Observable behavior or acceptance criteria must change | Amend in place if `First entered In-Testing: Never`; **freeze byte-for-byte** and mint new repo-wide `REQ-NNN` IDs if tested | Open linked 5-file delta package (`Proposed: Changes\|Retires`). When delta hits `In-Testing`, mark `Implemented:` and update **1-hop `- Current contract:` pointers** across every ancestor in the chain |

That split eliminates the two biggest sources of spec drift: bugfixes no longer spawn bloated delta folders, and post-testing requirement changes can never quietly rewrite what earlier test runs proved.

---

## 4. Mechanical Honesty: Inside `validate_specs.py` (Zero Dependencies, 97 Tests)

Rather than trusting LLM self-grading (`"PASS — looks good"`), `skills/spec-driven/scripts/validate_specs.py` provides a **1,079-line, zero-dependency Python 3 stdlib CLI linter** verified by **`97` non-mocked `pytest` tests** (`tests/test_validate_specs.py`).

Running `python3 <skill-dir>/scripts/validate_specs.py docs/specs/<feature-id>` (or `--stage gate1`, `--all`, `--check-paths`, `--json`) catches subtle plan bugs before a single line of production code is written:

1. **Anti-Vacuity & Prose Hygiene**: Rejects `PASS` rows in Gate 1 lacking concrete evidence (`n/a` / `none` / blank), leftover `<placeholders>`, unowned `TODO`/`TBD`/`FIXME`, and `In-Testing`/`Verified` packages whose `verification.md` still says `Execution: Not run.` or omits `### Run N` result lines.
2. **Catalog, ID & Anchor Integrity**: Verifies `INDEX.md` status, `REQ-NNN`/`ADR-NNN` ranges (`..` or `,`, banning ambiguous `REQ-001 - REQ-003` hyphens), cross-package duplicate IDs, workspace-confined relative links, and live **GFM `#heading-anchor` resolution** across all five files.
3. **Transitive Parallel Task DAG & Write-Set Disjointness (`_validate_task_parallelism`)**: Parses every `## Task ...` block's `- Dependencies:`, `- Blocked by:`, and `- Files:` fields, computes transitive reachability across tasks, and fails whenever two concurrently runnable tasks share overlapping files, parent/child directories, or `*`/`**` globs (`_paths_overlap`).
4. **Lifecycle-Aware Disk Path Verification (`--check-paths`)**: Normalizes links and `path/file.py::symbol` references from `design.md` and `tasks.md`; greenfield files tagged `(new)` are allowed to be missing in `Planning`/`In-Progress` but **must exist on disk once the package enters `In-Testing` or `Verified`**.

```bash
# Normative Gate 1 check before deriving design.md / tasks.md / verification.md
python3 ~/.gemini/config/plugins/spec-driven-plugin/skills/spec-driven/scripts/validate_specs.py \
  docs/specs/2026-12-14-my-feature --stage gate1

# Full Gate 2 + transitive write-set DAG + disk path audit across all packages
python3 ~/.gemini/config/plugins/spec-driven-plugin/skills/spec-driven/scripts/validate_specs.py \
  docs/specs --all --check-paths
```

---

## 5. Antigravity 2.0 Multi-Agent Execution & Zero-Duplication Brain Bridge

Because `tasks.md` already proves which task write-sets are disjoint, **`references/antigravity.md`** maps task topology directly to Antigravity 2.0 execution primitives—without over-delegating trivial edits or paying redundant token overhead:

* **1–2 coupled files or spec authoring**: Execute directly in the Primary Agent (no subagent spawn tax).
* **2 parallel disjoint tasks**: Launch concurrent `invoke_subagent(TypeName="self", Workspace="share")` calls (keeping `model` on `inherit` by default).
* **3+ disjoint tasks or staged fan-out/fan-in**: Use `run_workflow` (`phase`, `parallel(..., workspace="share")`) with structured JSON completion schemas, landing verified commits back onto the primary branch before updating `verification.md`.
* **Explicit `/swarm` sessions**: Load `swarm_pane`, assign one `workspace:"share"` worker per disjoint `- Files:` slice plus one `workspace:"inherit"` `@verifier`, and park via `swarm_wait`.
* **Optional Orthogonal Peer Review**: Pair Gate 1 with `spec-review` and Gate 2 with `design-review` from `ai-review-plugin` (or [AI Review Server v1.0](/posts/ai-review-server-v1-cordis-multi-agent-quorum/)) while keeping `INDEX.md` status synced with `spec.md`.
* **Zero-Duplication Brain Artifact Bridge**: Across Antigravity's `exit_plan_mode` boundary, `<artifact-dir>/implementation_plan.md` and `walkthrough.md` stay concise **~20–30 line pointer briefs** linking straight to `docs/specs/<feature-id>/` and `verification.md#run-1--<yyyy-mm-dd>` instead of duplicating five documents.

---

## Frequently Asked Questions

### Why did Spec-Driven Plugin v3.2 remove PreToolUse hooks and always-on AGENTS.md rules?
Always-on rules and `PreToolUse` write blockers taxed routine edits and `*.spec.*` test files with spec ceremony. Replacing them with a 22-line `model_decision` rule and an optional zero-dependency `validate_specs.py` CLI keeps routine work zero-friction while making `docs/specs/` governance portable across Antigravity 2.0, OpenAI Codex, and Gemini Web.

### How does First entered In-Testing protect specification history without blocking bugfixes?
Once a package reaches `In-Testing`, `First entered In-Testing` locks existing `REQ-NNN` and `AC-NNN-M` bodies byte-for-byte. Implementation bugs (**Case 1**) still update `tasks.md` and `verification.md` in place with zero new files or `REQ` IDs, while actual contract changes (**Case 3**) open a linked delta package and cascade 1-hop `Current contract` pointers.

### What does validate_specs.py check before parallel multi-agent execution starts?
The 1,079-line Python stdlib linter validates Gate 1 and Gate 2 evidence, GFM `#heading-anchors`, cross-package `REQ`/`ADR` uniqueness, cited disk paths (`--check-paths`), and a transitive dependency DAG proving that concurrently runnable tasks in `tasks.md` declare strictly disjoint `- Files:` write-sets.

---

* **Source & Tests (`v3.2.0`)**: [github.com/vinhthang/spec-driven-plugin](https://github.com/vinhthang/spec-driven-plugin) — 97 stdlib-only validator tests passing in `tests/test_validate_specs.py`.

> **Related in the Series:** [t3-rex Stateless Go Worktree Bridge](/posts/t3-rex-stateless-go-worktree-bridge-rex-server/) · [Surgical Agent Execution Stack (agy-fast, RTK & CodeGraph)](/posts/agy-fast-rtk-codegraph-surgical-agent-execution-stack/) · [Two-Stage Spec-Driven Development](/posts/two-stage-spec-driven-development-ai-review/)
