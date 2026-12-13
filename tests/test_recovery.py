from contextlib import closing, contextmanager
import hashlib
import json
import sqlite3
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from tus import access
from tus.app import create_app
from tus.recovery import backup_home, restore


@contextmanager
def offline(run):
    run.owner.__exit__(None, None, None)
    try:
        yield run.home
    finally:
        run.owner.__enter__()


def test_isolated_restore(run, tmp_path, source, passphrase):
    run.start()
    recovery = access.sys.stdout.getvalue().split()[-1]
    old_code = run.owner.post("/api/enroll", json={
        "role": "owner", "device": "old", "passphrase": passphrase, "scope": [],
    }).json()["code"]
    with pytest.raises(BlockingIOError):
        backup_home(run.home, tmp_path / "busy")
    with offline(run) as home:
        saved = backup_home(home, tmp_path / "backup")
    assert run.owner.get("/api/desk").json()["last_verified_backup"]
    assert "last_verified_backup" not in run.operator.get("/api/desk").json()
    (source / "Performance-Media_v4/01.mp4").unlink()
    (source / "Performance-Media_v4/02.mp4").write_bytes(b"changed")
    fresh = tmp_path / "fresh"
    report = restore(saved, fresh)
    assert "01" in report["missing"] and "02" in report["changed"]
    assert report["dispatch_blocked"] and report["dependent_work"]["CL01"]
    assert report["interrupted"] == [run.read()["attempts"][0]["id"]]
    with pytest.raises(FileExistsError):
        restore(saved, fresh)
    for old in (run.owner, run.operator):
        with TestClient(create_app(fresh), base_url=str(old.base_url), headers=old.headers,
                        cookies=old.cookies) as stale:
            assert stale.get("/api/session").status_code == 401
            assert stale.post("/api/pair", json={"code": old_code}).status_code == 403
    with pytest.raises(access.RecoveryRequired):
        access.issue_pair(fresh)
    with pytest.raises(access.RecoveryRequired):
        access.issue_pair(fresh, recovery="invalid")
    with pytest.raises(access.RecoveryRequired):
        access.issue_pair(fresh, recovery=recovery)
    code = access.issue_pair(fresh, recovery=recovery, old_host_isolated=True)
    rotated = access.sys.stdout.getvalue().split()[-1]
    assert rotated != recovery
    with pytest.raises(access.RecoveryRequired):
        access.issue_pair(fresh, recovery=recovery)
    new_phrase = "test recovered confirmation"
    access.set_passphrase(fresh, rotated, new_phrase)
    origin = run.owner.headers["Origin"]
    with TestClient(create_app(fresh), base_url=origin, headers={"Origin": origin}) as client:
        paired = client.post("/api/pair", json={"code": code})
        client.headers["X-TUS-Proof"] = paired.json()["proof"]
        client.headers["X-TUS-CSRF"] = client.get("/api/session").json()["csrf"]
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(run, "owner", client)
            assert run.send("dispatch.resume").status_code == 409
            challenge = client.post("/api/enroll", json={
                "role": "operator", "device": "replacement", "passphrase": new_phrase, "scope": ["C1"],
            }).json()["code"]
            replacement = TestClient(client.app, base_url=origin, headers={"Origin": origin})
            result = replacement.post("/api/pair", json={"code": challenge})
            replacement.headers["X-TUS-Proof"] = result.json()["proof"]
            replacement.headers["X-TUS-CSRF"] = replacement.get("/api/session").json()["csrf"]
            patch.setattr(run, "operator", replacement)
            assert run.send("attempt.intent").status_code == 409
            assert run.send("attempt.reconcile", evidence="confirmed termination").is_success
            assert run.send("dispatch.resume").is_success
            assert run.send("attempt.intent").is_success


@pytest.mark.parametrize("damage", ["missing", "changed", "database", "manifest", "link", "relationship"])
def test_reject_damage(run, tmp_path, damage):
    run.start()
    with offline(run) as home:
        saved = backup_home(home, tmp_path / "backup")
    item = next((saved / "evidence").iterdir())
    if damage == "missing":
        item.unlink()
    elif damage == "changed":
        item.write_bytes(b"?" * item.stat().st_size)
    elif damage == "database":
        (saved / "tus.sqlite3").write_bytes(b"broken")
    elif damage == "relationship":
        database = saved / "tus.sqlite3"
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("UPDATE attempt SET device='gone'")
        path = saved / "manifest.json"
        manifest = json.loads(path.read_text())
        manifest["sha256"] = hashlib.sha256(database.read_bytes()).hexdigest()
        path.write_text(json.dumps(manifest))
    elif damage == "manifest":
        (saved / "manifest.json").write_text("{}")
    else:
        item.unlink()
        item.symlink_to(run.home / "evidence" / item.name)
    fresh = tmp_path / "fresh"
    with pytest.raises(ValueError):
        restore(saved, fresh)
    assert not fresh.exists()


