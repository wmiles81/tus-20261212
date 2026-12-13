import pytest
from playwright.sync_api import expect


def button(page, name):
    return page.get_by_role("button", name=name, exact=True)


def open_trial(page):
    page.get_by_role("link", name="C1 · Series research").first.press("Enter")


def approve(page):
    open_trial(page)
    for note in ("Audience disputed", "KDSPY unavailable"):
        page.get_by_role("checkbox", name=note).check()
    button(page, "Approve").click()
    expect(page.locator("dialog")).to_contain_text("Revision 1 · main")
    button(page, "Confirm approval").click()


def test_drilldown(work_page, run):
    run.start()
    run.start("discovery")
    run.finish("discovery", handoff={"variant": "main", "checks": {}, "usage": "none",
                                     "gaps": [], "dependencies": [], "expires_at": "2020-01-01T00:00:00Z"})
    run.start("marketing", next_check="2020-01-01T00:00:00Z")
    assert run.send("attempt.block", task="marketing", next_check="2020-01-01T00:00:00Z",
                    evidence="missed").is_success
    p = work_page
    button(p, "Agents").first.click()
    p.get_by_text("Chief of Staff", exact=True).click()
    p.get_by_text("Discovery", exact=True).click()
    for label in ("Operator-reported", "unknown", "stale", "/root/discovery"):
        expect(p.get_by_text(label, exact=True).first).to_be_visible()
    expect(p.locator("main")).to_contain_text("Market evidence or gaps")
    expect(p.locator("main")).to_contain_text("2 deployed")
    expect(p.locator("main")).to_contain_text("2 queued")
    p.set_viewport_size({"width": 375, "height": 812})
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.fixture
def drop_reply(ready, work_page):
    class Dropped:
        page = work_page
        read = ready.read

        def confirm_approval(self):
            def commit(route):
                assert route.fetch().ok
                route.abort()

            self.page.route("**/api/commands", commit)
            self.page.route("**/api/receipts/*", lambda route: route.abort())
            approve(self.page)

        def reconnect(self):
            self.page.unroute("**/api/receipts/*")
            button(self.page, "Retry").click()
            expect(self.page.locator("#notice")).to_contain_text("accepted")

    return Dropped()


def test_lost_reply(drop_reply):
    drop_reply.confirm_approval()
    expect(drop_reply.page.get_by_text("Outcome unknown", exact=True)).to_be_visible()
    expect(button(drop_reply.page, "Approve")).to_be_disabled()
    drop_reply.reconnect()
    assert len(drop_reply.read()["decisions"]) == 1


def test_directory_and_conflict(ready, work_page):
    p = work_page
    p.get_by_role("link", name="County").press("Enter")
    p.get_by_label("Search County").fill("discovery")
    p.get_by_text("Discovery", exact=True).first.press("Enter")
    open_trial(p)
    for what in ("Revision 1 · main", "Demand unknown", "Wait for data"):
        expect(p.locator("main")).to_contain_text(what)
    button(p, "Defer").click()
    assert ready.send("decision.return", change="Revise figures").is_success
    button(p, "Confirm deferral").click()
    expect(p.locator("#notice")).to_contain_text("Commission version changed")
    expect(p.locator("main")).to_contain_text("Revise figures")
    expect(button(p, "Approve")).to_have_count(0)
    assert len(ready.read()["decisions"]) == 1


def test_new_brief_and_stop(work_page, run):
    p = work_page
    p.get_by_role("link", name="New commission").first.click()
    p.get_by_label("Project name").fill("Research")
    p.get_by_label("Owner brief").fill("Test the audience")
    p.context.set_offline(True)
    expect(button(p, "Issue brief")).to_be_disabled()
    p.context.set_offline(False)
    button(p, "Retry").click()
    expect(p.locator("#error")).to_be_hidden()
    expect(p.get_by_label("Owner brief")).to_have_value("Test the audience")
    button(p, "Issue brief").click()
    expect(p.locator("#notice")).to_contain_text("queued")
    expect(p.locator("#workspace h1")).to_have_text("Research")
    run.start()
    button(p, "Stop dispatch").click()
    button(p, "Confirm stop").click()
    expect(p.locator("#notice")).to_contain_text("dispatch.stop")
    button(p, "Agents").click()
    p.get_by_role("link", name="All commissions").click()
    expect(p.locator("main")).to_contain_text("1 outstanding")


