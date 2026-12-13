import pytest


def test_stop(run):
    assert run.send("attempt.intent").json()["status"] == "dispatch pending"
    assert run.send("attempt.intent").status_code == 409
    assert run.send("attempt.dispatch", path="/root/lead", evidence="dispatch").json()["status"] == "dispatched"
    assert run.send("attempt.ack").status_code == 422
    assert run.send("attempt.ack", evidence="ack").json()["status"] == "working"
    run.send("dispatch.stop")
    run.restart()
    assert run.read()["stop"] == "stop requested"
    assert run.send("attempt.intent").status_code == 409
    assert run.send("attempt.return", evidence="late").is_success
    assert run.read()["candidate"] is None
    assert run.read()["attempts"][0]["late"] is True
    assert run.send("dispatch.resume").is_success
    assert run.send("attempt.intent").status_code == 409
    assert run.send("attempt.reconcile").status_code == 422
    assert run.send("attempt.reconcile", evidence="confirmed stopped").is_success
    assert run.send("attempt.intent").is_success


def test_competing_editor_and_global_stop(run, enroll, brief):
    second = enroll(run.owner, "operator", "other", ["C2"])
    assert run.owner.post("/api/commands", json=dict(brief, target="C2", request_id="other")).is_success
    run.start(editor="filmcraft")
    run.target, run.operator = "C2", second
    assert run.send("attempt.intent", editor="filmcraft").status_code == 409
    assert run.send("attempt.intent").is_success
    assert second.post("/api/commands", json=run.command("dispatch.stop")).status_code == 403
    assert len(second.get("/api/agents").json()["attempts"]) == 1
    assert second.get("/api/agents?commission=C1").status_code == 403
    assert second.get("/api/agents").json()["count"] == 0
    assert run.send("dispatch.stop").is_success
    assert run.send("attempt.dispatch", path="/root/test", evidence="late dispatch").status_code == 409
    run.target = "C1"
    assert run.read()["attempts"][0]["interrupted"]
    assert run.upload(run.read()["attempts"][0]["id"], "test", b"test").status_code == 403


def test_agents_and_decline(run):
    run.start()
    assert run.send("attempt.intent", task="discovery").is_success
    assert run.send("attempt.dispatch", task="discovery", path="/root/resident",
                    evidence="sent", next_check="2020-04-01T00:00:00Z").is_success
    tree = run.operator.get("/api/agents").json()
    assert tree["count"] == 2 and len(tree["queued"]) == 3
    assert tree["attempts"][1]["parent_attempt"] == tree["attempts"][0]["id"]
    assert tree["attempts"][1]["status"] == "unknown"
    assert run.send("attempt.decline", task="discovery", evidence="declined").is_success
    assert run.send("attempt.intent", task="discovery").is_success
    assert run.send("attempt.block", task="discovery", evidence="uncertain").is_success
    assert run.send("attempt.intent", task="discovery").status_code == 409


def test_evidence_scope_and_integrity(run, enroll):
    run.start()
    attempt = run.read()["attempts"][0]["id"]
    for name in ("../up", "/tmp/name", "bad/../../p", "a//b", "a\\b", "a/./b"):
        assert run.upload(attempt, name, b"x").status_code == 422
    path = f"/api/commissions/C1/evidence?attempt={attempt}&name=file"
    assert run.owner.post(path, content=b"x").status_code == 403
    other = enroll(run.owner, "operator", "other")
    assert other.post(path, content=b"x").status_code == 403
    assert other.post("/api/commands", json=run.command("attempt.block", evidence="wrong actor")).status_code == 403
    run.start("marketing")
    media = run.upload(attempt, "linked/clip", b"file").json()
    assert run.send("attempt.return", task="marketing", evidence=[media["id"]]).status_code == 422
    specialist = run.read()["attempts"][1]["id"]
    media = run.upload(specialist, "linked/clip", b"file").json()
    assert run.send("attempt.return", task="marketing", evidence=[media["id"]], handoff={}).status_code == 422
    assert run.send("attempt.return", task="marketing", evidence=[media["id"]]).is_success
    path = "/api/commissions/C1/evidence/" + media["id"]
    assert run.owner.get(path).content == b"file"
    (run.home / "evidence" / media["id"]).write_bytes(b"edit")
    assert run.owner.get(path).status_code == 409
    assert run.send("attempt.receipt", task="marketing", evidence="receipt").status_code == 409


def test_review_and_late_result(run, brief):
    run.start()
    for task in brief["payload"]["contributions"]:
        run.start(task)
        run.finish(task)
    run.finish()
    candidate = run.read()["candidate"]
    assert candidate["revision"] == 1 and len(candidate["contributions"]) == 4
    assert run.send("attempt.return", evidence="late").is_success
    assert run.read()["candidate"] == candidate
    assert run.read()["attempts"][0]["late"]
    assert run.send("attempt.intent").status_code == 409


def test_preserve(tmp_path):
    from tus.evidence import preserve, verify_manifest

    manifest = preserve(tmp_path, {"file": b"a", "linked/clip": b"b"})
    assert not verify_manifest(tmp_path, manifest)
    with pytest.raises(ValueError):
        preserve(tmp_path, {"../up": b"a"})
    path = tmp_path / "evidence" / manifest[1]["id"]
    path.unlink()
    path.symlink_to(tmp_path / "secret")
    assert verify_manifest(tmp_path, manifest) == ["linked/clip"]


