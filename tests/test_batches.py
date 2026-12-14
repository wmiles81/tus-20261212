def test_fixed_scope(batch):
    assert batch.authorize(paid_calls=1) == 403
    assert batch.authorize(retries=1) == 403
    assert batch.authorize() == 200
    assert batch.claim(13) == 403
    assert batch.claim(1, changed_settings=True) == 403
    assert sorted(batch.race_claim(1)) == [200, 409]
    batch.restart()
    assert batch.reservations(1) == 1
    assert batch.claim(1) == 409


def test_replay_and_capacity(batch):
    assert batch.authorize() == 200
    first, other = batch.workers
    command = batch.claim_body(2)
    response = first.post("/api/commands", json=command)
    assert response.is_success
    receipt = response.json()
    assert receipt["task"]["first_frame"] == 24 and "tasks" not in receipt
    assert receipt["host"] == "machine-one"
    lookup = "/api/receipts/" + command["request_id"]
    assert first.get(lookup).json() == receipt
    assert other.get(lookup).status_code == 404
    assert batch.owner.get(lookup).status_code == 404
    assert first.post("/api/commands", json=command).json() == receipt
    assert other.post("/api/commands", json=command).status_code == 409
    command["payload"]["task_id"] = 3
    assert first.post("/api/commands", json=command).status_code == 409
    assert batch.claim(3) == 409
    assert batch.claim(3, worker=1) == 200
    batch.advance(16)
    assert batch.claim(4) == 409


def test_no_client_authority(batch, operator):
    assert batch.authorize() == 200
    for client in [batch.owner, operator]:
        assert client.post("/api/commands", json=batch.claim_body(2)).status_code == 403
    worker = batch.workers[0]
    assert not worker.get("/api/desk").is_success
    assert not worker.get("/api/compute/C1").is_success
    assert worker.post("/api/commands", json=batch.body("dispatch.stop")).status_code == 403
    assert batch.owner.post("/api/commands", json=batch.body("dispatch.stop")).is_success
    assert batch.claim(1) == 403


def test_wrong_sample_and_expired_code(batch):
    code = batch.challenge("machine-three")
    body = dict(code=code, profile=batch.preview()["profile"], sample_sha256="0" * 64)
    assert batch.client().post("/api/worker/pair", json=body).status_code == 403
    code = batch.challenge("machine-three")
    body["code"] = code
    batch.advance(301)
    body["sample_sha256"] = batch.sample(code)
    assert batch.client().post("/api/worker/pair", json=body).status_code == 403


def test_compute_screen(batch, work_page, passphrase):
    from playwright.sync_api import expect
    page = work_page
    page.get_by_role("link", name="C1 · Series research").first.click()
    page.get_by_role("link", name="Compute", exact=True).click()
    expect(page.locator("main")).to_contain_text("clip-12.y4m")
    expect(page.locator("main")).to_contain_text("machine-two")
    page.get_by_text("Enroll a local worker", exact=True).click()
    machines = page.get_by_role("combobox", name="Registered machine")
    expect(machines.locator('option[value="machine-three"]')).to_have_count(1)
    expect(machines.locator('option[value="machine-one"]')).to_have_count(0)
    machines.select_option("machine-three")
    page.get_by_label("Owner confirmation passphrase").first.fill(passphrase)
    page.get_by_role("button", name="Issue worker code").click()
    expect(page.locator("#notice")).to_contain_text("machine-three")
    page.get_by_label("Owner confirmation passphrase").last.fill(passphrase)
    page.get_by_role("button", name="Authorize 12 clips").click()
    expect(page.locator("#notice")).to_contain_text("authorized")
    expect(page.locator("main")).to_contain_text("Grant history")
    page.set_viewport_size({"width": 375, "height": 812})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_backup_suspends_compute(batch, tmp_path):
    from tus.access import access_db
    from tus.recovery import backup_home, restore
    assert batch.authorize() == 200
    assert batch.claim(1) == 200
    batch.challenge("machine-three")
    batch.owner.__exit__(None, None, None)
    try:
        saved = backup_home(batch.home, tmp_path / "saved")
    finally:
        batch.owner.__enter__()
    fresh = tmp_path / "fresh"
    report = restore(saved, fresh)
    with access_db(fresh) as db:
        assert not db.execute("SELECT 1 FROM compute_host WHERE credential IS NOT NULL OR challenge IS NOT NULL").fetchone()
        assert db.execute("SELECT revoked FROM compute_grant").fetchone()[0]
        assert report["interrupted"] == [db.execute("SELECT id FROM compute_attempt WHERE reserved=1").fetchone()[0]]


