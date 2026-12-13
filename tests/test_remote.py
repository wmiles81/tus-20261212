import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from tus import access
from tus.app import create_app

ORIGIN = "https://desk.test"


def client(app, origin=ORIGIN):
    return TestClient(app, base_url=origin, headers={"Origin": origin})


@pytest.fixture
def remote(owner, passphrase, monkeypatch):
    now = access._now()
    monkeypatch.setattr(access, "_now", lambda: now)

    class Remote:
        home = owner.app.state.home
        config = home / "remote.json"

        def register(self, origin=ORIGIN):
            self.config.write_text(json.dumps({"origin": origin}))

        def issue(self, role="companion"):
            return owner.post("/api/enroll", json=dict(role=role, device="second Mac",
                              machine="machine-second", scope=[], passphrase=passphrase)).json()["code"]

        def pair(self, role="companion"):
            c = client(owner.app)
            result = c.post("/api/pair", json={"code": self.issue(role)})
            assert result.status_code == 200, result.text
            cookie = result.headers["set-cookie"].lower()
            assert all(flag in cookie for flag in ["secure", "httponly", "samesite=strict", "path=/"])
            assert "domain=" not in cookie
            c.headers["X-TUS-Proof"] = result.json()["proof"]
            return c

        def invalid_config(self):
            self.config.write_text("{")
            return owner.get("/api/desk").status_code, client(owner.app).get("/").status_code

        def pair_readers(self):
            self.register()
            self.mac = self.pair()
            self.browser = self.pair()
            session = self.mac.get("/api/session").json()
            assert session["allowed_actions"] == ["read"]
            self.device = session["device"]

        def paired_read(self):
            response = self.mac.get("/api/evidence/07A")
            assert response.headers["cache-control"] == "no-store"
            return response.status_code

        def revoked_read(self):
            cmd = dict(action="device.revoke", target=self.device, version=0, payload={}, request_id=uuid4().hex)
            assert owner.post("/api/confirm", json=dict(command=cmd, passphrase=passphrase)).is_success
            assert owner.post("/api/commands", json=cmd).is_success
            response = self.mac.get("/api/evidence/07A", headers={"Range": "bytes=0-1"})
            assert response.headers["cache-control"] == "no-store"
            with access.access_db(self.home) as db:
                assert db.execute("""SELECT 1 FROM audit WHERE target='evidence-preview'
                                   AND device=? AND outcome='denied'""", (self.device,)).fetchone()
                audit = str([tuple(row) for row in db.execute("SELECT * FROM audit")])
                assert all(secret not in audit for secret in (
                    passphrase, self.mac.headers["X-TUS-Proof"], self.mac.cookies[access.COOKIE]))
            assert self.browser.get("/api/evidence/07A").is_success
            assert owner.get("/api/desk").is_success
            return response.status_code

    return Remote()


def test_remote_boundary(remote):
    assert remote.invalid_config() == (200, 403)
    remote.pair_readers()
    assert remote.paired_read() == 200
    assert remote.revoked_read() == 403


def test_remote_write_headers(remote, brief):
    remote.register()
    writer = remote.pair("owner")
    session = writer.get("/api/session").json()
    assert brief["action"] in session["allowed_actions"]
    csrf = {"X-TUS-CSRF": session["csrf"]}
    foreign = {**csrf, "Origin": "https://desk.test.example"}
    assert writer.post("/api/commands", json=brief, headers=foreign).status_code == 403
    assert writer.post("/api/commands", json=brief).status_code == 403
    assert writer.get("/api/receipts/" + brief["request_id"]).status_code == 404
    assert writer.post("/api/commands", json=brief, headers=csrf).json()["status"] == "queued"


def test_configuration(remote, owner):
    from tus.remote import private_origin

    assert private_origin(remote.home) is None
    for value in ["https://user@desk.test", "http://desk.test", "https://localhost", "https://127.0.0.1",
                  "https://desk.test:0", "https://desk.test:65536", "https://desk.test/extra",
                  "https://desk.test?", "https://desk.test#", "https://desk.test\n", 12, None]:
        remote.register(value)
        assert private_origin(remote.home) is None
    for raw in ['{"origin":"https://desk.test","key":"no"}',
                '{"origin":"https://desk.test","origin":"https://desk.test"}', "[]", "{" * 1500]:
        remote.config.write_text(raw)
        assert private_origin(remote.home) is None
    remote.config.unlink()
    remote.config.symlink_to("remote.json")
    assert private_origin(remote.home) is None
    assert owner.get("/api/desk").is_success


