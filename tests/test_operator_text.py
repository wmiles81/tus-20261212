from datetime import datetime, timezone

import pytest
from playwright.sync_api import expect


@pytest.fixture
def operator_page(work_page, run, browser, passphrase):
    code = run.owner.post("/api/enroll", json={
        "role": "operator", "device": "desk", "scope": ["C1"], "passphrase": passphrase,
    }).json()["code"]
    with browser.new_context(timezone_id="America/Denver") as profile:
        page = profile.new_page()
        page.goto(work_page.url)
        page.get_by_label("Pairing code").fill(code)
        page.get_by_label("Pairing code").press("Enter")
        page.get_by_role("link", name="C1 · Series research").first.click()
        yield page


@pytest.mark.parametrize("paste", [True, False], ids=["markdown", "upload"])
def test_operator_evidence(operator_page, run, paste):
    page = operator_page
    writes = []
    page.on("request", lambda r: writes.append(r.url) if r.method == "POST" else None)
    page.get_by_role("button", name="Operator log", exact=True).click(timeout=3000)
    expect(page.get_by_role("heading", name="Operator log")).to_be_focused()
    page.locator("summary").filter(has_text="Chief of Staff").first.click()
    for action, label in (("intent", "Record intent"), ("dispatch", "Record dispatch"),
                          ("ack", "Record acknowledgment")):
        form = page.locator("form").filter(has=page.get_by_role("button", name=label, exact=True))
        check = form.get_by_label("Next check")
        expect(check).to_be_editable()
        minutes = check.evaluate("input => (new Date(input.value) - Date.now()) / 60000")
        assert 43 < minutes <= 45
        record = form.get_by_role("button", name=label)
        text = form.get_by_label("Paste Markdown")
        if action == "intent":
            expect(text).to_have_count(0)
            form.get_by_label("Session reference").fill("trial")
        else:
            if action == "dispatch":
                form.get_by_label("Actual worker path").fill("/root/chief")
            text.fill("  \n")
            record.click()
            expect(text).to_be_focused()
            content = f"  # {action} — reçu ✨  \n\n\t**Original**\n"
            if paste:
                text.fill(content)
                name = f"chief-{action}.md"
            else:
                name = f"{action}.txt"
                form.get_by_label("Receipt and evidence files").set_input_files({
                    "name": name, "mimeType": "text/plain", "buffer": content.encode(),
                })
        assert writes == []
        record.click()
        expect(page.locator("#notice")).to_contain_text("attempt." + action)
        assert len(writes) == (1 if action == "intent" else 2)
        writes.clear()
        attempt, = run.read()["attempts"]
        event = attempt["events"][-1]
        assert event["action"] == "attempt." + action
        remaining = datetime.fromisoformat(attempt["next_check"]) - datetime.now(timezone.utc)
        assert 43 * 60 < remaining.total_seconds() <= 45 * 60
        if action != "intent":
            item, = event["manifest"]
            assert item["name"] == name
            assert run.owner.get("/api/commissions/C1/evidence/" + item["id"]).content == content.encode()
    assert attempt["state"] == "working"
    assert not page.locator("input[type=checkbox]:checked").count()


@pytest.mark.parametrize("case", ["fallback", "expired", "edited"])
def test_next_check(operator_page, run, case):
    page = operator_page
    # The second 01:25 in Denver is 08:25 UTC. Parsing a wall-clock value picks the first.
    page.clock.set_fixed_time("2030-11-03T07:40:00Z")
    page.reload()
    page.locator("summary").filter(has_text="Chief of Staff").first.click()
    page.get_by_label("Session reference").fill("trial")
    check = page.get_by_label("Next check")
    expect(check).to_have_value("2030-11-03T01:25")
    record = page.get_by_role("button", name="Record intent")
    expected = "2030-11-03T08:25:00+00:00"
    if case == "edited":
        check.fill("2030-11-03T00:10")
        expected = "2030-11-03T06:10:00+00:00"
    if case != "fallback":
        page.clock.set_fixed_time("2030-11-03T09:00:00Z")
    if case == "expired":
        record.click()
        expect(check).to_have_value("2030-11-03T02:45", timeout=1500)
        expect(check).to_be_focused()
        expect(page.get_by_text("Next check expired", exact=False)).to_be_visible()
        assert run.read()["attempts"] == []
        expected = "2030-11-03T09:45:00+00:00"
    record.click()
    expect(page.locator("#notice")).to_contain_text("attempt.intent")
    assert run.read()["attempts"][0]["next_check"] == expected


