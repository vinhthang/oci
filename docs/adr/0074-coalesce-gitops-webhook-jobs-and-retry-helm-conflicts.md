# ADR-0074: Coalesce `gitops-webhook` Jobs and Retry Helm Release Conflicts

* **Status**: 🟢 Accepted
* **Date**: 2027-01-01
* **Authors**: Thang Hoang & Claude Code
* **Amends**: [ADR-0017](0017-strict-exit-codes-for-ai-incident-commander.md) (one error class), [ADR-0060](0060-automated-ghcr-custom-service-webhook-rollout.md) (queue handling)

---

## Context

`receiver.py` ran one full fleet `helm upgrade` per queued job and exited on any Helm error. Two incidents showed the cost.

1. **Duplicate upgrades.** On 2027-01-01, one `vietcalendar` publish sent 10 webhook deliveries within 3 seconds: GitHub reports each untagged manifest and each tag separately, and the repository hook subscribes to both `package` and `registry_package`, which doubles them. The worker ran 10 upgrades in a row (revisions `220884` to `220893`, 09:49:12 to 09:51:39 UTC). Each one set a new `rolloutTimestamp`, so the pod restarted repeatedly, and early upgrades deployed `:latest` and `:master` before the final `:sha-` tag. `collab-mcp` publishes on 12-08, 12-10 and 12-13 each caused 3 upgrades.
2. **Crash on a concurrent writer.** On 2026-12-18 the worker failed twice with `UPGRADE FAILED: release: already exists`. Another Helm process had created revisions `220861` and `220862` 1 and 3 seconds earlier. That process did not pass the webhook's overrides, so `collab-mcp` went from `v0.12.0` back to the Git baseline `v0.9.1`. The webhook had exited and lost its job, so the downgrade stayed until the next successful webhook run at 12:13 UTC. The other process was not identified; no webhook job matches its revisions.

## Decision

1. **Coalesce queued jobs.** The worker takes every job waiting in the queue, applies them to the override state in arrival order, and runs one `git clone` and one `helm upgrade`. It calls the edge sync once if the batch contains a `gitops_sync`. There is no debounce timer: jobs that arrive during an upgrade form the next batch.
2. **Retry release conflicts only.** When Helm reports `release: already exists` or `another operation (install/upgrade/rollback) is in progress`, the worker logs it and retries every 10 seconds, up to 6 attempts. Helm uses both errors as its lock between concurrent upgrades and returns them before it applies any manifest.
3. **Keep ADR-0017 for everything else.** Any other Helm error, or a sixth conflict, still exits the process so that Kubernetes restarts the pod and Grafana alerts.

## Consequences

### Positive
* A publish burst costs at most 2 upgrades instead of one per delivery, and the final image is unchanged.
* After a manual `helm upgrade` races the webhook, the webhook finishes its own upgrade and restores the active overrides.

### Negative / Trade-offs
* A batch fails as a unit. This loses no more than before, because the process already dropped its in-memory queue on exit.
* A release stuck in a `pending-*` state now alerts about a minute later.
* A manual `helm upgrade` that runs when no webhook job follows it can still drop active overrides. This ADR does not prevent that.
