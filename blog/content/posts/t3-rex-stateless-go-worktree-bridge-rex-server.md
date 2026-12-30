---
title: "t3-rex: A Zero-Dependency Go Bridge Between T3 Code Worktrees and Rex Server"
description: "How we built t3-rex: a zero-dependency Go bridge uniting T3 Code worktrees with Rex Server 1.0.1 using live CWD inspection, flock, and a UEK ELF patcher."
summary: "Inside t3-rex v0.1.1: a zero-dependency Go bridge connecting T3 Code worktrees with Rex Server 1.0.1—live CWD inspection, safe settle guards, per-repo flock, macOS launchd tunnel, and Oracle UEK ELF64 patching."
author: "Thang Hoang"
date: "2026-12-30T18:30:00+07:00"
draft: false
showToc: true
TocOpen: false
categories: ["Systems Engineering", "Developer Tools", "Go", "Open Source"]
tags: ["t3-rex", "Rex", "T3 Code", "Go", "Git Worktrees", "WireGuard", "Oracle Linux", "ELF", "Open Source"]
faq:
  - question: "Why does t3-rex inspect Rex Server live instead of keeping a local SQLite or JSON mapping database?"
    answer: "External mapping databases drift as soon as users close tabs manually, rename branches, switch checkouts, or restart rex server. Querying live rex session inspect --json and com.superlogical.terminal.{modes,process} snapshots with bounded 4-way concurrency and per-call procCache keeps the bridge stateless until a single repo exceeds roughly 50 concurrent worktree tabs."
  - question: "How does t3-rex settle avoid killing active coding agents, Vim sessions, or another checkout's tab?"
    answer: "Settle runs with --autostart=false, skips main checkouts, refuses to close any tab without an observed pane CWD inside the target worktree root even under --force, rejects tabs claimed by another git worktree list entry, preserves alternate-screen TUIs via com.superlogical.terminal.modes without waking idle shells, and treats unreadable foreground processes (unknown) or unproven macOS login subshells as busy."
  - question: "Why does t3-rex use an advisory flock if it has no state database?"
    answer: "Rex 1.0.1's session.destroy (rex kill) has no conditional kill-if-empty precondition. Without serializing open and settle per repository via flock on <git-common-dir>/t3-rex.lock, a settling thread that observes zero remaining windows could race a concurrent open and destroy the newly created worktree tab."
  - question: "What does t3-rex patch-uek fix on Oracle Linux UEK hosts, and how does it avoid breaking Node SEA?"
    answer: "Oracle Linux UEK's fs/binfmt_elf.c enforces a 4 MiB MAX_FILE_NOTE_SIZE ceiling, causing Node Single Executable Application (SEA) t3 binaries with large PT_NOTE blobs to fail with Exec format error. PatchELFForUEK trims only PT_NOTE p_filesz to the largest whole aligned note prefix within 4 MiB while leaving p_memsz intact for postject_find_resource, and atomically replaces the symlink target via a synced sibling inode so running binaries never hit ETXTBSY."
---

Running parallel AI coding threads in **T3 Code (`t3`)** works best when every thread gets its own isolated Git worktree (`~/.t3/worktrees/<repo>/<branch>-<id>`) on an always-on **Linux WireGuard hub** (like our `arm10` `4 OCPU / 24 GB ARM64` host at `10.10.0.5`), while your Mac stays a thin `Rex.app` + T3 Desktop client.