def test_evidence_filename_collisions(operator_page, run):
    page = operator_page
    chief = page.locator("summary").filter(has_text="Chief of Staff").first
    chief.click()
    page.get_by_label("Session reference").fill("trial")
    page.get_by_role("button", name="Record intent").click()
    expect(page.locator("#notice")).to_contain_text("attempt.intent")
    page.get_by_label("Actual worker path").fill("/root/chief")
    page.get_by_label("Paste Markdown").filter(visible=True).fill("Pasted")
    upload = page.get_by_label("Receipt and evidence files").filter(visible=True)
    first = {"name": "chief-dispatch.md", "mimeType": "text/markdown", "buffer": b"First"}
    writes = []
    page.on("request", lambda r: writes.append(r.url) if r.method == "POST" else None)
    upload.set_input_files([first, dict(first, buffer=b"Duplicate")])
    record = page.get_by_role("button", name="Record dispatch")
    record.click()
    expect(upload).to_be_focused(timeout=1500)
    assert "chief-dispatch.md" in upload.evaluate("el => el.validationMessage")
    assert writes == []
    upload.set_input_files([first, dict(first, name="chief-dispatch-2.md", buffer=b"Second")])
    expect(page.get_by_label("Paste Markdown evidence · chief-dispatch-3.md")).to_be_visible()
    record.click()
    expect(page.locator("#notice")).to_contain_text("attempt.dispatch")
    event = run.read()["attempts"][0]["events"][-1]
    contents = {item["name"]: run.owner.get("/api/commissions/C1/evidence/" + item["id"]).content
                for item in event["manifest"]}
    assert contents == {"chief-dispatch.md": b"First", "chief-dispatch-2.md": b"Second",
                        "chief-dispatch-3.md": b"Pasted"}


def test_operator_round_trip(operator_page, run):
    page = operator_page
    commands = []
    page.on("request", lambda r: commands.append(r.post_data_json) if r.url.endswith("/api/commands") else None)
    page.locator("summary").filter(has_text="Chief of Staff").first.click()

    def record(task, action):
        label = "Record " + ("acknowledgment" if action == "ack" else action)
        form = page.locator("form:visible").filter(has=page.get_by_role("button", name=label, exact=True))
        expect(form).to_have_count(1, timeout=2000)
        expect(form.get_by_label("Observed")).to_have_value("")
        if action == "intent":
            ref = form.get_by_label("Session reference")
            expect(ref).to_have_value("" if task == "chief" else "chief-session")
            expect(form.get_by_label("Shared editor key")).to_have_value("")
            if task == "chief":
                form.get_by_label("Shared editor key").fill("one")
            ref.fill(task + "-session")
        else:
            paste = form.get_by_label("Paste Markdown")
            expect(paste).to_have_value("")
            expect(form.get_by_label("Receipt and evidence files")).to_have_value("")
            if action == "dispatch":
                expect(form.get_by_label("Actual worker path")).to_have_value("")
                form.get_by_label("Actual worker path").fill("/root/" + task)
            elif action == "return":
                assert not form.locator("input:checked").count()
                expect(form.get_by_label("Usage and charges")).to_have_value("")
                form.get_by_label("Usage and charges").fill("zero")
                form.get_by_label("sources").check()
            elif action == "review":
                review = form.get_by_label("Technical review" if task == "chief" else "Lead review")
                expect(review).to_have_value("")
                review.fill("checked")
            paste.fill(task + " " + action)
        form.get_by_role("button", name=label).click()
        expect(page.locator("#notice")).to_contain_text("attempt." + action)
        assert commands[-1]["payload"]["task"] == task
        if action == "intent":
            expect(page.get_by_label("Actual worker path")).to_be_visible()
            page.get_by_role("button", name="Refresh before launch").click()
            expect(page.get_by_role("button", name="Refresh before launch")).to_have_count(0)
        if task != "chief" or action != "review":
            expect(page.get_by_role("heading", level=3).filter(has_text="Next")).to_be_focused()

    for action in ("intent", "dispatch", "ack"):
        record("chief", action)
    for index, (task, name) in enumerate([("discovery", "Discovery"), ("book-development", "Book Development"),
                                          ("marketing", "Marketing"), ("finance", "Finance")]):
        expect(page.locator("summary").filter(has_text="Record return")).to_have_count(0)
        if index < 3:
            expect(page.get_by_role("button", name="Record intent", exact=True)).to_have_count(0)
            page.get_by_role("button", name=name + " · Record intent").click()
        for action in ("intent", "dispatch", "ack", "return", "receipt", "review"):
            record(task, action)
    for action in ("return", "receipt", "review"):
        record("chief", action)
    assert len(commands) == 30
    assert run.read()["status"] == "reviewed"
    expect(page.locator("#notice")).to_be_focused()