def test_preserves_decision_and_excludes_credentials(ready, tmp_path):
    assert ready.send("decision.accept").is_success
    saved = tmp_path / "backup"
    fresh = tmp_path / "fresh"
    with offline(ready) as home, closing(sqlite3.connect(home / "tus.sqlite3")) as original:
        def cli(*args):
            return subprocess.check_output([sys.executable, "-m", "tus", "--home", *args], text=True)
        assert "Verified backup" in cli(home, "backup", saved)
        assert json.loads(cli(fresh, "restore", saved))["interrupted"] == []
        bundle = (saved / "tus.sqlite3").read_bytes()
        proof, verifier = original.execute("SELECT recovery_digest,verifier FROM owner").fetchone()
        assert proof.encode() not in bundle and verifier not in bundle
        for digest, in original.execute("SELECT session_digest FROM device"):
            assert digest.encode() not in bundle
        with closing(sqlite3.connect(fresh / "tus.sqlite3")) as recovered:
            for table in ("receipt", "history", "decision", "evidence"):
                query = f"SELECT * FROM {table} ORDER BY request_id"
                assert recovered.execute(query).fetchall() == original.execute(query).fetchall()
        with pytest.raises(ValueError):
            access.issue_pair(saved, recovery=access.sys.stdout.getvalue().split()[-1])


def test_missing_attachment_row_blocks_backup(run, tmp_path):
    run.start()
    with offline(run) as home:
        with access.access_db(home) as db:
            db.execute("DELETE FROM evidence")
        with pytest.raises(ValueError):
            backup_home(home, tmp_path / "incomplete")
    assert not (tmp_path / "incomplete").exists()
    assert run.owner.get("/api/desk").json()["last_verified_backup"] is None


def test_private_paths_and_reuse(run, tmp_path):
    with offline(run) as home:
        (tmp_path / "alias").symlink_to(tmp_path)
        for dest in (home / "save", tmp_path / "alias" / "save", tmp_path / "Dropbox" / "save"):
            with pytest.raises(ValueError):
                backup_home(home, dest)
        saved = backup_home(home, tmp_path / "saved")
        with pytest.raises(FileExistsError):
            backup_home(home, saved)
        with pytest.raises(ValueError):
            restore(saved, saved / "copy")


def test_backup_in_desk(page, run, tmp_path, request):
    from playwright.sync_api import expect

    with offline(run) as home:
        backup_home(home, tmp_path / "saved")
    label = request.getfixturevalue("work_page").locator("#limits")
    expect(label).to_contain_text("Last verified backup")
    expect(label).not_to_contain_text("unavailable")


def test_missing_index_identifies_operator_work(run, tmp_path, source):
    with offline(run) as home:
        saved = backup_home(home, tmp_path / "saved")
    (source / "README.md").unlink()
    report = restore(saved, tmp_path / "fresh")
    assert report["missing"] == ["index"]
    work = report["dependent_work"]["CL01"]
    assert work["operator_work/Codex/Operated LTX and prepared the camera clips for editorial."] == "missing"


@pytest.mark.parametrize("missing", ["Perry-Performance-Review_v1.md", "Performance-Media_v4/07A.mp4"])
def test_affected_recommendation_separate_from_credit(tmp_path, source, paired_client, missing):
    from tus.cl01 import import_cl01

    (source / "Perry-Performance-Review_v1.md").write_text("By `/root/perry_nance`\nStart with Cast 1, A.\n")
    home = tmp_path / "home"
    import_cl01(home, source)
    with paired_client(home):
        pass
    saved = backup_home(home, tmp_path / "saved")
    (source / missing).unlink()
    work = restore(saved, tmp_path / "fresh")["dependent_work"]["CL01"]
    assert work["recommendation/Perry Nance/Cast 1 A"] == "missing"
    if missing.endswith(".md"):
        assert work["Perry-Performance-Review"] == "missing"
    else:
        assert "Perry-Performance-Review" not in work
        assert work["38"] == "missing"
