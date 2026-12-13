from uuid import uuid4

import pytest
from playwright.sync_api import expect

from tus import access
from tus.recovery import backup_home, restore


def session(client):
    return client.get("/api/session").json()


def send(client, command):
    return client.post("/api/commands", json=command)


def change(action, target, version=0, **payload):
    return dict(action=action, target=target, version=version, payload=payload, request_id=uuid4().hex)


@pytest.fixture
def desk(run, enroll, passphrase, monkeypatch):
    class Desk:
        now = int(access._now())
        phone = enroll(run.owner, "companion", "phone", ["C1"])
        operator = session(run.operator)["device"]

        def confirm(self, command, client=run.owner):
            return client.post("/api/confirm", json=dict(command=command, passphrase=passphrase))

        def apply(self, command):
            assert self.confirm(command).is_success
            return send(run.owner, command)

        def raise_budget(self, who, confirmed, submitted):
            client = self.phone if who == "companion" else run.owner
            cmd = run.command("budget.set", ceiling=confirmed, estimate=None)
            result = self.confirm(cmd, client)
            if client == run.owner:
                assert result.is_success
            cmd["payload"]["ceiling"] = submitted
            return send(client, cmd).status_code

        def amounts(self):
            with access.access_db(run.home) as db:
                return tuple(db.execute("SELECT ceiling, committed, actual FROM budget WHERE commission_id='C1'").fetchone())

        def delegate(self, scope):
            return self.apply(change("delegation.set", self.operator, actions=["read", "oversight.report"],
                                     scope=scope, expires_at=self.now + 600))

        def staff(self, resident="perry-nance", division="Last Light Studios", version=0):
            return self.apply(change("appointment.set", "resident-" + resident, version, division=division))

        def assign(self, kind, division, resident="perry-nance", route="direct"):
            return send(run.owner, change("commission.create", "C2", project="Screen", purpose="Assess only",
                        lead=resident if route == "direct" else "chief", reviewer="owner", resident=resident,
                        route=route, division=division, deliverable=kind, cost_ceiling=0, required_checks=["sources"],
                        source_ids=["owner-brief"]))

        def pitch(self):
            evidence = run.read()["attempts"][0]["events"][-1]["manifest"][0]["id"]
            cmd = run.command("pitch.submit", resident="chief", evidence=evidence, origin="Review",
                              counterargument="Weak market", test="Compare two titles", estimate=200)
            return send(run.operator, cmd).json()

    desk = Desk()
    monkeypatch.setattr(access, "_now", lambda: desk.now)
    return desk


def test_management(desk, run):
    assert desk.raise_budget("companion", 500, 500) == 403
    assert desk.raise_budget("management", 500, 501) == 403
    assert desk.raise_budget("management", 500, 500) == 200
    assert desk.amounts() == (500, 0, None)
    assert desk.delegate(["C1", "C2"]).status_code == 403
    assert desk.assign("trailer", "Last Light Studios").status_code == 422
    assert desk.staff().is_success
    assert desk.assign("adaptation", "Last Light Studios").status_code == 422
    assert desk.assign("trailer", "Last Light Studios").is_success
    assert desk.confirm(run.command("budget.set", ceiling=700, estimate=5), run.operator).status_code == 403
    assert send(run.owner, run.command("oversight.suppress")).status_code == 403
    assert run.read()["status"] == "queued"
    assert run.owner.get("/api/commissions/C2").json()["tasks"][0]["resident"] == "perry-nance"


def test_pitch(desk, run, brief):
    run.start()
    pitch = desk.pitch()
    assert pitch["status"] == "proposed"
    assert send(run.owner, run.command("pitch.pass", pitch_id=pitch["request_id"])).json()["status"] == "passed"
    assert len(run.read()["attempts"]) == 1
    cmd = {**brief, "target": "C2", "request_id": "test", "payload": {
        **brief["payload"], "pitch_id": pitch["request_id"], "purpose": "Compare two titles"}}
    assert send(run.owner, cmd).status_code == 409
    second = desk.pitch()
    cmd["payload"]["pitch_id"] = second["request_id"]
    assert send(run.operator, cmd).status_code == 403
    assert send(run.owner, cmd).json()["status"] == "queued"
    assert send(run.owner, {**cmd, "target": "C3", "request_id": "again"}).status_code == 409
    assert run.owner.get("/api/commissions/C2").json()["attempts"] == []
    assert [p["state"] for p in run.owner.get("/api/management").json()["pitches"]] == ["passed", "queued"]
    assert run.operator.get("/api/management").status_code == 403
    with access.access_db(run.home) as db:
        assert db.execute("SELECT coalesce(sum(committed),0) FROM budget").fetchone()[0] == 0