def test_stop_before_launch(operator_page, run):
    page = operator_page
    page.locator("summary").filter(has_text="Chief of Staff").first.click()
    page.get_by_label("Session reference").fill("trial")
    page.get_by_role("button", name="Record intent").click()
    expect(page.locator("#notice")).to_contain_text("attempt.intent")
    assert run.send("dispatch.stop").is_success
    page.get_by_role("button", name="Refresh before launch").click()
    expect(page.get_by_text("Do not launch", exact=False).first).to_be_visible()
    expect(page.get_by_label("Actual worker path")).to_have_count(0)
    expect(page.locator("details[open]")).to_have_count(0)


def test_operator_manual_other_device(operator_page, run):
    run.start(session="private reference")
    page = operator_page
    page.reload()
    page.locator("summary").filter(has_text="Discovery").first.click()
    expect(page.get_by_label("Session reference").filter(visible=True)).to_have_value("")
    expect(page.get_by_role("heading", level=3).filter(has_text="Next")).to_have_count(0)


@pytest.mark.parametrize("case", ["expired", "conflict", "recovered", "resume"])
def test_operator_does_not_follow_unconfirmed_or_stale_intent(operator_page, run, case):
    page = operator_page
    page.locator("summary").filter(has_text="Chief of Staff").first.click()
    page.get_by_label("Session reference").fill("trial")
    if case == "expired":
        page.get_by_label("Next check").fill("2020-01-01T05:00")
    elif case == "conflict":
        assert run.send("attempt.intent").is_success
    elif case == "recovered":
        def lose_ack(route):
            assert route.fetch().ok
            route.abort()

        page.route("**/api/commands", lose_ack)
    page.get_by_role("button", name="Record intent").click()
    expect(page.locator("#notice")).to_contain_text("choose again" if case == "conflict" else "attempt.intent")
    if case == "resume":
        expect(page.get_by_label("Actual worker path")).to_be_visible()
        request_id = run.read()["attempts"][0]["id"]
        page.evaluate("id => { window.TUS.suspend(); return window.TUS.resume(id); }", request_id)
    expect(page.locator("details[open]")).to_have_count(0)
    expect(page.get_by_role("button", name="Refresh before launch")).to_have_count(0)
    assert len(run.read()["attempts"]) == 1


def test_late_return_has_no_next_step(operator_page, run):
    page = operator_page
    page.locator("summary").filter(has_text="Chief of Staff").first.click()
    page.get_by_label("Session reference").fill("trial")
    page.get_by_role("button", name="Record intent").click()
    expect(page.locator("#notice")).to_contain_text("attempt.intent")
    assert run.send("dispatch.stop").is_success
    page.reload()
    page.locator("summary").filter(has_text="Late returns").click()
    page.locator("summary").filter(has_text="Chief of Staff / 1").click()
    page.get_by_label("Usage and charges").fill("zero")
    page.get_by_label("Paste Markdown").filter(visible=True).fill("late")
    page.get_by_role("button", name="Record return").click()
    expect(page.locator("#notice")).to_contain_text("attempt.return")
    expect(page.locator("details[open]")).to_have_count(0)
    assert run.read()["attempts"][0]["events"][-1]["late"]