def test_operator_enrollment_and_files(work_page, run, browser, passphrase):
    p = work_page
    p.get_by_role("link", name="Access").click()
    p.get_by_label("Device name").fill("Operator")
    p.get_by_label("C1 · Series research").check()
    p.get_by_label("Owner confirmation passphrase").fill(passphrase)
    button(p, "Create pairing code").click()
    code = p.locator("code").inner_text()
    with browser.new_context() as profile:
        op = profile.new_page()
        op.goto(p.url.split("#")[0])
        op.get_by_label("Pairing code").fill(code)
        op.get_by_label("Pairing code").press("Enter")
        open_trial(op)
        expect(op.locator("#limits")).to_contain_text("operator")
        expect(op.get_by_role("link", name="County")).to_have_count(0)
        expect(button(op, "Cancel commission")).to_have_count(0)
        for action, label in (("intent", "Record intent"), ("dispatch", "Record dispatch"),
                              ("ack", "Record acknowledgment")):
            op.locator("summary").filter(has_text="Chief of Staff").first.click()
            if action == "intent":
                op.get_by_label("Session reference").fill("trial")
            else:
                op.locator("summary").filter(has_text=label).click()
                op.get_by_label("Receipt and evidence files").filter(visible=True).set_input_files({
                    "name": action + ".txt", "mimeType": "text/plain", "buffer": b"synthetic receipt",
                })
            if action == "dispatch":
                op.get_by_label("Actual worker path").fill("/root/chief")
            op.get_by_label("Next check").filter(visible=True).fill("2030-01-01T10:00")
            button(op, label).click()
            expect(op.locator("#notice")).to_contain_text("attempt." + action)
        assert run.read()["attempts"][0]["state"] == "working"
        button(op, "Agents").click()
        op.get_by_text("Chief of Staff", exact=True).click()
        op.locator("summary").filter(has_text="dispatch ·").click()
        button(op, "dispatch.txt").click()
        expect(op.locator("pre")).to_contain_text("synthetic receipt")


def test_revision_and_comparison(ready, work_page):
    p = work_page
    open_trial(p)
    p.get_by_text("Send back", exact=True).click()
    p.get_by_label("One change").fill("Show the range")
    button(p, "Request revision").click()
    expect(p.locator("dialog")).to_contain_text("Show the range")
    button(p, "Confirm revision").click()
    expect(p.locator("#notice")).to_contain_text("decision.return")
    ready.start()
    ready.finish()
    button(p, "Refresh").click()
    expect(p.get_by_role("heading", name="Revision 2 · main")).to_be_visible()
    p.locator("summary").filter(has_text="decision.return").click()
    expect(p.get_by_role("heading", name="Revision 1 · main")).to_be_visible()


def test_replacement_retires_requested_change(ready, work_page):
    assert ready.send("decision.return", change="Show the range").is_success
    p = work_page
    open_trial(p)
    expect(p.get_by_text("Requested change · Show the range")).to_be_visible()
    p.get_by_text("Brief, inputs and limits", exact=True).click()
    p.get_by_text("Revise entire brief", exact=True).click()
    p.get_by_label("Owner brief").fill("Test another premise")
    button(p, "Replace brief").click()
    button(p, "Confirm replacement").click()
    expect(p.locator("#notice")).to_contain_text("commission.revise")
    expect(p.get_by_text("Test another premise", exact=True).first).to_be_visible()
    expect(p.get_by_text("Requested change ·")).to_have_count(0)
    p.locator("summary").filter(has_text="decision.return").click()
    expect(p.get_by_text("Show the range", exact=True)).to_be_visible()


def test_concurrent_intake(work_page, run, brief):
    p = work_page
    p.get_by_role("link", name="New commission").first.click()
    p.get_by_label("Project name").fill("Independent proposal")
    p.get_by_label("Owner brief").fill("Check demand")
    p.get_by_label("Include Discovery").uncheck()
    assert run.owner.post("/api/commands", json=dict(brief, target="C2", request_id="other")).is_success
    button(p, "Issue brief").click()
    expect(p.locator("#workspace")).to_contain_text("under C3")
    expect(p.get_by_label("Project name")).to_have_value("Independent proposal")
    expect(p.get_by_label("Owner brief")).to_have_value("Check demand")
    expect(p.get_by_label("Include Discovery")).not_to_be_checked()
    assert run.owner.get("/api/commissions/C3").status_code == 404
    button(p, "Issue brief").click()
    expect(p.locator("#notice")).to_contain_text("C3 · commission.create")
    p.get_by_role("link", name="New commission").click()
    expect(p.get_by_label("Owner brief")).to_have_value("")


@pytest.mark.parametrize("action", ["dispatch.stop", "decision.cancel", "offline"])
def test_operator_permission(work_page, run, browser, passphrase, action):
    code = run.owner.post("/api/enroll", json={
        "role": "operator", "device": "desk", "scope": ["C1"], "passphrase": passphrase,
    }).json()["code"]
    with browser.new_context() as profile:
        op = profile.new_page()
        op.clock.install()
        op.goto(work_page.url)
        op.get_by_label("Pairing code").fill(code)
        op.get_by_label("Pairing code").press("Enter")
        open_trial(op)
        op.locator("summary").filter(has_text="Chief of Staff").first.click()
        op.get_by_label("Session reference").fill("trial")
        op.get_by_label("Next check").fill("2030-01-01T10:00")
        button(op, "Record intent").click()
        expect(op.locator("#notice")).to_contain_text("attempt.intent")
        op.locator("summary").filter(has_text="Chief of Staff").first.click()
        op.locator("summary").filter(has_text="Record dispatch").click()
        op.get_by_label("Actual worker path").fill("/root/unsent")
        if action == "offline":
            op.route("**/api/commissions/C1", lambda route: route.abort())
        else:
            assert run.send(action).is_success
        if action == "dispatch.stop":
            op.clock.fast_forward(16000)
        else:
            op.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(op.get_by_text("Do not launch", exact=False).first).to_be_visible()
        expect(op.get_by_text("Dispatch enabled", exact=False)).to_have_count(0)
        expect(button(op, "Record dispatch")).to_be_disabled()
        expect(op.get_by_label("Actual worker path")).to_have_value("/root/unsent")


