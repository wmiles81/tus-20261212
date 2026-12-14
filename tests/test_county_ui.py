import hashlib
import re

import pytest
from playwright.sync_api import expect

from test_county import PNG
from tus import app


PLACES = {"County Seat", "Studio City", "Last Light", "University Town",
          "Publishing Village", "Technology District", "Music Community", "Commercial District"}


def check_layout(page):
    assert page.evaluate("document.documentElement.scrollWidth - innerWidth") == 0
    assert page.locator("p, summary, button, [role=status], #session span").evaluate_all("""
        nodes => nodes.filter(n => n.clientWidth && (n.scrollWidth > n.clientWidth + 1 ||
          n.scrollHeight > n.clientHeight + 1)).map(n => n.innerText)
    """) == []


@pytest.fixture
def county(desk_page, monkeypatch, tmp_path, brief):
    page = desk_page
    art = tmp_path / "desk/art/county.png"
    art.parent.mkdir()
    art.write_bytes(PNG)
    monkeypatch.setattr("tus.county.COUNTY_SHA256", hashlib.sha256(PNG).hexdigest())
    original = app.directory

    def directory(db):
        result = original(db)
        result["residents"].append(dict(id="test", name="Test Resident", appointment="Trial",
                                        home_id="studio-city", workplace_id="last-light",
                                        commission_ids=["C1", "C999"]))
        return result

    monkeypatch.setattr(app, "directory", directory)

    def command(body):
        page.evaluate("async body => (await import('/main.js')).post('/api/commands', body)", body)

    command(brief)

    class County:
        def advance(self, version):
            command(dict(brief, version=version, request_id="new-brief", action="commission.revise",
                         payload=dict(brief["payload"], purpose="New question")))

        def open(self):
            page.get_by_role("link", name="County", exact=True).press("Enter")
            expect(page.get_by_label("Search County")).to_be_visible()
            check_layout(page)

        def read(self):
            status = page.locator("#workspace .eyebrow").first
            expect(status).to_have_text(re.compile(r"C1 / v\d+ · .*"))
            check_layout(page)
            return status.text_content().split(" · ")[0]

        def desk(self):
            page.get_by_role("link", name="Executive Desk", exact=True).press("Enter")
            page.locator(".project").get_by_role("link", name="C1 · Series research").press("Enter")
            return self.read()

        def visit(self, route, place):
            self.open()
            if route == "map":
                expect(page.locator("canvas")).to_be_visible()
                page.get_by_role("button", name=place, exact=True).click()
            else:
                self.tab_to(place)
            check_layout(page)
            resident = page.locator("details").filter(has_text="Test Resident")
            if not resident.count():
                return None
            resident.locator("summary").press("Enter")
            expect(resident).to_contain_text("Home · Studio City")
            expect(resident.get_by_role("link")).to_have_count(1)
            resident.get_by_role("link", name="C1 · Series research").press("Enter")
            return self.read()

        def tab_to(self, place):
            page.get_by_label("Search County").focus()
            for _ in range(10):
                page.keyboard.press("Tab")
                if page.evaluate("document.activeElement.textContent") == place:
                    page.keyboard.press("Enter")
                    expect(page.locator("#workspace [role=status]")).to_contain_text(place)
                    check_layout(page)
                    return place
            pytest.fail(f"Cannot reach {place} by keyboard")

    return County(), page, art


def test_workplace(county):
    ui, page, art = county
    assert ui.visit("map", "Studio City") is None
    before = ui.desk()
    assert ui.visit("map", "Last Light") == before
    ui.advance(int(before.split("/ v")[1]))
    art.unlink()
    page.set_viewport_size({"width": 375, "height": 812})
    page.evaluate("document.documentElement.style.fontSize = '200%'")
    ui.open()
    expect(page.locator("canvas")).not_to_be_visible()
    assert {ui.tab_to(place) for place in PLACES} == PLACES
    assert ui.visit("keyboard", "Last Light") == ui.desk() != before
    expect(page.locator("main")).to_contain_text("New question")


def test_historical_and_fallback(county):
    ui, page, art = county
    expected = page.locator(".edition").text_content()
    ui.open()
    expect(page.locator("canvas")).to_be_visible()
    page.evaluate("document.documentElement.style.fontSize = '200%'")
    expect(page.locator("canvas")).not_to_be_visible()
    ui.tab_to("Last Light")
    page.get_by_text("Perry Nance", exact=True).press("Enter")
    page.get_by_role("link", name="CL01 · Historical review").press("Enter")
    expect(page.locator(".edition")).to_have_text(expected)
    check_layout(page)
    page.evaluate("document.documentElement.style.fontSize = ''")
    art.write_bytes(b"replacement")
    page.get_by_role("link", name="Executive Desk", exact=True).press("Enter")
    with page.expect_response("**/api/county/map") as response:
        ui.open()
    assert response.value.status == 404
    expect(page.locator("canvas")).not_to_be_visible()
    page.get_by_label("Search County").fill("The Commons")
    expect(page.get_by_text("Chief of Staff", exact=True)).to_be_visible()