def test_inspector_and_restore(desk, run, tmp_path):
    report = run.command("oversight.report", finding="Independent finding", evidence="Review 1")
    assert send(run.operator, report).status_code == 403
    assert desk.delegate(["C1"]).is_success
    assert send(run.operator, report).is_success
    assert run.owner.get("/api/management").json()["reports"][0]["payload"]["finding"] == "Independent finding"
    assert "Independent finding" not in desk.phone.get("/api/commissions/C1").text
    assert "Independent finding" not in run.operator.get("/api/commissions/C1").text
    assert desk.staff().is_success
    assert desk.staff(division=None, version=1).is_success
    assert desk.staff().status_code == 409
    desk.now += 600
    assert run.operator.get("/api/session").status_code == 403
    run.owner.__exit__(None, None, None)
    try:
        restore(backup_home(run.home, tmp_path / "saved"), tmp_path / "fresh")
    finally:
        run.owner.__enter__()
    with access.access_db(tmp_path / "fresh") as db:
        assert not db.execute("SELECT 1 FROM role_grant").fetchone()
        assert db.execute("SELECT COUNT(*) FROM receipt WHERE action='appointment.set'").fetchone()[0] == 2


def test_controls_and_confirmation(desk, run):
    phone = session(desk.phone)["device"]
    cmd = change("device.set", phone, scope=["C1"], ceiling=["read", "decision.cancel"])
    assert desk.apply(cmd).is_success
    assert desk.apply({**cmd, "request_id": "stale"}).status_code == 409
    assert session(desk.phone)["allowed_actions"] == ["decision.cancel", "read"]
    assert desk.phone.get("/api/management").status_code == 403
    assert desk.confirm(cmd, desk.phone).status_code == 403
    assert send(desk.phone, run.command("decision.cancel")).is_success
    assert send(run.owner, run.command("dispatch.stop")).is_success
    assert send(run.owner, run.command("release.authorize", revision=1)).status_code == 403


def test_browser_limits(work_page, browser, run, passphrase):
    p = work_page
    p.set_default_timeout(4000)
    p.get_by_role("link", name="Access").click()
    p.get_by_role("combobox", name="Role").select_option("companion")
    p.get_by_label("Device name").fill("Tablet")
    p.get_by_label("C1 · Series research", exact=True).first.check()
    p.get_by_label("Owner confirmation passphrase").fill(passphrase)
    p.get_by_role("button", name="Create pairing code").click()
    code = p.locator("code").first.inner_text(timeout=4000)
    with browser.new_context(viewport={"width": 375, "height": 812}) as context:
        q = context.new_page()
        q.goto(p.url.split("#")[0])
        q.get_by_label("Pairing code").fill(code)
        q.get_by_label("Pairing code").press("Enter")
        q.get_by_role("link", name="C1 · Series research").click()
        expect(q.get_by_role("heading", name="Series research")).to_be_visible()
        expect(q.get_by_role("link", name="Management")).to_have_count(0)
        expect(q.get_by_role("button", name="Cancel commission")).to_have_count(0)
        assert q.evaluate("""async () => (await (await import('/main.js')).api('/api/management')
                             .catch(e => e.status))""") == 403
        p.get_by_role("link", name="Management").click()
        p.get_by_label("Ceiling in cents").fill("500")
        p.get_by_role("button", name="Review budget").click()
        expect(p.locator("dialog")).to_contain_text("500")
        p.locator("dialog input").fill(passphrase)

        def drop(route):
            assert route.fetch().ok
            route.abort()

        p.route("**/api/commands", drop)
        p.get_by_role("button", name="Confirm change").click()
        expect(p.locator("#notice")).to_contain_text("budget.set")
        expect(p.locator("main")).to_contain_text("Committed $0.00")
        expect(p.locator("main")).to_contain_text("Actual unknown")
        expect(p.locator("main")).to_contain_text("management · management")
        p.unroute("**/api/commands")
        p.get_by_role("link", name="Access").click()
        p.get_by_text("Tablet", exact=False).filter(visible=True).first.click()
        p.get_by_label("decision.cancel", exact=True).filter(visible=True).check()
        p.get_by_role("button", name="Review device").filter(visible=True).click()
        p.locator("dialog input").fill(passphrase)
        p.get_by_role("button", name="Confirm change").click()
        expect(p.locator("#notice")).to_contain_text("device.set")
        q.reload()
        expect(q.get_by_role("button", name="Cancel commission")).to_be_visible()
        expect(q.get_by_role("button", name="Stop dispatch")).to_have_count(0)
        with access.access_db(run.home) as db:
            assert db.execute("SELECT count(*) FROM receipt WHERE action='budget.set'").fetchone()[0] == 1
            assert tuple(db.execute("SELECT ceiling,committed,actual FROM budget").fetchone()) == (500, 0, None)