def test_route_and_origin_binding(remote, owner):
    remote.register()
    mac = remote.pair()
    for header in ("Forwarded", "X-Forwarded-For", "X-Forwarded-Proto", "X-Forwarded-Host", "X-Real-IP"):
        for c in [owner, mac]:
            assert c.get("/", headers={header: "https"}).status_code == 403
    for host in ["desk.test.invalid", "desk.test:444", "user@desk.test"]:
        assert mac.get("/", headers={"Host": host}).status_code == 403
    assert mac.get("/", headers=[("Host", "desk.test")] * 2).status_code == 403
    assert mac.post("/api/commands", headers=[("Origin", ORIGIN)] * 2, json={}).status_code == 403
    code = remote.issue()
    remote.register(ORIGIN + ":8443")
    assert mac.get("/").status_code == 403
    other = client(owner.app, ORIGIN + ":8443")
    assert other.get("/").is_success
    assert other.post("/api/pair", json={"code": code}).status_code == 403
    for src, dest in [(mac, other), (mac, owner), (owner, other)]:
        assert dest.get("/api/session", headers={
            "Cookie": f"{access.COOKIE}={src.cookies[access.COOKIE]}",
            "X-TUS-Proof": src.headers["X-TUS-Proof"]}).status_code == 401
    assert owner.get("/api/session", headers={
        "Cookie": f"{access.COOKIE}={mac.cookies[access.COOKIE]}",
        "X-TUS-Proof": mac.headers["X-TUS-Proof"] + " " + ORIGIN}).status_code == 401
    remote.config.unlink()
    assert other.get("/").status_code == 403
    assert owner.get("/api/desk").is_success


def test_terminal_pairing_stays_local(tmp_path, monkeypatch):
    secrets = []
    monkeypatch.setattr(access, "_reveal_recovery", secrets.append)
    app = create_app(tmp_path)
    local = client(app, "http://127.0.0.1:8765")
    for attempt in range(2):
        code = access.issue_pair(tmp_path, recovery=secrets[0] if attempt else None)
        (tmp_path / "remote.json").write_text(json.dumps({"origin": ORIGIN}))
        if not attempt:
            assert client(app).get("/").status_code == 403
            access.set_passphrase(tmp_path, secrets[0], "synthetic phrase")
            assert client(app).get("/").status_code == 403
        else:
            assert client(app).get("/").is_success
        assert client(app).post("/api/pair", json={"code": code}).status_code == 403
        assert local.post("/api/pair", json={"code": code}).is_success


def test_null_origin_cannot_pair(remote, owner):
    remote.register()
    c = client(owner.app)
    code = remote.issue()
    assert c.post("/api/pair", json={"code": code}, headers={"Origin": "null"}).status_code == 403
    assert c.post("/api/pair", json={"code": code}).status_code == 200


def test_remote_browser(page, remote, owner):
    from playwright.sync_api import expect

    remote.register()

    def respond(route):
        req = route.request
        assert req.url.startswith(ORIGIN + "/")
        c = TestClient(owner.app, base_url=ORIGIN)
        response = c.request(req.method, req.url, headers=req.all_headers(), content=req.post_data_buffer)
        route.fulfill(status=response.status_code, headers=dict(response.headers), body=response.content)

    page.route("**/*", respond)
    page.add_init_script("""
        const send = window.fetch.bind(window);
        window.fetch = (url, options) => {
            if (new URL(url, location.href).pathname === "/api/pair")
                window.pairPolicy = options.referrerPolicy;
            return send(url, options);
        };
    """)
    document = page.goto(ORIGIN)
    assert document.headers["referrer-policy"] == "no-referrer"
    expect(page.locator("#pair")).to_be_visible()
    labels = page.locator("#pair form .eyebrow, #pair form h1").all_text_contents()
    page.locator("#code").fill(remote.issue())
    with page.expect_request(ORIGIN + "/api/pair") as pairing:
        page.locator("#pair button").click()
    assert pairing.value.all_headers()["origin"] == ORIGIN
    assert (page.evaluate("window.pairPolicy"), labels) == (
        "same-origin", ["Private access · desk.test", "Pair this device"])
    expect(page.locator("#connection")).to_contain_text("Connected · https://desk.test")
    expect(page.locator("#limits")).to_contain_text("owner · Device")
    expect(page.locator("#limits")).to_contain_text("read")
    page.reload()
    expect(page.locator("#verified")).to_contain_text("Last verified")
    remote.config.unlink()
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.locator("#pair")).to_be_visible()
    expect(page.locator("#workspace")).to_be_empty()
    assert owner.get("/api/desk").is_success
