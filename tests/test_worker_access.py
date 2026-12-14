"""Isolated service tests. The proxy boundary is simulated, with no real network."""
import json
from argparse import Namespace
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from tus import worker
from tus.access import access_db
from tus.devices import command_digest


PRIVATE = "https://coltrane.example.test:8443"
OTHER = "https://other.example.test"
MAC = "machine-third-mac"


def endpoint(batch, origin=PRIVATE, peer="127.0.0.1"):
    return TestClient(batch.owner.app, base_url=origin, client=(peer, 40000), headers={"Origin": origin})


@pytest.fixture
def paired_browser(batch, passphrase):
    (batch.home / "remote.json").write_text(json.dumps({"origin": PRIVATE}))
    code = batch.owner.post("/api/enroll", json=dict(machine=MAC, role="companion", scope=[],
        device="Independent browser", passphrase=passphrase)).raise_for_status().json()["code"]
    with closing(endpoint(batch)) as client:
        client.headers["X-TUS-Proof"] = client.post("/api/pair", json={"code": code}).raise_for_status().json()["proof"]
        assert client.get("/api/desk").is_success
        yield client


def issue(batch):
    return batch.confirm(batch.body("worker.enroll", machine=MAC, profile=batch.preview()["profile"],
                                    origin=PRIVATE)).raise_for_status().json()["code"]


def test_separate_authority(batch, paired_browser):
    with closing(endpoint(batch)) as client:
        data = dict(code=issue(batch), profile=batch.preview()["profile"])
        data["sample_sha256"] = batch.sample(data["code"])
        token = client.post("/api/worker/pair", json=data).raise_for_status().json()["token"]
        client.headers["Authorization"] = "Bearer " + token
        assert batch.authorize() == 200
        claim = batch.claim_body(1)
        assert client.post("/api/commands", json=claim, headers={"Origin": OTHER}).status_code == 403
        assert client.get("/api/desk").status_code == 403
        task = client.post("/api/commands", json=claim).raise_for_status().json()
        identity = {k: task[k] for k in ("attempt", "grant", "host")}
        start = batch.body("job.start", **identity, claim=task["request_id"], digest=command_digest(task))
        assert batch.workers[0].post("/api/commands", json=start).status_code == 403
        client.post("/api/commands", json=start).raise_for_status()
        renew = batch.body("job.renew", **identity)
        device = paired_browser.get("/api/session").json()
        batch.confirm(dict(batch.body("device.revoke"), target=device["device"], version=device["version"])).raise_for_status()
        assert paired_browser.get("/api/desk").status_code == 403
        batch.advance(5)
        assert client.post("/api/commands", json=renew).status_code == 200
        batch.confirm(dict(batch.body("machine.lost"), target=MAC, version=0)).raise_for_status()
        assert client.post("/api/commands", json=renew).status_code == 403
        assert client.post("/api/commands", json=batch.claim_body(2)).status_code == 403
        assert client.get("/api/receipts/" + task["request_id"]).status_code == 403
        assert batch.preview()["attempts"][0]["state"] == "stop requested"
        assert batch.claim(2) == 200


def test_bound_route(batch, paired_browser):
    assert batch.preview()["private_origin"] == PRIVATE
    profile = batch.preview()["profile"]
    assert batch.confirm(batch.body("worker.enroll", machine=MAC, profile=profile, origin=OTHER)).status_code == 403
    code = issue(batch)
    data = dict(code=code, profile=profile, sample_sha256=batch.sample(code))
    with closing(batch.client()) as local, closing(endpoint(batch)) as private:
        for wrong in (local, paired_browser, endpoint(batch, peer="192.0.2.1"), endpoint(batch, OTHER)):
            assert wrong.post("/api/worker/pair", json=data).status_code == 403
        token = private.post("/api/worker/pair", json=data).raise_for_status().json()["token"]
        assert batch.authorize() == 200
        command = batch.claim_body(1)
        auth = {"Authorization": "Bearer " + token}
        for wrong in (local, paired_browser, endpoint(batch, peer="192.0.2.1"), endpoint(batch, OTHER)):
            assert wrong.post("/api/commands", json=command, headers=auth).status_code == 403
        assert private.post("/api/commands", json=command, headers={
            "Authorization": batch.workers[0].headers["Authorization"]}).status_code == 403
        assert private.post("/api/commands", json=command, headers=auth).status_code == 200
        from tus.worker_access import eligible
        attempt = batch.preview()["attempts"][0]["id"]
        with access_db(batch.home) as db:
            assert eligible(db, MAC, attempt)
            assert not eligible(db, "machine-one", attempt)
        (batch.home / "remote.json").write_text(json.dumps(dict(origin=OTHER)))
        with closing(endpoint(batch, OTHER)) as changed:
            assert changed.post("/api/commands", json=command, headers=auth).status_code == 403
        assert private.post("/api/commands", json=command, headers=auth).status_code == 403
        assert MAC not in batch.preview()["manifest"]["hosts"]
        with access_db(batch.home) as db:
            assert not eligible(db, MAC, attempt)


