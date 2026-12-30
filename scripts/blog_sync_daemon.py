#!/usr/bin/env python3
"""Dual-edge Hugo blog GitOps rebuild & WireGuard mirror daemon (amd10 -> gce10).

Triggered by the in-cluster gitops-webhook on arm10 (POST http://10.0.0.235:8999/).
Runs strictly on Python 3 stdlib alongside git, rsync, hugo, tar, and ssh.
"""

from __future__ import annotations

import http.server
import json
import os
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

DEFAULT_PORT = 8999
DEFAULT_REPO_DIR = Path("/opt/hugo-blog/repo")
DEFAULT_HUGO_DIR = Path("/opt/hugo-blog")
DEFAULT_MIRROR_SSH_TARGET = "oracle@10.10.0.4"
DEFAULT_MIRROR_SSH_KEY = Path.home() / ".ssh" / "id_ed25519_blog_sync"
DEFAULT_MIRROR_SSH_TIMEOUT = 45
BLOG_SUBDIRS = ("content", "layouts", "static")

BUILD_LOCK = threading.Lock()


@dataclass(frozen=True)
class SyncConfig:
    repo_dir: Path = DEFAULT_REPO_DIR
    hugo_dir: Path = DEFAULT_HUGO_DIR
    mirror_ssh_target: str = DEFAULT_MIRROR_SSH_TARGET
    mirror_ssh_key: Path = DEFAULT_MIRROR_SSH_KEY
    mirror_ssh_timeout: int = DEFAULT_MIRROR_SSH_TIMEOUT


def load_config_from_env() -> SyncConfig:
    return SyncConfig(
        repo_dir=Path(os.environ.get("REPO_DIR", str(DEFAULT_REPO_DIR))),
        hugo_dir=Path(os.environ.get("HUGO_DIR", str(DEFAULT_HUGO_DIR))),
        mirror_ssh_target=os.environ.get("MIRROR_SSH_TARGET", DEFAULT_MIRROR_SSH_TARGET).strip(),
        mirror_ssh_key=Path(os.environ.get("MIRROR_SSH_KEY", str(DEFAULT_MIRROR_SSH_KEY))),
        mirror_ssh_timeout=int(
            os.environ.get("MIRROR_SSH_TIMEOUT", str(DEFAULT_MIRROR_SSH_TIMEOUT))
        ),
    )


def _default_run_cmd(
    cmd: list[str], *, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd is not None else None,
        capture_output=True,
        text=True,
        check=False,
    )


def build_mirror_ssh_cmd(cfg: SyncConfig) -> list[str]:
    """Build strict, non-interactive WireGuard SSH command to the pinned gce10 receiver."""
    return [
        "ssh",
        "-i",
        str(cfg.mirror_ssh_key),
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ConnectTimeout=10",
        "-o",
        "ServerAliveInterval=10",
        "-o",
        "ServerAliveCountMax=3",
        cfg.mirror_ssh_target,
    ]


