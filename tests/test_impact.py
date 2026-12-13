from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from tus.access import access_db
from tus.impact import impact


@pytest.fixture
def sample(run, brief, enroll, monkeypatch):
    clock = SimpleNamespace(now=datetime(2026, 12, 13, 12, tzinfo=timezone.utc))
    monkeypatch.setattr("tus.impact.utc_now", lambda: clock.now)
    deadline = clock.now + timedelta(hours=1)
    run.seed(chief={"forecast": True, "dependencies": ["discovery"]}, discovery={"gaps": []})
    for cid in ("C2", "C3", "C4"):
        assert run.owner.post("/api/commands", json=dict(brief, target=cid, request_id="brief"+cid)).is_success
    scoped = run.operator
    run.operator = enroll(run.owner, "operator", "provider", ["C2"])
    run.target = "C2"
    run.seed(discovery={"gaps": []})
    artifact = run.read()["candidate"]["contributions"]["discovery"]["manifest"][2]["id"]
    record = dict(provider="Discovery", marketplace="Amazon US", query="cozy secrets",
                  collected="2026-12-13", estimate="40 monthly sales", artifact=artifact,
                  fallback="Withdraw the forecast", expires_at=deadline.isoformat(), next_check=deadline.isoformat())
    result = run.send("service.record", **record)
    assert result.is_success, result.text
    pin = dict(source="C2", revision=result.json()["version"])
    for cid in ("C3", "C1"):
        run.target = cid
        assert run.send("service.link", **pin).is_success
    run.operator = scoped
    with access_db(run.home) as db:
        yield SimpleNamespace(run=run, db=db, deadline=deadline, clock=clock, record=record, pin=pin)


def test_missed_check(sample):
    run = sample.run
    initial = run.read()["candidate"]
    assert not initial["blockers"]
    old = run.command("decision.accept", impact_digest=initial["impact_digest"])
    sample.clock.now = sample.deadline
    for target in ("C1", "C3"):
        row = impact(sample.db, target, sample.deadline)
        assert (row["evidence"], row["monitor"], row["blocked"]) == ("stale", "unknown", True)
    assert run.owner.post("/api/commands", json=old).status_code == 409
    assert impact(sample.db, "C4", sample.deadline)["blocked"] is False
    desk = run.owner.get("/api/desk").json()["commissions"]
    assert [c["id"] for c in desk if c.get("impact", {}).get("blocked")] == ["C1", "C2", "C3"]
    run.target = "C2"
    assert run.send("service.check", next_check=(sample.deadline+timedelta(days=1)).isoformat()).is_success
    run.target = "C1"
    result = run.read()["impact"]
    assert (result["monitor"], result["evidence"]) == ("current", "stale")
    assert result["sources"][0]["query"] == "cozy secrets"
    assert run.send("decision.accept", impact_digest=result["digest"]).status_code == 409


def test_required_artifact_and_recheck(sample):
    run = sample.run
    path = run.home / "evidence" / sample.record["artifact"]
    original = path.read_bytes()
    stale = run.command("decision.accept", impact_digest=run.read()["impact"]["digest"])
    path.unlink()
    assert run.read()["impact"]["evidence"] == "missing"
    assert run.owner.post("/api/commands", json=stale).status_code == 409
    path.write_bytes(original)
    path.chmod(0o600)
    run.target = "C2"
    assert run.send("service.check", next_check=(sample.deadline+timedelta(hours=1)).isoformat()).is_success
    run.target = "C1"
    assert run.owner.post("/api/commands", json=stale).status_code == 409
    assert run.send("decision.accept").status_code == 409
    assert run.send("decision.accept", impact_digest=run.read()["impact"]["digest"]).is_success


def test_scope_and_pins(sample):
    run = sample.run
    blocked = run.command("service.link", **sample.pin)
    assert run.operator.post("/api/commands", json=blocked).status_code == 403
    for url in ("/api/desk", "/api/commissions/C1"):
        response = run.operator.get(url)
        assert response.is_success and "cozy secrets" not in response.text and '"C2"' not in response.text
    assert run.send("service.link", source="C2", revision=1).status_code == 409
    run.target = "C2"
    assert run.send("service.record", **dict(sample.record, collected="2099-01-01")).status_code == 422
    assert run.send("service.record", **dict(sample.record, artifact="missing")).status_code == 409


