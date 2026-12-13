import os
import stat
import subprocess
import sys
from contextlib import closing
from io import StringIO
from types import SimpleNamespace

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from tus import access
from tus.access import issue_pair
from tus.app import create_app
from tus.db import connect, home_lock, migrate


ORIGIN = "http://127.0.0.1:8765"


class Terminal(StringIO):
    def isatty(self):
        return True


@pytest.fixture
def pair_terminal(monkeypatch):
    terminal = Terminal()
    monkeypatch.setattr(access, "sys", SimpleNamespace(stdin=terminal, stdout=terminal))
    return terminal


@pytest.mark.usefixtures("pair_terminal")
def test_pair_once(tmp_path):
    origin = "http://127.0.0.1:8765"
    c = TestClient(create_app(tmp_path), base_url=origin)
    assert c.get("/api/session").status_code == 401
    body = {"code": issue_pair(tmp_path)}

    def pair(site):
        return c.post("/api/pair", json=body, headers={"Origin": site})

    assert pair("https://example.invalid").status_code == 403
    paired = pair(origin)
    assert paired.status_code == 200
    for path in ("/api/session", "/api/desk", "/api/commissions/CL01", "/api/evidence/07A"):
        assert c.get(path).status_code == 401
        assert c.get(path, headers={"X-TUS-Proof": "wrong"}).status_code == 401
    proof = paired.json()["proof"]
    assert len(proof) == 43 and proof != c.cookies["tus_session"]
    with closing(connect(tmp_path)) as db:
        assert proof not in "\n".join(db.iterdump())
    c.headers["X-TUS-Proof"] = proof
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


@pytest.mark.usefixtures("pair_terminal")
def test_pair_expires(tmp_path, monkeypatch):
    now = 10_000
    monkeypatch.setattr(access, "_now", lambda: now)
    client = TestClient(create_app(tmp_path), base_url=ORIGIN)
    code = issue_pair(tmp_path)
    now += 301
    assert client.post(
        "/api/pair", json={"code": code}, headers={"Origin": ORIGIN}
    ).status_code == 403


def test_recovery_replaces_browser(tmp_path, pair_terminal):
    code = issue_pair(tmp_path)
    transcript = pair_terminal.getvalue()
    recovery = transcript.split()[-1]
    app = create_app(tmp_path)
    old = TestClient(app, base_url=ORIGIN)
    new = TestClient(app, base_url=ORIGIN)
    headers = {"Origin": ORIGIN}
    result = old.post("/api/pair", json={"code": code}, headers=headers)
    assert result.status_code == 200
    cookie = result.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    old.headers["X-TUS-Proof"] = result.json()["proof"]
    original = old.get("/api/session").json()
    assert set(original) == {"actor", "role", "device", "csrf", "allowed_actions", "scope", "version"}

    for proof in (None, "incorrect"):
        with pytest.raises(access.RecoveryRequired):
            issue_pair(tmp_path, recovery=proof)
    replacement = issue_pair(tmp_path, recovery=recovery)
    assert pair_terminal.getvalue() == transcript
    assert old.get("/api/session").status_code == 200
    paired = new.post("/api/pair", json={"code": replacement}, headers=headers)
    assert paired.status_code == 200
    assert new.get("/api/session", headers={"X-TUS-Proof": result.json()["proof"]}).status_code == 401
    new.headers["X-TUS-Proof"] = paired.json()["proof"]
    assert new.get("/api/session").json()["device"] != original["device"]
    assert old.get("/api/session").status_code == 401


