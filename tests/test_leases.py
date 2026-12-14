import hashlib
import json
import os
import time
from datetime import timedelta

import httpx
import pytest

from tus import leases, worker
from tus.access import access_db


def send(client, command):
    return client.post("/api/commands", json=command)


def start(batch):
    client = batch.workers[0]
    task = send(client, batch.claim_body(1)).raise_for_status().json()
    identity = {k: task[k] for k in ("attempt", "grant", "host")}
    digest = hashlib.sha256(json.dumps(task, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    command = batch.body("job.start", **identity, claim=task["request_id"], digest=digest)
    send(client, command).raise_for_status()
    return identity


def test_limits(batch):
    now = batch.now
    assert leases.expiry(now, now + timedelta(seconds=20), now + timedelta(seconds=8)) == now + timedelta(seconds=8)
    assert batch.authorize(deadline=(now + timedelta(seconds=19)).isoformat()) == 200
    identity = start(batch)
    assert "Queued" in send(batch.workers[0], batch.claim_body(2)).text
    batch.advance(5)
    renewal = send(batch.workers[0], batch.body("job.renew", **identity)).raise_for_status().json()
    assert renewal["lease_expiry"] == (now + timedelta(seconds=19)).isoformat()
    batch.advance(7)
    assert batch.preview()["attempts"][0]["state"] == "unknown"
    assert send(batch.workers[0], batch.body("job.renew", **identity)).status_code == 403


@pytest.mark.parametrize("action", ["worker.pause", "worker.revoke", "batch.revoke", "job.cancel", "dispatch.stop"])
def test_interrupt_persists(batch, action):
    assert batch.authorize() == 200
    identity = start(batch)
    params = {"machine": identity["host"]} if action.startswith("worker.") else {
        "batch.revoke": {"grant": batch.grant}, "job.cancel": {"attempt": identity["attempt"]},
        "dispatch.stop": {}}[action]
    body = batch.body(action, **params)
    assert send(batch.workers[0], body).status_code == 403
    if action == "dispatch.stop":
        send(batch.owner, body).raise_for_status()
    else:
        batch.confirm(body).raise_for_status()
    assert batch.preview()["attempts"][0]["state"] == "stop requested"
    if action == "worker.pause":
        assert batch.claim(2) == 403
        batch.confirm(batch.body("worker.resume", **params)).raise_for_status()
    if action == "dispatch.stop":
        batch.version += 1
        send(batch.owner, batch.body("dispatch.resume", stop_id=body["request_id"])).raise_for_status()
        batch.version += 1
        assert batch.claim(2) == 403
        assert batch.authorize() == 409
    batch.restart()
    assert send(batch.workers[0], batch.body("job.renew", **identity)).status_code == 403
    assert batch.preview()["attempts"][0]["reserved"] == 1
    batch.advance(16)
    assert batch.preview()["attempts"][0]["state"] == "unknown"
    assert batch.confirm(batch.body("job.reconcile", attempt=identity["attempt"], evidence={})).status_code == 409
    proof = dict(terminated=True, process="wait4 receipt checked on host", files=[],
                 usage=dict(cpu_ns=100, memory_bytes=1000, cost=0, paid_calls=0))
    batch.confirm(batch.body("job.reconcile", attempt=identity["attempt"], evidence=proof)).raise_for_status()
    assert batch.preview()["attempts"][0]["reserved"] == 0
    if action == "worker.revoke":
        other = batch.pair(identity["host"])
        assert send(other, batch.claim_body(2)).status_code == 403
        other.close()
    if action == "dispatch.stop":
        assert batch.authorize() == 200


def test_uncertain_clock(batch, supervised_worker, monkeypatch):
    client, root = supervised_worker
    task = send(client, batch.claim_body(1)).json()
    monkeypatch.setattr(worker, "utc_now", lambda: batch.now + timedelta(seconds=2))
    with pytest.raises(ValueError, match="clock"):
        worker.run_one(client, task, root)
    assert not (root / "attempts" / task["attempt"] / "process.json").exists()


def test_expiry(batch, supervised_worker, tmp_path, monkeypatch):
    """Real heartbeat, elapsed expiry and reaping, with requests dropped after renewal."""
    client, root = supervised_worker
    task = send(client, batch.claim_body(1)).json()
    path = root / "attempts" / task["attempt"]
    stall = tmp_path / "stall.py"
    stall.write_text(worker.CHILD.read_text().replace(
        "clip.write(HEADER)", """Path("partial.pid").write_text(str(os.getpid()))
            clip.write(b"partial")
            clip.flush()
            import time
            time.sleep(60)"""))
    monkeypatch.setattr(worker, "CHILD", stall)
    events = []
    post = client.post
    clock = time.monotonic()
    def disconnect(url, **kwargs):
        action = kwargs["json"]["action"]
        now = time.monotonic()
        if events and events[-1][0] == "job.renew":
            if action == "job.check":
                batch.advance(7)
                send(batch.owner, batch.body("dispatch.stop")).raise_for_status()
                assert batch.preview()["attempts"][0]["state"] == "unknown"
            events.append((action, now))
            raise httpx.ReadError("lost contact")
        if action == "job.renew":
            batch.advance(5)
        events.append((action, now))
        return post(url, **kwargs)
    monkeypatch.setattr(client, "post", disconnect)
    with pytest.raises(httpx.ReadError):
        worker.run_one(client, task, root)
    elapsed = time.monotonic() - clock
    renewal, = [at-clock for action, at in events if action == "job.renew"]
    assert 4.8 <= renewal <= 5.5
    assert 13 <= elapsed - renewal < 15
    with pytest.raises(ProcessLookupError):
        os.kill(int((path / "partial.pid").read_text()), 0)
    process = json.loads((path / "process.json").read_text())
    assert process["by_expiry"] and process["terminated"]
    print(f"renewal {renewal:.3f}s, reaped by {elapsed:.3f}s, {elapsed-renewal:.3f}s from renewal")
    batch.advance(16)
    monkeypatch.setattr(client, "post", post)
    with pytest.raises(ValueError):
        worker.run_one(client, task, root)
    receipt = worker.deliver(client, root, task["attempt"])
    assert receipt["status"] == "held"
    assert receipt["file"]["sha256"] == hashlib.sha256(b"partial").hexdigest()
    assert batch.preview()["attempts"][0]["reserved"] == 1
    proof = dict(process="verified process.json", terminated=True, usage=process["usage"], files=[])
    body = batch.body("job.reconcile", attempt=task["attempt"], evidence=proof)
    assert batch.confirm(body).status_code == 409
    proof["files"] = [receipt["file"]["sha256"]]
    batch.confirm(batch.body("job.reconcile", attempt=task["attempt"], evidence=proof)).raise_for_status()
    assert batch.preview()["attempts"][0]["state"] == "reconciled"


def test_restored_owner_reconciles_without_dispatch(batch, tmp_path):
    from fastapi.testclient import TestClient
    from tus import access
    from tus.app import create_app
    from tus.recovery import backup_home, restore

    recovery = access.sys.stdout.getvalue().split()[-1]
    assert batch.authorize() == 200
    identity = start(batch)
    batch.owner.__exit__(None, None, None)
    try:
        saved = backup_home(batch.home, tmp_path / "backup")
    finally:
        batch.owner.__enter__()
    fresh = tmp_path / "fresh"
    restore(saved, fresh)
    code = access.issue_pair(fresh, recovery=recovery, old_host_isolated=True)
    phrase = "isolated owner test proof"
    access.set_passphrase(fresh, access.sys.stdout.getvalue().split()[-1], phrase)
    origin = batch.owner.headers["Origin"]
    with TestClient(create_app(fresh), base_url=origin, headers={"Origin": origin}) as client:
        client.headers["X-TUS-Proof"] = client.post("/api/pair", json={"code": code}).json()["proof"]
        client.headers["X-TUS-CSRF"] = client.get("/api/session").json()["csrf"]
        view = client.get("/api/compute/C1").raise_for_status().json()
        assert view["stop_id"] and view["attempts"][0]["reserved"]
        resume = batch.body("dispatch.resume", stop_id=view["stop_id"])
        assert send(client, resume).status_code == 409
        proof = dict(terminated=True, process="checked process.json and local files", files=[],
                     usage=dict(cpu_ns=8000, memory_bytes=1000, cost=0, paid_calls=0))
        command = batch.body("job.reconcile", attempt=identity["attempt"], evidence=proof)
        assert send(client, command).status_code == 403
        client.post("/api/confirm", json=dict(command=command, passphrase=phrase)).raise_for_status()
        send(client, command).raise_for_status()
        assert client.get("/api/compute/C1").json()["stop_id"]
        send(client, resume).raise_for_status()
        with access_db(fresh) as db:
            assert db.execute("SELECT revoked FROM compute_grant").fetchone()[0]
            assert not db.execute("SELECT 1 FROM compute_attempt WHERE reserved=1").fetchone()


def test_controls_in_browser(batch, work_page, passphrase):
    from playwright.sync_api import expect
    assert batch.authorize() == 200
    start(batch)
    page = work_page
    page.get_by_role("link", name="C1 · Series research").first.click()
    page.get_by_role("link", name="Compute", exact=True).click()
    page.get_by_text("Controls for machine-one", exact=True).click()
    controls = page.locator("details").filter(has_text="Controls for machine-one")
    controls.get_by_label("Owner confirmation passphrase").first.fill(passphrase)
    controls.get_by_role("button", name="Pause worker").click()
    expect(page.locator("main")).to_contain_text("stop requested")
    page.get_by_role("button", name="Emergency stop all dispatch").click()
    expect(page.locator("main")).to_contain_text("Dispatch stopped")
    expect(page.locator("main")).to_contain_text("revoked")


@pytest.mark.parametrize("limit", ["cpu", "memory", "cancel"])
def test_child_limits_and_reachable_stop(batch, supervised_worker, tmp_path, monkeypatch, limit):
    """Run the standard child bootstrap with a test-only payload after extraction."""
    client, root = supervised_worker
    task = send(client, batch.claim_body(1)).json()
    path = root / "attempts" / task["attempt"]
    child = tmp_path / "limits.py"
    payload = {"cpu": "while True: pass", "memory": "data = b'x' * (270 * 1024**2)\n    time.sleep(20)",
               "cancel": "time.sleep(20)"}[limit]
    child.write_text(worker.CHILD.read_text().replace('\n\nif __name__', '\n    ' + payload + '\n\nif __name__'))
    monkeypatch.setattr(worker, "CHILD", child)
    post = client.post
    def interrupt(url, **kwargs):
        if limit == "cancel" and kwargs["json"]["action"] == "job.check":
            batch.confirm(batch.body("job.cancel", attempt=task["attempt"])).raise_for_status()
        return post(url, **kwargs)
    monkeypatch.setattr(client, "post", interrupt)
    before = time.monotonic()
    assert worker.run_one(client, task, root)["status"] == "held"
    elapsed = time.monotonic() - before
    record = json.loads((path / "process.json").read_text())
    assert record["terminated"] and record["exit"] != 0 and record["by_expiry"]
    print(limit, elapsed, record)
    if limit == "cpu":
        assert 2e9 <= record["usage"]["cpu_ns"] < 4e9
    elif limit == "memory":
        assert elapsed < 3
    else:
        assert elapsed < 2 and record["reason"] == "authority withdrawn"


def test_terminal_pause(batch, supervised_worker, monkeypatch):
    from argparse import Namespace
    from contextlib import closing
    client, root = supervised_worker
    assert send(client, batch.body("job.pause", machine="machine-one")).status_code == 403
    monkeypatch.setattr(worker.httpx, "Client", lambda **kwargs: closing(client))
    origin = str(client.base_url)
    worker.main(Namespace(home=root.parent, operation="pause", target="C1"), origin)
    assert (root / "paused").exists()
    machine = next(h for h in batch.preview()["hosts"] if h["machine"] == "machine-three")
    assert machine["reason"] == "paused"
    worker.main(Namespace(home=root.parent, operation="resume-local"), origin)
    assert not (root / "paused").exists()
    assert next(h for h in batch.preview()["hosts"] if h["machine"] == "machine-three")["reason"] == "paused"


def test_contact_failure_at_exit(batch, supervised_worker, tmp_path, monkeypatch):
    client, root = supervised_worker
    task = send(client, batch.claim_body(1)).json()
    path = root / "attempts" / task["attempt"]
    child = tmp_path / "finish.py"
    child.write_text(worker.CHILD.read_text().replace(
        '\n\nif __name__', '\n    while not Path("checking").exists(): time.sleep(.01)\n\nif __name__'))
    monkeypatch.setattr(worker, "CHILD", child)
    post = client.post

    def drop_check(url, **kwargs):
        if kwargs["json"]["action"] == "job.check":
            (path / "checking").touch()
            time.sleep(.2)
            raise httpx.ReadError("disconnected as child exited")
        return post(url, **kwargs)

    monkeypatch.setattr(client, "post", drop_check)
    with pytest.raises(httpx.ReadError):
        worker.run_one(client, task, root)
    assert batch.preview()["attempts"][0]["reserved"]
    assert worker.deliver(client, root, task["attempt"])["status"] == "held"


def test_sleep_before_launch(batch, supervised_worker, monkeypatch):
    client, root = supervised_worker
    task = send(client, batch.claim_body(1)).json()
    guard = worker._guard

    def sleep_after_ack(*args):
        cutoff = guard(*args)
        batch.advance(16)
        clock = worker.clips.continuous
        monkeypatch.setattr(worker.clips, "continuous", lambda: clock() + 16)
        return cutoff

    monkeypatch.setattr(worker, "_guard", sleep_after_ack)
    monkeypatch.setattr(worker.subprocess, "Popen", lambda *a, **kw: pytest.fail("stale launch"))
    with pytest.raises(ValueError, match="expired"):
        worker.run_one(client, task, root)


def test_revoked_local_partial(batch):
    assert batch.authorize() == 200
    identity = start(batch)
    batch.confirm(batch.body("worker.revoke", machine=identity["host"])).raise_for_status()
    proof = dict(terminated=True, process="worker/attempts/ID/process.json checked", files=[],
                 usage=dict(cpu_ns=12000, memory_bytes=1000, cost=0, paid_calls=0))
    digest = hashlib.sha256(b"partial").hexdigest()
    for hashes in [["bad"], [digest, digest], digest, [42]]:
        body = batch.body("job.reconcile", attempt=identity["attempt"], evidence=dict(proof, local_files=hashes))
        assert batch.confirm(body).status_code == 409
    body = batch.body("job.reconcile", attempt=identity["attempt"], evidence=dict(proof, local_files=[digest]))
    batch.confirm(body).raise_for_status()
    with access_db(batch.home) as db:
        saved = db.execute("SELECT payload FROM compute_receipt WHERE request_id=?", (body["request_id"],)).fetchone()
        assert json.loads(saved[0])["evidence"]["local_files"] == [digest]
        assert not db.execute("SELECT 1 FROM compute_output").fetchone()


def test_child_wakes_after_expiry(batch, supervised_worker, tmp_path, monkeypatch):
    """Only the child's suspend-inclusive clock advances. Its parent cannot detect the jump."""
    client, root = supervised_worker
    task = send(client, batch.claim_body(1)).json()
    child = tmp_path / "wake.py"
    child.write_text(worker.CHILD.read_text().replace(
        "clip.write(HEADER)", """clip.write(HEADER)
            clip.flush()
            global continuous
            original = continuous
            continuous = lambda: original() + 16"""))
    monkeypatch.setattr(worker, "CHILD", child)
    result = worker.run_one(client, task, root)
    assert result["status"] == "held"
    assert result["file"]["size"] == len(worker.clips.HEADER)
    process = json.loads((root / "attempts" / task["attempt"] / "process.json").read_text())
    assert process["exit"] == 1


def test_local_partial_in_browser(batch, work_page, passphrase):
    from playwright.sync_api import expect
    assert batch.authorize() == 200
    identity = start(batch)
    batch.confirm(batch.body("worker.revoke", machine=identity["host"])).raise_for_status()
    page = work_page
    page.get_by_role("link", name="C1 · Series research").first.click()
    page.get_by_role("link", name="Compute", exact=True).click()
    page.locator("summary").filter(has_text=batch.grant).click()
    page.get_by_text("Interruption and accounting", exact=True).click()
    form = page.locator("form").filter(has_text="Release reservation")
    digest = hashlib.sha256(b"partial clip").hexdigest()
    form.get_by_label("Local partial SHA-256").fill(digest)
    form.get_by_label("Process receipt reference").fill("local process.json checked")
    form.get_by_label("Measured CPU").fill("2000")
    form.get_by_label("Peak memory").fill("50000")
    form.get_by_label("I verified termination").check()
    form.get_by_label("Owner confirmation passphrase").fill(passphrase)
    form.get_by_role("button", name="Release reservation").click()
    expect(page.locator("#notice")).to_contain_text("reconciled")
    with access_db(batch.home) as db:
        saved = db.execute("SELECT payload FROM compute_receipt WHERE action='job.reconcile'").fetchone()
        assert json.loads(saved[0])["evidence"]["local_files"] == [digest]


@pytest.mark.parametrize("offset_ms", [-100, 100])
def test_worker_clock_offset(batch, supervised_worker, monkeypatch, offset_ms):
    client, root = supervised_worker
    monkeypatch.setattr(worker, "utc_now", lambda: batch.now + timedelta(milliseconds=offset_ms))
    task = send(client, batch.claim_body(1)).json()
    assert worker.run_one(client, task, root)["status"] == "awaiting review"


@pytest.mark.parametrize("offset_ms", [-751, 751])
def test_out_of_bounds_return_clock(batch, supervised_worker, monkeypatch, offset_ms):
    client, root = supervised_worker
    post = client.post

    def skew(url, **kwargs):
        body = kwargs["json"]
        if body["action"] == "job.return":
            stamp = (batch.now + timedelta(milliseconds=offset_ms)).isoformat()
            body["payload"].update(started=stamp, finished=stamp)
        return post(url, **kwargs)

    monkeypatch.setattr(client, "post", skew)
    task = send(client, batch.claim_body(1)).json()
    assert worker.run_one(client, task, root)["status"] == "held"


def test_clock_tolerance_never_extends_server_expiry(batch, supervised_worker, monkeypatch):
    client, root = supervised_worker
    assert batch.confirm(batch.body("batch.revoke", grant=batch.grant)).is_success
    assert batch.authorize(deadline=(batch.now + timedelta(seconds=2)).isoformat()) == 200
    monkeypatch.setattr(worker, "utc_now", lambda: batch.now - timedelta(milliseconds=100))
    post = client.post

    def delay(url, **kwargs):
        if kwargs["json"]["action"] == "job.return":
            batch.advance(2)
        return post(url, **kwargs)

    monkeypatch.setattr(client, "post", delay)
    task = send(client, batch.claim_body(1)).json()
    assert worker.run_one(client, task, root)["status"] == "held"