def test_service_desk(ready, brief, work_page):
    from playwright.sync_api import expect

    p = work_page
    assert ready.owner.post("/api/commands", json=dict(brief, target="C2", request_id="consumer")).is_success
    p.get_by_role("link", name="C1 · Series research").first.click()
    p.get_by_text("Record KDSPY evidence", exact=True).click(timeout=3000)
    p.get_by_label("Marketplace").fill("Amazon US")
    p.get_by_label("Query or category").fill("cozy secrets")
    p.get_by_label("Collection date").fill("2025-01-01")
    p.get_by_label("Sales estimate").fill("40 monthly")
    p.get_by_label("Fallback").fill("Pause forecasts")
    p.get_by_label("Evidence expires").fill("2025-01-03T12:00")
    p.get_by_label("Next monitor check").fill("2099-01-01T12:00")
    p.get_by_role("button", name="Save sample").click()
    expect(p.get_by_text("Evidence stale · Monitor current", exact=True)).to_be_visible()
    p.get_by_role("link", name="Executive Desk").first.click()
    p.get_by_role("link", name="C2 · Series research").first.click()
    p.get_by_text("Require service evidence", exact=True).click()
    p.get_by_role("button", name="Link required source").click()
    expect(p.get_by_text("Evidence stale · Monitor current", exact=True)).to_be_visible()
    expect(p.locator("main")).to_contain_text("40 monthly")


def test_replacement_and_indirect_links(sample):
    run = sample.run
    first = run.read()["candidate"]["contributions"]["discovery"]["manifest"][2]["id"]
    event = run.send("service.record", **dict(sample.record, artifact=first))
    assert event.is_success
    intermediate = dict(source="C1", revision=event.json()["version"])
    run.target = "C3"
    assert run.send("service.link", **intermediate).is_success
    assert len(run.read()["impact"]["sources"]) == 2
    run.target = "C2"
    assert run.send("service.link", **intermediate).status_code == 409
    assert run.send("service.record", **dict(sample.record, query="corrected")).is_success
    run.target = "C1"
    assert run.read()["impact"]["changed"]
    run.target = "C3"
    assert run.read()["impact"]["blocked"]
    assert impact(sample.db, "C4", sample.deadline)["blocked"] is False


def test_restore_rechecks_deadlines(sample, tmp_path):
    from tus.recovery import backup_home, restore

    sample.run.owner.__exit__(None, None, None)
    try:
        backup = backup_home(sample.run.home, tmp_path / "backup")
        sample.clock.now = sample.deadline
        report = restore(backup, tmp_path / "recovered")
    finally:
        sample.run.owner.__enter__()
    for cid in ("C1", "C2", "C3"):
        assert report["dependent_work"][cid] == {"evidence": "stale", "monitor": "unknown"}
    assert "C4" not in report["dependent_work"]


def test_scoped_decision(sample, enroll, passphrase):
    run = sample.run
    phone = enroll(run.owner, "companion", "restricted", ["C1"])
    cmd = dict(action="device.set", request_id="decisions", target=phone.get("/api/session").json()["device"],
               version=0, payload=dict(scope=["C1"], ceiling=["read", "decision.accept"]))
    assert run.owner.post("/api/confirm", json=dict(command=cmd, passphrase=passphrase)).is_success
    assert run.owner.post("/api/commands", json=cmd).is_success
    approval = run.command("decision.accept", impact_digest=run.read()["impact"]["digest"])
    assert phone.post("/api/commands", json=approval).status_code == 403
    assert phone.get("/api/commissions/C1").json()["candidate"]["blockers"]