def test_remote_cli(batch, paired_browser, tmp_path, monkeypatch):
    home = tmp_path / "remote-worker"
    home.mkdir(mode=0o700)
    origin = str(batch.owner.base_url)
    args = Namespace(operation="pair", home=home, private=True)
    with pytest.raises(ValueError, match="private"):
        worker.main(args, origin)
    (home / "remote.json").write_text(json.dumps(dict(origin=PRIVATE)))
    code = issue(batch)
    monkeypatch.setattr(worker, "getpass", lambda _: code)
    monkeypatch.setattr(worker, "utc_now", lambda: batch.now)
    monkeypatch.setattr(worker.os, "nice", lambda _: None)
    monkeypatch.setattr("builtins.input", lambda _: "RUN")

    def transport(**kwargs):
        assert kwargs["base_url"] == PRIVATE and kwargs["trust_env"] is False
        assert kwargs.get("verify", True) and not kwargs.get("follow_redirects")
        client = endpoint(batch)
        client.headers.update(kwargs["headers"])
        return closing(client)

    monkeypatch.setattr(worker.httpx, "Client", transport)
    worker.main(args, origin)
    assert batch.authorize() == 200
    worker.main(Namespace(operation="run", home=home, target="C1", version=1, grant=batch.grant,
                          task=1, private=True), origin)
    attempt, = batch.preview()["attempts"]
    assert attempt["state"] == "awaiting review"
    saved = json.loads((home / "worker" / "attempts" / attempt["id"] / "return.json").read_text())
    wrong = batch.workers[0].post("/api/commands", json=dict(saved, request_id="wrong-host-return"))
    assert wrong.status_code == 403
    worker.main(Namespace(operation="deliver", home=home, attempt=attempt["id"], private=True), origin)
    assert batch.preview()["attempts"] == [attempt]
    worker.main(Namespace(operation="pause", home=home, target="C1", private=True), origin)
    assert MAC not in batch.preview()["manifest"]["hosts"]
    assert not list(home.rglob("*.sqlite3"))
    batch.confirm(dict(batch.body("machine.lost"), target=MAC, version=0)).raise_for_status()
    assert paired_browser.get("/api/desk").status_code == 403
    with closing(endpoint(batch)) as revoked:
        token = json.loads((home / "worker" / "worker.json").read_text())["token"]
        revoked.headers["Authorization"] = "Bearer " + token
        assert revoked.post("/api/commands", json=saved).status_code == 403


def test_private_enrollment_screen(batch, paired_browser, work_page, passphrase):
    from playwright.sync_api import expect
    page = work_page
    page.get_by_role("link", name="C1 · Series research").first.click()
    page.get_by_role("link", name="Compute", exact=True).click()
    page.get_by_text("Enroll a worker", exact=True).click()
    page.get_by_role("combobox", name="Registered machine").select_option(MAC)
    page.get_by_role("combobox", name="Worker connection").select_option(PRIVATE)
    page.get_by_label("Owner confirmation passphrase").first.fill(passphrase)
    page.get_by_role("button", name="Issue worker code").click()
    expect(page.locator("#notice")).to_contain_text(PRIVATE)
    assert any(h["machine"] == MAC and h["origin"] == PRIVATE for h in batch.preview()["hosts"])


def test_private_race_restart_and_expiry(batch, paired_browser, tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    with closing(endpoint(batch)) as remote:
        worker.pair(remote, issue(batch), tmp_path / "worker")
        assert batch.authorize() == 200
        requests = [batch.claim_body(1), batch.claim_body(1)]
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda client, body: client.post("/api/commands", json=body),
                                    (batch.workers[0], remote), requests))
        assert sorted(r.status_code for r in results) == [200, 409]
        winner = next(i for i, r in enumerate(results) if r.is_success)
        auth = remote.headers["Authorization"]
    batch.restart()
    with closing(endpoint(batch)) as remote:
        remote.headers["Authorization"] = auth
        clients = [batch.workers[0], remote]
        claim = clients[winner].post("/api/commands", json=requests[winner]).raise_for_status().json()
        assert claim == results[winner].json()
        assert batch.reservations(1) == 1
        receipt = "/api/receipts/" + claim["request_id"]
        assert clients[1 - winner].get(receipt).status_code == 404
        assert clients[winner].get(receipt).json() == claim
        batch.advance(16)
        identity = {k: claim[k] for k in ("attempt", "grant", "host")}
        start = batch.body("job.start", **identity, claim=claim["request_id"], digest=command_digest(claim))
        assert clients[winner].post("/api/commands", json=start).status_code == 403
        assert batch.preview()["attempts"][0]["state"] == "unknown"


def test_pause_command_uses_enrolled_route(batch, paired_browser, work_page, tmp_path):
    from playwright.sync_api import expect

    with closing(endpoint(batch)) as remote:
        worker.pair(remote, issue(batch), tmp_path / "worker")
    page = work_page
    page.get_by_role("link", name="C1 · Series research").first.click()
    page.get_by_role("link", name="Compute", exact=True).click()
    expect(page.get_by_text("Worker capacity", exact=True)).to_be_visible()
    prefix = '~/.venvs/tus/bin/python -m tus --home "${trial:?}" worker '
    for host, flag in (("machine-one", ""), (MAC, "--private ")):
        controls = page.locator("details").filter(has_text="Controls for " + host)
        expect(controls.locator("code")).to_have_text(prefix + flag + "pause C1", timeout=1500)
    expect(page.locator("main")).not_to_contain_text("python -m tus worker pause")
