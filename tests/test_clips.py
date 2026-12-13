import base64
from contextlib import closing
from hashlib import sha256
from pathlib import Path

import httpx
import pytest

from tus import batches, clips, worker
from tus.access import access_db
from tus.recovery import backup_home, restore


def claim(batch, client, index=1):
    return client.post("/api/commands", json=batch.claim_body(index)).raise_for_status().json()


def test_clips(batch, supervised_worker, tmp_path):
    client, root = supervised_worker
    results = [worker.run_one(client, claim(batch, client, i), root) for i in range(1, 13)]
    assert batch.claim(13) == 403
    assert client.get("/api/compute/C1").status_code in (401, 403)
    for i, receipt in enumerate(results):
        assert receipt["status"] == "awaiting review"
        data = batch.owner.get("/api/compute/C1/files/" + receipt["file"]["id"]).raise_for_status().content
        assert data.startswith(batches.HEADER)
        frames = data[len(batches.HEADER):]
        assert len(frames) == 24 * 6150
        for j in range(24):
            assert frames[j*6150:(j+1)*6150] == b"FRAME\n" + bytes([(24*i+j)%256])*4096 + b"\x80"*2048
    assert len(batch.preview()["attempts"]) == 12
    assert (root / "inputs/synthetic.y4m").read_bytes() == batches.synthetic()
    with access_db(batch.home) as db:
        assert db.execute("SELECT count(*) FROM attempt").fetchone()[0] == 0
        assert db.execute("SELECT version FROM commission WHERE id='C1'").fetchone()[0] == 1
    batch.owner.__exit__(None, None, None)
    try:
        saved = backup_home(batch.home, tmp_path / "saved")
        restore(saved, tmp_path / "fresh")
        path = Path("jobs/evidence") / results[-1]["file"]["id"]
        assert (tmp_path / "fresh" / path).read_bytes() == data
        (saved / path).write_bytes(b"corrupt")
        with pytest.raises(ValueError):
            restore(saved, tmp_path / "bad")
    finally:
        batch.owner.__enter__()


def test_changed_input(batch, supervised_worker, monkeypatch):
    client, root = supervised_worker
    source = root / "inputs/synthetic.y4m"
    source.write_bytes(b"changed")
    monkeypatch.setattr(clips, "extract", lambda *a: pytest.fail("launched"))
    assert worker.run_one(client, claim(batch, client), root)["status"] == "blocked"
    assert source.read_bytes() == b"changed"
    assert batch.preview()["attempts"][0]["state"] == "blocked"


def test_premature_delivery(batch, supervised_worker):
    client, root = supervised_worker
    task = claim(batch, client)
    with pytest.raises(FileNotFoundError):
        worker.deliver(client, root, task["attempt"])
    assert not (root / "attempts" / task["attempt"]).exists()
    assert batch.preview()["attempts"][0]["state"] == "pending"
    assert worker.run_one(client, task, root)["status"] == "awaiting review"


def test_repeat_delivery(batch, supervised_worker, monkeypatch):
    client, root = supervised_worker
    task = claim(batch, client)
    post = client.post
    def drop(url, **kwargs):
        response = post(url, **kwargs)
        if kwargs["json"]["action"] == "job.return":
            response.raise_for_status()
            raise httpx.ReadError("lost response")
        return response
    monkeypatch.setattr(client, "post", drop)
    with pytest.raises(httpx.ReadError):
        worker.run_one(client, task, root)
    monkeypatch.setattr(client, "post", post)
    batch.restart()
    receipt = worker.deliver(client, root, task["attempt"])
    assert receipt == worker.deliver(client, root, task["attempt"])
    assert len(list((batch.home / "jobs/evidence").iterdir())) == 1
    assert batch.claim(1) == 409