@pytest.mark.parametrize("route", ["direct", "lead"])
def test_staffed_workflow_and_release(desk, run, enroll, route):
    assert desk.staff("roz-fine", "Major Studio").is_success
    assert desk.assign("adaptation", "Major Studio", "roz-fine", route).is_success
    run.target = "C2"
    run.operator = enroll(run.owner, "operator", "studio", ["C2"])
    run.start()
    if route == "lead":
        run.start("roz-fine")
        run.finish("roz-fine")
    run.finish()
    assert run.read()["attempts"][-1]["resident"] == "roz-fine"
    assert run.send("decision.accept").is_success
    cmd = run.command("release.authorize", revision=1, variant="main")
    assert send(run.owner, cmd).status_code == 403
    result = desk.apply(cmd)
    assert result.is_success
    assert send(run.owner, cmd).json() == result.json()
    assert run.read()["status"] == "accepted"
    assert desk.apply(run.command("release.authorize", revision=1, variant="main")).status_code == 409


def test_browser_opportunities_and_reports(work_page, run, browser, passphrase):
    run.start()
    p = work_page
    p.set_default_timeout(5000)
    code = run.owner.post("/api/enroll", json=dict(role="operator", device="Reporter", scope=["C1"],
                                                  passphrase=passphrase)).json()["code"]
    with browser.new_context() as profile:
        op = profile.new_page()
        op.set_default_timeout(5000)
        op.goto(p.url)
        op.get_by_label("Pairing code").fill(code)
        op.get_by_label("Pairing code").press("Enter")
        op.get_by_role("link", name="C1 · Series research").click()
        op.get_by_text("Propose an opportunity", exact=True).click()
        evidence = op.get_by_role("combobox", name="Resident evidence").locator("option")
        assert len(evidence.all_text_contents()) == 1
        assert "attempt.ack" in evidence.first.inner_text()
        op.get_by_label("Origin", exact=True).fill("Review")
        op.get_by_label("Smallest useful test").fill("Compare two titles")
        op.get_by_label("Estimated cents").fill("200")
        op.get_by_label("Counterargument").fill("Weak market")
        op.get_by_role("button", name="Submit proposal").click()
        expect(op.locator("#notice")).to_contain_text("proposed")
        p.get_by_role("link", name="Opportunities").click()
        expect(p.locator("main")).to_contain_text("Weak market")
        p.get_by_role("button", name="Commission test").click()
        p.get_by_role("button", name="Confirm change").click()
        expect(p.locator("#notice")).to_contain_text("queued")
        p.get_by_role("link", name="Access").click()
        p.locator("summary").filter(has_text="Reporter").click()
        p.get_by_text("Limit delegation", exact=True).filter(visible=True).click()
        grant = p.locator("details[open] details[open]")
        grant.get_by_label("oversight.report").check()
        from datetime import datetime, timedelta
        grant.get_by_label("Expires").fill((datetime.now() + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"))
        p.get_by_role("button", name="Review delegation").click()
        p.locator("dialog input").fill(passphrase)
        p.get_by_role("button", name="Confirm change").click()
        expect(p.locator("#notice")).to_contain_text("delegated")
        op.reload()
        op.get_by_text("Inspector General report", exact=True).click()
        op.get_by_label("Finding").fill("Review dependencies")
        op.get_by_label("Evidence reference").fill("Synthetic record")
        op.get_by_role("button", name="Report directly to Owner").click()
        op.get_by_role("button", name="Confirm change").click()
        expect(op.locator("#notice")).to_contain_text("reported to Owner")
        p.get_by_role("link", name="Management").click()
        p.locator("summary").filter(has_text="local-operator").first.click()
        expect(p.get_by_text("Review dependencies", exact=True)).to_be_visible()


def test_inspector_role_and_missing_grant(desk, run):
    cmd = run.command("oversight.report", finding="Requires independent review", evidence="Review 1")
    with access.access_db(run.home) as db:
        db.execute("UPDATE device SET role='inspector-general' WHERE id=?", (desk.operator,))
        db.execute("""INSERT INTO role_grant VALUES (?, 'inspector-general', '["read","oversight.report"]',
                      '["C1"]', ?)""", (desk.operator, desk.now + 60))
    assert send(run.operator, cmd).is_success
    assert run.owner.get("/api/management").json()["reports"][0]["actor"] == "inspector-general"
    assert send(run.operator, run.command("decision.cancel")).status_code == 403
    with access.access_db(run.home) as db:
        db.execute("DELETE FROM role_grant")
    assert run.operator.get("/api/session").status_code == 403


def test_budget_replay_and_stale_confirmation(desk, run):
    cmd = run.command("budget.set", ceiling=750, estimate=250)
    assert desk.confirm(cmd).is_success
    assert run.send("dispatch.stop").is_success
    assert send(run.owner, cmd).status_code == 409
    assert send(run.owner, cmd).status_code == 403
    assert desk.amounts() == (0, 0, None)
    for value in (-1, False, 1.5, 2**54):
        assert desk.apply(run.command("budget.set", ceiling=value, estimate=10)).status_code == 422
    cmd = run.command("budget.set", ceiling=700, estimate=25)
    saved = desk.apply(cmd).json()
    assert desk.apply(run.command("budget.set", ceiling=900, estimate=50)).is_success
    assert send(run.owner, cmd).json() == saved
    assert run.owner.get("/api/receipts/" + cmd["request_id"]).json() == saved
    assert desk.amounts() == (900, 0, None)


def test_agents_equal_interrupt_count(work_page, run, browser, passphrase, brief, enroll):
    assert send(run.owner, {**brief, "target": "C2", "request_id": "second"}).is_success
    run.start()
    first = run.operator
    run.target = "C2"
    run.operator = enroll(run.owner, "operator", "Second", ["C2"])
    run.start()
    run.target = "C1"
    run.operator = first
    assert run.send("decision.cancel").is_success
    code = run.owner.post("/api/enroll", json=dict(role="operator", device="Watch", scope=["C1", "C2"],
                                                  passphrase=passphrase)).json()["code"]
    with browser.new_context() as profile:
        page = profile.new_page()
        page.set_default_timeout(5000)
        page.goto(work_page.url)
        page.get_by_label("Pairing code").fill(code)
        page.get_by_label("Pairing code").press("Enter")
        page.get_by_role("button", name="Agents").click()
        expect(page.locator("main")).to_contain_text("1 outstanding")
        assert run.send("attempt.reconcile", evidence="Confirmed termination").is_success
        run.target = "C2"
        assert run.send("decision.cancel").is_success
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(page.get_by_text("Do not launch", exact=False)).to_contain_text("1 outstanding")


def test_pitch_requires_resident_credit(run):
    run.start()
    attempt = run.read()["attempts"][0]
    events = {e["action"]: e for e in attempt["events"]}
    for action, status in (("attempt.dispatch", 409), ("attempt.ack", 200)):
        cmd = run.command("pitch.submit", resident=attempt["resident"], origin="Review", test="Compare titles",
                          evidence=events[action]["manifest"][0]["id"], counterargument="Weak market", estimate=200)
        assert send(run.operator, cmd).status_code == status
    assert len(run.owner.get("/api/management").json()["pitches"]) == 1


def test_direct_advisory_credit(desk, run, enroll, work_page):
    assert desk.staff("roz-fine", "Major Studio").is_success
    assert desk.assign("adaptation", "Major Studio", "roz-fine").is_success
    run.target = "C2"
    run.operator = enroll(run.owner, "operator", "studio", ["C2"])
    run.start()
    run.finish(handoff={"variant": "main", "checks": {"sources": True}, "usage": "none",
                        "gaps": ["Missing source"], "dependencies": []})
    work_page.goto(work_page.url.split("#")[0] + "#C2")
    expect(work_page.get_by_text("Roz Fine · gaps", exact=True)).to_be_visible(timeout=2500)
    expect(work_page.get_by_text("Chief of Staff · gaps", exact=True)).to_have_count(0)