@pytest.mark.usefixtures("pair_terminal")
def test_host_origin_csrf_and_unknown_action(tmp_path):
    app = create_app(tmp_path)

    @app.post("/test-write")
    def write(request: Request):
        return {"role": access.require(request, "read", "session").role}

    @app.get("/test-unknown")
    def unknown(request: Request):
        return {"role": access.require(request, "unknown", "test").role}

    client = TestClient(app, base_url=ORIGIN)
    code = issue_pair(tmp_path)
    assert client.post("/api/pair", json={"code": code}, headers={
        "Host": "example.invalid", "Origin": ORIGIN,
    }).status_code == 403
    assert client.post("/api/pair", json={"code": code}).status_code == 403
    paired = client.post("/api/pair", json={"code": code}, headers={"Origin": ORIGIN})
    assert paired.status_code == 200
    client.headers["X-TUS-Proof"] = paired.json()["proof"]
    csrf = client.get("/api/session").json()["csrf"]
    assert client.post("/test-write", headers={"Origin": ORIGIN}).status_code == 403
    assert client.post(
        "/test-write", headers={"Origin": ORIGIN, "X-TUS-CSRF": csrf}
    ).status_code == 200
    assert client.get("/test-unknown").status_code == 403


@pytest.mark.usefixtures("pair_terminal")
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


def test_default_bootstrap_reveals_working_recovery_at_terminal(tmp_path, pair_terminal):
    code = issue_pair(tmp_path)
    output = pair_terminal.getvalue().splitlines()
    assert len(output) == 1
    assert output[0].startswith("Recovery secret (retain offline): ")
    recovery = output[0].split()[-1]
    assert recovery != code
    client = TestClient(create_app(tmp_path), base_url=ORIGIN)
    assert client.post("/api/pair", headers={"Origin": ORIGIN}, json={"code": code}).status_code == 200
    assert issue_pair(tmp_path, recovery=recovery) != code
    assert pair_terminal.getvalue().splitlines() == output


def test_bootstrap_rejects_nonterminal_without_persisting_owner(tmp_path, monkeypatch):
    redirected = StringIO()
    monkeypatch.setattr(access, "sys", SimpleNamespace(stdin=redirected, stdout=redirected))
    with pytest.raises(ValueError, match="terminal"):
        issue_pair(tmp_path)
    assert not redirected.getvalue()
    with closing(connect(tmp_path)) as db:
        assert not db.execute("SELECT 1 FROM owner").fetchone()
        assert not db.execute("SELECT 1 FROM pair_challenge").fetchone()


def test_failed_recovery_display_rolls_back_bootstrap(tmp_path, monkeypatch):
    class UnwritableTerminal(Terminal):
        def write(self, value):
            raise OSError("output disconnected")

    monkeypatch.setattr(access, "sys", SimpleNamespace(stdin=Terminal(), stdout=UnwritableTerminal()))
    with pytest.raises(ValueError, match="display the recovery secret"):
        issue_pair(tmp_path)
    with closing(connect(tmp_path)) as db:
        assert not db.execute("SELECT 1 FROM owner").fetchone()
        assert not db.execute("SELECT 1 FROM pair_challenge").fetchone()


def test_sync_home_rejected_before_creation(tmp_path):
    sync = tmp_path / "Library" / "CloudStorage" / "provider"
    sync.mkdir(parents=True)
    home = sync / "private"
    with pytest.raises(ValueError):
        connect(home)
    assert not home.exists()


def test_audit_does_not_record_invalid_payload(tmp_path, pair_terminal):
    client = TestClient(create_app(tmp_path), base_url=ORIGIN)
    code = issue_pair(tmp_path)
    data = "synthetic-private-payload"
    assert client.post(
        "/api/pair", headers={"Origin": ORIGIN}, json={"code": data}
    ).status_code == 403
    assert client.post(
        "/api/pair", headers={"Origin": ORIGIN}, json={"code": code}
    ).status_code == 200
    cookie = client.cookies["tus_session"]
    recovery = pair_terminal.getvalue().split()[-1]
    with closing(connect(tmp_path)) as db:
        assert {"granted", "denied"} == {
            row["outcome"] for row in db.execute("SELECT outcome FROM audit")
        }
        dump = "\n".join(db.iterdump())
        assert all(secret not in dump for secret in (code, cookie, data, recovery))