def test_linked_names_staleness_and_operator_credit(run):
    run.start()
    run.start("finance")
    attempt = run.read()["attempts"][1]["id"]
    handoff = {"variant": "main", "checks": {}, "gaps": [], "usage": "no charge", "dependencies": [],
               "linked_media": ["linked/media"], "expires_at": "2020-04-01T00:00:00Z"}
    assert run.send("attempt.return", task="finance", evidence="receipt", handoff=handoff).status_code == 422
    files = [run.upload(attempt, name, b"data").json()["id"] for name in ("receipt", "linked/media")]
    assert run.send("attempt.return", task="finance", evidence=files, handoff=handoff).is_success
    entry = run.read()["attempts"][1]
    assert entry["freshness"] == "stale"
    assert entry["events"][-1]["actor"] == "local-operator"
    assert entry["events"][-1]["acting"] == "finance"


def test_delayed_resume_and_retry(run):
    run.start()
    run.send("dispatch.stop")
    previous = run.read()["stop_id"]
    run.send("dispatch.stop")
    assert run.send("dispatch.resume", stop_id=previous).status_code == 409
    assert run.send("attempt.reconcile", evidence="stopped").is_success
    assert run.send("dispatch.resume").is_success
    original = run.read()["attempts"][0]["id"]
    run.start()
    assert run.send("attempt.return", attempt=original, evidence="partial file").is_success
    old, new = run.read()["attempts"]
    assert old["late"] and not new["late"] and new["status"] == "working"


def test_reconcile_revoked_operator(run, enroll):
    from tus.access import access_db

    run.start()
    run.send("dispatch.stop")
    with access_db(run.home) as db:
        db.execute("UPDATE device SET revoked_at=1 WHERE role='operator'")
    run.operator = enroll(run.owner, "operator", "recovery")
    assert run.send("attempt.reconcile", evidence="confirmed stopped").is_success
    row = run.read()["attempts"][0]
    assert row["device"] != row["events"][-1]["device"]


@pytest.mark.parametrize("state,loss", [("returned", "revoked_at"), ("received", "expires_at")])
def test_recover_unreviewed_handoff(run, enroll, state, loss):
    from tus.access import access_db

    run.start()
    run.start("finance")
    assert run.send("attempt.return", task="finance", evidence="original").is_success
    if state == "received":
        assert run.send("attempt.receipt", task="finance", evidence="received").is_success
    assert run.send("attempt.reconcile", task="finance", evidence="premature").status_code == 409
    with access_db(run.home) as db:
        db.execute(f"UPDATE device SET {loss}=1 WHERE role='operator'")
    assert run.send("dispatch.stop").is_success
    run.operator = enroll(run.owner, "operator", "replacement")
    _, held = run.read()["attempts"]
    assert held["state"] == state and held["needs_interruption"] and not held["deployed"]
    assert run.send("attempt.reconcile", task="finance").status_code == 422
    assert run.send("attempt.reconcile", task="finance", evidence="handoff retained").is_success
    assert run.send("attempt.reconcile", evidence="lead stopped").is_success
    assert run.send("dispatch.resume").is_success
    run.start()
    run.start("finance")
    prior = run.read()["attempts"][1]
    assert not prior["current"] and prior["state"] == "reconciled"
    assert prior["events"][:-1] == held["events"]
    assert prior["events"][-1]["device"] != held["device"]


def test_changed_upload_rejected_before_attachment(run):
    run.start()
    before = run.read()
    key = run.upload(before["attempts"][0]["id"], "receipt", b"good").json()["id"]
    path = run.home / "evidence" / key
    path.write_bytes(b"evil")
    assert run.send("attempt.block", evidence=[key]).status_code == 409
    assert run.read() == before
    assert run.owner.get("/api/commissions/C1/evidence/" + key).status_code == 404


@pytest.mark.parametrize("departure", ["decline", "reconcile", "block"])
def test_lead_departure_holds_unfinished_specialists(run, departure):
    run.start()
    run.start("discovery")
    run.finish("discovery")
    run.start("marketing")
    assert run.send("attempt.return", task="marketing", evidence="work").is_success
    assert run.send("attempt.receipt", task="marketing", evidence="received").is_success
    assert run.send("attempt.intent", task="finance").is_success
    assert run.send("attempt." + departure, evidence="lead left").is_success
    assert run.send("attempt.dispatch", task="finance", path="/root/f", evidence="sent").status_code == 409
    assert run.send("attempt.review", task="marketing", review="passed", evidence="review").status_code == 409
    if departure == "block":
        assert run.send("attempt.reconcile", evidence="lead stopped").is_success
    assert run.send("attempt.intent").status_code == 409
    for task in ("finance", "marketing"):
        assert run.send("attempt.reconcile", task=task, evidence="confirmed stopped").is_success
    run.start()
    for task in ("marketing", "finance", "book-development"):
        run.start(task)
        run.finish(task)
    run.finish()
    assert run.read()["candidate"]["contributions"]["discovery"]["revision"] == 1