def test_recovery_requires_explicit_relink(sample):
    run = sample.run
    sample.clock.now = sample.deadline
    run.target = "C2"
    expiry = (sample.deadline + timedelta(hours=1)).isoformat()
    refreshed = dict(sample.record, next_check=expiry, expires_at=expiry)
    assert run.send("service.record", **refreshed).status_code == 409
    fresh = run.read()["candidate"]["manifest"][2]["id"]
    result = run.send("service.record", **dict(refreshed, artifact=fresh))
    assert result.is_success
    assert run.send("service.record", **refreshed).status_code == 409
    run.target = "C1"
    assert run.read()["impact"]["blocked"]
    assert run.send("service.link", source="C2", revision=result.json()["version"]).is_success
    assert not run.read()["impact"]["blocked"]
    run.target = "C3"
    assert run.read()["impact"]["blocked"]


def test_replace_closed_provider(sample, enroll, work_page):
    from playwright.sync_api import expect

    run = sample.run
    run.target = "C2"
    assert run.send("decision.accept", impact_digest=run.read()["impact"]["digest"]).is_success
    decision = run.read()["decisions"]
    sample.clock.now = sample.deadline
    expiry = (sample.deadline + timedelta(hours=2)).isoformat()
    assert run.send("service.check", next_check=expiry).is_success
    assert run.read()["impact"]["blocked"]
    run.target = "C4"
    restricted = run.operator
    run.operator = enroll(run.owner, "operator", "replacement", ["C4"])
    run.seed(discovery={"gaps": []})
    artifact = run.read()["candidate"]["contributions"]["discovery"]["manifest"][2]["id"]
    result = run.send("service.record", **dict(sample.record, artifact=artifact, expires_at=expiry, next_check=expiry))
    assert result.is_success
    successor = run.read()["impact"]["digest"]
    run.operator = restricted
    run.target = "C1"
    before = run.read()["impact"]
    assert before["blocked"]
    replacement = dict(source="C4", revision=result.json()["version"], replaces=sample.pin,
                       impact_digest=before["digest"], successor_digest=successor)
    command = run.command("service.link", **replacement)
    assert restricted.post("/api/commands", json=command).status_code == 403
    for fields in (dict(replaces=dict(sample.pin, revision=1)), dict(impact_digest="wrong"), dict(successor_digest="wrong")):
        assert run.send("service.link", **dict(replacement, **fields)).status_code == 409
    p = work_page
    p.clock.install(time=sample.clock.now)
    p.goto(p.url.split("#")[0] + "#C1")
    p.get_by_text("Replace required source", exact=True).click(timeout=5000)
    p.get_by_role("button", name="Confirm source replacement").click()
    expect(p.get_by_text("Evidence current · Monitor current", exact=True)).to_be_visible()
    after = run.read()
    assert [h["payload"] for h in after["history"] if h["action"] == "service.link"] == [sample.pin, replacement]
    assert not after["impact"]["blocked"]
    assert [s["source"] for s in after["impact"]["sources"]] == ["C4"]
    assert run.send("decision.accept", impact_digest=before["digest"]).status_code == 409
    assert run.send("decision.accept", impact_digest=after["impact"]["digest"]).is_success
    run.target = "C3"
    assert run.read()["impact"]["blocked"]
    run.target = "C2"
    assert run.read()["decisions"] == decision


def test_open_service_deadline_preserves_form(sample, work_page):
    from playwright.sync_api import expect

    p = work_page
    p.clock.install(time=sample.deadline - timedelta(seconds=10))
    p.get_by_role("link", name="C2 · Series research").first.click()
    expect(p.get_by_text("Record KDSPY evidence", exact=True)).to_be_visible()
    expect(p.get_by_text("Evidence current · Monitor current", exact=True)).to_be_visible()
    p.get_by_text("Record KDSPY evidence", exact=True).click()
    p.get_by_label("Marketplace").fill("Unsent")
    sample.clock.now = sample.deadline
    p.clock.fast_forward(16000)
    expect(p.locator("#workspace")).to_contain_text("Evidence stale · Monitor unknown")
    expect(p.locator("#workspace")).not_to_contain_text("Evidence current · Monitor current")
    expect(p.get_by_label("Marketplace")).to_have_value("Unsent")
