from contextlib import closing

import pytest

from tus.db import connect


def test_new_clients(owner, enroll):
    mac = enroll(owner, "owner", "mac")
    op = enroll(owner, "operator", "work-profile")
    assert [c.get("/api/session").json()["role"] for c in (owner, mac, op)] == ["owner", "owner", "operator"]
    assert op.post("/api/enroll", json={"role": "owner"}).status_code == 403


def test_intake(owner, operator, reopen_owner, brief):
    directory = owner.get("/api/directory").json()
    assert len(directory["divisions"]) == 10 and len(directory["places"]) == 8
    assert len([r for r in directory["residents"] if r["commission_ids"] == ["CL01"]]) == 6
    assert operator.post("/api/commands", json=brief).status_code == 403
    first = owner.post("/api/commands", json=brief).json()
    assert (first["version"], first["status"]) == (1, "queued")
    assert reopen_owner().post("/api/commands", json=brief).json() == first
    assert owner.post("/api/commands", json={**brief, "target": "C2"}).status_code == 409
    assert owner.post("/api/commands", json={**brief, "request_id": "another"}).status_code == 409
    row = owner.get("/api/commissions/C1").json()
    assert row["attempts"] == [] and len(row["tasks"]) == 5 and len(row["history"]) == 1
    assert owner.get("/api/receipts/" + brief["request_id"]).json() == first
    assert len([r for r in owner.get("/api/directory").json()["residents"] if "C1" in r["commission_ids"]]) == 5


def test_scope(owner, operator, enroll, brief):
    mac = enroll(owner, "owner", "mac")
    assert owner.post("/api/commands", json=brief).status_code == 200
    assert mac.post("/api/commands", json=brief).status_code == 409
    assert owner.post("/api/commands", json={**brief, "target": "C2", "request_id": "second"}).is_success
    assert operator.get("/api/commissions/C1").is_success
    assert [c["id"] for c in operator.get("/api/desk").json()["commissions"]] == ["C1"]
    for path in ("commissions/C2", "commissions/CL01", "directory", "evidence/07A"):
        assert operator.get("/api/" + path).status_code == 403
    for client in operator, mac:
        assert not client.get("/api/receipts/" + brief["request_id"]).is_success


@pytest.mark.parametrize("bad", [
    {"cost_ceiling": 1}, {"cost_ceiling": False}, {"lead": "marketing"}, {"contributions": {}},
    {"required_checks": []}, {"source_ids": ["new-paid-call"]}, {"deliverable": "production"},
    {"publish": True}, {"purpose": " "},
])
def test_reject_unsupported(owner, brief, bad):
    brief["payload"].update(bad)
    assert owner.post("/api/commands", json=brief).status_code == 422
    assert owner.get("/api/commissions/C1").status_code == 404


def test_confirmation_and_denial(owner, brief, passphrase, monkeypatch):
    from tus import access

    now = access._now()
    monkeypatch.setattr(access, "_now", lambda: now)
    body = {"role": "operator", "scope": ["C1"], "device": "test", "passphrase": passphrase}
    for key, value in [("scope", []), ("scope", ["CL01"]), ("passphrase", "wrong")]:
        assert not owner.post("/api/enroll", json={**body, key: value}).is_success
    for path, payload in [("enroll", body), ("commands", brief)]:
        assert owner.post("/api/" + path, json=payload, headers={"X-TUS-CSRF": ""}).status_code == 403
    assert owner.post("/api/enroll", json=body).status_code == 403
    now += 2
    response = owner.post("/api/enroll", json=body)
    assert response.is_success
    assert owner.post("/api/commands", json={**brief, "target": "CL01"}).status_code == 403
    with closing(connect(owner.app.state.home)) as db:
        dump = "\n".join(db.iterdump())
        assert all(word not in dump for word in [passphrase, response.json()["code"], brief["payload"]["purpose"]])
        assert db.execute("SELECT 1 FROM audit WHERE outcome='denied'").fetchone()