def test_exact_manifest_and_earlier_deadline(batch):
    from datetime import timedelta
    preview = batch.preview()["manifest"]
    assert batch.authorize(source=dict(preview["source"], revision=2)) == 403
    assert batch.authorize(tasks=preview["tasks"][:-1]) == 403
    assert batch.authorize(profile=dict(preview["profile"], unattended=True)) == 403
    assert batch.authorize(max_cost=False) == 403
    deadline = (batch.now + timedelta(seconds=7)).isoformat()
    assert batch.authorize(deadline=deadline) == 200
    assert batch.claim(True) == 403
    response = batch.workers[0].post("/api/commands", json=batch.claim_body(1))
    assert response.json()["lease_expiry"] == deadline
    batch.advance(7)
    assert batch.claim(2, worker=1) == 403


def test_only_registered_machines(batch):
    profile = batch.preview()["profile"]
    assert batch.confirm(batch.body("worker.enroll", machine="machine-fresh", profile=profile)).status_code == 403
    assert batch.confirm(batch.body("worker.enroll", machine="machine-one", profile=profile)).status_code == 409
    assert batch.authorize() == 200
    lost = dict(batch.body("machine.lost"), target="machine-one", version=0)
    assert batch.confirm(lost).is_success
    assert batch.claim(1) == 403
    assert batch.claim(1, worker=1) == 200


def test_challenge_specific_sample():
    from tus.batches import sample_digest
    assert len({sample_digest(str(n).zfill(43)) for n in range(13)}) == 13


def test_queued_capacity(batch, work_page):
    from playwright.sync_api import expect
    assert batch.authorize() == 200
    assert batch.claim(1) == 200
    assert batch.claim(1) == 409
    waiting = batch.claim_body(2)
    assert batch.workers[0].post("/api/commands", json=waiting).status_code == 409
    assert batch.claim(2) == 409
    assert batch.reservations(2) == 0
    queued, = batch.preview()["queued"]
    assert (queued["task_id"], queued["host"], queued["grant"]) == (2, "machine-one", batch.grant)
    page = work_page
    page.get_by_role("link", name="C1 · Series research").first.click()
    page.get_by_role("link", name="Compute", exact=True).click()
    expect(page.locator("main")).to_contain_text("Task 2 · Queued")
    assert batch.claim(2, worker=1) == 200
    assert batch.preview()["queued"] == []
    assert batch.claim(3) == 409
    assert batch.preview()["queued"]
    assert batch.confirm(batch.body("batch.revoke", grant=batch.grant)).is_success
    assert batch.preview()["queued"] == []


def test_queued_replay_never_launches(batch, supervised_worker):
    from tus import worker
    client, root = supervised_worker
    task = client.post("/api/commands", json=batch.claim_body(1)).json()
    waiting = batch.claim_body(2)
    assert client.post("/api/commands", json=waiting).status_code == 409
    refused = client.get("/api/receipts/" + waiting["request_id"]).json()
    assert refused["status"] == "queued" and "attempt" not in refused
    forged = batch.body("job.start", claim=waiting["request_id"], digest="0" * 64,
                        host=task["host"], attempt=task["attempt"], grant=batch.grant)
    assert client.post("/api/commands", json=forged).status_code == 403
    assert worker.run_one(client, task, root)["status"] == "awaiting review"
    assert client.post("/api/commands", json=waiting).status_code == 409
    assert batch.reservations(2) == 0
    assert batch.preview()["queued"]
    batch.advance(3600)
    assert batch.preview()["queued"] == []