def test_operator_agents_stop(work_page, run, browser, passphrase):
    code = run.owner.post("/api/enroll", json={
        "role": "operator", "device": "desk", "scope": ["C1"], "passphrase": passphrase,
    }).json()["code"]
    run.start()
    with browser.new_context() as profile:
        op = profile.new_page()
        op.goto(work_page.url)
        op.get_by_label("Pairing code").fill(code)
        op.get_by_label("Pairing code").press("Enter")
        button(op, "Agents").click()
        expect(op.get_by_text("1 deployed")).to_be_visible()
        assert run.send("dispatch.stop").is_success
        op.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(op.get_by_text("Do not launch", exact=False)).to_be_visible()
        expect(op.get_by_text("Dispatch enabled", exact=False)).to_have_count(0)


def change_browser(owner, passphrase, action, **payload):
    from uuid import uuid4

    devices = owner.get("/api/devices").json()["devices"]
    device = next(d for d in devices if d["label"] == "test-browser")
    body = dict(action=action, payload=payload, version=device["version"],
                target=device["id"], request_id=uuid4().hex)
    assert owner.post("/api/confirm", json=dict(command=body, passphrase=passphrase)).is_success
    assert owner.post("/api/commands", json=body).is_success


def test_revoked_browser_can_pair_again(work_page, run, passphrase):
    p = work_page
    open_trial(p)
    expect(p.locator("#workspace h1")).to_have_text("Series research")
    change_browser(run.owner, passphrase, "device.revoke")
    p.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(p.locator("#pair")).to_be_visible()
    expect(p.locator("#workspace")).to_be_empty()
    expect(p.locator("#session")).to_be_hidden()
    expect(p.locator("#error")).to_be_hidden()
    code = run.owner.post("/api/enroll", json={
        "role": "owner", "device": "replacement", "scope": [], "passphrase": passphrase,
    }).json()["code"]
    p.get_by_label("Pairing code").fill(code)
    p.get_by_label("Pairing code").press("Enter")
    expect(p.locator("#workspace h1")).to_have_text("Series research")


def test_lost_reply_with_narrower_access(drop_reply, run, brief, passphrase):
    p = drop_reply.page
    assert run.owner.post("/api/commands", json=dict(brief, target="C2", request_id="second")).is_success
    writes = []
    p.on("request", lambda r: writes.append(r.post_data_json["request_id"]) if r.url.endswith("/api/commands") else None)
    drop_reply.confirm_approval()
    expect(p.locator("#notice")).to_contain_text("Checking receipt")
    change_browser(run.owner, passphrase, "device.set", scope=["C2"], ceiling=["read"])
    p.unroute("**/api/receipts/*")
    button(p, "Retry").click()
    expect(p.locator("#notice")).to_contain_text("Access changed")
    expect(p.locator("#notice")).to_contain_text(writes[0])
    for _ in range(2):
        expect(p.locator("#error")).to_be_hidden()
        expect(p.locator("#workspace")).to_contain_text("C2 · Series research")
        expect(p.locator("#workspace")).not_to_contain_text("C1")
        p.reload()
    expect(p.locator("#session")).to_be_visible()
    assert p.evaluate("Object.values(sessionStorage)") == writes
    change_browser(run.owner, passphrase, "device.set", scope=["C1"], ceiling=["read"])
    p.reload()
    button(p, "Check receipt").click()
    expect(p.locator("#notice")).to_contain_text("accepted")
    assert p.evaluate("sessionStorage.length") == 0
    assert len(writes) == len(drop_reply.read()["decisions"]) == 1


def test_action_denial_keeps_paired_session(work_page):
    p = work_page
    p.get_by_role("link", name="New commission").first.click()
    p.get_by_label("Project name").fill("Research")
    p.get_by_label("Owner brief").fill("Unsent brief")
    p.route("**/api/commands", lambda route: route.fulfill(status=403, json={"detail": "Action denied."}))
    button(p, "Issue brief").click()
    expect(p.locator("#notice")).to_contain_text("Action denied.")
    expect(p.locator("#pair")).to_be_hidden()
    expect(p.locator("#session")).to_be_visible()
    expect(p.get_by_label("Owner brief")).to_have_value("Unsent brief")