def test_recheck_revoked_device_before_replay(owner, brief):
    from fastapi import HTTPException

    from tus.access import Principal
    from tus.commands import submit

    home = owner.app.state.home
    session = owner.get("/api/session").json()
    principal = Principal(session["actor"], session["role"], session["device"])
    assert submit(home, principal, brief)["version"] == 1
    with closing(connect(home)) as db, db:
        db.execute("UPDATE device SET revoked_at=1 WHERE id=?", (principal.device,))
    with pytest.raises(HTTPException) as revoked:
        submit(home, principal, brief)
    assert revoked.value.status_code == 401
    with closing(connect(home)) as db:
        assert db.execute("SELECT count(*) FROM history").fetchone()[0] == 1
        assert db.execute("SELECT outcome FROM audit ORDER BY id DESC").fetchone()[0] == "denied"


def test_concurrent_replay(owner, reopen_owner, brief):
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(2) as pool:
        clients = (owner, reopen_owner())
        replies = list(pool.map(lambda c: c.post("/api/commands", json=brief), clients))
    assert replies[0].is_success and replies[0].json() == replies[1].json()
    assert len(owner.get("/api/commissions/C1").json()["history"]) == 1


def test_offline_passphrase_requires_recovery(tmp_path, paired_client, passphrase):
    from tus import access

    paired_client(tmp_path)
    with pytest.raises(access.RecoveryRequired):
        access.set_passphrase(tmp_path, "wrong", passphrase)
    with closing(connect(tmp_path)) as db:
        assert db.execute("SELECT verifier FROM owner").fetchone()[0] is None


def test_revoked_issuer_cannot_pair(owner, passphrase):
    from fastapi.testclient import TestClient

    body = {"role": "operator", "scope": ["C1"], "device": "work", "passphrase": passphrase}
    code = owner.post("/api/enroll", json=body).json()["code"]
    with closing(connect(owner.app.state.home)) as db, db:
        db.execute("UPDATE device SET revoked_at=1")
    client = TestClient(owner.app, base_url=str(owner.base_url), headers={"Origin": owner.headers["Origin"]})
    assert client.post("/api/pair", json={"code": code}).status_code == 403


def test_lost_reply_across_service_lifetimes(tmp_path, paired_client, brief):
    from fastapi.testclient import TestClient
    from tus.app import create_app

    with paired_client(tmp_path) as owner:
        owner.headers.update({"Origin": str(owner.base_url).rstrip("/"),
                              "X-TUS-CSRF": owner.get("/api/session").json()["csrf"]})
        owner.post("/api/commands", json=brief)
    with TestClient(create_app(tmp_path), base_url=str(owner.base_url),
                    headers=owner.headers, cookies=owner.cookies) as restarted:
        saved = restarted.get("/api/receipts/" + brief["request_id"])
        assert saved.is_success and saved.json()["version"] == 1
        replay = restarted.post("/api/commands", json=dict(reversed(list(brief.items()))))
        assert replay.is_success and replay.json() == saved.json()
        assert len(restarted.get("/api/commissions/C1").json()["history"]) == 1


def test_expiry_during_enrollment_audits_denial(owner, passphrase, monkeypatch):
    from tus import access

    home = owner.app.state.home
    session = owner.get("/api/session").json()
    with closing(connect(home)) as db:
        expiry = db.execute("SELECT expires_at FROM device WHERE id=?", (session["device"],)).fetchone()[0]
    times = iter([expiry - 1, expiry])
    monkeypatch.setattr(access, "_now", lambda: next(times, expiry))
    body = {"role": "operator", "device": "work", "scope": ["C1"], "passphrase": passphrase}
    assert owner.post("/api/enroll", json=body).status_code == 401
    with closing(connect(home)) as db:
        assert not db.execute("SELECT 1 FROM pair_challenge").fetchone()
        events = db.execute("SELECT outcome FROM audit WHERE action='enroll' AND actor=? AND device=? ORDER BY id",
                            (session["actor"], session["device"]))
        assert [row["outcome"] for row in events] == ["granted", "denied"]