@pytest.mark.parametrize("expired", ["lead", "specialist", "evidence"])
def test_guidance_expires_without_version_change(operator_page, run, monkeypatch, expired):
    from datetime import timedelta
    from tus import attempts

    page = operator_page
    page.locator("summary").filter(has_text="Chief of Staff").first.click()
    page.get_by_label("Session reference").fill("trial")

    def submit(action, label, minutes=120):
        form = page.locator("form:visible").filter(has=page.get_by_role("button", name=label, exact=True))
        if action != "intent":
            form.get_by_label("Paste Markdown").fill(action)
        form.get_by_label("Next check").fill(page.evaluate(
            """minutes => { const d = new Date(Date.now() + minutes * 60000);
                return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16); }""", minutes))
        form.get_by_role("button", name=label).click()
        expect(page.locator("#notice")).to_contain_text("attempt." + action)

    submit("intent", "Record intent")
    page.get_by_label("Actual worker path").fill("/root/chief")
    submit("dispatch", "Record dispatch")
    submit("ack", "Record acknowledgment", 45 if expired == "lead" else 120)
    page.get_by_role("button", name="Discovery · Record intent").click()
    submit("intent", "Record intent", 45 if expired == "specialist" else 120)
    page.get_by_role("button", name="Refresh before launch").click()
    expect(page.get_by_text("Launch manually in Codex", exact=False)).to_be_visible()
    label = "Record dispatch"
    if expired == "evidence":
        page.get_by_label("Actual worker path").fill("/root/discovery")
        submit("dispatch", "Record dispatch")
        submit("ack", "Record acknowledgment")
        page.get_by_label("Usage and charges").fill("zero")
        page.get_by_label("Evidence expiry").fill(page.get_by_label("Next check").filter(visible=True).input_value())
        submit("return", "Record return")
        label = "Record receipt"

    notes = page.get_by_label("Paste Markdown").filter(visible=True)
    notes.fill("unsent")
    version = run.read()["version"]

    class Future(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(minutes=46)

    monkeypatch.setattr(attempts, "datetime", Future)
    with page.expect_response("**/api/commissions/C1") as refreshed:
        page.evaluate("window.dispatchEvent(new Event('focus'))")
    assert refreshed.value.json()["version"] == version
    expect(page.get_by_role("button", name=label, exact=True)).to_be_disabled(timeout=1800)
    expect(page.get_by_text("Launch manually in Codex", exact=False)).to_have_count(0)
    expect(page.locator(".operator-next")).to_have_count(0)
    expect(notes).to_have_value("unsent")
    if expired != "lead":
        page.locator("summary").filter(has_text="Finance").first.click()
        expect(page.get_by_role("button", name="Record intent", exact=True)).to_be_enabled()
    page.reload()
    page.locator("summary").filter(has_text="Discovery").first.click()
    page.locator("summary").filter(has_text=label).first.click()
    expect(page.get_by_role("button", name=label, exact=True)).to_be_enabled()
    assert run.read()["version"] == version


@pytest.mark.parametrize("navigate", [True, False], ids=["navigation", "refresh"])
def test_failed_session_load_retires_guidance(operator_page, run, navigate):
    page = operator_page
    page.locator("summary").filter(has_text="Chief of Staff").first.click()
    page.get_by_label("Session reference").fill("trial")
    page.get_by_role("button", name="Record intent").click()
    refresh = page.get_by_role("button", name="Refresh before launch")
    expect(refresh).to_be_visible()
    if navigate:
        refresh.click()
        expect(page.get_by_text("Launch manually in Codex", exact=False)).to_be_visible()
    expect(page.get_by_text("Do not launch", exact=False)).to_have_count(0)
    page.route("**/api/session", lambda route: route.abort())
    if navigate:
        page.evaluate("location.hash = 'desk'")
    else:
        refresh.click()
    expect(page.locator("#error")).to_be_visible()
    expect(page.locator(".operator-next")).to_have_count(0, timeout=1500)
    expect(page.get_by_text("Do not launch", exact=False).first).to_be_visible()
    expect(page.get_by_role("button", name="Record dispatch")).to_be_disabled()
    assert run.read()["version"] == 2


@pytest.mark.parametrize("missing", ["evidence.upload", "attempt.dispatch"])
def test_intent_without_dispatch_permissions(operator_page, run, passphrase, missing):
    from uuid import uuid4

    page = operator_page
    devices = run.owner.get("/api/devices").json()["devices"]
    device = next(d for d in devices if d["label"] == "desk")
    actions = ["read", "attempt.intent", "attempt.dispatch", "evidence.upload"]
    actions.remove(missing)
    body = dict(action="device.set", target=device["id"], version=device["version"],
                request_id=uuid4().hex, payload=dict(scope=["C1"], ceiling=actions))
    assert run.owner.post("/api/confirm", json=dict(command=body, passphrase=passphrase)).is_success
    assert run.owner.post("/api/commands", json=body).is_success
    page.reload()
    page.locator("summary").filter(has_text="Chief of Staff").first.click()
    page.get_by_label("Session reference").fill("trial")
    page.get_by_role("button", name="Record intent").click()
    expect(page.locator("#notice")).to_contain_text("attempt.intent")
    expect(page.get_by_role("button", name="Refresh before launch")).to_have_count(0, timeout=1200)
    expect(page.get_by_text("Do not launch", exact=False)).to_contain_text(missing, timeout=1200)
    expect(page.locator("summary").filter(has_text="Record dispatch")).to_have_count(0)
    assert run.read()["version"] == 2


def _operator_lead(page):
    page.locator("summary").filter(has_text="Chief of Staff").first.click()
    page.get_by_label("Session reference").fill("trial")
    page.get_by_role("button", name="Record intent").click()
    page.get_by_label("Actual worker path").fill("/root/lead")
    page.get_by_label("Paste Markdown").filter(visible=True).fill("dispatch")
    page.get_by_role("button", name="Record dispatch").click()
    expect(page.locator("#notice")).to_contain_text("attempt.dispatch")
    page.get_by_label("Paste Markdown").filter(visible=True).fill("ack")
    page.get_by_role("button", name="Record acknowledgment").click()
    expect(page.locator("#notice")).to_contain_text("attempt.ack")


def test_inherited_references_expire_after_reload(operator_page, run, monkeypatch):
    from datetime import timedelta
    from tus import attempts

    page = operator_page
    _operator_lead(page)
    page.reload()
    page.locator("summary").filter(has_text="Discovery").first.click()
    page.get_by_label("Session reference").filter(visible=True).fill("operator edit")
    page.locator("summary").filter(has_text="Finance").first.click()
    refs = page.get_by_label("Session reference").filter(visible=True)
    expect(refs.last).to_have_value("trial")

    class Future(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(minutes=46)

    monkeypatch.setattr(attempts, "datetime", Future)
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(refs.last).to_have_value("", timeout=1800)
    expect(refs.first).to_have_value("operator edit")
    assert run.read()["version"] == 4


def test_review_does_not_open_another_pending_dispatch(operator_page, run):
    page = operator_page
    _operator_lead(page)
    page.get_by_role("button", name="Discovery · Record intent").click()
    page.get_by_role("button", name="Record intent", exact=True).click()
    expect(page.locator("#notice")).to_contain_text("attempt.intent")
    for task in ("book-development", "marketing"):
        run.start(task)
        run.finish(task)
    page.reload()
    page.locator("summary").filter(has_text="Finance").first.click()
    page.get_by_role("button", name="Record intent", exact=True).click()
    page.get_by_label("Actual worker path").filter(visible=True).fill("/root/finance")
    for action, label in [("dispatch", "dispatch"), ("ack", "acknowledgment"), ("return", "return"),
                          ("receipt", "receipt"), ("review", "review")]:
        if action == "return":
            page.get_by_label("Usage and charges").filter(visible=True).fill("zero")
        if action == "review":
            page.get_by_label("Lead review").fill("checked")
        page.get_by_label("Paste Markdown").filter(visible=True).fill(action)
        page.get_by_role("button", name="Record " + label, exact=True).click()
        expect(page.locator("#notice")).to_contain_text("attempt." + action)
    expect(page.locator(".operator-next")).to_have_count(0, timeout=1800)
    page.locator("summary").filter(has_text="Discovery").first.click()
    page.locator("summary").filter(has_text="Record dispatch").click()
    expect(page.get_by_label("Actual worker path")).to_be_visible()
