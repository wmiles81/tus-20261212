import pytest
from playwright.sync_api import expect


def test_review_without_editor(desk_page):
    p = desk_page
    for label in ("Last Light", "Lamp House", "Perry Nance", "CL01"):
        p.get_by_role("link", name=label, exact=True).click()
    for label in ("Perry Nance recommends Cast 1 A", "Owner selection open",
                  "Live activity unknown", "FilmCraft", "Cast 2 A", "Cast 1 B"):
        expect(p.locator("main")).to_contain_text(label)
    expect(p.locator("main")).to_contain_text("No second cup appears. The floor remains outside the frame.")
    expect(p.locator("[data-credit]")).to_have_count(6)
    expect(p.get_by_role("button", name="Approve")).to_have_count(0)


def test_direct_review_and_reconnection(desk_page, source):
    p = desk_page
    expect(p.locator("main")).to_contain_text("KDSPY listed in Chrome")
    (source / "Performance-Media_v4/07A.mp4").write_bytes(b"changed")
    p.get_by_role("link", name="Open review").press("Enter")
    expect(p.locator("main")).to_contain_text("Historical recommendation · changed")
    expect(p.locator("video[aria-label^='07A']")).to_have_count(0)
    p.get_by_role("link", name="Inspect evidence").click()
    p.reload()
    expect(p.locator("#evidence")).to_be_visible()
    p.locator("summary").filter(has_text="Inez Bell").click()
    expect(p.locator("main")).to_contain_text("The cut's timing is verified.")
    expect(p.locator("main")).not_to_contain_text("private-store")
    p.context.set_offline(True)
    expect(p.locator("#error")).to_contain_text("Connection lost")
    expect(p.locator("#verified")).to_contain_text("Last verified")
    with p.expect_event("requestfailed", predicate=lambda req: req.url.endswith("/api/session")):
        p.get_by_role("button", name="Retry").click()
    expect(p.locator("#error")).to_be_visible()
    p.context.set_offline(False)
    p.get_by_role("button", name="Retry").click()
    expect(p.locator("#error")).to_be_hidden()
    expect(p.locator("#evidence")).to_be_visible()


def test_cookie_alone_cannot_play_media(desk_page):
    p = desk_page
    assert p.request.get(p.url + "api/session").status == 401
    assert p.request.get(p.url + "api/evidence/07A").status == 401
    with p.expect_response(lambda r: r.url.endswith("/api/evidence/07A")) as preview:
        p.reload()
    assert preview.value.status == 200
    assert preview.value.request.headers.get("x-tus-proof")
    p.evaluate("localStorage.clear()")
    p.reload()
    expect(p.get_by_label("Pairing code")).to_be_visible()


@pytest.mark.parametrize("desk_page", ["mismatch"], indirect=True)
def test_import_discrepancy_and_original_availability(desk_page):
    p = desk_page
    expect(p.locator("main")).to_contain_text("Import mismatch · project · Current original verified")
    p.get_by_role("link", name="Open review").click()
    expect(p.locator("#evidence")).to_contain_text("FilmCraft · Original verified · Import changed")


def test_authenticated_audio_playback(desk_page):
    p = desk_page
    p.get_by_role("link", name="Open review").click()
    with p.expect_response(lambda r: r.url.endswith("/api/evidence/Cast1-L01")) as audio:
        p.locator("summary").filter(has_text="Voice auditions").click()
    assert audio.value.status == 200
    assert audio.value.request.headers.get("x-tus-proof")
    clip = p.locator('audio[aria-label="Cast1-L01"]')
    expect(p.locator('audio[aria-label="Cast1-L01"][src^="blob:"]')).to_have_count(1)
    clip.evaluate("el => el.play()")
    expect(clip).to_have_js_property("ended", True)
