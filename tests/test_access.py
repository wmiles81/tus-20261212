import os
import stat
import subprocess
import sys
from contextlib import closing

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from tus import access
from tus.access import issue_pair
from tus.app import create_app
from tus.db import connect, home_lock, migrate


ORIGIN = "http://127.0.0.1:8765"


def test_pair_once(tmp_path):
    origin = "http://127.0.0.1:8765"
    c = TestClient(create_app(tmp_path), base_url=origin)
    assert c.get("/api/session").status_code == 401
    body = {"code": issue_pair(tmp_path)}

    def pair(site):
        return c.post("/api/pair", json=body, headers={"Origin": site})

    assert pair("https://example.invalid").status_code == 403
    assert pair(origin).status_code == 200
    assert c.get("/api/session").json()["role"] == "owner"
    assert pair(origin).status_code == 403


def test_unsafe_home(tmp_path):
    checkout = tmp_path / "repo"
    (checkout / ".git").mkdir(parents=True)
    unsafe = tmp_path / "alias"
    unsafe.symlink_to(checkout, target_is_directory=True)
    for parent in (checkout, unsafe):
        with pytest.raises(ValueError):
            connect(parent / "private")
    assert not (checkout / "private").exists()


def test_pair_expires(tmp_path, monkeypatch):
    now = 10_000
    monkeypatch.setattr(access, "_now", lambda: now)
    client = TestClient(create_app(tmp_path), base_url=ORIGIN)
    code = issue_pair(tmp_path)
    now += 301
    assert client.post(
        "/api/pair", json={"code": code}, headers={"Origin": ORIGIN}
    ).status_code == 403


def test_recovery_replaces_browser(tmp_path):
    secrets = []
    code = issue_pair(tmp_path, reveal_recovery=secrets.append)
    assert len(secrets) == 1
    app = create_app(tmp_path)
    old = TestClient(app, base_url=ORIGIN)
    new = TestClient(app, base_url=ORIGIN)
    headers = {"Origin": ORIGIN}
    result = old.post("/api/pair", json={"code": code}, headers=headers)
    assert result.status_code == 200
    cookie = result.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    original = old.get("/api/session").json()
    assert set(original) == {"actor", "role", "device", "csrf"}

    for proof in (None, "incorrect"):
        with pytest.raises(access.RecoveryRequired):
            issue_pair(tmp_path, recovery=proof)
    replacement = issue_pair(tmp_path, recovery=secrets[0], reveal_recovery=secrets.append)
    assert len(secrets) == 1
    assert old.get("/api/session").status_code == 200
    assert new.post("/api/pair", json={"code": replacement}, headers=headers).status_code == 200
    assert new.get("/api/session").json()["device"] != original["device"]
    assert old.get("/api/session").status_code == 401


def test_host_origin_csrf_and_unknown_action(tmp_path):
    app = create_app(tmp_path)

    @app.post("/test-write")
    def write(request: Request):
        return {"role": access.require(request, "read", "test").role}

    @app.get("/test-unknown")
    def unknown(request: Request):
        return {"role": access.require(request, "unknown", "test").role}

    client = TestClient(app, base_url=ORIGIN)
    code = issue_pair(tmp_path)
    assert client.post("/api/pair", json={"code": code}, headers={
        "Host": "example.invalid", "Origin": ORIGIN,
    }).status_code == 403
    assert client.post("/api/pair", json={"code": code}).status_code == 403
    assert client.post("/api/pair", json={"code": code}, headers={"Origin": ORIGIN}).status_code == 200
    csrf = client.get("/api/session").json()["csrf"]
    assert client.post("/test-write", headers={"Origin": ORIGIN}).status_code == 403
    assert client.post(
        "/test-write", headers={"Origin": ORIGIN, "X-TUS-CSRF": csrf}
    ).status_code == 200
    assert client.get("/test-unknown").status_code == 403


def test_private_home_and_exclusive_service_lock(tmp_path):
    home = tmp_path / "private"
    code = issue_pair(home)

    with closing(connect(home)) as db:
        migrate(db)
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert db.execute("PRAGMA user_version").fetchone()[0] >= 1
        assert code not in "\n".join(db.iterdump())

    assert stat.S_IMODE(home.stat().st_mode) == 0o700
    assert stat.S_IMODE((home / "tus.sqlite3").stat().st_mode) == 0o600
    with TestClient(create_app(home), base_url=ORIGIN):
        with pytest.raises(BlockingIOError), home_lock(home):
            pytest.fail("The running service already holds this home's lock.")
    with home_lock(home):
        pass


def test_rejects_worktree_and_unguarded_alias(tmp_path):
    checkout = tmp_path / "worktree"
    checkout.mkdir()
    (checkout / ".git").write_text("gitdir: elsewhere\n")
    ordinary = tmp_path / "ordinary"
    ordinary.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(ordinary, target_is_directory=True)
    for path in (checkout, alias):
        with pytest.raises(ValueError):
            connect(path / "private")
        assert not (path / "private").exists()


def test_cli_pair_requires_terminal(tmp_path):
    home = tmp_path / "private"
    result = subprocess.run(
        [sys.executable, "-m", "tus", "--home", os.fspath(home), "pair"],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False,
    )
    assert result.returncode != 0
    assert "terminal" in result.stderr
    assert not home.exists()


def test_sync_home_rejected_before_creation(tmp_path):
    sync = tmp_path / "Library" / "CloudStorage" / "provider"
    sync.mkdir(parents=True)
    home = sync / "private"
    with pytest.raises(ValueError):
        connect(home)
    assert not home.exists()


def test_audit_does_not_record_invalid_payload(tmp_path):
    client = TestClient(create_app(tmp_path), base_url=ORIGIN)
    code = issue_pair(tmp_path)
    data = "synthetic-private-payload"
    assert client.post(
        "/api/pair", headers={"Origin": ORIGIN}, json={"code": data}
    ).status_code == 422
    assert client.post(
        "/api/pair", headers={"Origin": ORIGIN}, json={"code": code}
    ).status_code == 200
    cookie = client.cookies["tus_session"]
    with closing(connect(tmp_path)) as db:
        assert {"granted", "denied"} == {
            row["outcome"] for row in db.execute("SELECT outcome FROM audit")
        }
        dump = "\n".join(db.iterdump())
        assert all(secret not in dump for secret in (code, cookie, data))