def mirror_public_to_edge(public_dir: Path, cfg: SyncConfig) -> None:
    """Stream built Hugo public/ tarball over WireGuard SSH to gce10's command-restricted receiver."""
    if not cfg.mirror_ssh_target:
        return
    if not (public_dir / "index.html").is_file():
        raise RuntimeError(f"Refusing to mirror {public_dir}: missing index.html")

    tar_cmd = ["tar", "-czf", "-", "-C", str(public_dir), "."]
    ssh_cmd = build_mirror_ssh_cmd(cfg)

    tar_proc = subprocess.Popen(tar_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert tar_proc.stdout is not None
    ssh_proc = subprocess.Popen(
        ssh_cmd,
        stdin=tar_proc.stdout,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    tar_proc.stdout.close()

    try:
        _, ssh_stderr_bytes = ssh_proc.communicate(timeout=cfg.mirror_ssh_timeout)
        _, tar_stderr_bytes = tar_proc.communicate(timeout=cfg.mirror_ssh_timeout)
    except subprocess.TimeoutExpired as exc:
        ssh_proc.kill()
        tar_proc.kill()
        ssh_proc.communicate()
        tar_proc.communicate()
        raise RuntimeError(
            f"Mirror stream to {cfg.mirror_ssh_target} timed out after {cfg.mirror_ssh_timeout}s"
        ) from exc

    tar_err = tar_stderr_bytes.decode("utf-8", errors="replace").strip()
    ssh_err = ssh_stderr_bytes.decode("utf-8", errors="replace").strip()
    if tar_proc.returncode != 0:
        raise RuntimeError(f"tar archive failed ({tar_proc.returncode}): {tar_err}")
    if ssh_proc.returncode != 0:
        raise RuntimeError(
            f"SSH mirror to {cfg.mirror_ssh_target} failed ({ssh_proc.returncode}): {ssh_err}"
        )


def _run_checked(
    run_cmd: Callable[..., Any],
    cmd: list[str],
    *,
    cwd: Path | None = None,
    label: str,
) -> Any:
    proc = run_cmd(cmd, cwd=cwd) if cwd is not None else run_cmd(cmd)
    if proc.returncode != 0:
        err_text = (getattr(proc, "stderr", "") or getattr(proc, "stdout", "")).strip()
        raise RuntimeError(f"{label} failed ({proc.returncode}): {err_text}")
    return proc


def sync_and_build(
    cfg: SyncConfig,
    *,
    run_cmd: Callable[..., Any] | None = None,
    mirror_fn: Callable[[Path, SyncConfig], None] | None = None,
) -> tuple[bool, str]:
    """Fetch origin/main, sync blog sources, rebuild Hugo cleanly, and mirror to gce10."""
    runner = run_cmd or _default_run_cmd
    mirror = mirror_fn or mirror_public_to_edge

    with BUILD_LOCK:
        try:
            # Prevent .git/logs/HEAD reflog growth on repeated resets (ADR-0070).
            _run_checked(
                runner,
                ["git", "-C", str(cfg.repo_dir), "config", "core.logAllRefUpdates", "false"],
                label="git config",
            )
            _run_checked(
                runner,
                ["git", "-C", str(cfg.repo_dir), "fetch", "origin", "main"],
                label="git fetch",
            )
            _run_checked(
                runner,
                ["git", "-C", str(cfg.repo_dir), "reset", "--hard", "origin/main"],
                label="git reset",
            )

            cfg.hugo_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(cfg.repo_dir / "blog" / "hugo.toml", cfg.hugo_dir / "hugo.toml")

            for sub in BLOG_SUBDIRS:
                src_dir = cfg.repo_dir / "blog" / sub
                dst_dir = cfg.hugo_dir / sub
                if src_dir.is_dir():
                    dst_dir.mkdir(parents=True, exist_ok=True)
                    _run_checked(
                        runner,
                        ["rsync", "-a", "--delete", f"{src_dir}/", f"{dst_dir}/"],
                        label=f"rsync blog/{sub}",
                    )

            lock_file = cfg.hugo_dir / ".hugo_build.lock"
            if lock_file.exists():
                lock_file.unlink(missing_ok=True)

            _run_checked(
                runner,
                ["hugo", "--minify", "--cleanDestinationDir"],
                cwd=cfg.hugo_dir,
                label="hugo build",
            )

            if cfg.mirror_ssh_target:
                mirror(cfg.hugo_dir / "public", cfg)

            return True, "Build and dual-edge mirror successful"
        except Exception as exc:
            sys.stderr.write(f"Blog sync error: {exc}\n")
            return False, str(exc)


def create_sync_handler(
    trigger_fn: Callable[[], tuple[bool, str]],
) -> type[http.server.BaseHTTPRequestHandler]:
    class SyncHandler(http.server.BaseHTTPRequestHandler):
        def _send_json(self, code: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            self._send_json(
                200,
                {"status": "ready", "service": "Hugo Blog Dual-Edge Git Sync Daemon"},
            )

        def do_POST(self) -> None:
            ok, msg = trigger_fn()
            if ok:
                self._send_json(200, {"status": "success", "message": msg})
            else:
                self._send_json(500, {"status": "error", "message": msg})

        def log_message(self, format: str, *args: Any) -> None:
            sys.stderr.write(f"[{self.log_date_time_string()}] {format % args}\n")

    return SyncHandler


def main() -> None:
    port = int(os.environ.get("PORT", str(DEFAULT_PORT)))
    cfg = load_config_from_env()
    handler_cls = create_sync_handler(lambda: sync_and_build(cfg))
    server = http.server.HTTPServer(("0.0.0.0", port), handler_cls)
    sys.stderr.write(
        f"Hugo Blog Dual-Edge Sync Daemon listening on 0.0.0.0:{port} "
        f"(mirror={cfg.mirror_ssh_target or 'disabled'})...\n"
    )
    server.serve_forever()


if __name__ == "__main__":
    main()