In practice, wiring T3 Code threads to persistent [Superlogical Rex](https://github.com/superlogical-ai) (`rex 1.0.1`, API rev `31`) terminal sessions ran straight into five operational edge cases:
1. **Tab sprawl & basename collisions**: Linked worktrees live outside the main repo checkout, branches get renamed mid-thread, and distinct repos (`org-a/api` vs `org-b/api`) share the same directory basename.
2. **Unattended teardown hazards (`runOnSettle`)**: T3's `runOnSettle` hook fires automatically when a thread settles—closing the wrong tab or killing a pane running `nvim`, `claude`, `agy`, or a subshell is unacceptable.
3. **Concurrent `open` vs. `rex kill` races**: Rex `1.0.1` exposes unconditional `rex kill`, with no atomic `kill-if-empty` RPC.
4. **Oracle Linux UEK `Exec format error`**: Upstream Node Single Executable Application (SEA) `t3` binaries embed a `>4 MiB` `NODE_SEA_BLOB` inside `PT_NOTE`, triggering UEK's `MAX_FILE_NOTE_SIZE` rejection in `fs/binfmt_elf.c`.
5. **Stripped GUI/systemd environments & non-WireGuard Mac hops**: Launching hooks from `systemd --user` or `T3 Code.app` drops `~/.local/bin` from `PATH`, and macOS laptops aren't always on WireGuard.

So we built and open-sourced [**`t3-rex`**](https://github.com/vinhthang/t3-rex) (`v0.1.1`)—a **pure Go 1.24+ (`CGO_ENABLED=0`, zero external dependencies)** lifecycle bridge, ELF64 UEK patcher, and Linux/macOS provisioning kit governed by our [Spec-Driven Development v3.2](/posts/spec-driven-v3-five-document-lifecycle-parallel-agent-governance/) workflow and pairing cleanly with [Rex WebUI](/posts/rex-webui-multi-host-terminal-workbench-wasm-ssh/).

![t3-rex Worktree Lifecycle Bridge Architecture](/images/diagrams/t3-rex-architecture.svg)

---

## 1. Stateless Live Inspection & 3-Pass Git Topology Resolution

The first architectural choice (`ADR-001` in `docs/specs/2026-12-30-t3-rex-worktree-bridge/decisions.md`) was to **ban any local SQLite or JSON mapping database**. Mapping files drift the moment a developer closes a tab in `Rex.app`, switches branches inside a shell, or restarts `rex server`.

Instead, `t3-rex` keeps a 3-line `go.mod` (`module github.com/vinhthang/t3-rex`, `go 1.24`, zero third-party modules) and resolves live ground truth on every invocation using a **1 Rex session per repository → 1 Rex tab (`window`) per worktree** invariant:

1. **Canonical Git Coordinates (`internal/bridge/git.go`)**: `ResolveWorktree` runs `git rev-parse --git-dir --git-common-dir --show-toplevel`, classifying linked worktrees whenever `gitDir != commonDir`. Detached-`HEAD` checkouts receive deterministic labels (`wt:<dir>:<short-sha>`), and `CandidateSessionLabels()` emits a three-step collision ladder:
   ```text
   1. <repo>                   # e.g. api
   2. <parent>/<repo>          # e.g. org-b/api
   3. <parent>/<repo>#<hash6>  # SHA-256 prefix of canonical CommonDir
   ```
2. **Three-Pass Session & Window Resolution (`internal/bridge/lifecycle.go`)**: `inspectCandidateSession` probes live `rex session inspect --json` and `com.superlogical.terminal.process` snapshots behind a bounded **4-way concurrency semaphore** (`maxBlockProbeConcurrency = 4`) and a per-call `procCache` (so `settle` and `status` never re-probe blocks twice):
   * **Pass 1 (Label-First CWD Verification)**: Inspects windows matching `wt.WindowLabel` (primary pane first, then splits) and confirms `pathWithinRoot(cwd, wt.Root)`. If its shells left every checkout or have unreadable CWD, `open` still preserves it as an unverified label match so re-opening focuses rather than duplicating tabs.
   * **Pass 2 (Branch-Rename CWD Fallback)**: Scans panes across the candidate session for an observed CWD inside `wt.Root`—surviving mid-thread `git branch -m` or `git checkout -b` renames—while skipping any window `claimedByOtherCheckout` via `git worktree list --porcelain` (using innermost `checkoutContaining` so nested worktrees never steal a parent checkout's tab).
   * **Pass 3 (Rival-Repo Disambiguation)**: Rejects a candidate session as foreign *only* when a pane sits inside a distinct repository (`ResolveCommonDir`) whose own `CandidateSessionLabels()` would claim the same session label. A shell merely `cd`-ing into an unrelated repo (`org-a/web`) never splits `org-a/api` into two sessions, whereas `org-b/api` cleanly rolls over to `org-b/api`.

For `open`, once the tab is created or focused (`created_session`, `created_window`, or `focused_window`, plus an optional `70/30` right split via `T3_REX_LAYOUT=split` strictly on initial creation), `t3-rex` queries connected GUI clients (`rex client ls`), verifies `session.select` support (`--timeout 2s`), and switches `Rex.app` automatically—degrading to a non-fatal warning if Remote Control is disabled.

---

## 2. Unattended `runOnSettle` Guards & Why a Stateless Bridge Uses `flock`

Because `templates/t3.json` binds `t3-rex settle` to `runOnSettle: true`, it runs **unattended** whenever a T3 thread finishes. Every guard in `Settle()` (`INV-3`, `INV-5`, `INV-6`, `INV-7`) fails closed rather than guessing:

```mermaid
flowchart TD
    Start["t3-rex settle<br/>(--autostart=false)"] --> Main{"Linked worktree<br/>or --force?"}
    Main -->|"No"| SkipMain["Exit 0:<br/>skipped_main_checkout"]
    Main -->|"Yes"| Lock["Acquire flock:<br/>&lt;common-dir&gt;/t3-rex.lock"]
    Lock --> CWD{"Matched tab &amp;&amp;<br/>cwdVerified?"}
    CWD -->|"No (even --force)"| NotFound["Exit 0: not_found<br/>(probe errors -&gt; Exit 1)"]
    CWD -->|"Yes"| Modes{"Any pane on<br/>alternate screen?"}
    Modes -->|"Yes (!force)"| SkipAlt["Exit 0:<br/>skipped_alternate_screen"]
    Modes -->|"No"| Proc{"Positive idle proof<br/>or --allow-foreground?"}
    Proc -->|"No (busy / unknown)"| SkipBusy["Exit 0:<br/>skipped_busy_foreground"]
    Proc -->|"Yes / --force"| Close["rex window close<br/>+ inspect remaining"]
    Close --> Empty{"0 windows &amp;&amp;<br/>0 detached blocks?"}
    Empty -->|"No / --keep-empty"| ClosedWin["Exit 0: closed_window"]
    Empty -->|"Yes"| Kill["rex kill (LIFO)<br/>closed_window_and_session"]
```

Four safety invariants make unattended teardown trustworthy:

1. **Zero Autostart & Honest Error Classification**: `settle` and `status` always pass `--autostart=false` (and `open --dry-run` does too), so tearing down a worktree never boots a stopped local Rex daemon. When a local Unix socket is down, `settle` returns `not_found` (`exit 0`); when a remote `-S <host>` SSH transport fails, a pane probe errors without a verified match, or `ctx` cancels, `t3-rex` returns `exit 1` instead of silently claiming `not_found`.
2. **Observed CWD Identity Cannot Be Waived (`INV-5`)**: Even with `--force`, `Settle` refuses to close a tab unless an observed pane CWD actually lies inside `wt.Root` (`!resolved.cwdVerified` → `not_found`). `--force` overrides activity guards, never tab identity.
3. **Positive-Evidence Idleness (`INV-6`)**: First, `com.superlogical.terminal.modes` checks whether any pane is on the `alternate` screen (`nvim`, `vim`, `htop`, `lazygit`) without waking idle shells. Next, `busyForegroundProcess` demands positive proof of idleness:
   * Either a kept-open exited pane (`proc.Child == nil && proc.LastExit != nil`),
   * Or a known root shell (`fg.PID == proc.Child.PID`),
   * Or a macOS `login` root shell **only when `ancestors` explicitly proves `login` is the direct parent** (`isLoginProcess(*proc.Child) && len(proc.Ancestors) == 1 && proc.Ancestors[0].PID == proc.Child.PID`), because Rex omits `ancestors` on deep or partially exited chains where an empty list could hide a nested subshell.
   * If Rex omits `foreground` because it cannot read the process, `t3-rex` reports `unknown` and protects the pane unless `--allow-foreground` / `T3_REX_ALLOW_FOREGROUND` or `--force` applies.
4. **Per-Repository Advisory `flock` (`internal/bridge/lock.go`, `INV-7`)**: Rex `1.0.1` has no conditional `kill-if-empty` RPC. If Thread A settles its last tab, observes `0` windows and `0` detached blocks (`rex block ls`), and calls `rex kill` right as Thread B runs `t3-rex open`, Thread A would destroy Thread B's brand-new tab. Non-`--dry-run` `open` and `settle` therefore serialize on `<git-common-dir>/t3-rex.lock` via `syscall.Flock(fd, LOCK_EX|LOCK_NB)` polled every `25ms` inside `--timeout`—and intentionally never unlink the lock file so two processes can never lock distinct inodes.

---

## 3. Eight Real Bugs Caught by Spec-Driven Review & Mutation Testing

`t3-rex` was promoted with a full 5-document baseline spec (`docs/specs/2026-12-30-t3-rex-worktree-bridge/{spec,decisions,design,tasks,verification}.md`). Running a rigorous code review and **Case 1** defect pass (`verification.md` Run 2: **`86` race tests on Go 1.24**, `5x` race soak on Go 1.27.5, `0` `golangci-lint` issues, and **`15/15` mutants killed** across the changed guards) plus commit `5554c99` caught subtle production traps before public release:

| Defect Caught in Review / Conformance Audit | Root Cause | Hardened Fix |
| :--- | :--- | :--- |
| **Inherited pipe timeout hang (`8.0s` on `200ms` deadline)** | A descendant outliving a killed child (such as `ssh` under `rex -S`) keeps inherited stdout/stderr pipes open after `SIGKILL`. | `ExecRunner` sets Go's `cmd.WaitDelay = time.Second` (`pipeDrainGrace`), verified by `TestExecRunner_DeadlineBoundsInheritedPipes`. |
| **Detached-`HEAD` sibling prefix collision** | Checking `strings.HasPrefix(label, "wt:"+base)` let `wt-api` falsely claim `wt:wt-api-2:abc1234` during CWD fallback. | `checkout.ownsLabel` now requires exact `wt:<base>` or a `:` delimiter (`wt:<base>:` — tested in `TestCWDMatch_DetachedHeadPrefixDoesNotCollide`). |
| **Relative `ResolveCommonDir` resolution** | Passing `"."` or `"nested/pkg"` returned relative `.git` paths under certain Git invocations. | Canonicalize `cwd` via `filepath.Abs` + `canonicalPath` before `git -C` (`TestResolveCommonDir_ResolvesRelativePath`). |
| **`patch-uek <elf-path> --json` flag order** | Go's `flag.FlagSet` stops parsing at the first positional argument, rejecting the documented order. | Re-parse trailing `fs.Args()[1:]` after capturing `target` so `--json` works before or after `<elf-path>`. |
| **Silent CI `bash -n` blind spot** | `bash -n hub/*.sh macos/*.sh scripts/*.sh` only syntax-checks the **first** argument and treats the rest as positional parameters. | CI now loops one `bash -n "${script}"` invocation per file (`Task 7`). |
| **Bash octal port traps (`03773` / `0800`)** | Leading zeros make Bash `(( ... ))` treat port arguments as octal integers. | Both host scripts enforce `^[1-9][0-9]{0,4}$` and reject relative `--install-dir` paths. |

---

## 4. Fixing Oracle Linux UEK `Exec format error` with `t3-rex patch-uek`

Deploying T3 Code on Oracle Linux UEK ARM64 (`arm10`) or x86_64 (`gce10`, [Oracle Linux 10 UEK](/posts/gcp-always-free-oracle-linux-10-cross-cloud/)) immediately hits an infamous kernel check: UEK's `fs/binfmt_elf.c` enforces `MAX_FILE_NOTE_SIZE = 4 MiB` (`4,194,304` bytes). Upstream Node Single Executable Application (SEA) `t3` binaries (prior to `pingdotgg/t3code` PR `#43571`) pack a `>4 MiB` `NODE_SEA_BLOB` inside a `PT_NOTE` segment, so executing `t3` fails immediately with `Exec format error`.

`internal/bridge/uek.go` ships a self-contained, zero-dependency binary patcher (`t3-rex patch-uek ~/.t3/runtime/versions/<ver>/t3`) engineered around two surgical invariants (`INV-4`):

1. **Trim `p_filesz`, Preserve `p_memsz` (`TrimElfNotesForUEK`)**: Parses the little-endian ELF64 program header table (`p_type == 4` / `PT_NOTE`), walks aligned ELF notes (`4`- or `8`-byte alignment from `p_align`) to find the largest whole-note prefix `kept <= 4 MiB`, and rewrites **only `p_filesz` (`hdr+32:hdr+40`)** while leaving **`p_memsz` untouched**. That satisfies UEK's loader while keeping Node SEA's `postject_find_resource` intact at runtime.
2. **Symlink-Safe Atomic Inode Swap (`PatchELFForUEK`)**: Resolves symlinks via `filepath.EvalSymlinks` (so symlink wrappers stay symlinks), writes to a sibling `.uek-*` temp file, preserves exact file permissions (`0755`), calls `Sync()` and `Close()`, and performs an atomic `os.Rename`. Running executables mapped on the old inode never fail with `ETXTBSY`, and re-running `patch-uek` on an already-compliant binary returns early with zero inode churn.

```bash
# Idempotently patch extracted Node SEA t3 binary on Oracle Linux UEK
./dist/t3-rex-linux-arm64 patch-uek ~/.t3/runtime/versions/<ver>/t3 --json
```

---

## 5. WireGuard Hub Provisioning, Zero-WireGuard macOS Tunnel & Worker Fan-Out

Beyond the Go binary, the repository ships a cohesive operational kit designed to be preview-by-default and fail-closed:

* **Linux WireGuard Hub (`hub/bootstrap-linux-hub.sh`)**: Defaults to `--dry-run` and refuses to run as `root` or `--apply` on non-Linux hosts. It verifies the requested WireGuard IPv4 (`10.10.0.5`) is actually assigned on a local interface (`ip -o -4 addr show`), atomically writes `0600` `~/.t3/service.env` (`T3CODE_HOST=10.10.0.5`, `T3CODE_PORT=3773`, `DO_NOT_TRACK=1`—overriding `T3CODE_LAN` so port `3773` never listens on public `eth0`), warns if Linux `usageAccess` is enabled, runs `rex skill setup`, and installs a `systemd --user` drop-in (`~/.config/systemd/user/t3code.service.d/path.conf`) so stripped systemd units always find `t3-rex` (complementing `ExecRunner`'s own `~/.local/bin` / `/opt/homebrew/bin` fallback).
* **Zero-WireGuard macOS LaunchAgent Tunnel (`macos/t3-hub-tunnel.sh`)**: When your Mac is off WireGuard, `t3-hub-tunnel.sh install` runs a clean-environment SSH auth preflight (`env -i HOME=... /usr/bin/ssh -o BatchMode=yes`), lints the generated plist with `plutil -lint`, bootstraps a persistent `launchd` forward (`127.0.0.1:13773 -> 10.10.0.5:3773` with `ExitOnForwardFailure=yes`, `ServerAliveInterval=15`, `ThrottleInterval=5`), and polls HTTP readiness up to `15s`—with clean LIFO `uninstall` teardown.
* **Drop-In Repo Wiring (`templates/t3.json`) & Static Cross-Builds (`scripts/build-dist.sh`)**: Copy `templates/t3.json` into any repository for one-click **Open in Rex**, **Open Split in Rex**, and automatic **`runOnSettle: true`** cleanup. Running `./scripts/build-dist.sh` emits stripped static `CGO_ENABLED=0` binaries for `linux/amd64`, `linux/arm64`, and `darwin/arm64` alongside `SHA256SUMS`, and because `rex skill setup` runs on the hub, hub-side agents can fan out across worker hosts via `rex -S <worker>` without installing T3 Code on worker boxes.

---

## Frequently Asked Questions

### Why does t3-rex inspect Rex Server live instead of keeping a local SQLite or JSON mapping database?
External mapping databases drift as soon as users close tabs manually, rename branches, switch checkouts, or restart `rex server`. Querying live `rex session inspect --json` and `com.superlogical.terminal.{modes,process}` snapshots with bounded 4-way concurrency and per-call `procCache` keeps the bridge stateless until a single repo exceeds roughly 50 concurrent worktree tabs.

### How does t3-rex settle avoid killing active coding agents, Vim sessions, or another checkout's tab?
`Settle` runs with `--autostart=false`, skips main checkouts, refuses to close any tab without an observed pane CWD inside the target worktree root even under `--force`, rejects tabs claimed by another `git worktree list` entry, preserves `alternate`-screen TUIs via `com.superlogical.terminal.modes` without waking idle shells, and treats unreadable foreground processes (`unknown`) or unproven macOS `login` subshells as busy.

### Why does t3-rex use an advisory flock if it has no state database?
Rex `1.0.1`'s `session.destroy` (`rex kill`) has no conditional `kill-if-empty` precondition. Without serializing `open` and `settle` per repository via `flock` on `<git-common-dir>/t3-rex.lock`, a settling thread that observes zero remaining windows could race a concurrent `open` and destroy the newly created worktree tab.

### What does t3-rex patch-uek fix on Oracle Linux UEK hosts, and how does it avoid breaking Node SEA?
Oracle Linux UEK's `fs/binfmt_elf.c` enforces a `4 MiB` `MAX_FILE_NOTE_SIZE` ceiling, causing Node Single Executable Application (SEA) `t3` binaries with large `PT_NOTE` blobs to fail with `Exec format error`. `PatchELFForUEK` trims only `PT_NOTE` `p_filesz` to the largest whole aligned note prefix within `4 MiB` while leaving `p_memsz` intact for `postject_find_resource`, and atomically replaces the symlink target via a synced sibling inode so running binaries never hit `ETXTBSY`.

---

* **Source & Tests (`v0.1.1`)**: [github.com/vinhthang/t3-rex](https://github.com/vinhthang/t3-rex) — verified with `go vet ./...`, `go test -race -count=1 ./...`, `t3-rex --self-test`, per-file `bash -n`, and `./scripts/build-dist.sh`.

> **Related in the Series:** [Rex WebUI (v0.5.0) Multi-Host Terminal Workbench](/posts/rex-webui-multi-host-terminal-workbench-wasm-ssh/) · [Spec-Driven Development v3.2](/posts/spec-driven-v3-five-document-lifecycle-parallel-agent-governance/) · [Surgical Agent Execution Stack (agy-fast, RTK & CodeGraph)](/posts/agy-fast-rtk-codegraph-surgical-agent-execution-stack/) · [GCP `gce10` Cross-Cloud Outpost on Oracle Linux 10 UEK](/posts/gcp-always-free-oracle-linux-10-cross-cloud/) · [WireGuard `wg0` Dual-Edge Architecture](/posts/web-reader-bilingual-audio-streaming-wireguard-edge/)
