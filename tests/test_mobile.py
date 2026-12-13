"""Isolated paired clients. Browser viewports do not certify device installations."""
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

from test_work_ui import button, change_browser, drop_reply, open_trial


def shot(page, name):
    if folder := os.getenv("TUS_MOBILE_SHOTS"):
        page.screenshot(path=Path(folder) / (name + ".png"))


@pytest.fixture
def phone(work_page):
    work_page.set_viewport_size({"width": 360, "height": 800})
    work_page.evaluate("document.documentElement.style.fontSize = '210%'")
    return work_page


def fits(page):
    assert page.evaluate("""() => [document.documentElement, ...document.querySelectorAll('dialog[open]')]
        .every(e => e.scrollWidth <= e.clientWidth)""")


def tab_to(page, control):
    for _ in range(50):
        page.keyboard.press("Tab")
        if control.evaluate("e => e === document.activeElement"):
            expect(control).to_be_in_viewport()
            box = control.bounding_box()
            assert 0 <= box["x"] and box["x"] + box["width"] <= 360
            fits(page)
            return
    pytest.fail("Control not reachable in tab order")


def test_agents(phone, run, passphrase, brief, enroll):
    p = phone
    run.start()
    run.start("discovery")
    assert run.send("attempt.return", task="discovery", evidence="market gap").is_success
    run.start("marketing", next_check="2020-01-01T00:00:00Z")
    assert run.send("attempt.block", task="marketing", next_check="2020-01-01T00:00:00Z",
                    evidence="missed").is_success
    run.start("finance")
    assert run.owner.post("/api/commands", json=dict(brief, target="C2", request_id="other")).is_success
    run.target = "C2"
    run.operator = enroll(run.owner, "operator", "restricted", ["C2"])
    run.start()
    change_browser(run.owner, passphrase, "device.set", scope=["C1"], ceiling=["read"])
    p.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(p.locator("#limits")).to_contain_text("C1")
    tab_to(p, button(p, "Agents"))
    p.keyboard.press("Enter")
    p.locator("summary").filter(has_text="Chief of Staff").first.press("Enter")
    summaries = p.locator("summary")
    expect(p.locator(".metrics")).to_contain_text("1 queued")
    expect(p.locator(".metrics")).to_contain_text("3 deployed")
    expect(p.locator("#workspace")).not_to_contain_text("C2")
    assert tuple(summaries.filter(has_text=t).count() for t in
                 ["returned", "unknown", "Book Development", "C2"]) == (1, 1, 0, 0)
    summaries.filter(has_text="Discovery").press("Enter")
    summaries.filter(has_text="return ·").press("Enter")
    expect(p.locator(".file button:visible")).to_have_count(1)
    p.locator(".file button:visible").press("Enter")
    expect(p.locator("pre")).to_have_text("market gap")
    p.locator("pre").scroll_into_view_if_needed()
    fits(p)
    shot(p, "evidence")


def test_tablet_conflict(ready, phone, browser, passphrase):
    p = phone
    open_trial(p)
    expect(p.locator("#workspace h1")).to_have_text("Series research")
    tab_to(p, button(p, "Agents"))
    for note in ("Audience disputed", "KDSPY unavailable"):
        p.get_by_role("checkbox", name=note).check()
    tab_to(p, button(p, "Approve"))
    p.keyboard.press("Enter")
    tab_to(p, button(p, "Confirm approval"))
    shot(p, "confirm")
    with browser.new_context(viewport={"width": 820, "height": 1180}) as tablet:
        q = tablet.new_page()
        q.goto(p.url)
        code = ready.owner.post("/api/enroll", json={
            "role": "owner", "device": "tablet", "scope": [], "passphrase": passphrase,
        }).json()["code"]
        q.get_by_label("Pairing code").fill(code)
        q.get_by_label("Pairing code").press("Enter")
        q.get_by_text("Send back", exact=True).click()
        q.get_by_label("One change").fill("Show the range")
        button(q, "Request revision").click()
        fits(q)
        shot(q, "tablet")
        button(q, "Confirm revision").click()
        expect(q.locator("#notice")).to_contain_text("decision.return")
    with p.expect_response("**/api/commands") as response:
        button(p, "Confirm approval").press("Enter")
    assert response.value.status == 409
    expect(p.locator("#notice")).to_contain_text("choose again")
    expect(button(p, "Approve")).to_have_count(0)
    expect(p.locator("main")).to_contain_text("Show the range")
    fits(p)


