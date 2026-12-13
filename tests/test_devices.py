from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from tus import access
from tus.app import create_app
from tus.recovery import backup_home, restore


def session(client):
    return client.get("/api/session").json()


def command(action, target):
    return dict(action=action, target=target, request_id=uuid4().hex, version=0, payload={})


@pytest.fixture
def pair(owner, passphrase, tmp_path, monkeypatch, brief):
    class Pair:
        now = access._now()
        home = owner.app.state.home

        def issue(self, machine="machine-phone", role="companion", scope=None):
            return owner.post("/api/enroll", json=dict(role=role, device="phone", machine=machine,
                              scope=scope or [], passphrase=passphrase))

        def redeem(self, code):
            client = TestClient(owner.app, base_url=str(owner.base_url), headers={"Origin": owner.headers["Origin"]})
            result = client.post("/api/pair", json={"code": code})
            if result.is_success:
                client.headers["X-TUS-Proof"] = result.json()["proof"]
                client.headers["X-TUS-CSRF"] = session(client)["csrf"]
            return result.status_code, client

        def expired(self, after_seconds):
            code = self.issue().json()["code"]
            self.now += after_seconds
            return self.redeem(code)[0]

        def redeem_twice(self):
            code = self.issue().json()["code"]
            status, self.phone = self.redeem(code)
            assert session(self.phone)["allowed_actions"] == ["read"]
            assert self.phone.get("/api/evidence/07A").is_success
            self.pending = self.issue().json()["code"]
            owner.__exit__(None, None, None)
            try:
                self.saved = backup_home(self.home, tmp_path / "saved")
            finally:
                owner.__enter__()
            return status, self.redeem(code)[0]

        def raise_own_limit(self):
            return self.phone.post("/api/enroll", json=dict(role="owner", device="phone", scope=[],
                                                            passphrase=passphrase)).status_code

        def send(self, action, target):
            body = command(action, target)
            assert owner.post("/api/commands", json=body).status_code == 403
            assert owner.post("/api/confirm", json=dict(command=body, passphrase=passphrase)).is_success
            first = owner.post("/api/commands", json=body)
            assert first.is_success, first.text
            assert owner.post("/api/commands", json=body).json() == first.json()
            assert owner.get("/api/receipts/" + body["request_id"]).json() == first.json()

        def revoke_during_submit(self):
            from tus import app
            mac = self.redeem(self.issue("machine-mac", "owner").json()["code"])[1]
            device = session(mac)["device"]
            submit = app.submit

            def race(home, principal, body):
                if principal.device == device:
                    self.send("device.revoke", device)
                return submit(home, principal, body)

            monkeypatch.setattr(app, "submit", race)
            result = mac.post("/api/commands", json=brief)
            with access.access_db(self.home) as db:
                assert not db.execute("SELECT 1 FROM commission").fetchone()
                assert not db.execute("SELECT 1 FROM receipt WHERE request_id=?", (brief["request_id"],)).fetchone()
                assert db.execute("SELECT 1 FROM audit WHERE request_id=? AND outcome='denied'",
                                  (brief["request_id"],)).fetchone()
            self.send("device.revoke", session(self.phone)["device"])
            return result.status_code

        def reopen_preview(self):
            return self.phone.get("/api/evidence/07A").status_code

        def restore_then_reuse(self):
            fresh = tmp_path / "fresh"
            restore(self.saved, fresh)
            with TestClient(create_app(fresh), base_url=str(owner.base_url), headers=self.phone.headers,
                            cookies=self.phone.cookies) as old:
                return (old.post("/api/pair", json={"code": self.pending}).status_code,
                        old.get("/api/session").status_code)

    p = Pair()
    monkeypatch.setattr(access, "_now", lambda: p.now)
    return p


def test_pair_lifecycle(pair):
    assert pair.expired(after_seconds=301) == 403
    assert pair.redeem_twice() == (200, 403)
    assert pair.raise_own_limit() == 403
    assert pair.revoke_during_submit() == 403
    assert pair.reopen_preview() == 403
    assert pair.restore_then_reuse() == (403, 401)


def test_machine_loss(pair, owner, tmp_path):
    first, second, pending = [pair.issue().json()["code"] for _ in range(3)]
    a, b = [pair.redeem(code)[1] for code in (first, second)]
    pair.send("device.revoke", session(a)["device"])
    assert b.get("/api/session").is_success
    pair.send("machine.lost", "machine-phone")
    assert b.get("/api/desk").status_code == 403
    assert pair.redeem(pending)[0] == pair.issue().status_code == 403
    assert owner.get("/api/devices").is_success
    owner.__exit__(None, None, None)
    try:
        restore(backup_home(pair.home, tmp_path / "saved"), tmp_path / "fresh")
    finally:
        owner.__enter__()


def test_file_and_intersection(pair, run, brief):
    run.start()
    with access.access_db(run.home) as db:
        key = db.execute("SELECT id FROM evidence LIMIT 1").fetchone()[0]
    assert run.owner.post("/api/commands", json={**brief, "target": "C2", "request_id": "other"}).is_success
    phone = pair.redeem(pair.issue(scope=["C2"]).json()["code"])[1]
    assert [r["id"] for r in phone.get("/api/desk").json()["commissions"]] == ["C2"]
    assert phone.get("/api/agents").json()["count"] == 0
    for path in ("directory", "evidence/07A", "commissions/C1", f"commissions/C1/evidence/{key}", "devices"):
        assert phone.get("/api/" + path).status_code == 403
    assert phone.post("/api/commands", json=run.command("dispatch.stop")).status_code == 403
    op = session(run.operator)["device"]
    pair.send("device.revoke", op)
    assert run.operator.get(f"/api/commissions/C1/evidence/{key}").status_code == 403
    assert run.read()["attempts"][0]["interrupted"]


