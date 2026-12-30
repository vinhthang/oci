"""Unit and integration tests for dual-edge Hugo blog sync daemon and gce10 receiver."""

from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import sys
import tarfile
import threading
import urllib.error
import urllib.request
from http.server import HTTPServer
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from conftest import REPO_ROOT

DAEMON_PATH = REPO_ROOT / "scripts" / "blog_sync_daemon.py"
RECEIVER_SCRIPT = REPO_ROOT / "scripts" / "receive_blog_site.sh"


def _load_daemon() -> ModuleType:
    assert DAEMON_PATH.is_file(), f"Missing {DAEMON_PATH}"
    spec = importlib.util.spec_from_file_location("blog_sync_daemon_under_test", DAEMON_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _make_tar_gz(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, content in files.items():
            info = tarfile.TarInfo(name=name)
            info.size = len(content)
            tf.addfile(info, io.BytesIO(content))
    return buf.getvalue()


def test_sync_and_build_runs_clean_hugo_and_mirrors_to_gce10(tmp_path: Path) -> None:
    mod = _load_daemon()
    repo_dir = tmp_path / "repo"
    hugo_dir = tmp_path / "hugo"
    (repo_dir / "blog" / "content" / "posts").mkdir(parents=True)
    (repo_dir / "blog" / "layouts").mkdir(parents=True)
    (repo_dir / "blog" / "static").mkdir(parents=True)
    (repo_dir / "blog" / "hugo.toml").write_text('title = "test"\n', encoding="utf-8")
    (hugo_dir / "public").mkdir(parents=True)
    (hugo_dir / "public" / "index.html").write_text("<html>ok</html>", encoding="utf-8")
    lock_file = hugo_dir / ".hugo_build.lock"
    lock_file.write_text("stale", encoding="utf-8")

    commands: list[list[str]] = []
    mirror_calls: list[tuple[Path, Any]] = []

    class _Proc:
        def __init__(self, rc: int = 0, stdout: str = "", stderr: str = "") -> None:
            self.returncode = rc
            self.stdout = stdout
            self.stderr = stderr

    def fake_run(cmd: list[str], **kwargs: Any) -> _Proc:
        commands.append(cmd)
        return _Proc(0, "Built in 12 ms\n", "")

    def fake_mirror(public_dir: Path, cfg: Any) -> None:
        mirror_calls.append((public_dir, cfg))

    cfg = mod.SyncConfig(
        repo_dir=repo_dir,
        hugo_dir=hugo_dir,
        mirror_ssh_target="oracle@10.10.0.4",
        mirror_ssh_key=tmp_path / "id_ed25519_blog_sync",
    )
    ok, msg = mod.sync_and_build(cfg, run_cmd=fake_run, mirror_fn=fake_mirror)

    assert ok is True, f"Expected sync_and_build success, got: {msg}"
    assert not lock_file.exists(), "Stale .hugo_build.lock must be removed before building"
    assert (hugo_dir / "hugo.toml").read_text(encoding="utf-8") == 'title = "test"\n'

    # Must disable reflog bloat, fetch/reset origin/main, rsync --delete subdirs, and build cleanly
    assert ["git", "-C", str(repo_dir), "config", "core.logAllRefUpdates", "false"] in commands
    assert ["git", "-C", str(repo_dir), "fetch", "origin", "main"] in commands
    assert ["git", "-C", str(repo_dir), "reset", "--hard", "origin/main"] in commands
    rsync_cmds = [c for c in commands if c and c[0] == "rsync"]
    assert len(rsync_cmds) == 3 and all("--delete" in c for c in rsync_cmds)
    assert ["hugo", "--minify", "--cleanDestinationDir"] in commands
    assert len(mirror_calls) == 1 and mirror_calls[0][0] == hugo_dir / "public"


def test_sync_and_build_aborts_mirror_on_hugo_error_and_fails_on_mirror_error(
    tmp_path: Path,
) -> None:
    mod = _load_daemon()
    repo_dir = tmp_path / "repo"
    hugo_dir = tmp_path / "hugo"
    (repo_dir / "blog" / "content").mkdir(parents=True)
    (repo_dir / "blog" / "hugo.toml").write_text('title = "test"\n', encoding="utf-8")
    hugo_dir.mkdir(parents=True)

    class _Proc:
        def __init__(self, rc: int = 0, stderr: str = "") -> None:
            self.returncode = rc
            self.stdout = ""
            self.stderr = stderr

    mirrored = False

    def fail_hugo(cmd: list[str], **kwargs: Any) -> _Proc:
        if cmd[0] == "hugo":
            return _Proc(1, "template syntax error")
        return _Proc(0)

    def track_mirror(public_dir: Path, cfg: Any) -> None:
        nonlocal mirrored
        mirrored = True

    cfg = mod.SyncConfig(repo_dir=repo_dir, hugo_dir=hugo_dir, mirror_ssh_target="oracle@10.10.0.4")
    ok, msg = mod.sync_and_build(cfg, run_cmd=fail_hugo, mirror_fn=track_mirror)
    assert ok is False and "template syntax error" in msg
    assert mirrored is False, "Must never mirror to gce10 when Hugo build fails"

    def fail_mirror(public_dir: Path, cfg: Any) -> None:
        raise RuntimeError("ssh mirror to oracle@10.10.0.4 failed: timeout")

    ok2, msg2 = mod.sync_and_build(cfg, run_cmd=lambda cmd, **kw: _Proc(0), mirror_fn=fail_mirror)
    assert ok2 is False and "10.10.0.4" in msg2


def test_build_mirror_ssh_cmd_enforces_strict_host_key_and_batch_mode(tmp_path: Path) -> None:
    mod = _load_daemon()
    key_path = tmp_path / "id_ed25519_blog_sync"
    cfg = mod.SyncConfig(
        repo_dir=tmp_path / "repo",
        hugo_dir=tmp_path / "hugo",
        mirror_ssh_target="oracle@10.10.0.4",
        mirror_ssh_key=key_path,
    )
    cmd = mod.build_mirror_ssh_cmd(cfg)
    assert cmd[0] == "ssh"
    assert "BatchMode=yes" in cmd
    assert "StrictHostKeyChecking=yes" in cmd
    assert str(key_path) in cmd
    assert cmd[-1] == "oracle@10.10.0.4"


def test_daemon_http_handler_get_and_post() -> None:
    mod = _load_daemon()
    state = {"ok": True, "msg": "Built and mirrored"}
    handler_cls = mod.create_sync_handler(lambda: (state["ok"], state["msg"]))
    server = HTTPServer(("127.0.0.1", 0), handler_cls)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"
        with urllib.request.urlopen(f"{base}/") as resp:
            assert resp.status == 200
            assert json.loads(resp.read())["status"] == "ready"

        req = urllib.request.Request(f"{base}/", method="POST")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            assert json.loads(resp.read())["status"] == "success"

        state["ok"] = False
        state["msg"] = "mirror failed"
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(urllib.request.Request(f"{base}/", method="POST"))
        assert exc.value.code == 500
    finally:
        server.shutdown()
        server.server_close()


def test_receive_blog_public_script_atomic_swap_delete_and_fail_closed(tmp_path: Path) -> None:
    assert RECEIVER_SCRIPT.is_file(), f"Missing {RECEIVER_SCRIPT}"
    public_dir = tmp_path / "public"
    public_dir.mkdir()
    (public_dir / "index.html").write_text("<html>old</html>", encoding="utf-8")
    (public_dir / "stale-post.html").write_text("<html>stale</html>", encoding="utf-8")

    env = {"PATH": "/usr/bin:/bin:/opt/homebrew/bin", "BLOG_BASE_DIR": str(tmp_path)}

    # 1. Valid archive swaps cleanly and deletes stale files
    good_tar = _make_tar_gz(
        {
            "index.html": b"<html>new</html>",
            "images/diagrams/t3-rex.svg": b"<svg></svg>",
        }
    )
    proc = subprocess.run(
        ["bash", str(RECEIVER_SCRIPT)],
        input=good_tar,
        env=env,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, f"Valid receive failed: {proc.stderr.decode()}"
    assert (public_dir / "index.html").read_text(encoding="utf-8") == "<html>new</html>"
    assert (public_dir / "images" / "diagrams" / "t3-rex.svg").is_file()
    assert not (public_dir / "stale-post.html").exists(), "Stale files must be deleted by rsync --delete"
    assert not list(tmp_path.glob(".public-stage.*")), "Staging dir must be cleaned up"

    # 2. Broken archive missing index.html must fail closed and keep existing public/ intact
    bad_tar = _make_tar_gz({"only-partial.txt": b"incomplete"})
    bad_proc = subprocess.run(
        ["bash", str(RECEIVER_SCRIPT)],
        input=bad_tar,
        env=env,
        capture_output=True,
        check=False,
    )
    assert bad_proc.returncode != 0, "Archive missing index.html must fail closed"
    assert (public_dir / "index.html").read_text(encoding="utf-8") == "<html>new</html>"
    assert not list(tmp_path.glob(".public-stage.*")), "Staging dir must be cleaned up on error"