@pytest.mark.parametrize("restart", [True, False], ids=["restart", "online"])
def test_recovery(drop_reply, phone, restart):
    p = phone
    posts, receipts = [], []
    p.context.on("request", lambda r: posts.append(r.post_data_json["request_id"])
                 if r.url.endswith("/api/commands") and r.post_data_json["action"] == "decision.accept" else None)
    p.context.on("response", lambda r: receipts.append(r.url.split("/")[-1])
                 if "/api/receipts/" in r.url and r.ok else None)
    drop_reply.confirm_approval()
    expect(p.locator("#notice")).to_contain_text("Checking receipt")
    expect(button(p, "Approve")).to_be_disabled()
    expect(p.locator("#verified")).to_contain_text("Last verified")
    assert p.evaluate("Object.keys(localStorage).filter(k=>k!='tus-proof').map(k=>localStorage[k])") == posts
    if restart:
        url = p.url
        p.close()
        q = p.context.new_page()
        q.goto(url)
    else:
        q = p
        p.context.set_offline(True)
        p.unroute("**/api/receipts/*")
        p.context.set_offline(False)
    expect(q.locator("#notice")).to_contain_text("accepted")
    expect(q.locator("#notice")).to_contain_text(posts[0])
    assert posts == receipts and len(posts) == len(drop_reply.read()["decisions"]) == 1
    assert q.evaluate("Object.keys(localStorage)") == ["tus-proof"]


def test_foreground_isolation(phone):
    p = phone
    lookups = []
    p.on("request", lambda r: lookups.append(r.url) if "/api/receipts/" in r.url else None)
    p.evaluate("""() => {
        localStorage.setItem("tus-receipt-another-pending-foreign", "foreign");
        window.TUS.suspend();
        window.dispatchEvent(new Event("online"));
    }""")
    expect(p.locator("#workspace")).to_be_hidden()
    p.evaluate("window.TUS.resume('foreign')")
    expect(p.locator("#workspace")).to_be_visible()
    assert not lookups
    assert p.evaluate("localStorage.getItem('tus-receipt-another-pending-foreign')") == "foreign"


def test_suspension(phone, run, passphrase):
    p = phone
    open_trial(p)
    expect(p.locator("#workspace h1")).to_have_text("Series research")
    p.evaluate("window.dispatchEvent(new Event('pagehide'))")
    expect(p.locator("#workspace")).to_be_hidden()
    p.context.set_offline(True)
    p.evaluate("window.TUS.resume(null)")
    expect(p.locator("#workspace")).to_be_hidden()
    expect(p.locator("#error")).to_be_visible()
    change_browser(run.owner, passphrase, "device.revoke")
    p.context.set_offline(False)
    expect(p.locator("#pair")).to_be_visible()
    expect(p.locator("#workspace")).to_be_empty()


def test_management(phone, passphrase):
    p = phone
    for name in ("New commission", "Access", "Management"):
        p.get_by_role("link", name=name).first.click()
        expect(p.locator("#workspace h1")).to_have_text(name)
        fits(p)
    p.get_by_label("Ceiling in cents").fill("500")
    button(p, "Review budget").click()
    p.locator("dialog input").fill(passphrase)
    tab_to(p, button(p, "Confirm change"))
    p.keyboard.press("Enter")
    expect(p.locator("#notice")).to_contain_text("budget.set")
    fits(p)
    shot(p, "management")


@pytest.mark.parametrize("revoked", [False, True])
def test_reconnect_without_command(phone, run, passphrase, revoked):
    p = phone
    p.get_by_role("link", name="New commission").first.click()
    p.get_by_label("Owner brief").fill("Unsent idea")
    p.context.set_offline(True)
    expect(button(p, "Issue brief")).to_be_disabled()
    if revoked:
        change_browser(run.owner, passphrase, "device.revoke")
    p.context.set_offline(False)
    expect(p.locator("#error")).to_be_hidden()
    if revoked:
        expect(p.locator("#pair")).to_be_visible()
        expect(p.locator("#workspace")).to_be_empty()
    else:
        expect(button(p, "Issue brief")).to_be_enabled()
        expect(p.get_by_label("Owner brief")).to_have_value("Unsent idea")
        expect(p.locator("#connection")).to_contain_text("Connected")


def test_two_receipts_on_restart(phone, run, brief):
    p = phone
    assert run.owner.post("/api/commands", json=dict(brief, target="C2", request_id="second")).is_success
    q = p.context.new_page()
    q.goto(p.url + "#C2")
    open_trial(p)
    posts = []

    def drop(route):
        posts.append(route.request.post_data_json["request_id"])
        assert route.fetch().ok
        route.abort()

    # Both tabs hold their own open decision before either loses its reply.
    for tab in (p, q):
        button(tab, "Cancel commission").click()
        tab.route("**/api/commands", drop)
        tab.route("**/api/receipts/*", lambda route: route.abort())
    for tab in (p, q):
        button(tab, "Confirm cancellation").click()
        expect(tab.locator("#notice")).to_contain_text("Checking receipt")
        tab.close()
    assert len(set(posts)) == 2
    fresh = p.context.new_page()
    fresh.route("**/api/desk", lambda route: route.abort())
    fresh.goto(p.url)
    expect(fresh.locator("#error")).to_be_visible()
    assert set(fresh.evaluate("Object.values(localStorage)")) >= set(posts)
    fresh.unroute("**/api/desk")
    button(fresh, "Retry").click()
    expect(fresh.locator("#session")).to_be_visible()
    for request_id in posts:
        expect(fresh.locator("#notice")).to_contain_text(request_id)
    assert fresh.evaluate("Object.keys(localStorage)") == ["tus-proof"]