def test_confirmation_and_no_revival(pair, owner, passphrase):
    a = pair.redeem(pair.issue().json()["code"])[1]
    target = session(a)["device"]
    revoke = command("device.revoke", target)
    confirm = dict(command=revoke, passphrase=passphrase)
    assert a.post("/api/confirm", json=confirm).status_code == 403
    assert owner.post("/api/confirm", json=confirm).is_success
    assert owner.post("/api/commands", json={**revoke, "version": 1}).status_code == 403
    assert owner.post("/api/commands", json=revoke).status_code == 403
    assert owner.post("/api/confirm", json=confirm).is_success
    pair.now += 60
    assert owner.post("/api/commands", json=revoke).status_code == 403
    assert owner.post("/api/confirm", json=confirm).is_success
    pair.send("machine.lost", "machine-phone")
    assert owner.post("/api/commands", json=revoke).status_code == 403
    assert owner.post("/api/confirm", json=confirm).is_success
    assert owner.post("/api/commands", json=revoke).status_code == 409
    assert owner.post("/api/commands", json=revoke).status_code == 403
    assert a.get("/api/session").status_code == 403
    with access.access_db(pair.home) as db:
        assert passphrase not in "\n".join(db.iterdump())


def test_role_requires_current_grant_and_ceiling(pair, operator, brief, owner):
    assert owner.post("/api/commands", json=brief).is_success
    device = session(operator)["device"]
    with access.access_db(pair.home) as db:
        db.execute("""UPDATE device SET role='reviewer',scope='["C1","C2"]',ceiling='["read"]'
                      WHERE id=?""", (device,))
    assert operator.get("/api/session").status_code == 403
    with access.access_db(pair.home) as db:
        db.execute("""INSERT INTO role_grant VALUES (?,'reviewer','["read","review.record","decision.accept"]',
                      '["C1","C3"]',?)""", (device, pair.now + 60))
    assert session(operator)["allowed_actions"] == ["read"]
    for target, status in (("C1", 200), ("C2", 403), ("C3", 403)):
        assert operator.get("/api/commissions/" + target).status_code == status
    with access.access_db(pair.home) as db:
        db.execute("""UPDATE device SET ceiling='["*"]' WHERE id=?""", (device,))
    assert session(operator)["allowed_actions"] == ["read", "review.record"]
    assert operator.post("/api/commands", json=command("decision.accept", "C1")).status_code == 403
    pair.now += 60
    assert operator.get("/api/desk").status_code == 403
    with access.access_db(pair.home) as db:
        db.execute("UPDATE device SET role='service' WHERE id=?", (device,))
    assert operator.get("/api/desk").status_code == 403


def test_issue_cannot_outlive_issuer_limits(pair, owner, passphrase):
    mac = pair.redeem(pair.issue("machine-mac", "owner").json()["code"])[1]
    device = session(mac)["device"]
    request = dict(role="owner", device="other", scope=[], passphrase=passphrase)
    code = mac.post("/api/enroll", json=request).json()["code"]
    stale = access.Principal(access.OWNER, "owner", device)
    with access.access_db(pair.home) as db:
        db.execute("""UPDATE device SET ceiling='["read","enroll"]', version=version+1 WHERE id=?""", (device,))
    assert mac.post("/api/enroll", json=request).status_code == 403
    with access.access_db(pair.home) as db:
        db.execute("""UPDATE device SET ceiling='["*"]', version=version+1 WHERE id=?""", (device,))
        with pytest.raises(access.HTTPException):
            access.check(db, stale, "enroll", "device")
    assert pair.redeem(code)[0] == 403
    assert mac.post("/api/enroll", json=request).is_success


def test_previous_release_backup(tmp_path):
    import json
    from contextlib import closing
    from tus import db, recovery

    saved = tmp_path / "backup"
    saved.mkdir(mode=0o700)
    (saved / "evidence").mkdir(mode=0o700)
    path = saved / "tus.sqlite3"
    with closing(db.connect(saved)) as legacy, legacy:
        for migration in db.MIGRATIONS[:6]:
            for statement in migration:
                legacy.execute(statement)
        legacy.execute("PRAGMA user_version=6")
        legacy.execute("INSERT INTO owner(id,recovery_digest) VALUES ('local-owner','')")
        legacy.execute("UPDATE recovery_state SET pending=1,proof='synthetic'")
        legacy.commit()
        recovery._write(saved / "manifest.json", json.dumps(recovery._manifest(legacy, path)).encode())
    original = path.read_bytes()
    assert restore(saved, tmp_path / "fresh")["recovery_required"]
    assert path.read_bytes() == original


def test_preview_revoked_during_read_records_denial(pair, monkeypatch):
    from tus import app

    phone = pair.redeem(pair.issue().json()["code"])[1]
    device = session(phone)["device"]
    read_preview = app.read_preview

    def race(home, asset_id):
        result = read_preview(home, asset_id)
        pair.send("device.revoke", device)
        return result

    monkeypatch.setattr(app, "read_preview", race)
    assert phone.get("/api/evidence/07A").status_code == 403
    with access.access_db(pair.home) as db:
        rows = db.execute("""SELECT outcome FROM audit WHERE actor=? AND device=?
                             AND action='read' AND target='evidence-preview' ORDER BY id""",
                          (access.OWNER, device))
        assert [row[0] for row in rows] == ["granted", "denied"]
