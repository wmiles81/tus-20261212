from concurrent.futures import ThreadPoolExecutor

import pytest


def test_exact_verdict(ready):
    command = ready.command("decision.accept")
    assert ready.operator.post("/api/commands", json=command).status_code == 403
    for fields in ({"revision": True}, {"revision": 2}, {"variant": "other"}, {"purpose": "Release"},
                   {"acknowledged": []}, {"acknowledged": ["yes"]}, {"acknowledged": ["chief.dissent.1"]}):
        assert ready.send("decision.accept", **fields).status_code == 409
    assert ready.send("decision.accept", actor="operator").status_code == 422
    assert ready.send("decision.return", change=" ").status_code == 422
    assert ready.read()["decisions"] == []
    result = ready.owner.post("/api/commands", json=command)
    assert result.json()["status"] == "accepted"
    ready.restart()
    assert ready.owner.post("/api/commands", json=command).json() == result.json()
    assert ready.send("decision.accept").status_code == 409
    assert ready.send("attempt.intent").status_code == 409
    row = ready.read()
    assert len(row["decisions"]) == 1 and len(row["attempts"]) == 5
    assert row["decisions"][0]["candidate"]["handoff"]["alternatives"] == ["Wait for data"]


@pytest.mark.parametrize("task", ["chief", "finance"])
def test_changed_required_file(ready, task):
    candidate = ready.read()["candidate"]
    work = candidate if task == "chief" else candidate["contributions"][task]
    path = ready.home / "evidence" / work["manifest"][2]["id"]
    command = ready.command("decision.accept")
    path.write_bytes(b"x" * path.stat().st_size)
    assert ready.owner.post("/api/commands", json=command).status_code == 409
    assert ready.read()["candidate"]["blockers"]
    path.unlink()
    assert ready.send("decision.accept").status_code == 409
    assert ready.send("decision.return", change="Restore evidence").is_success


def test_race(ready):
    commands = [ready.command("decision.accept"), ready.command("decision.return", change="Review")]
    assert commands[0]["version"] == commands[1]["version"]
    assert commands[0]["request_id"] != commands[1]["request_id"]
    with ThreadPoolExecutor(2) as pool:
        codes = pool.map(lambda c: ready.owner.post("/api/commands", json=c).status_code, commands)
        assert sorted(codes) == [200, 409]
    assert len(ready.read()["decisions"]) == 1


def test_revision(ready):
    original = ready.read()["candidate"]
    stale = ready.command("decision.accept")
    command = ready.command("decision.return", change="Show sources")
    result = ready.owner.post("/api/commands", json=command)
    assert result.is_success
    ready.start()
    row = ready.read()
    assert row["candidate"] is None and row["decisions"][0]["candidate"] == original
    ready.finish()
    assert ready.owner.post("/api/commands", json=command).json() == result.json()
    assert ready.read()["candidate"]["revision"] == 2
    stale["version"] = ready.read()["version"]
    assert ready.owner.post("/api/commands", json=stale).status_code == 409
    assert ready.send("decision.defer").json()["status"] == "deferred"
    assert ready.send("decision.accept").json()["status"] == "accepted"


@pytest.mark.parametrize("task,checks", [("chief", {}), ("marketing", {"sources": True, "forecast": False}),
                                         ("chief", {"sources": 1, "forecast": True})])
def test_checks(run, task, checks):
    run.seed(**{task: {"checks": checks}})
    assert run.send("decision.accept").status_code == 409


@pytest.mark.parametrize("forecast,code", [(True, 409), (False, 200)])
def test_stale_market_evidence(run, forecast, code):
    run.seed(discovery={"expires_at": "2020-01-01T00:00:00Z", "gaps": [] if forecast else ["Unavailable"]},
             chief={"forecast": forecast, "dependencies": ["discovery"] if forecast else []})
    assert run.send("decision.accept").status_code == code


def test_cancel_unfinished(run):
    run.start()
    assert run.send("decision.accept").status_code == 409
    assert run.send("decision.cancel").json()["status"] == "cancelled"
    assert run.read()["attempts"][0]["needs_interruption"]
    assert run.send("attempt.reconcile", evidence="stopped").json()["status"] == "cancelled"
    assert run.send("attempt.intent").status_code == 409


def test_changed_brief(ready, brief):
    revised = dict(brief["payload"], purpose="Review an alternate premise")
    assert ready.send("commission.revise", **dict(revised, cost_ceiling=1)).status_code == 422
    assert ready.send("commission.revise", **revised).is_success
    assert ready.read()["candidate"] is None
    ready.start()
    assert ready.send("attempt.return", evidence="old inputs").status_code == 409
    assert ready.send("commission.revise", **brief["payload"]).is_success
    assert ready.read()["attempts"][-1]["needs_interruption"]
    assert ready.send("attempt.reconcile", evidence="stopped").is_success
    ready.seed()
    assert ready.read()["candidate"]["revision"] == 2
    assert ready.send("decision.accept").is_success
    assert ready.send("commission.revise", **revised).status_code == 409


def test_missing_manifest_record(ready):
    from tus.access import access_db

    key = ready.read()["candidate"]["contributions"]["discovery"]["manifest"][2]["id"]
    with access_db(ready.home) as db:
        db.execute("DELETE FROM evidence WHERE id=?", (key,))
    assert ready.send("decision.accept").status_code == 409


def test_unreviewed_lead_cannot_be_accepted(run, brief):
    run.start()
    for task in brief["payload"]["contributions"]:
        run.start(task)
        run.finish(task)
    assert run.send("attempt.return", evidence="submit").is_success
    assert run.send("attempt.receipt", evidence="received").is_success
    assert run.send("decision.accept", revision=1, variant="main",
                    purpose=brief["payload"]["purpose"], acknowledged=[]).status_code == 409
    assert run.send("decision.cancel").is_success
    assert run.read()["attempts"][0]["needs_interruption"]


def test_unrelated_expiry_does_not_block_forecast(run):
    run.seed(chief={"forecast": True, "dependencies": ["discovery"]},
             discovery={"expires_at": "2099-01-01T00:00:00Z", "gaps": []},
             marketing={"expires_at": "2020-01-01T00:00:00Z"})
    assert run.read()["candidate"]["blockers"] == []
    assert run.send("decision.accept").status_code == 200


@pytest.mark.parametrize("dependencies", [[], ["unknown"], ["chief"], ["discovery", {}], ["finance", "finance"]])
def test_forecast_requires_current_sources(run, dependencies):
    run.seed(chief={"forecast": True, "dependencies": dependencies})
    assert run.send("decision.accept").status_code == 409


def test_indirect_expired_source(run):
    run.seed(chief={"forecast": True, "dependencies": ["finance"]},
             finance={"dependencies": ["discovery"]}, discovery={"expires_at": "2020-01-01T00:00:00Z"})
    assert run.send("decision.accept").status_code == 409


def test_cyclic_forecast_support(run):
    run.seed(finance={"forecast": True, "dependencies": ["discovery"]}, discovery={"dependencies": ["finance"]})
    assert run.send("decision.accept").status_code == 409