@pytest.mark.parametrize("change", ["late", "revoked", "different", "hash"])
def test_held(batch, supervised_worker, monkeypatch, change):
    client, root = supervised_worker
    post = client.post
    def tamper(url, **kwargs):
        body = kwargs["json"]
        if body["action"] == "job.return":
            assert batch.workers[0].post(url, json=body).status_code == 403
            if change == "late":
                batch.advance(16)
            elif change == "revoked":
                with access_db(batch.home) as db:
                    db.execute("UPDATE compute_grant SET revoked=1")
            elif change == "different":
                other = batches.synthetic(24, 24)
                body["payload"]["data"] = base64.b64encode(other).decode()
                body["payload"]["file"]["sha256"] = sha256(other).hexdigest()
            else:
                body["payload"]["file"]["sha256"] = "0" * 64
        return post(url, **kwargs)
    monkeypatch.setattr(client, "post", tamper)
    assert worker.run_one(client, claim(batch, client), root)["status"] == "held"
    assert batch.preview()["attempts"][0]["state"] == "held"


def test_changed_task_and_oversized_command(batch, supervised_worker):
    client, root = supervised_worker
    task = claim(batch, client)
    task["task"]["limits"]["paid_calls"] = 1
    with pytest.raises(ValueError):
        worker.run_one(client, task, root)
    assert batch.preview()["attempts"][0]["state"] == "pending"
    assert client.post("/api/commands", json={"data": "x"*300000}).status_code == 413


def test_claim_bound_to_exact_slice(batch, supervised_worker, monkeypatch):
    client, root = supervised_worker
    task = claim(batch, client)
    task["task"].update(task_id=2, first_frame=24, destination="clip-02.y4m")
    monkeypatch.setattr(clips, "extract", lambda *a: pytest.fail("launched"))
    with pytest.raises(httpx.HTTPStatusError):
        worker.run_one(client, task, root)
    assert batch.preview()["attempts"][0]["state"] == "pending"


def test_interrupted_store(batch, supervised_worker, monkeypatch):
    from tus import evidence

    client, root = supervised_worker
    task = claim(batch, client)
    preserve = evidence.preserve

    def fail(*args):
        preserve(*args)
        raise OSError("storage interrupted")

    monkeypatch.setattr(evidence, "preserve", fail)
    with pytest.raises(OSError):
        worker.run_one(client, task, root)
    monkeypatch.setattr(evidence, "preserve", preserve)
    batch.restart()
    assert len(list((batch.home / "jobs").glob("uncommitted-*"))) == 1
    assert batch.preview()["attempts"][0]["file_id"] is None
    assert worker.deliver(client, root, task["attempt"])["status"] == "awaiting review"


def test_supervised_command(batch, tmp_path, monkeypatch):
    from argparse import Namespace

    args = Namespace(operation="pair", home=tmp_path / "isolated-worker")
    origin = str(batch.owner.base_url)
    code = batch.challenge("machine-three")
    monkeypatch.setattr(worker, "getpass", lambda _: code)
    monkeypatch.setattr(worker, "utc_now", lambda: batch.now)
    monkeypatch.setattr(worker.os, "nice", lambda _: None)
    monkeypatch.setattr(worker.httpx, "Client", lambda **kwargs: closing(batch.client()))
    monkeypatch.setattr("builtins.input", lambda _: "RUN")
    worker.main(args, origin)
    assert batch.authorize() == 200
    worker.main(Namespace(operation="run", home=args.home, target="C1", version=1,
                          grant=batch.grant, task=None), origin)
    assert len([a for a in batch.preview()["attempts"] if a["state"] == "awaiting review"]) == 12
    assert not (args.home / "tus.sqlite3").exists()


def test_owner_save(batch, supervised_worker, work_page):
    client, root = supervised_worker
    worker.run_one(client, claim(batch, client), root)
    page = work_page
    page.get_by_role("link", name="C1 · Series research").first.click()
    page.get_by_role("link", name="Compute", exact=True).click()
    page.locator("summary").filter(has_text=batch.grant).click()
    page.get_by_role("button", name="clip-01.y4m").click(timeout=3000)
    page.get_by_text("Verified file hash · ").wait_for(timeout=3000)
    with page.expect_download(timeout=3000) as event:
        page.get_by_role("link", name="Save file").click(timeout=3000)
    assert event.value.path().read_bytes() == batches.synthetic(0, 24)
