from playwright.sync_api import expect


def test_review_without_editor(desk_page):
    p = desk_page
    for label in ("Last Light", "Lamp House", "Perry Nance", "CL01"):
        p.get_by_role("link", name=label, exact=True).click()
    for label in ("Perry Nance recommends Cast 1 A", "Owner selection open",
                  "Live activity unknown", "FilmCraft", "Cast 2 A", "Cast 1 B"):
        expect(p.locator("main")).to_contain_text(label)
    expect(p.locator("[data-credit]")).to_have_count(6)
    expect(p.get_by_role("button", name="Approve")).to_have_count(0)


def test_direct_review_and_reconnection(desk_page, source):
    p = desk_page
    expect(p.locator("main")).to_contain_text("KDSPY listed in Chrome")
    (source / "Performance-Media_v4/07A.mp4").write_bytes(b"changed")
    p.get_by_role("link", name="Open review").press("Enter")
    expect(p.locator("main")).to_contain_text("Historical recommendation · changed")
    expect(p.locator("video[src$='07A']")).to_have_count(0)
    p.get_by_role("link", name="Inspect evidence").click()
    p.reload()
    expect(p.locator("#evidence")).to_be_visible()
    p.locator("summary").filter(has_text="Inez Bell").click()
    expect(p.locator("main")).to_contain_text("The cut's timing is verified.")
    expect(p.locator("main")).not_to_contain_text("private-store")
    p.evaluate("window.dispatchEvent(new Event('offline'))")
    expect(p.locator("#error")).to_contain_text("Connection lost")
    expect(p.locator("#verified")).to_contain_text("Last verified")
    p.get_by_role("button", name="Retry").click()
    expect(p.locator("#error")).to_be_hidden()
    expect(p.locator("#evidence")).to_be_visible()
