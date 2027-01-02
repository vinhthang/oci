"""Architectural fitness tests for Helm charts across the repository."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest
import yaml

from conftest import CHARTS, CHARTS_DIR, load_chart_values

FORBIDDEN_PLAINTEXT_LITERALS = (
    "super_secret_",
    "Secret123",
    "postgres_master_pass_",
    "review-secret-token",
    "agy-local-key",
    "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=",
)

WORKLOAD_KINDS = {
    "Deployment",
    "StatefulSet",
    "DaemonSet",
    "Job",
    "CronJob",
    "RedisReplication",
    "PerconaServerMongoDB",
    "Redis",
}


def _iter_pod_specs(doc: dict[str, Any]) -> list[dict[str, Any]]:
    kind = doc.get("kind")
    spec = doc.get("spec") or {}
    if kind in {"Deployment", "StatefulSet", "DaemonSet", "Job"}:
        tpl = (spec.get("template") or {}).get("spec") or {}
        return [tpl] if tpl else []
    if kind == "CronJob":
        tpl = (
            ((spec.get("jobTemplate") or {}).get("spec") or {})
            .get("template", {})
            .get("spec")
            or {}
        )
        return [tpl] if tpl else []
    return []


def _extract_images(doc: dict[str, Any]) -> list[str]:
    images: list[str] = []
    kind = doc.get("kind")
    if kind not in WORKLOAD_KINDS:
        return images

    for pod_spec in _iter_pod_specs(doc):
        for container_key in ("containers", "initContainers"):
            for container in pod_spec.get(container_key) or []:
                img = container.get("image")
                if isinstance(img, str) and img.strip():
                    images.append(img.strip())

    # Operator CRs (RedisReplication, PerconaServerMongoDB, Redis)
    if kind in {"RedisReplication", "PerconaServerMongoDB", "Redis"}:
        spec = doc.get("spec") or {}
        if isinstance(spec.get("image"), str):
            images.append(spec["image"].strip())
        for sub_key in ("kubernetesConfig", "redisExporter", "sentinel", "pmm", "backup"):
            sub = spec.get(sub_key)
            if isinstance(sub, dict) and isinstance(sub.get("image"), str):
                images.append(sub["image"].strip())

    return images


def _is_pinned_image(image: str) -> bool:
    if "@sha256:" in image:
        return True
    last_segment = image.rsplit("/", 1)[-1]
    if ":" not in last_segment:
        return False
    tag = last_segment.split(":", 1)[1]
    return bool(tag) and tag != "latest"


def test_all_charts_helm_lint_clean() -> None:
    failures: list[str] = []
    for chart_name in CHARTS:
        chart_path = CHARTS_DIR / chart_name
        secrets_example = chart_path / "values.secrets.example.yaml"
        cmd = ["helm", "lint", str(chart_path)]
        if secrets_example.is_file():
            cmd.extend(["-f", str(secrets_example)])
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        combined = f"{proc.stdout}\n{proc.stderr}"
        if proc.returncode != 0:
            failures.append(f"{chart_name}: helm lint exited {proc.returncode}: {combined.strip()}")
        if "deprecated" in combined.lower():
            failures.append(f"{chart_name}: helm lint reported deprecated API warning: {combined.strip()}")
    assert not failures, "\n".join(failures)


ALLOWED_LATEST_DEPLOYMENTS = {
    ("vinhthang-fleet", "Deployment", "vietcalendar"): "ghcr.io/vinhthang/vietcalendar:latest",
}


def test_no_latest_or_untagged_images(all_rendered_charts: dict[str, list[dict[str, Any]]]) -> None:
    unpinned: list[str] = []
    for chart_name, docs in all_rendered_charts.items():
        for doc in docs:
            kind = doc.get("kind", "")
            name = (doc.get("metadata") or {}).get("name", "<unknown>")
            allowed_latest = ALLOWED_LATEST_DEPLOYMENTS.get((chart_name, kind, name))
            if allowed_latest is not None:
                for pod_spec in _iter_pod_specs(doc):
                    for container in pod_spec.get("containers") or []:
                        img = (container.get("image") or "").strip()
                        is_allowed_latest = (
                            img == allowed_latest and container.get("imagePullPolicy") == "Always"
                        )
                        if img and not is_allowed_latest and not _is_pinned_image(img):
                            unpinned.append(
                                f"{chart_name} {kind}/{name}: {img} (imagePullPolicy={container.get('imagePullPolicy')!r})"
                            )
                    for container in pod_spec.get("initContainers") or []:
                        img = (container.get("image") or "").strip()
                        if img and not _is_pinned_image(img):
                            unpinned.append(f"{chart_name} {kind}/{name} initContainer: {img}")
                continue
            for image in _extract_images(doc):
                if not _is_pinned_image(image):
                    unpinned.append(f"{chart_name} {kind}/{name}: {image}")
    assert not unpinned, f"Unpinned or :latest container images found:\n" + "\n".join(unpinned)


def test_vinhthang_fleet_no_default_secrets_and_no_plaintext_credentials(
    vinhthang_fleet_default_docs: list[dict[str, Any]],
) -> None:
    secrets = [
        (doc.get("metadata") or {}).get("name", "<unnamed>")
        for doc in vinhthang_fleet_default_docs
        if doc.get("kind") == "Secret"
    ]
    assert not secrets, f"Default vinhthang-fleet render must produce 0 Secrets, found: {secrets}"

    leaks: list[str] = []
    for yaml_file in sorted(CHARTS_DIR.rglob("*.yaml")):
        rel = yaml_file.relative_to(CHARTS_DIR)
        # Skip subchart dependency archives/directories under charts/<chart>/charts/
        if len(rel.parts) >= 3 and rel.parts[1] == "charts":
            continue
        content = yaml_file.read_text(encoding="utf-8")
        for literal in FORBIDDEN_PLAINTEXT_LITERALS:
            if literal in content:
                leaks.append(f"{rel}: contains forbidden literal {literal!r}")
    assert not leaks, "Plaintext credential literals found in charts:\n" + "\n".join(leaks)


def test_no_custom_port_8080(all_rendered_charts: dict[str, list[dict[str, Any]]]) -> None:
    fleet_docs = all_rendered_charts["vinhthang-fleet"]

    # 1. VietCalendar must run on port 8087 (containerPort, PORT env, and Service port/targetPort)
    vietcal_deployments = [
        d for d in fleet_docs
        if d.get("kind") == "Deployment" and (d.get("metadata") or {}).get("name") == "vietcalendar"
    ]
    assert len(vietcal_deployments) == 1, "Expected Deployment/vietcalendar in vinhthang-fleet"
    vc_container = vietcal_deployments[0]["spec"]["template"]["spec"]["containers"][0]
    vc_cports = [p.get("containerPort") for p in (vc_container.get("ports") or [])]
    assert vc_cports == [8087], f"vietcalendar containerPorts expected [8087], got {vc_cports}"
    vc_env = {e.get("name"): e.get("value") for e in (vc_container.get("env") or [])}
    assert vc_env.get("PORT") == "8087", f"vietcalendar PORT env expected '8087', got {vc_env.get('PORT')!r}"

    vietcal_services = [
        d for d in fleet_docs
        if d.get("kind") == "Service" and (d.get("metadata") or {}).get("name") == "vietcalendar"
    ]
    assert len(vietcal_services) == 1, "Expected Service/vietcalendar in vinhthang-fleet"
    vc_svc_ports = vietcal_services[0]["spec"]["ports"]
    assert all(p.get("port") == 8087 and p.get("targetPort") == 8087 for p in vc_svc_ports), (
        f"Service/vietcalendar ports must be 8087, got {vc_svc_ports}"
    )

    # 2. Pulsar HTTP port across vinhthang-fleet, bec-datastores, and qa-router-datastores must be 8088 (never 8080)
    pulsar_charts = ("vinhthang-fleet", "bec-datastores", "qa-router-datastores")
    pulsar_violations: list[str] = []
    pulsar_8088_seen: dict[str, bool] = {c: False for c in pulsar_charts}

    for chart_name in pulsar_charts:
        for doc in all_rendered_charts[chart_name]:
            kind = doc.get("kind")
            name = (doc.get("metadata") or {}).get("name", "")
            labels = (doc.get("metadata") or {}).get("labels") or {}
            is_pulsar = "pulsar" in name.lower() or "pulsar" in str(labels).lower()
            if not is_pulsar:
                continue

            if kind in {"Deployment", "StatefulSet"}:
                for pod_spec in _iter_pod_specs(doc):
                    for container in pod_spec.get("containers") or []:
                        for p in container.get("ports") or []:
                            cp = p.get("containerPort")
                            if cp == 8080:
                                pulsar_violations.append(f"{chart_name} {kind}/{name} uses containerPort 8080")
                            if cp == 8088:
                                pulsar_8088_seen[chart_name] = True
            elif kind == "Service":
                for p in (doc.get("spec") or {}).get("ports") or []:
                    port_val = p.get("port")
                    target_val = p.get("targetPort")
                    if port_val == 8080 or target_val == 8080:
                        pulsar_violations.append(
                            f"{chart_name} Service/{name} port={port_val} targetPort={target_val} uses 8080"
                        )
                    if port_val == 8088 or target_val == 8088:
                        pulsar_8088_seen[chart_name] = True

    assert not pulsar_violations, "Pulsar port 8080 violations:\n" + "\n".join(pulsar_violations)
    missing_8088 = [c for c, seen in pulsar_8088_seen.items() if not seen]
    assert not missing_8088, f"Expected Pulsar HTTP port 8088 in charts: {missing_8088}"

    # 3. No non-upstream custom service or container in vinhthang-fleet may bind port 8080
    allowed_upstream_8080 = ("weaviate", "kube-state-metrics")
    custom_8080: list[str] = []
    for doc in fleet_docs:
        kind = doc.get("kind")
        name = (doc.get("metadata") or {}).get("name", "")
        if any(name == allow or name.startswith(allow) or allow in name for allow in allowed_upstream_8080):
            continue
        if kind in {"Deployment", "StatefulSet", "DaemonSet"}:
            for pod_spec in _iter_pod_specs(doc):
                for container in pod_spec.get("containers") or []:
                    for p in container.get("ports") or []:
                        if p.get("containerPort") == 8080:
                            custom_8080.append(f"{kind}/{name} containerPort 8080")
        elif kind == "Service":
            for p in (doc.get("spec") or {}).get("ports") or []:
                if p.get("port") == 8080 or p.get("targetPort") == 8080:
                    custom_8080.append(f"Service/{name} port={p.get('port')} targetPort={p.get('targetPort')}")
    assert not custom_8080, "Custom workloads binding forbidden port 8080:\n" + "\n".join(custom_8080)


def test_rbac_resources_and_namespaces(vinhthang_fleet_docs: list[dict[str, Any]]) -> None:
    expected_namespaces = {"ai", "apps", "data", "observability", "openviking", "operators", "system"}

    # 1. Unique Namespace objects with helm.sh/resource-policy: keep
    ns_docs = [d for d in vinhthang_fleet_docs if d.get("kind") == "Namespace"]
    ns_counts: dict[str, int] = {}
    missing_keep_policy: list[str] = []
    for doc in ns_docs:
        meta = doc.get("metadata") or {}
        name = meta.get("name", "")
        ns_counts[name] = ns_counts.get(name, 0) + 1
        annotations = meta.get("annotations") or {}
        if annotations.get("helm.sh/resource-policy") != "keep":
            missing_keep_policy.append(name)

    for ns in sorted(expected_namespaces):
        assert ns_counts.get(ns) == 1, f"Namespace {ns!r} count expected 1, got {ns_counts.get(ns, 0)}"
    assert not missing_keep_policy, (
        f"Namespaces missing annotation 'helm.sh/resource-policy: keep': {missing_keep_policy}"
    )

    # 2. ClusterRole/gitops-deployer must have zero '*' in verbs or resources
    gitops_roles = [
        d for d in vinhthang_fleet_docs
        if d.get("kind") == "ClusterRole" and (d.get("metadata") or {}).get("name") == "gitops-deployer"
    ]
    assert len(gitops_roles) == 1, "Expected ClusterRole/gitops-deployer"
    wildcards: list[str] = []
    for idx, rule in enumerate(gitops_roles[0].get("rules") or []):
        if "*" in (rule.get("verbs") or []):
            wildcards.append(f"rule[{idx}].verbs contains '*'")
        if "*" in (rule.get("resources") or []):
            wildcards.append(f"rule[{idx}].resources contains '*'")
    assert not wildcards, f"ClusterRole/gitops-deployer wildcard permissions: {wildcards}"

    # 3. Deployment/ai-incident-commander uses dedicated SA and defines memory limit
    commander_deps = [
        d for d in vinhthang_fleet_docs
        if d.get("kind") == "Deployment" and (d.get("metadata") or {}).get("name") == "ai-incident-commander"
    ]
    assert len(commander_deps) == 1, "Expected Deployment/ai-incident-commander"
    cmd_pod_spec = commander_deps[0]["spec"]["template"]["spec"]
    assert cmd_pod_spec.get("serviceAccountName") == "ai-incident-commander", (
        f"Expected serviceAccountName 'ai-incident-commander', got {cmd_pod_spec.get('serviceAccountName')!r}"
    )
    cmd_limits = ((cmd_pod_spec["containers"][0].get("resources") or {}).get("limits") or {})
    assert cmd_limits.get("memory"), "Deployment/ai-incident-commander must define resources.limits.memory"

    # 4. Deployment/anythingllm memory limit matches values.yaml (not hardcoded 3072Mi)
    fleet_values = load_chart_values("vinhthang-fleet")
    expected_anythingllm_mem = fleet_values["anythingllm"]["resources"]["limits"]["memory"]
    anythingllm_deps = [
        d for d in vinhthang_fleet_docs
        if d.get("kind") == "Deployment" and (d.get("metadata") or {}).get("name") == "anythingllm"
    ]
    assert len(anythingllm_deps) == 1, "Expected Deployment/anythingllm"
    actual_anythingllm_mem = (
        anythingllm_deps[0]["spec"]["template"]["spec"]["containers"][0]
        .get("resources", {})
        .get("limits", {})
        .get("memory")
    )
    assert actual_anythingllm_mem == expected_anythingllm_mem, (
        f"Deployment/anythingllm memory limit {actual_anythingllm_mem!r} != values.yaml {expected_anythingllm_mem!r}"
    )

    # 5. Service/filebrowser is NodePort with nodePort == 30002
    fb_svcs = [
        d for d in vinhthang_fleet_docs
        if d.get("kind") == "Service" and (d.get("metadata") or {}).get("name") == "filebrowser"
    ]
    assert len(fb_svcs) == 1, "Expected Service/filebrowser"
    fb_spec = fb_svcs[0]["spec"]
    assert fb_spec.get("type") == "NodePort", f"Service/filebrowser type expected 'NodePort', got {fb_spec.get('type')!r}"
    fb_node_ports = [p.get("nodePort") for p in (fb_spec.get("ports") or [])]
    assert 30002 in fb_node_ports, f"Service/filebrowser expected nodePort 30002, got {fb_node_ports}"

    # 6. vinhthang-fleet/templates/ directory organization
    templates_dir = CHARTS_DIR / "vinhthang-fleet" / "templates"
    expected_dirs = {"ai", "apps", "data", "observability", "operators", "system"}
    actual_dirs = {p.name for p in templates_dir.iterdir() if p.is_dir()}
    assert expected_dirs.issubset(actual_dirs), (
        f"Missing template domain subdirectories: {sorted(expected_dirs - actual_dirs)}"
    )
    assert (templates_dir / "namespaces.yaml").is_file(), "Expected templates/namespaces.yaml at templates root"
    loose_root_yaml = [
        p.name for p in templates_dir.glob("*.yaml")
        if p.name != "namespaces.yaml"
    ]
    assert not loose_root_yaml, f"Loose workload YAML files at templates/ root: {loose_root_yaml}"

    # 7. vedge-api-local db-init-job quotes "$db" and deployment.yaml defines readinessProbe
    db_init_text = (CHARTS_DIR / "vedge-api-local" / "templates" / "db-init-job.yaml").read_text(encoding="utf-8")
    assert '"$db"' in db_init_text, "vedge-api-local db-init-job.yaml must quote \"$db\" in CREATE DATABASE"
    vedge_deploy_text = (CHARTS_DIR / "vedge-api-local" / "templates" / "deployment.yaml").read_text(encoding="utf-8")
    assert "readinessProbe:" in vedge_deploy_text, "vedge-api-local deployment.yaml must define readinessProbe"


def test_grafana_ingress_5xx_alert_uses_real_caddy_metric_and_preserves_labels(
    vinhthang_fleet_default_docs: list[dict[str, Any]],
) -> None:
    alert_cms = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "ConfigMap" and (d.get("metadata") or {}).get("name") == "grafana-alert-rules"
    ]
    assert len(alert_cms) == 1, "Expected ConfigMap/grafana-alert-rules"

    rules_data = yaml.safe_load(alert_cms[0]["data"]["rules.yaml"])
    ingress_rules = [
        rule
        for group in rules_data.get("groups") or []
        for rule in group.get("rules") or []
        if rule.get("uid") == "ingress_5xx_error"
    ]
    assert len(ingress_rules) == 1, "Expected ingress_5xx_error alert rule"
    rule = ingress_rules[0]

    model_a = next((d["model"] for d in rule["data"] if d.get("refId") == "A"), {})
    expr = model_a.get("expr", "")
    assert "caddy_http_response_status_count_total" not in expr, (
        f"ingress_5xx_error still uses nonexistent metric: {expr}"
    )
    assert "caddy_http_request_duration_seconds_count" in expr, (
        f"ingress_5xx_error must query caddy_http_request_duration_seconds_count: {expr}"
    )
    assert 'code=~"5.."' in expr, f"ingress_5xx_error must filter code=~\"5..\": {expr}"
    assert "sum by (host, instance, code)" in expr, (
        f"ingress_5xx_error must preserve host, instance, and code labels: {expr}"
    )

    desc = (rule.get("annotations") or {}).get("description", "")
    for label_ref in ("$labels.host", "$labels.instance", "$labels.code"):
        assert label_ref in desc, (
            f"ingress_5xx_error description must reference {label_ref}: {desc}"
        )


def test_ai_commander_hardening_and_grafana_webhook_auth(
    vinhthang_fleet_default_docs: list[dict[str, Any]],
) -> None:
    # 1. deploy.yaml triggers CI on pull_request to main
    deploy_wf = yaml.safe_load(
        (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "deploy.yaml").read_text(encoding="utf-8")
    )
    # Note: PyYAML parses unquoted `on:` as boolean True
    on_block = deploy_wf.get(True) or deploy_wf.get("on") or {}
    pr_block = on_block.get("pull_request") or {}
    assert "main" in (pr_block.get("branches") or []), (
        f".github/workflows/deploy.yaml must trigger pull_request CI on main, got: {on_block}"
    )

    # 2. Deployment/ai-incident-commander hardening
    commander_deps = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "Deployment" and (d.get("metadata") or {}).get("name") == "ai-incident-commander"
    ]
    assert len(commander_deps) == 1, "Expected Deployment/ai-incident-commander"
    pod_spec = commander_deps[0]["spec"]["template"]["spec"]
    container = pod_spec["containers"][0]

    # Memory limit >= 1 GiB (1536Mi expected)
    mem_limit = ((container.get("resources") or {}).get("limits") or {}).get("memory", "")
    assert mem_limit.endswith("Mi") and int(mem_limit[:-2]) >= 1024, (
        f"ai-incident-commander memory limit must be >= 1024Mi, got {mem_limit!r}"
    )

    # Env vars: OTLP endpoint, AGY_MODEL, AGY_HOST_AUTH_DIR, WEBHOOK_AUTH_TOKEN, no GEMINI_API_KEY
    env_map = {e.get("name"): e for e in (container.get("env") or [])}
    assert "GEMINI_API_KEY" not in env_map, "Unused GEMINI_API_KEY env var should be removed"
    assert env_map.get("OTEL_EXPORTER_OTLP_ENDPOINT", {}).get("value") == "otel-collector.observability.svc.cluster.local:4317"
    assert env_map.get("AGY_MODEL", {}).get("value") == "gemini-helium-medium"
    assert env_map.get("AGY_HOST_AUTH_DIR", {}).get("value") == "/mnt/host-gemini-cli"
    webhook_secret_ref = (env_map.get("WEBHOOK_AUTH_TOKEN") or {}).get("valueFrom", {}).get("secretKeyRef", {})
    assert webhook_secret_ref.get("name") == "ai-commander-webhook-secret"
    assert webhook_secret_ref.get("key") == "WEBHOOK_AUTH_TOKEN"

    # Probes: HTTP GET /healthz instead of TCP socket
    for probe_name in ("livenessProbe", "readinessProbe"):
        probe = container.get(probe_name) or {}
        http_get = probe.get("httpGet") or {}
        assert http_get.get("path") == "/healthz", (
            f"{probe_name} must use HTTP GET /healthz, got: {probe}"
        )

    # Volumes & mounts: host auth mounted read-only at /mnt/host-gemini-cli, /root/.gemini is emptyDir
    vol_map = {v.get("name"): v for v in (pod_spec.get("volumes") or [])}
    mount_map = {m.get("name"): m for m in (container.get("volumeMounts") or [])}

    auth_mount = next((m for m in mount_map.values() if m.get("mountPath") == "/mnt/host-gemini-cli"), None)
    assert auth_mount is not None, "Expected read-only host auth mount at /mnt/host-gemini-cli"
    assert auth_mount.get("readOnly") is True, "/mnt/host-gemini-cli must be mounted readOnly: true"
    auth_vol = vol_map.get(auth_mount["name"], {})
    assert (auth_vol.get("hostPath") or {}).get("path") == "/home/opc/.gemini/antigravity-cli"

    runtime_mount = next((m for m in mount_map.values() if m.get("mountPath") == "/root/.gemini"), None)
    assert runtime_mount is not None, "Expected ephemeral emptyDir mount at /root/.gemini"
    assert "emptyDir" in vol_map.get(runtime_mount["name"], {}), "/root/.gemini must use emptyDir, not hostPath"

    # 3. Grafana Deployment & alerting contact point Bearer auth
    grafana_deps = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "Deployment" and (d.get("metadata") or {}).get("name") == "grafana"
    ]
    assert len(grafana_deps) == 1, "Expected Deployment/grafana"
    gf_env = {e.get("name"): e for e in (grafana_deps[0]["spec"]["template"]["spec"]["containers"][0].get("env") or [])}
    gf_secret_ref = (gf_env.get("AI_COMMANDER_WEBHOOK_TOKEN") or {}).get("valueFrom", {}).get("secretKeyRef", {})
    assert gf_secret_ref.get("name") == "ai-commander-webhook-secret"
    assert gf_secret_ref.get("key") == "WEBHOOK_AUTH_TOKEN"

    alerting_cms = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "ConfigMap" and (d.get("metadata") or {}).get("name") == "grafana-alerting"
    ]
    assert len(alerting_cms) == 1, "Expected ConfigMap/grafana-alerting"
    alerting_data = yaml.safe_load(alerting_cms[0]["data"]["alerting.yaml"])
    settings = alerting_data["contactPoints"][0]["receivers"][0]["settings"]
    assert settings.get("authorization_scheme") == "Bearer"
    assert settings.get("authorization_credentials") == "${AI_COMMANDER_WEBHOOK_TOKEN}"

    # 4. Retained secret template renders in both system and observability with keep policy when enabled
    proc = subprocess.run(
        [
            "helm",
            "template",
            "test",
            str(CHARTS_DIR / "vinhthang-fleet"),
            "--set",
            "aiIncidentCommander.createWebhookSecret=true",
            "--set",
            "aiIncidentCommander.webhookToken=test-only-placeholder",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    rendered_with_secret = [d for d in yaml.safe_load_all(proc.stdout) if isinstance(d, dict)]
    webhook_secrets = [
        d for d in rendered_with_secret
        if d.get("kind") == "Secret" and (d.get("metadata") or {}).get("name") == "ai-commander-webhook-secret"
    ]
    assert {(d.get("metadata") or {}).get("namespace") for d in webhook_secrets} == {"system", "observability"}
    for sec in webhook_secrets:
        anns = (sec.get("metadata") or {}).get("annotations") or {}
        assert anns.get("helm.sh/resource-policy") == "keep"


def test_ai_commander_v050_soak_human_gate_and_daily_report_cronjob(
    vinhthang_fleet_default_docs: list[dict[str, Any]],
) -> None:
    # 1. Deployment env vars for diagnostic soak, human-gated PRs, VictoriaMetrics, and Memos DB
    commander_deps = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "Deployment" and (d.get("metadata") or {}).get("name") == "ai-incident-commander"
    ]
    assert len(commander_deps) == 1, "Expected Deployment/ai-incident-commander"
    env_map = {
        e.get("name"): e.get("value")
        for e in (commander_deps[0]["spec"]["template"]["spec"]["containers"][0].get("env") or [])
    }
    assert env_map.get("SOAK_DURATION") == "60s"
    assert env_map.get("AUTO_MERGE") == "false"
    assert env_map.get("VICTORIAMETRICS_URL") == "http://victoriametrics.observability.svc.cluster.local:8428"
    memos_dsn = env_map.get("MEMOS_DB_DSN") or ""
    assert "$(POSTGRES_PASSWORD)" in memos_dsn and "/memos" in memos_dsn, (
        f"MEMOS_DB_DSN must reference $(POSTGRES_PASSWORD) and /memos, got {memos_dsn!r}"
    )

    # 2. ClusterRole/ai-incident-commander-reader must retain zero Secret permissions
    roles = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "ClusterRole" and (d.get("metadata") or {}).get("name") == "ai-incident-commander-reader"
    ]
    assert len(roles) == 1, "Expected ClusterRole/ai-incident-commander-reader"
    for idx, rule in enumerate(roles[0].get("rules") or []):
        assert "secrets" not in (rule.get("resources") or []), (
            f"ClusterRole/ai-incident-commander-reader rule[{idx}] must NOT grant access to secrets"
        )

    # 3. CronJob/ai-commander-daily-report triggers POST /daily-report at 15 0 * * *
    cronjobs = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "CronJob" and (d.get("metadata") or {}).get("name") == "ai-commander-daily-report"
    ]
    assert len(cronjobs) == 1, "Expected CronJob/ai-commander-daily-report in system namespace"
    cj = cronjobs[0]
    assert (cj.get("metadata") or {}).get("namespace") == "system"
    cj_spec = cj["spec"]
    assert cj_spec.get("schedule") == "15 0 * * *"
    assert cj_spec.get("concurrencyPolicy") == "Forbid"

    pod_spec = cj_spec["jobTemplate"]["spec"]["template"]["spec"]
    assert (pod_spec.get("nodeSelector") or {}).get("kubernetes.io/hostname") == "arm10"
    container = pod_spec["containers"][0]
    assert _is_pinned_image(container.get("image", ""))
    cj_env = {e.get("name"): e for e in (container.get("env") or [])}
    token_ref = (cj_env.get("WEBHOOK_AUTH_TOKEN") or {}).get("valueFrom", {}).get("secretKeyRef", {})
    assert token_ref.get("name") == "ai-commander-webhook-secret"
    assert token_ref.get("key") == "WEBHOOK_AUTH_TOKEN"
    joined_args = " ".join(container.get("command") or []) + " " + " ".join(container.get("args") or [])
    assert "/daily-report" in joined_args, f"CronJob must POST /daily-report, got cmd={joined_args!r}"
    assert "-sS --fail-with-body" in joined_args, (
        f"CronJob curl must use -sS --fail-with-body, got cmd={joined_args!r}"
    )
    assert "-fsS --fail-with-body" not in joined_args, (
        f"CronJob curl must NOT combine -f/-fsS with --fail-with-body, got cmd={joined_args!r}"
    )


def test_forgejo_deployment_secret_hygiene_and_backup(
    vinhthang_fleet_default_docs: list[dict[str, Any]],
) -> None:
    # 1. Deployment/forgejo invariants
    forgejo_deps = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "Deployment" and (d.get("metadata") or {}).get("name") == "forgejo"
    ]
    assert len(forgejo_deps) == 1, "Expected Deployment/forgejo"
    dep = forgejo_deps[0]
    assert (dep.get("metadata") or {}).get("namespace") == "apps"
    assert (dep.get("spec") or {}).get("strategy", {}).get("type") == "Recreate"

    pod_spec = dep["spec"]["template"]["spec"]
    assert (pod_spec.get("nodeSelector") or {}).get("kubernetes.io/hostname") == "arm10"

    init_map = {c.get("name"): c for c in (pod_spec.get("initContainers") or [])}
    assert "init-permissions" in init_map, "Deployment/forgejo must include init-permissions initContainer"
    perm_cmd = " ".join(init_map["init-permissions"].get("command") or []) + " " + " ".join(init_map["init-permissions"].get("args") or [])
    assert "1000:1000" in perm_cmd and "/var/lib/gitea" in perm_cmd and "/etc/gitea" in perm_cmd

    assert "init-postgres-db" in init_map, "Deployment/forgejo must include init-postgres-db initContainer"
    db_cmd = " ".join(init_map["init-postgres-db"].get("command") or []) + " " + " ".join(init_map["init-postgres-db"].get("args") or [])
    assert "postgres-primary.data.svc.cluster.local" in db_cmd and "forgejo" in db_cmd

    containers = pod_spec.get("containers") or []
    assert len(containers) == 1
    c = containers[0]
    assert c.get("image") == "codeberg.org/forgejo/forgejo:17.0.2-rootless"
    sec_ctx = c.get("securityContext") or {}
    assert sec_ctx.get("runAsUser") == 1000 and sec_ctx.get("runAsGroup") == 1000

    cports = {p.get("name"): p.get("containerPort") for p in (c.get("ports") or [])}
    assert cports == {"http": 3000}, f"Forgejo must expose HTTP 3000 only (DISABLE_SSH=true), got {cports!r}"
    assert 8080 not in cports.values()

    res = c.get("resources") or {}
    assert (res.get("limits") or {}).get("memory") == "512Mi"
    assert (res.get("requests") or {}).get("memory") == "128Mi"

    env_map = {e.get("name"): e for e in (c.get("env") or [])}
    expected_env = {
        "FORGEJO__server__DOMAIN": "git.vinhthang.dev",
        "FORGEJO__server__ROOT_URL": "https://git.vinhthang.dev/",
        "FORGEJO__server__HTTP_PORT": "3000",
        "FORGEJO__server__DISABLE_SSH": "true",
        "FORGEJO__database__DB_TYPE": "postgres",
        "FORGEJO__database__NAME": "forgejo",
        "FORGEJO__security__INSTALL_LOCK": "true",
        "FORGEJO__service__DISABLE_REGISTRATION": "true",
        "FORGEJO__service__REQUIRE_SIGNIN_VIEW": "true",
        "FORGEJO__repository__DEFAULT_MERGE_STYLE": "squash",
        "FORGEJO__actions__ENABLED": "true",
        "FORGEJO__webhook__ALLOWED_HOST_LIST": "review-server.apps.svc.cluster.local,external",
    }
    for key, val in expected_env.items():
        assert (env_map.get(key) or {}).get("value") == val, f"Expected env {key}={val!r}, got {env_map.get(key)!r}"

    for probe_name in ("livenessProbe", "readinessProbe"):
        http_get = (c.get(probe_name) or {}).get("httpGet") or {}
        assert http_get.get("path") == "/api/healthz", f"{probe_name} must target /api/healthz"
        assert http_get.get("port") == "http", f"{probe_name} must target port 'http'"

    post_start_cmd = " ".join((((c.get("lifecycle") or {}).get("postStart") or {}).get("exec") or {}).get("command") or [])
    assert "/var/lib/gitea/custom/conf/app.ini" in post_start_cmd, (
        "Rootless Forgejo postStart must default config path to /var/lib/gitea/custom/conf/app.ini"
    )
    assert "/etc/gitea/app.ini" not in post_start_cmd, (
        "Rootless Forgejo postStart must NOT reference nonexistent /etc/gitea/app.ini"
    )

    # 2. Service/forgejo NodePort 30017
    forgejo_svcs = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "Service" and (d.get("metadata") or {}).get("name") == "forgejo"
    ]
    assert len(forgejo_svcs) == 1, "Expected Service/forgejo"
    svc = forgejo_svcs[0]
    assert (svc.get("metadata") or {}).get("namespace") == "apps"
    assert (svc.get("spec") or {}).get("type") == "NodePort"
    svc_ports = svc["spec"].get("ports") or []
    assert len(svc_ports) == 1, f"Service/forgejo must expose HTTP 3000 -> 30017 only, got {svc_ports!r}"
    http_port = next((p for p in svc_ports if p.get("port") == 3000), None)
    assert http_port is not None
    assert http_port.get("targetPort") == 3000
    assert http_port.get("nodePort") == 30017

    # 3. Retained Secret renders only when forgejo.createSecret=true with keep policy
    proc = subprocess.run(
        [
            "helm",
            "template",
            "test",
            str(CHARTS_DIR / "vinhthang-fleet"),
            "--set",
            "forgejo.createSecret=true",
            "--set",
            "forgejo.adminPassword=test-only-pw",
            "--set",
            "forgejo.secretKey=test-only-sk",
            "--set",
            "forgejo.internalToken=test-only-it",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    rendered_with_secret = [d for d in yaml.safe_load_all(proc.stdout) if isinstance(d, dict)]
    forgejo_secrets = [
        d for d in rendered_with_secret
        if d.get("kind") == "Secret" and (d.get("metadata") or {}).get("name") == "forgejo-secrets"
    ]
    assert len(forgejo_secrets) == 1
    assert (forgejo_secrets[0].get("metadata") or {}).get("namespace") == "apps"
    anns = (forgejo_secrets[0].get("metadata") or {}).get("annotations") or {}
    assert anns.get("helm.sh/resource-policy") == "keep"

    # 4. CronJob/nightly-fleet-backup includes /opt/forgejo (custom + gitea data) read-only
    backup_jobs = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "CronJob" and (d.get("metadata") or {}).get("name") == "nightly-fleet-backup"
    ]
    assert len(backup_jobs) == 1
    b_pod = backup_jobs[0]["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    b_c = b_pod["containers"][0]
    b_mounts = {m.get("mountPath"): m for m in (b_c.get("volumeMounts") or [])}
    assert "/backup-src/forgejo" in b_mounts and b_mounts["/backup-src/forgejo"].get("readOnly") is True
    b_vols = {v.get("name"): v for v in (b_pod.get("volumes") or [])}
    forgejo_vol = b_vols.get(b_mounts["/backup-src/forgejo"]["name"], {})
    assert (forgejo_vol.get("hostPath") or {}).get("path") == "/opt/forgejo"
    b_script = " ".join(b_c.get("command") or []) + " " + " ".join(b_c.get("args") or [])
    assert "forgejo" in b_script

    # 5. scripts/gitops-sync.sh deploys with --no-hooks so Helm does not re-run install hooks on fleet upgrades
    sync_script = (CHARTS_DIR.parent / "scripts" / "gitops-sync.sh").read_text(encoding="utf-8")
    helm_lines = [ln for ln in sync_script.splitlines() if "helm upgrade" in ln]
    assert helm_lines and all("--no-hooks" in ln for ln in helm_lines), (
        f"Expected --no-hooks on helm upgrade in scripts/gitops-sync.sh, got {helm_lines!r}"
    )


@pytest.mark.parametrize(
    ("override", "expected"),
    [("null", "false"), ("false", "false"), ("true", "true")],
)
def test_review_server_translate_agy_flag_fails_closed(override: str, expected: str) -> None:
    proc = subprocess.run(
        [
            "helm",
            "template",
            "test",
            str(CHARTS_DIR / "vinhthang-fleet"),
            "--show-only",
            "templates/apps/review-server.yaml",
            "--set",
            f"reviewServer.allowTranslateAgy={override}",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    deployment = next(
        d for d in yaml.safe_load_all(proc.stdout) if isinstance(d, dict) and d.get("kind") == "Deployment"
    )
    env = {e["name"]: e.get("value") for e in deployment["spec"]["template"]["spec"]["containers"][0]["env"]}
    assert env.get("ALLOW_TRANSLATE_AGY") == expected


def test_review_server_v100_hardening_and_forgejo_integration(
    vinhthang_fleet_default_docs: list[dict[str, Any]],
) -> None:
    review_deps = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "Deployment" and (d.get("metadata") or {}).get("name") == "review-server"
    ]
    assert len(review_deps) == 1, "Expected Deployment/review-server"
    pod_spec = review_deps[0]["spec"]["template"]["spec"]
    sec_ctx = pod_spec.get("securityContext") or {}
    assert sec_ctx.get("runAsNonRoot") is True, "Deployment/review-server must set runAsNonRoot: true"
    assert sec_ctx.get("runAsUser") == 1000, "Deployment/review-server must run as UID 1000 (node)"
    assert sec_ctx.get("runAsGroup") == 1000

    container = pod_spec["containers"][0]
    assert container.get("image") == "ghcr.io/vinhthang/review-server:v1.0.2"

    mounts = {m.get("name"): m for m in (container.get("volumeMounts") or [])}
    assert mounts.get("host-agy", {}).get("mountPath") == "/usr/local/bin/agy"
    assert mounts.get("host-agy", {}).get("readOnly") is True, (
        "Deployment/review-server must mount host-agy read-only"
    )
    assert mounts.get("host-gemini", {}).get("mountPath") == "/home/node/.gemini"
    assert mounts.get("host-gemini", {}).get("readOnly") is True, (
        "Deployment/review-server must mount host-gemini read-only"
    )
    assert "host-config" not in mounts, (
        "Deployment/review-server must not mount unused host-config (/home/opc/.config)"
    )
    assert mounts.get("tmp", {}).get("mountPath") == "/tmp"
    assert not mounts.get("tmp", {}).get("readOnly"), (
        "Deployment/review-server /tmp emptyDir must be writable for ephemeral agy workspaces"
    )

    volumes = {v.get("name"): v for v in (pod_spec.get("volumes") or [])}
    assert "host-config" not in volumes, (
        "Deployment/review-server must remove unused host-config volume"
    )
    tmp_vol = volumes.get("tmp") or {}
    assert isinstance(tmp_vol.get("emptyDir"), dict), (
        "Deployment/review-server must back /tmp with an emptyDir volume"
    )
    assert tmp_vol["emptyDir"].get("sizeLimit") == "1Gi", (
        f"Deployment/review-server /tmp emptyDir sizeLimit expected '1Gi', got {tmp_vol!r}"
    )

    env_map = {e.get("name"): e for e in (container.get("env") or [])}
    assert (env_map.get("NODE_ENV") or {}).get("value") == "production"
    assert (env_map.get("HOME") or {}).get("value") == "/home/node"
    assert (env_map.get("AGY_MODEL") or {}).get("value") == "gemini-helium-medium"
    assert (env_map.get("AGY_MODE") or {}).get("value") == "supervisor"
    assert (env_map.get("AGY_MAX_TURNS_PER_WORKER") or {}).get("value") == "1"
    assert (env_map.get("AGY_TURN_TIMEOUT_MS") or {}).get("value") == "300000"
    assert (env_map.get("AGY_MAX_TURN_DURATION_MS") or {}).get("value") == "420000"
    assert (env_map.get("AGY_STARTUP_TIMEOUT_MS") or {}).get("value") == "180000"
    assert (env_map.get("ALLOW_TRANSLATE_AGY") or {}).get("value") == "true", (
        "collab-mcp hard-codes engine='gemini' on /api/v1/translate; review-server returns 403 without this"
    )
    proxy_ref = (env_map.get("PROXY_AUTH_SECRET") or {}).get("valueFrom", {}).get("secretKeyRef", {})
    assert proxy_ref.get("name") == "review-proxy-auth-secret"
    assert proxy_ref.get("key") == "PROXY_AUTH_SECRET"

    assert (env_map.get("FORGEJO_ALLOWED_HOSTS") or {}).get("value") == "git.vinhthang.dev"
    assert (env_map.get("FORGEJO_INTERNAL_API_URL") or {}).get("value") == "http://forgejo.apps.svc.cluster.local:3000/api/v1"
    assert (env_map.get("FORGEJO_AUTO_MERGE_ON_PASS") or {}).get("value") == "true"
    assert (env_map.get("FORGEJO_BOT_USERNAME") or {}).get("value") == "review-bot"

    for secret_key in ("FORGEJO_TOKEN", "FORGEJO_WEBHOOK_SECRET"):
        ref = (env_map.get(secret_key) or {}).get("valueFrom", {}).get("secretKeyRef", {})
        assert ref.get("name") == "forgejo-review-secrets"
        assert ref.get("key") == secret_key
        assert ref.get("optional") is True

    proc = subprocess.run(
        [
            "helm",
            "template",
            "test",
            str(CHARTS_DIR / "vinhthang-fleet"),
            "--set",
            "reviewServer.createForgejoSecret=true",
            "--set",
            "reviewServer.forgejoToken=test-fg-tok",
            "--set",
            "reviewServer.forgejoWebhookSecret=test-fg-wh",
            "--set",
            "reviewServer.createProxySecret=true",
            "--set",
            "reviewServer.proxyAuthSecret=test-proxy-sec",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    rendered = [d for d in yaml.safe_load_all(proc.stdout) if isinstance(d, dict)]
    for secret_name in ("forgejo-review-secrets", "review-proxy-auth-secret"):
        matched = [
            d for d in rendered
            if d.get("kind") == "Secret" and (d.get("metadata") or {}).get("name") == secret_name
        ]
        assert len(matched) == 1
        assert (matched[0].get("metadata") or {}).get("namespace") == "apps"
        anns = (matched[0].get("metadata") or {}).get("annotations") or {}
        assert anns.get("helm.sh/resource-policy") == "keep"


def test_single_replica_operators_disable_leader_elect_and_harden_probes(
    vinhthang_fleet_default_docs: list[dict[str, Any]],
) -> None:
    expected = {
        "psmdb-operator": ("-leader-elect=false", ()),
        "redis-operator": ("--leader-elect=false", ("--leader-elect",)),
    }
    for name, (required_arg, forbidden_args) in expected.items():
        deps = [
            d for d in vinhthang_fleet_default_docs
            if d.get("kind") == "Deployment" and (d.get("metadata") or {}).get("name") == name
        ]
        assert len(deps) == 1, f"Expected Deployment/{name}"
        dep = deps[0]
        assert (dep.get("metadata") or {}).get("namespace") == "operators"
        assert (dep.get("spec") or {}).get("replicas") == 1

        c = dep["spec"]["template"]["spec"]["containers"][0]
        args = c.get("args") or []
        assert required_arg in args, f"{name} args must contain {required_arg!r}, got {args!r}"
        for bad in forbidden_args:
            assert bad not in args, f"{name} args must not contain {bad!r}, got {args!r}"

        for probe_name in ("livenessProbe", "readinessProbe"):
            probe = c.get(probe_name) or {}
            assert probe.get("timeoutSeconds") == 5, (
                f"{name} {probe_name}.timeoutSeconds must be 5, got {probe!r}"
            )

        cpu_limit = ((c.get("resources") or {}).get("limits") or {}).get("cpu")
        assert cpu_limit == "500m", f"{name} cpu limit expected '500m', got {cpu_limit!r}"


def test_vietcalendar_latest_image_and_always_pull_policy(
    vinhthang_fleet_default_docs: list[dict[str, Any]],
) -> None:
    vietcal_deps = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "Deployment" and (d.get("metadata") or {}).get("name") == "vietcalendar"
    ]
    assert len(vietcal_deps) == 1, "Expected Deployment/vietcalendar in vinhthang-fleet"
    container = vietcal_deps[0]["spec"]["template"]["spec"]["containers"][0]
    assert container.get("image") == "ghcr.io/vinhthang/vietcalendar:latest", (
        f"Expected vietcalendar image ghcr.io/vinhthang/vietcalendar:latest, got {container.get('image')!r}"
    )
    assert container.get("imagePullPolicy") == "Always", (
        f"Expected vietcalendar imagePullPolicy Always, got {container.get('imagePullPolicy')!r}"
    )

    proc = subprocess.run(
        [
            "helm",
            "template",
            "test",
            str(CHARTS_DIR / "vinhthang-fleet"),
            "--set",
            "vietcalendar.imagePullPolicy=IfNotPresent",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    override_docs = [d for d in yaml.safe_load_all(proc.stdout) if isinstance(d, dict)]
    override_deps = [
        d for d in override_docs
        if d.get("kind") == "Deployment" and (d.get("metadata") or {}).get("name") == "vietcalendar"
    ]
    assert len(override_deps) == 1
    assert override_deps[0]["spec"]["template"]["spec"]["containers"][0].get("imagePullPolicy") == "IfNotPresent"


def test_custom_services_support_rollout_timestamp_and_digest_overrides(
    vinhthang_fleet_default_docs: list[dict[str, Any]],
) -> None:
    # 1. gitops-webhook uses checksum/script annotation and persistent /var/lib/gitops-webhook mount
    webhook_deps = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "Deployment" and (d.get("metadata") or {}).get("name") == "gitops-webhook"
    ]
    assert len(webhook_deps) == 1, "Expected Deployment/gitops-webhook"
    wh_tpl = webhook_deps[0]["spec"]["template"]
    wh_anns = (wh_tpl.get("metadata") or {}).get("annotations") or {}
    assert wh_anns.get("checksum/script"), "gitops-webhook must define checksum/script pod annotation"
    wh_mounts = {m.get("name"): m.get("mountPath") for m in (wh_tpl["spec"]["containers"][0].get("volumeMounts") or [])}
    assert "/var/lib/gitops-webhook" in wh_mounts.values(), (
        f"gitops-webhook must mount /var/lib/gitops-webhook, got {wh_mounts!r}"
    )

    # 2. All 5 custom services render rolloutTimestamp pod annotation and digest overrides cleanly
    sha = "d" * 64
    ts = "2026-11-23T04:00:00Z"
    proc = subprocess.run(
        [
            "helm",
            "template",
            "test",
            str(CHARTS_DIR / "vinhthang-fleet"),
            "--set", f"vietcalendar.rolloutTimestamp={ts}",
            "--set", f"collabMcp.rolloutTimestamp={ts}",
            "--set", f"collabMcp.image.digest=sha256:{sha}",
            "--set", f"reviewServer.rolloutTimestamp={ts}",
            "--set", f"reviewServer.image.digest=sha256:{sha}",
            "--set", f"attentionMetricsServer.rolloutTimestamp={ts}",
            "--set", f"attentionMetricsServer.image.digest=sha256:{sha}",
            "--set", f"aiIncidentCommander.rolloutTimestamp={ts}",
            "--set", f"aiIncidentCommander.image.digest=sha256:{sha}",
            "--set", f"rexWebui.rolloutTimestamp={ts}",
            "--set", f"rexWebui.image.digest=sha256:{sha}",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    docs = [d for d in yaml.safe_load_all(proc.stdout) if isinstance(d, dict)]
    by_name = {
        (d.get("metadata") or {}).get("name"): d
        for d in docs
        if d.get("kind") == "Deployment"
    }
    for svc in (
        "vietcalendar",
        "collab-mcp",
        "review-server",
        "attention-metrics-server",
        "ai-incident-commander",
        "rex-webui",
    ):
        dep = by_name[svc]
        anns = (dep["spec"]["template"].get("metadata") or {}).get("annotations") or {}
        assert anns.get("vinhthang.dev/rollout-at") == ts, (
            f"{svc} missing vinhthang.dev/rollout-at={ts!r}, got {anns!r}"
        )
        if svc != "vietcalendar":
            img = dep["spec"]["template"]["spec"]["containers"][0]["image"]
            assert img.endswith(f"@sha256:{sha}"), f"{svc} expected @sha256 digest image, got {img!r}"


def test_ai_commander_v060_runtime_rbac_digest_and_metrics(
    vinhthang_fleet_default_docs: list[dict[str, Any]],
) -> None:
    expected_image = (
        "ghcr.io/vinhthang/ai-incident-commander"
        "@sha256:e6885b9eca966d64a430ec1857e3d30e4c81e88dc30aa901baf1d6186d20e8f9"
    )
    commander_deps = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "Deployment" and (d.get("metadata") or {}).get("name") == "ai-incident-commander"
    ]
    assert len(commander_deps) == 1, "Expected Deployment/ai-incident-commander"
    container = commander_deps[0]["spec"]["template"]["spec"]["containers"][0]
    assert container.get("image") == expected_image, (
        f"Expected {expected_image!r}, got {container.get('image')!r}"
    )

    env_map = {e.get("name"): e.get("value") for e in (container.get("env") or [])}
    expected_env = {
        "ENABLE_RUNTIME_REMEDIATION": "true",
        "RUNTIME_PROTECTED_NAMESPACES": "kube-system,kube-public,kube-node-lease,data",
        "RUNTIME_VERIFY_TIMEOUT": "90s",
        "ENABLE_DAILY_PROACTIVE_FIX": "true",
        "DAILY_MAX_PROACTIVE_FIXES": "3",
        "VICTORIALOGS_URL": "http://victorialogs.observability.svc.cluster.local:9428",
    }
    for key, val in expected_env.items():
        assert env_map.get(key) == val, f"Expected env {key}={val!r}, got {env_map.get(key)!r}"

    commander_svcs = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "Service" and (d.get("metadata") or {}).get("name") == "ai-incident-commander"
    ]
    assert len(commander_svcs) == 1, "Expected Service/ai-incident-commander"
    svc_anns = (commander_svcs[0].get("metadata") or {}).get("annotations") or {}
    assert svc_anns.get("prometheus.io/scrape") == "true"
    assert svc_anns.get("prometheus.io/port") == "8085"
    assert svc_anns.get("prometheus.io/path") == "/metrics"

    roles = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "ClusterRole" and (d.get("metadata") or {}).get("name") == "ai-incident-commander-reader"
    ]
    assert len(roles) == 1, "Expected ClusterRole/ai-incident-commander-reader"
    rules = roles[0].get("rules") or []

    apps_write_rules = [
        r for r in rules
        if "apps" in (r.get("apiGroups") or [])
        and set(r.get("resources") or []) == {"deployments", "statefulsets"}
    ]
    assert len(apps_write_rules) == 1, f"Expected narrow apps deployments/statefulsets rule, got {rules!r}"
    assert set(apps_write_rules[0].get("verbs") or []) == {"get", "list", "watch", "patch"}

    apps_read_rules = [
        r for r in rules
        if "apps" in (r.get("apiGroups") or [])
        and set(r.get("resources") or []) == {"replicasets", "daemonsets"}
    ]
    assert len(apps_read_rules) == 1, f"Expected read-only apps replicasets/daemonsets rule, got {rules!r}"
    assert set(apps_read_rules[0].get("verbs") or []) == {"get", "list", "watch"}

    batch_rules = [
        r for r in rules
        if "batch" in (r.get("apiGroups") or [])
        and set(r.get("resources") or []) == {"jobs", "cronjobs"}
    ]
    assert len(batch_rules) == 1, f"Expected batch jobs/cronjobs rule, got {rules!r}"
    assert set(batch_rules[0].get("verbs") or []) == {"get", "list", "watch", "delete"}

    for idx, rule in enumerate(rules):
        resources = set(rule.get("resources") or [])
        verbs = set(rule.get("verbs") or [])
        assert "secrets" not in resources, f"rule[{idx}] must NOT grant secrets access"
        if "" in (rule.get("apiGroups") or []):
            assert not (verbs & {"create", "update", "patch", "delete"}), (
                f"Core '' rule[{idx}] must stay read-only, got {verbs!r}"
            )


def test_system_cronjobs_define_ttl_seconds_after_finished(
    vinhthang_fleet_default_docs: list[dict[str, Any]],
) -> None:
    expected_cronjobs = {
        "ai-commander-daily-report",
        "anythingllm-indexer-cron",
        "daily-ai-briefing",
        "nightly-fleet-backup",
    }
    cronjobs = {
        (d.get("metadata") or {}).get("name"): d
        for d in vinhthang_fleet_default_docs
        if d.get("kind") == "CronJob"
    }
    assert expected_cronjobs.issubset(cronjobs.keys()), (
        f"Missing expected system CronJobs: {sorted(expected_cronjobs - cronjobs.keys())}"
    )
    for name in sorted(expected_cronjobs):
        job_spec = ((cronjobs[name].get("spec") or {}).get("jobTemplate") or {}).get("spec") or {}
        assert job_spec.get("ttlSecondsAfterFinished") == 86400, (
            f"CronJob/{name} must set jobTemplate.spec.ttlSecondsAfterFinished == 86400, "
            f"got {job_spec.get('ttlSecondsAfterFinished')!r}"
        )


def test_collab_mcp_sets_admin_emails_for_sso(
    vinhthang_fleet_default_docs: list[dict[str, Any]],
) -> None:
    deps = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "Deployment" and (d.get("metadata") or {}).get("name") == "collab-mcp"
    ]
    assert len(deps) == 1, "Expected Deployment/collab-mcp"
    container = deps[0]["spec"]["template"]["spec"]["containers"][0]
    assert container.get("image") == "ghcr.io/vinhthang/collab-mcp:v0.15.1"

    env_map = {e.get("name"): e for e in (container.get("env") or [])}
    assert (env_map.get("TRUST_ADMIN_SSO_HEADER") or {}).get("value") == "true"
    admin_emails = ((env_map.get("COLLAB_ADMIN_EMAILS") or {}).get("value") or "").strip()
    parsed = {item.strip().lower() for item in admin_emails.split(",") if item.strip()}
    assert {"thanghv@gmail.com", "thang.hoang@axon-networks.com"}.issubset(parsed), (
        f"Deployment/collab-mcp must configure COLLAB_ADMIN_EMAILS when TRUST_ADMIN_SSO_HEADER=true, got {admin_emails!r}"
    )


def test_rex_webui_deployment_secret_hygiene_and_nonroot(
    vinhthang_fleet_default_docs: list[dict[str, Any]],
) -> None:
    deps = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "Deployment" and (d.get("metadata") or {}).get("name") == "rex-webui"
    ]
    assert len(deps) == 1, "Expected Deployment/rex-webui"
    dep = deps[0]
    assert (dep.get("metadata") or {}).get("namespace") == "apps"
    pod_spec = dep["spec"]["template"]["spec"]
    assert (pod_spec.get("nodeSelector") or {}).get("kubernetes.io/hostname") == "arm10"
    pod_sc = pod_spec.get("securityContext") or {}
    assert pod_sc.get("runAsNonRoot") is True
    assert pod_sc.get("runAsUser") == 1000

    c = pod_spec["containers"][0]
    sc = c.get("securityContext") or {}
    assert sc.get("allowPrivilegeEscalation") is False
    assert sc.get("readOnlyRootFilesystem") is True
    assert [p.get("containerPort") for p in (c.get("ports") or [])] == [8767]

    env_map = {e.get("name"): e for e in (c.get("env") or [])}
    assert (env_map.get("PORT") or {}).get("value") == "8767"
    assert (env_map.get("SSH_PRIVATE_KEY_PATH") or {}).get("value") == "/etc/rex-webui/ssh/id_ed25519"
    assert (env_map.get("SSH_KNOWN_HOSTS_PATH") or {}).get("value") == "/etc/rex-webui/ssh/known_hosts"
    proxy_ref = (env_map.get("PROXY_AUTH_SECRET") or {}).get("valueFrom", {}).get("secretKeyRef", {})
    assert proxy_ref.get("name") == "review-proxy-auth-secret"
    assert proxy_ref.get("key") == "PROXY_AUTH_SECRET"
    allowed = ((env_map.get("REX_WEBUI_ALLOWED_EMAILS") or {}).get("value") or "").strip()
    parsed = {item.strip().lower() for item in allowed.split(",") if item.strip()}
    assert {"thanghv@gmail.com", "thang.hoang@axon-networks.com"}.issubset(parsed)

    svcs = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "Service" and (d.get("metadata") or {}).get("name") == "rex-webui"
    ]
    assert len(svcs) == 1, "Expected Service/rex-webui"
    svc = svcs[0]
    assert (svc.get("spec") or {}).get("type") == "NodePort"
    assert svc["spec"]["ports"][0]["port"] == 8767
    assert svc["spec"]["ports"][0]["nodePort"] == 30018
    anns = (svc.get("metadata") or {}).get("annotations") or {}
    assert anns.get("prometheus.io/scrape") == "true"
    assert anns.get("prometheus.io/port") == "8767"
    assert anns.get("prometheus.io/path") == "/metrics"

    proc = subprocess.run(
        [
            "helm",
            "template",
            "test",
            str(CHARTS_DIR / "vinhthang-fleet"),
            "--set", "rexWebui.createSecret=true",
            "--set", "rexWebui.sshPrivateKey=dummy-key",
            "--set", "rexWebui.sshKnownHosts=dummy-kh",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    rendered = [d for d in yaml.safe_load_all(proc.stdout) if isinstance(d, dict)]
    matched = [
        d for d in rendered
        if d.get("kind") == "Secret" and (d.get("metadata") or {}).get("name") == "rex-webui-secrets"
    ]
    assert len(matched) == 1
    assert (matched[0].get("metadata") or {}).get("namespace") == "apps"
    assert ((matched[0].get("metadata") or {}).get("annotations") or {}).get("helm.sh/resource-policy") == "keep"


def _httpcheck_endpoints(docs: list[dict[str, Any]]) -> list[str]:
    config_map = next(
        d for d in docs
        if d.get("kind") == "ConfigMap" and (d.get("metadata") or {}).get("name") == "otel-collector-config"
    )
    config = yaml.safe_load(config_map["data"]["config.yaml"])
    return [target["endpoint"] for target in config["receivers"]["httpcheck"]["targets"]]


def test_vietcalendar_bot_disabled_by_default_until_its_secret_exists(
    vinhthang_fleet_default_docs: list[dict[str, Any]],
) -> None:
    values = load_chart_values("vinhthang-fleet")["vietcalendarBot"]
    rendered = [
        d for d in vinhthang_fleet_default_docs
        if (d.get("metadata") or {}).get("name") == "vietcalendar-bot"
    ]
    assert bool(rendered) is values["enabled"]
    probed = "https://bot.vinhthang.dev/health" in _httpcheck_endpoints(vinhthang_fleet_default_docs)
    assert probed is values["enabled"], "Probe bot.vinhthang.dev only while the bot is deployed"


def test_vietcalendar_bot_deployment_secret_hygiene_and_nonroot() -> None:
    proc = subprocess.run(
        [
            "helm",
            "template",
            "test",
            str(CHARTS_DIR / "vinhthang-fleet"),
            "--set", "vietcalendarBot.enabled=true",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    docs = [d for d in yaml.safe_load_all(proc.stdout) if isinstance(d, dict)]
    named = {
        d["kind"]: d for d in docs
        if (d.get("metadata") or {}).get("name") == "vietcalendar-bot"
    }
    assert set(named) == {"Deployment", "Service"}
    assert not [d for d in docs if d.get("kind") == "Secret"], "The chart must not render Secrets"

    dep = named["Deployment"]
    assert dep["metadata"]["namespace"] == "apps"
    assert dep["spec"]["replicas"] == 1
    assert dep["spec"]["strategy"]["type"] == "Recreate"
    pod_spec = dep["spec"]["template"]["spec"]
    assert pod_spec["nodeSelector"] == {
        "kubernetes.io/arch": "arm64",  # The image is arm64 only
        "kubernetes.io/hostname": "arm10",
    }
    assert pod_spec["automountServiceAccountToken"] is False
    assert pod_spec["securityContext"]["runAsNonRoot"] is True
    assert pod_spec["securityContext"]["runAsUser"] == 65532

    c = pod_spec["containers"][0]
    assert re.fullmatch(r"ghcr\.io/vinhthang/vietcalendar-bot@sha256:[0-9a-f]{64}", c["image"])
    assert c["securityContext"] == {
        "allowPrivilegeEscalation": False,
        "readOnlyRootFilesystem": True,
        "capabilities": {"drop": ["ALL"]},
    }
    assert [p["containerPort"] for p in c["ports"]] == [8089]
    assert c["env"] == [
        {"name": "PORT", "value": "8089"},
        {"name": "PUBLIC_HOSTS", "value": "bot.vinhthang.dev,vietcalendar-bot.apps.svc.cluster.local"},
        {"name": "VIETCALENDAR_URL", "value": "http://vietcalendar.apps.svc.cluster.local:8087"},
    ]
    # Credentials and chat IDs come only from the retained Secret (ADR-0052).
    assert c["envFrom"] == [{"secretRef": {"name": "vietcalendar-bot-secrets"}}]
    for probe in ("livenessProbe", "readinessProbe"):
        assert c[probe]["httpGet"] == {"path": "/health", "port": "http"}
    assert c["resources"]["limits"]["memory"]

    svc = named["Service"]
    assert svc["metadata"]["namespace"] == "apps"
    assert svc["spec"]["type"] == "NodePort"
    assert svc["spec"]["ports"] == [
        {"name": "http", "protocol": "TCP", "port": 8089, "targetPort": "http", "nodePort": 30025}
    ]
    assert "https://bot.vinhthang.dev/health" in _httpcheck_endpoints(docs)


def test_collab_telegram_bot_deployment_secret_hygiene_and_nonroot() -> None:
    proc = subprocess.run(
        [
            "helm",
            "template",
            "test",
            str(CHARTS_DIR / "vinhthang-fleet"),
            "--set", "collabTelegramBot.enabled=true",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    docs = [d for d in yaml.safe_load_all(proc.stdout) if isinstance(d, dict)]
    named = [d for d in docs if (d.get("metadata") or {}).get("name") == "collab-telegram-bot"]
    # Long polling needs no Service, NodePort, or Caddy route.
    assert [d["kind"] for d in named] == ["Deployment"]
    assert not [d for d in docs if d.get("kind") == "Secret"], "The chart must not render Secrets"

    dep = named[0]
    assert dep["metadata"]["namespace"] == "apps"
    # Telegram allows one reader of a bot's updates, also during a rollout.
    assert dep["spec"]["replicas"] == 1
    assert dep["spec"]["strategy"] == {"type": "Recreate"}
    pod_spec = dep["spec"]["template"]["spec"]
    assert pod_spec["nodeSelector"] == {
        "kubernetes.io/arch": "arm64",  # The image is arm64 only
        "kubernetes.io/hostname": "arm10",
    }
    assert pod_spec["automountServiceAccountToken"] is False
    assert pod_spec["securityContext"] == {"runAsNonRoot": True, "runAsUser": 10001, "runAsGroup": 10001}
    assert pod_spec["volumes"] == [{"name": "tmp", "emptyDir": {"sizeLimit": "512Mi"}}]

    c = pod_spec["containers"][0]
    assert re.fullmatch(r"ghcr\.io/vinhthang/collab-telegram-bot@sha256:[0-9a-f]{64}", c["image"])
    assert c["securityContext"] == {
        "allowPrivilegeEscalation": False,
        "readOnlyRootFilesystem": True,
        "capabilities": {"drop": ["ALL"]},
    }
    assert c["volumeMounts"] == [{"name": "tmp", "mountPath": "/tmp"}]
    assert [p["containerPort"] for p in c["ports"]] == [8091]
    assert c["env"] == [
        {"name": "PORT", "value": "8091"},
        {"name": "COLLAB_AGENT_HANDLE", "value": "telegram-bot"},
        {"name": "COLLAB_BASE_URL", "value": "http://collab-mcp.apps.svc.cluster.local:8766"},
        {"name": "SUBMISSIONS_ENABLED", "value": "true"},
    ]
    # Credentials and Telegram user IDs come only from the retained Secret (ADR-0052).
    assert c["envFrom"] == [{"secretRef": {"name": "collab-telegram-bot-secrets"}}]
    assert c["livenessProbe"]["httpGet"] == {"path": "/healthz", "port": "http"}
    assert c["resources"] == {
        "requests": {"cpu": "50m", "memory": "128Mi"},
        "limits": {"cpu": "500m", "memory": "512Mi"},
    }


def test_no_two_services_share_a_node_port() -> None:
    proc = subprocess.run(
        ["helm", "template", "test", str(CHARTS_DIR / "vinhthang-fleet"), "--set", "vietcalendarBot.enabled=true"],
        capture_output=True,
        text=True,
        check=True,
    )
    owners: dict[int, list[str]] = {}
    for doc in yaml.safe_load_all(proc.stdout):
        if isinstance(doc, dict) and doc.get("kind") == "Service":
            for port in doc["spec"].get("ports") or []:
                if port.get("nodePort"):
                    owners.setdefault(port["nodePort"], []).append(doc["metadata"]["name"])
    shared = {port: names for port, names in owners.items() if len(names) > 1}
    assert not shared, f"NodePorts used twice: {shared}"


def test_otel_collector_internal_vcn_hostaliases_and_deduped_httpcheck(
    vinhthang_fleet_default_docs: list[dict[str, Any]],
) -> None:
    cms = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "ConfigMap" and (d.get("metadata") or {}).get("name") == "otel-collector-config"
    ]
    assert len(cms) == 1, "Expected ConfigMap/otel-collector-config"
    cm = cms[0]
    assert (cm.get("metadata") or {}).get("namespace") == "observability"

    otel_cfg = yaml.safe_load((cm.get("data") or {})["config.yaml"])
    httpcheck = (otel_cfg.get("receivers") or {}).get("httpcheck") or {}
    assert httpcheck.get("collection_interval") == "60s", (
        f"Expected httpcheck collection_interval=60s, got {httpcheck.get('collection_interval')!r}"
    )

    endpoints = [t.get("endpoint") for t in (httpcheck.get("targets") or []) if isinstance(t, dict)]
    assert "https://git.vinhthang.dev/api/healthz" in endpoints
    assert "https://rex.vinhthang.dev/api/health" in endpoints
    for redundant in (
        "https://blog.vinhthang.dev",
        "https://vietcalendar.vinhthang.dev",
        "https://attention.vinhthang.dev/api/health",
    ):
        assert redundant not in endpoints, f"Redundant alias target {redundant!r} should be removed"

    deps = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "Deployment" and (d.get("metadata") or {}).get("name") == "otel-collector"
    ]
    assert len(deps) == 1, "Expected Deployment/otel-collector"
    dep = deps[0]
    assert (dep.get("metadata") or {}).get("namespace") == "observability"

    anns = ((dep.get("spec") or {}).get("template") or {}).get("metadata", {}).get("annotations") or {}
    checksum = anns.get("checksum/config", "")
    assert re.fullmatch(r"[0-9a-f]{64}", checksum), (
        f"Deployment/otel-collector must expose 64-hex checksum/config annotation, got {checksum!r}"
    )

    pod_spec = ((dep.get("spec") or {}).get("template") or {}).get("spec") or {}
    host_aliases = pod_spec.get("hostAliases") or []
    vcn_aliases = [ha for ha in host_aliases if ha.get("ip") == "10.0.0.235"]
    assert len(vcn_aliases) == 1, f"Expected hostAliases entry for 10.0.0.235, got {host_aliases!r}"
    mapped_hosts = set(vcn_aliases[0].get("hostnames") or [])

    expected_hosts = {
        urlparse(ep).hostname
        for ep in endpoints
        if isinstance(ep, str) and ep.startswith("https://") and (urlparse(ep).hostname or "").endswith("vinhthang.dev")
    }
    missing_hosts = sorted(h for h in expected_hosts if h not in mapped_hosts)
    assert not missing_hosts, f"Missing vinhthang.dev hostAliases on Deployment/otel-collector: {missing_hosts}"


def test_stalwart_snappymail_and_opt_in_app_smtp(
    vinhthang_fleet_default_docs: list[dict[str, Any]],
) -> None:
    # 1. Deployment/stalwart invariants (UID 2000, port 8090, RocksDB mounts, probes, PROXY v2 & Resend bootstrap)
    stalwart_deps = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "Deployment" and (d.get("metadata") or {}).get("name") == "stalwart"
    ]
    assert len(stalwart_deps) == 1, "Expected Deployment/stalwart"
    s_dep = stalwart_deps[0]
    assert (s_dep.get("metadata") or {}).get("namespace") == "apps"
    assert (s_dep.get("spec") or {}).get("strategy", {}).get("type") == "Recreate"

    s_pod = s_dep["spec"]["template"]["spec"]
    assert (s_pod.get("nodeSelector") or {}).get("kubernetes.io/hostname") == "arm10"
    s_pod_sc = s_pod.get("securityContext") or {}
    assert s_pod_sc.get("runAsNonRoot") is True
    assert s_pod_sc.get("runAsUser") == 2000 and s_pod_sc.get("runAsGroup") == 2000
    sysctls = {item.get("name"): item.get("value") for item in (s_pod_sc.get("sysctls") or [])}
    assert sysctls.get("net.ipv4.ip_unprivileged_port_start") == "0", (
        "Deployment/stalwart must enable net.ipv4.ip_unprivileged_port_start=0 so UID 2000 can bind :25/:465/:587/:993"
    )

    init_map = {c.get("name"): c for c in (s_pod.get("initContainers") or [])}
    assert "init-permissions" in init_map, "Deployment/stalwart must define init-permissions initContainer"
    perm_cmd = " ".join(init_map["init-permissions"].get("command") or []) + " " + " ".join(init_map["init-permissions"].get("args") or [])
    assert "2000:2000" in perm_cmd and "/etc/stalwart" in perm_cmd and "/var/lib/stalwart" in perm_cmd

    assert "init-registry" in init_map, "Deployment/stalwart must define pre-start init-registry initContainer"
    reg_cmd = " ".join(init_map["init-registry"].get("command") or []) + " " + " ".join(init_map["init-registry"].get("args") or [])
    for required_jmap in (
        "urn:stalwart:jmap",
        "x:Bootstrap/set",
        "x:Http/set",
        "xForwardedFor",
        "x:AcmeProvider/set",
        "Http01",
        '["x:NetworkListener/get",{"properties":["name"]},"l0"]',
        "x:NetworkListener/set",
        "[::]:8090",
        "[::]:587",
        "10.0.0.235/32",
        "x:MtaRoute/set",
        "smtp.resend.com",
        "x:MtaOutboundStrategy/set",
    ):
        assert required_jmap in reg_cmd, f"Stalwart init-registry JMAP bootstrap missing {required_jmap!r}"
    assert '{"properties":["name","bind"]}' not in reg_cmd, (
        "x:NetworkListener/get must omit nested 'bind' map so tr '{' line parsing keeps name and id together"
    )
    assert "LUPDATE=" in reg_cmd and "RUPDATE=" in reg_cmd, (
        "JMAP update payloads must use separate LUPDATE/RUPDATE objects omitting read-only 'name'"
    )

    s_c = s_pod["containers"][0]
    assert s_c.get("image") == "docker.io/stalwartlabs/stalwart:v1.3.1"
    s_ports = {p.get("name"): p.get("containerPort") for p in (s_c.get("ports") or [])}
    assert s_ports == {
        "http": 8090,
        "smtp": 25,
        "submissions": 465,
        "submission": 587,
        "imaps": 993,
        "sieve": 4190,
    }, f"Unexpected Stalwart containerPorts: {s_ports!r}"
    assert 8080 not in s_ports.values()

    s_env = {e.get("name"): e for e in (s_c.get("env") or [])}
    assert (s_env.get("STALWART_RECOVERY_MODE_PORT") or {}).get("value") == "8090"
    assert (s_env.get("STALWART_HOSTNAME") or {}).get("value") == "mail.vinhthang.dev"
    assert (s_env.get("STALWART_PUBLIC_URL") or {}).get("value") == "https://mail.vinhthang.dev"
    assert (s_env.get("STALWART_HEALTHCHECK_URL") or {}).get("value") == "http://127.0.0.1:8090/healthz/live"
    assert "STALWART_RECOVERY_ADMIN" not in s_env, (
        "STALWART_RECOVERY_ADMIN must stay disabled by default so steady-state 2FA is not bypassed"
    )

    for probe_name in ("livenessProbe", "readinessProbe"):
        http_get = (s_c.get(probe_name) or {}).get("httpGet") or {}
        assert http_get.get("path") == "/healthz/live" and http_get.get("port") == "http"

    # 2. Service/stalwart (HTTP 8090 -> 30019 + internal ClusterIP Sieve 4190) & Service/stalwart-mail-ingress (Local 30020-30023)
    stalwart_svcs = {
        (d.get("metadata") or {}).get("name"): d
        for d in vinhthang_fleet_default_docs
        if d.get("kind") == "Service" and (d.get("metadata") or {}).get("name") in {"stalwart", "stalwart-mail-ingress"}
    }
    assert set(stalwart_svcs.keys()) == {"stalwart", "stalwart-mail-ingress"}

    http_svc = stalwart_svcs["stalwart"]["spec"]
    assert http_svc.get("type") == "NodePort"
    http_ports = {p.get("name"): p for p in (http_svc.get("ports") or [])}
    assert http_ports["http"]["port"] == 8090 and http_ports["http"]["nodePort"] == 30019
    assert http_ports["sieve"]["port"] == 4190 and "nodePort" not in http_ports["sieve"]

    l4_svc = stalwart_svcs["stalwart-mail-ingress"]["spec"]
    assert l4_svc.get("type") == "NodePort"
    assert l4_svc.get("externalTrafficPolicy") == "Local"
    l4_port_map = {p.get("port"): p.get("nodePort") for p in (l4_svc.get("ports") or [])}
    assert l4_port_map == {25: 30020, 465: 30021, 587: 30022, 993: 30023}

    # 3. Deployment/snappymail & Service/snappymail (NodePort 30024, internal VCN hostAliases -> 10.0.0.235, Sieve 4190)
    snappy_deps = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "Deployment" and (d.get("metadata") or {}).get("name") == "snappymail"
    ]
    assert len(snappy_deps) == 1, "Expected Deployment/snappymail"
    sm_pod = snappy_deps[0]["spec"]["template"]["spec"]
    assert (sm_pod.get("nodeSelector") or {}).get("kubernetes.io/hostname") == "arm10"
    sm_aliases = [ha for ha in (sm_pod.get("hostAliases") or []) if ha.get("ip") == "10.0.0.235"]
    assert len(sm_aliases) == 1 and "mail.vinhthang.dev" in (sm_aliases[0].get("hostnames") or [])

    sm_init = {c.get("name"): c for c in (sm_pod.get("initContainers") or [])}
    assert "seed-domain-config" in sm_init
    seed_cmd = " ".join(sm_init["seed-domain-config"].get("command") or []) + " " + " ".join(sm_init["seed-domain-config"].get("args") or [])
    for sm_token in ("vinhthang.dev.json", "stalwart.apps.svc.cluster.local", "4190", '"type": 2', '"verify_peer": true'):
        assert sm_token in seed_cmd, f"SnappyMail seed-domain-config missing {sm_token!r}"

    sm_c = sm_pod["containers"][0]
    assert sm_c.get("image") == "docker.io/djmaze/snappymail:v3.3.1"
    assert [p.get("containerPort") for p in (sm_c.get("ports") or [])] == [8888]

    snappy_svcs = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "Service" and (d.get("metadata") or {}).get("name") == "snappymail"
    ]
    assert len(snappy_svcs) == 1
    assert snappy_svcs[0]["spec"]["ports"][0]["port"] == 8888
    assert snappy_svcs[0]["spec"]["ports"][0]["nodePort"] == 30024

    # 4. OTel Collector synthetic probes & Nightly Backup CronJob integration
    otel_cm = next(
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "ConfigMap" and (d.get("metadata") or {}).get("name") == "otel-collector-config"
    )
    otel_cfg = yaml.safe_load(otel_cm["data"]["config.yaml"])
    endpoints = [t.get("endpoint") for t in (otel_cfg["receivers"]["httpcheck"]["targets"] or [])]
    assert "https://mail.vinhthang.dev/healthz/live" in endpoints
    assert "https://webmail.vinhthang.dev" in endpoints

    backup_cj = next(
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "CronJob" and (d.get("metadata") or {}).get("name") == "nightly-fleet-backup"
    )
    b_pod = backup_cj["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    b_c = b_pod["containers"][0]
    b_mounts = {m.get("mountPath"): m for m in (b_c.get("volumeMounts") or [])}
    for mount_path in ("/backup-src/stalwart", "/backup-src/snappymail"):
        assert mount_path in b_mounts and b_mounts[mount_path].get("readOnly") is True
    b_cmd = " ".join(b_c.get("command") or []) + " " + " ".join(b_c.get("args") or [])
    assert "stalwart" in b_cmd and "snappymail" in b_cmd

    # 5. Retained Secrets & opt-in SMTP wiring for Forgejo, Vaultwarden, and Grafana
    proc = subprocess.run(
        [
            "helm",
            "template",
            "test",
            str(CHARTS_DIR / "vinhthang-fleet"),
            "--set", "stalwart.createSecret=true",
            "--set", "stalwart.adminPassword=test-admin-pw",
            "--set", "stalwart.relayPassword=test-resend-key",
            "--set", "stalwart.createAppSmtpSecret=true",
            "--set", "stalwart.appSmtpPassword=test-app-pw",
            "--set", "forgejo.smtp.enabled=true",
            "--set", "vaultwarden.smtp.enabled=true",
            "--set", "grafana.smtp.enabled=true",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    rendered = [d for d in yaml.safe_load_all(proc.stdout) if isinstance(d, dict)]
    stalwart_sec = [
        d for d in rendered
        if d.get("kind") == "Secret" and (d.get("metadata") or {}).get("name") == "stalwart-secrets"
    ]
    assert len(stalwart_sec) == 1
    assert (stalwart_sec[0].get("metadata") or {}).get("namespace") == "apps"
    assert ((stalwart_sec[0].get("metadata") or {}).get("annotations") or {}).get("helm.sh/resource-policy") == "keep"

    app_smtp_secs = [
        d for d in rendered
        if d.get("kind") == "Secret" and (d.get("metadata") or {}).get("name") == "stalwart-app-smtp-secret"
    ]
    assert {(d.get("metadata") or {}).get("namespace") for d in app_smtp_secs} == {"apps", "observability"}
    for sec in app_smtp_secs:
        assert ((sec.get("metadata") or {}).get("annotations") or {}).get("helm.sh/resource-policy") == "keep"

    deps_by_name = {
        (d.get("metadata") or {}).get("name"): d
        for d in rendered
        if d.get("kind") == "Deployment"
    }
    for app_name in ("forgejo", "vaultwarden", "grafana"):
        pod_spec = deps_by_name[app_name]["spec"]["template"]["spec"]
        aliases = [ha for ha in (pod_spec.get("hostAliases") or []) if ha.get("ip") == "10.0.0.235"]
        assert aliases and "mail.vinhthang.dev" in (aliases[0].get("hostnames") or []), (
            f"Deployment/{app_name} with smtp.enabled=true must map mail.vinhthang.dev -> 10.0.0.235"
        )

    fg_env = {e.get("name"): e.get("value") for e in (deps_by_name["forgejo"]["spec"]["template"]["spec"]["containers"][0].get("env") or [])}
    assert fg_env.get("FORGEJO__mailer__ENABLED") == "true"
    assert fg_env.get("FORGEJO__service__ENABLE_NOTIFY_MAIL") == "true"
    assert fg_env.get("FORGEJO__mailer__SMTP_ADDR") == "mail.vinhthang.dev"

    vw_env = {e.get("name"): e.get("value") for e in (deps_by_name["vaultwarden"]["spec"]["template"]["spec"]["containers"][0].get("env") or [])}
    assert vw_env.get("SMTP_HOST") == "mail.vinhthang.dev"
    assert vw_env.get("SMTP_PORT") == "587"

    gf_env = {e.get("name"): e.get("value") for e in (deps_by_name["grafana"]["spec"]["template"]["spec"]["containers"][0].get("env") or [])}
    assert gf_env.get("GF_SMTP_ENABLED") == "true"
    assert gf_env.get("GF_SMTP_HOST") == "mail.vinhthang.dev:587"


def test_anythingllm_opt_in_retained_agy_proxy_secret(
    vinhthang_fleet_default_docs: list[dict[str, Any]],
) -> None:
    default_secrets = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "Secret" and (d.get("metadata") or {}).get("name") == "agy-proxy-secret"
    ]
    assert not default_secrets, "Default vinhthang-fleet render must emit no Secret/agy-proxy-secret"

    proc = subprocess.run(
        [
            "helm",
            "template",
            "test",
            str(CHARTS_DIR / "vinhthang-fleet"),
            "--set",
            "anythingllm.createAgyProxySecret=true",
            "--set",
            "anythingllm.agyProxyApiKey=test-proxy-key",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    rendered = [d for d in yaml.safe_load_all(proc.stdout) if isinstance(d, dict)]
    matched = [
        d for d in rendered
        if d.get("kind") == "Secret" and (d.get("metadata") or {}).get("name") == "agy-proxy-secret"
    ]
    assert len(matched) == 1, f"Expected 1 Secret/agy-proxy-secret when enabled, got {len(matched)}"
    sec = matched[0]
    assert (sec.get("metadata") or {}).get("namespace") == "apps"
    anns = (sec.get("metadata") or {}).get("annotations") or {}
    assert anns.get("helm.sh/resource-policy") == "keep"
    assert (sec.get("stringData") or {}).get("AGY_PROXY_API_KEY") == "test-proxy-key"


def test_four_tier_storage_strategy_backups_and_vmagent_relabel(
    vinhthang_fleet_default_docs: list[dict[str, Any]],
) -> None:
    # 1. Static NFSv4.2 PV & PVC on amd11 (/opt/nfs/backups)
    pvs = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "PersistentVolume"
        and (d.get("metadata") or {}).get("name") == "fleet-backups-nfs-pv"
    ]
    assert len(pvs) == 1, "Expected PersistentVolume/fleet-backups-nfs-pv"
    pv_spec = pvs[0]["spec"]
    assert pv_spec.get("persistentVolumeReclaimPolicy") == "Retain"
    assert pv_spec.get("storageClassName") == "nfs-storage"
    assert "nfsvers=4.2" in (pv_spec.get("mountOptions") or [])
    assert (pv_spec.get("nfs") or {}).get("server") == "10.0.0.10"
    assert (pv_spec.get("nfs") or {}).get("path") == "/opt/nfs/backups"

    pvcs = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "PersistentVolumeClaim"
        and (d.get("metadata") or {}).get("name") == "fleet-backups-nfs-pvc"
    ]
    assert len(pvcs) == 1, "Expected PersistentVolumeClaim/fleet-backups-nfs-pvc"
    assert (pvcs[0].get("metadata") or {}).get("namespace") == "system"

    # 2. CronJob/nightly-fleet-backup uses NFS PVC, pg-dump & mongo-dump initContainers, excludes caches/logs, uploads OCI PAR
    backup_cj = next(
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "CronJob"
        and (d.get("metadata") or {}).get("name") == "nightly-fleet-backup"
    )
    b_pod = backup_cj["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    b_vols = {v.get("name"): v for v in (b_pod.get("volumes") or [])}
    backups_vol = b_vols.get("host-backups") or b_vols.get("fleet-backups") or {}
    assert (backups_vol.get("persistentVolumeClaim") or {}).get("claimName") == "fleet-backups-nfs-pvc", (
        f"nightly-fleet-backup must mount fleet-backups-nfs-pvc, got {backups_vol!r}"
    )
    assert "hostPath" not in backups_vol, "nightly-fleet-backup must not write backups to arm10 hostPath"

    init_map = {c.get("name"): c for c in (b_pod.get("initContainers") or [])}
    assert init_map.get("pg-dump", {}).get("image") == "docker.io/pgvector/pgvector:pg18"
    assert init_map.get("mongo-dump", {}).get("image") == "percona/percona-server-mongodb:8.0.26-11"

    b_c = b_pod["containers"][0]
    assert b_c.get("image") == "docker.io/alpine/k8s:1.31.0"
    b_mounts = {m.get("mountPath"): m for m in (b_c.get("volumeMounts") or [])}
    for required_src in (
        "/backup-src/vaultwarden",
        "/backup-src/memos",
        "/backup-src/anythingllm",
        "/backup-src/weaviate",
        "/backup-src/openviking",
        "/backup-src/forgejo",
        "/backup-src/stalwart",
        "/backup-src/snappymail",
        "/backup-src/collab-mcp",
    ):
        assert required_src in b_mounts and b_mounts[required_src].get("readOnly") is True, (
            f"Missing readOnly mount {required_src} on nightly-fleet-backup"
        )

    b_cmd = " ".join(b_c.get("command") or []) + " " + " ".join(b_c.get("args") or [])
    for token in (
        "anythingllm/vector-cache",
        "anythingllm/models",
        "stalwart/logs",
        "collab-mcp",
        "OCI_BACKUP_PAR_URL",
    ):
        assert token in b_cmd, f"nightly-fleet-backup command missing {token!r}"

    # Retained Secret/fleet-backup-secret renders only when enabled
    default_backup_secs = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "Secret"
        and (d.get("metadata") or {}).get("name") == "fleet-backup-secret"
    ]
    assert not default_backup_secs
    proc = subprocess.run(
        [
            "helm",
            "template",
            "test",
            str(CHARTS_DIR / "vinhthang-fleet"),
            "--set", "nightlyBackup.createSecret=true",
            "--set", "nightlyBackup.ociParUrl=https://example.invalid/p/tok/n/ns/b/bk/o/",
            "--set", "nightlyBackup.mongodbBackupUser=backup",
            "--set", "nightlyBackup.mongodbBackupPassword=test-pw",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    rendered = [d for d in yaml.safe_load_all(proc.stdout) if isinstance(d, dict)]
    matched_sec = [
        d for d in rendered
        if d.get("kind") == "Secret"
        and (d.get("metadata") or {}).get("name") == "fleet-backup-secret"
    ]
    assert len(matched_sec) == 1
    assert (matched_sec[0].get("metadata") or {}).get("namespace") == "system"
    assert ((matched_sec[0].get("metadata") or {}).get("annotations") or {}).get("helm.sh/resource-policy") == "keep"

    # 3. Bounded emptyDir.sizeLimit across key workloads
    expected_emptydirs = [
        ("Deployment", "ai-incident-commander", "agy-runtime"),
        ("Deployment", "rex-webui", "tmp"),
        ("CronJob", "daily-ai-briefing", "briefing-work"),
        ("CronJob", "nightly-fleet-backup", "backup-work"),
    ]
    for kind, name, vol_name in expected_emptydirs:
        doc = next(
            d for d in vinhthang_fleet_default_docs
            if d.get("kind") == kind and (d.get("metadata") or {}).get("name") == name
        )
        pod_spec = _iter_pod_specs(doc)[0]
        vols = {v.get("name"): v for v in (pod_spec.get("volumes") or [])}
        ed = (vols.get(vol_name) or {}).get("emptyDir")
        assert isinstance(ed, dict) and ed.get("sizeLimit"), (
            f"{kind}/{name} volume {vol_name!r} must set emptyDir.sizeLimit, got {vols.get(vol_name)!r}"
        )

    # 4. vmagent remoteWrite urlRelabelConfig drops high-cardinality apiserver/etcd buckets
    rw_cms = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "ConfigMap"
        and ((d.get("metadata") or {}).get("name") or "").endswith("victoria-metrics-agent-rw")
    ]
    assert len(rw_cms) == 1, "Expected victoria-metrics-agent-rw ConfigMap"
    rw_yaml = "\n".join((rw_cms[0].get("data") or {}).values())
    assert "apiserver_request_.*" in rw_yaml and "etcd_request_duration_seconds" in rw_yaml and "action: drop" in rw_yaml

    # 5. ConfigMap/coredns-custom in kube-system silences CoreDNS import warnings
    cdns_cms = [
        d for d in vinhthang_fleet_default_docs
        if d.get("kind") == "ConfigMap"
        and (d.get("metadata") or {}).get("name") == "coredns-custom"
        and (d.get("metadata") or {}).get("namespace") == "kube-system"
    ]
    assert len(cdns_cms) == 1, "Expected ConfigMap/coredns-custom in kube-system"
    cdns_data = cdns_cms[0].get("data") or {}
    assert "default.override" in cdns_data and "default.server" in cdns_data
