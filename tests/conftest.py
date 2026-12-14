import json

import pytest
from playwright.sync_api import Page


@pytest.fixture
def source(tmp_path):
    source = tmp_path / "fixture"
    source.mkdir()
    items = {}
    for item_id, filename in enumerate(
        [f"{shot:02}.mp4" for shot in range(1, 7)] + ["07A.mp4", "07B.mp4"], 101,
    ):
        items[str(item_id)] = _media(source, f"Performance-Media_v4/{filename}")
    for cast, first_id in ((1, 4), (2, 60)):
        for line in range(1, 7):
            person = "Claire" if line % 2 else "Lucy"
            path = f"Voice-Auditions_v1/Cast{cast}/L{line:02}_{person}_v1.wav"
            items[str(first_id + line - 1)] = _media(source, path)
    for item_id, name in {
        "38": "Cast 1 | A +12f | Kore & Heart",
        "138": "Cast 2 | A +12f | Aoede & Bella",
        "13": "Cast 1 | B +24f | Kore & Heart",
    }.items():
        items[item_id] = {"id": int(item_id), "name": name, "kind": {"Sequence": {}}}
    project = source / "Last-Light_Claire-and-Lucy_Performance_v4.fcproj"
    project.write_text(json.dumps({"project": {"items": items}, "view": {"active_sequence": 38}}))
    for report in (
        "Perry-Performance-Review", "Roz-Extract", "Kit-Direction",
        "Sol-Audition", "Inez-Edit", "Della-Continuity",
    ):
        (source / f"{report}_v1.md").write_text(f"Synthetic report for {report}\n")
    (source / "Inez-Edit_v1.md").write_text(
        f"Opened `{source}/private folder/project.fcproj`.\n"
        "Opened /Volumes/Private Drive/folder/project.fcproj.\n"
        "Copied from /root/private-store/project.fcproj.\n"
        "Relinked /root/perry_nance/inez_bell/cache/voice.wav.\n"
        'Opened "/ Private Folder/clip.mp4".\n'
        "See [draft](../Private (Draft) Export.md).\n"
        "Inez Bell `/root/perry_nance/inez_bell`\n"
        "The cut's timing is verified.\n"
    )
    (source / "README.md").write_text("Codex operated LTX.\n")
    for take in range(1, 4):
        _media(source, f"Performance-Media_v4/Camera/Claire-{take:02}.mp4")
    return source


def _media(source, path):
    file = source / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(f"Synthetic evidence for {path}\n".encode())
    return {"kind": {"Media": {"media": {"File": {"path": path}}}}}


@pytest.fixture
def paired_client(monkeypatch):
    from io import StringIO
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from tus import access
    from tus.app import create_app

    class Terminal(StringIO):
        def isatty(self):
            return True

    terminal = Terminal()
    monkeypatch.setattr(access, "sys", SimpleNamespace(stdin=terminal, stdout=terminal))
    def pair(home, passphrase=None):
        code = access.issue_pair(home)
        if passphrase:
            access.set_passphrase(home, terminal.getvalue().split()[-1], passphrase)
        origin = "http://127.0.0.1:8765"
        client = TestClient(create_app(home), base_url=origin)
        result = client.post("/api/pair", json={"code": code}, headers={"Origin": origin})
        assert result.status_code == 200
        client.headers["X-TUS-Proof"] = result.json()["proof"]
        return client

    return pair


@pytest.fixture
def owner(tmp_path, source, paired_client, passphrase):
    from tus.cl01 import import_cl01

    home = tmp_path / "private"
    import_cl01(home, source)
    with paired_client(home, passphrase) as client:
        client.headers.update({"Origin": str(client.base_url).rstrip("/"),
                               "X-TUS-CSRF": client.get("/api/session").json()["csrf"]})
        yield client


@pytest.fixture
def desk_page(page: Page, tmp_path, source, monkeypatch, request):
    """Pair a real browser against a private, pre-imported loopback server."""
    import shutil
    import wave
    from io import StringIO
    from types import SimpleNamespace

    from playwright.sync_api import expect

    from tus import access
    from tus.cl01 import import_cl01

    (source / "Perry-Performance-Review_v1.md").write_text(
        "Synthetic review by `/root/perry_nance`\nStart with Cast 1, A.\n"
    )
    (source / "Della-Continuity_v1.md").write_text(
        "# Continuity\n\nDella Roy `/root/perry_nance/della_roy`\n\n"
        "No second cup appears. The floor remains outside the frame.\n"
    )
    with wave.open(str(source / "Voice-Auditions_v1/Cast1/L01_Claire_v1.wav"), "wb") as audio:
        audio.setparams((1, 2, 8000, 0, "NONE", ""))
        audio.writeframes(bytes(1600))
    home = tmp_path / "desk"
    import_cl01(home, source)
    if getattr(request, "param", None) == "mismatch":
        replacement = shutil.copytree(source, tmp_path / "replacement")
        next(replacement.glob("*Performance_v4.fcproj")).write_text("Changed project")
        assert import_cl01(home, replacement) == "discrepancy"
    with monkeypatch.context() as patch:
        terminal = StringIO()
        patch.setattr(terminal, "isatty", lambda: True)
        patch.setattr(access, "sys", SimpleNamespace(stdin=terminal, stdout=terminal))
        code = access.issue_pair(home)

    for paired in _serve_browser(page, home, code):
        expect(page.get_by_role("link", name="Last Light", exact=True)).to_be_visible()
        yield paired


def _serve_browser(page, home, code, *, lifespan="on"):
    import socket
    import threading
    import time

    import uvicorn
    from playwright.sync_api import expect

    from tus.app import HOST, create_app

    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(
            create_app(home, port=port), lifespan=lifespan, proxy_headers=False, access_log=False, log_level="error",
        ))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started:
                assert thread.is_alive() and time.monotonic() < deadline
                time.sleep(0.01)
            page.goto(f"http://{HOST}:{port}/")
            field = page.get_by_label("Pairing code")
            expect(field).to_be_visible()
            field.focus()
            page.keyboard.insert_text(code)
            page.keyboard.press("Enter")
            yield page
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            assert not thread.is_alive()


@pytest.fixture
def passphrase():
    return "synthetic local confirmation"


@pytest.fixture
def enroll(passphrase):
    from fastapi.testclient import TestClient

    def pair(owner, role, device, scope=None):
        body = {"role": role, "device": device, "passphrase": passphrase,
                "scope": scope if scope is not None else (["C1"] if role == "operator" else [])}
        result = owner.post("/api/enroll", json=body)
        assert result.is_success
        client = TestClient(owner.app, base_url=str(owner.base_url), headers={"Origin": owner.headers["Origin"]})
        code = {"code": result.json()["code"]}
        paired = client.post("/api/pair", json=code)
        assert paired.is_success and paired.json()["role"] == ("owner" if role == "companion" else role)
        assert client.post("/api/pair", json=code).status_code == 403
        client.headers["X-TUS-Proof"] = paired.json()["proof"]
        client.headers["X-TUS-CSRF"] = client.get("/api/session").json()["csrf"]
        return client

    return pair


@pytest.fixture
def operator(enroll, owner):
    return enroll(owner, "operator", "work-profile")


@pytest.fixture
def reopen_owner(owner):
    from fastapi.testclient import TestClient
    from tus.app import create_app

    def reopen():
        return TestClient(create_app(owner.app.state.home), base_url=str(owner.base_url),
                          headers=owner.headers, cookies=owner.cookies)

    return reopen


@pytest.fixture
def brief():
    return {
        "request_id": "first-brief", "action": "commission.create", "target": "C1", "version": 0,
        "payload": {
            "project": "Series research", "purpose": "Investigate five revenge books for older readers?",
            "lead": "chief", "reviewer": "owner", "source_ids": ["owner-brief", "discovery-inventory"],
            "deliverable": "recommendation", "cost_ceiling": 0,
            "contributions": {"discovery": "Market evidence or gaps", "book-development": "One premise",
                              "marketing": "Audience", "finance": "Evidence limits"},
            "required_checks": ["sources", "forecast"],
        },
    }


@pytest.fixture
def run(owner, operator, brief):
    from datetime import datetime, timedelta, timezone
    from uuid import uuid4

    from fastapi.testclient import TestClient

    from tus.app import create_app

    class Run:
        target = "C1"

        def __init__(self):
            self.owner, self.operator = owner, operator
            self.home = owner.app.state.home
            assert owner.post("/api/commands", json=brief).is_success

        def restart(self):
            self.owner.__exit__(None, None, None)
            app = create_app(self.home)
            for role in ("owner", "operator"):
                old = getattr(self, role)
                new = TestClient(app, base_url=str(old.base_url), headers=old.headers, cookies=old.cookies)
                setattr(self, role, new)
            self.owner.__enter__()

        def read(self):
            return self.owner.get(f"/api/commissions/{self.target}").json()

        def upload(self, attempt, name, data):
            return self.operator.post(f"/api/commissions/{self.target}/evidence",
                                      params={"attempt": attempt, "name": name}, content=data)

        def command(self, action, **payload):
            row = self.read()
            request_id = uuid4().hex
            if action.startswith("attempt."):
                task = payload.setdefault("task", "chief")
                now = datetime.now(timezone.utc)
                payload.setdefault("next_check", (now + timedelta(hours=1)).isoformat())
                if action == "attempt.intent":
                    payload.setdefault("session", "test-session")
                else:
                    if "attempt" not in payload:
                        payload["attempt"] = next(a["id"] for a in reversed(row["attempts"]) if a["task"] == task)
                    if isinstance(payload.get("evidence"), str):
                        result = self.upload(payload["attempt"], request_id + ".txt", payload["evidence"].encode())
                        assert result.is_success, result.text
                        payload["evidence"] = [result.json()["id"]]
                    if action == "attempt.return":
                        payload.setdefault("handoff", {"variant": "main", "checks": {"sources": True, "forecast": True},
                                                       "gaps": [], "usage": "no charge", "dependencies": []})
            if action.startswith("decision.") and row["candidate"]:
                candidate = row["candidate"]
                payload.setdefault("revision", candidate["revision"])
                payload.setdefault("variant", candidate["variant"])
                payload.setdefault("purpose", row["brief"]["purpose"])
                if action == "decision.accept":
                    payload.setdefault("acknowledged", [a["id"] for a in candidate.get("advisories", [])])
            if action == "dispatch.resume":
                payload.setdefault("stop_id", row["stop_id"])
            return {"action": action, "target": self.target, "version": row["version"],
                    "request_id": request_id, "payload": payload}

        def send(self, action, **payload):
            client = self.operator if action.startswith("attempt.") else self.owner
            return client.post("/api/commands", json=self.command(action, **payload))

        def start(self, task="chief", **fields):
            for action, values in [("intent", fields), ("dispatch", {"path": "/root/" + task, "evidence": "dispatch"}),
                                   ("ack", {"evidence": "ack"})]:
                result = self.send("attempt." + action, task=task, **values)
                assert result.is_success, result.text

        def finish(self, task="chief", **fields):
            for action, values in [("return", fields), ("receipt", {}), ("review", {"review": "checked"})]:
                result = self.send("attempt." + action, task=task, evidence=action, **values)
                assert result.is_success, result.text

        def seed(self, **overrides):
            self.start()
            for task in [*brief["payload"]["contributions"], "chief"]:
                if task != "chief":
                    self.start(task)
                handoff = {"variant": "main", "checks": {"sources": True, "forecast": True},
                           "gaps": [], "usage": "no charge", "dependencies": [], "forecast": False}
                if task == "discovery":
                    handoff["gaps"] = ["KDSPY unavailable"]
                if task == "chief":
                    handoff.update(dissent=["Audience disputed"], alternatives=["Wait for data"],
                                   risks=["Demand unknown"])
                self.finish(task, handoff={**handoff, **overrides.get(task, {})})
            return self

    trial = Run()
    try:
        yield trial
    finally:
        if trial.owner is not owner:
            trial.owner.__exit__(None, None, None)


@pytest.fixture
def ready(run):
    return run.seed()


@pytest.fixture
def work_page(page, run, passphrase):
    """Use the existing test writer's lifespan, with a separate paired browser."""
    from playwright.sync_api import expect

    code = run.owner.post("/api/enroll", json={
        "role": "owner", "device": "test-browser", "scope": [], "passphrase": passphrase,
    }).json()["code"]
    for paired in _serve_browser(page, run.home, code, lifespan="off"):
        expect(page.locator("#session")).to_be_visible()
        yield paired


@pytest.fixture
def batch(run, monkeypatch, passphrase):
    """A temporary Coltrane, two independent worker clients and a controlled service clock."""
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime, timedelta, timezone
    from uuid import uuid4
    from fastapi.testclient import TestClient
    from tus import impact
    from tus.access import access_db

    class Batch:
        now = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)
        home = run.home
        owner = run.owner
        target = run.target
        version = 1

        def advance(self, seconds):
            self.now += timedelta(seconds=seconds)

        def preview(self):
            response = self.owner.get("/api/compute/" + self.target)
            assert response.is_success, response.text
            return response.json()

        def body(self, action, **payload):
            return dict(action=action, request_id=uuid4().hex, target=self.target, version=self.version,
                        payload=payload)

        def confirm(self, command):
            proof = self.owner.post("/api/confirm", json=dict(command=command, passphrase=passphrase))
            assert proof.is_success, proof.text
            return self.owner.post("/api/commands", json=command)

        def challenge(self, machine):
            command = self.body("worker.enroll", machine=machine, profile=self.preview()["profile"])
            response = self.confirm(command)
            assert response.is_success, response.text
            return response.json()["code"]

        def client(self):
            return TestClient(self.owner.app, base_url=str(self.owner.base_url), client=("127.0.0.1", 40001),
                              headers={"Origin": self.owner.headers["Origin"]})

        def register(self, machine):
            body = dict(role="companion", device=machine, scope=[], machine=machine, passphrase=passphrase)
            code = self.owner.post("/api/enroll", json=body).json()["code"]
            from contextlib import closing
            with closing(self.client()) as client:
                assert client.post("/api/pair", json={"code": code}).is_success

        def sample(self, code):
            from hashlib import sha256, shake_256
            from io import BytesIO

            header = b"YUV4MPEG2 W64 H64 F24:1 Ip A1:1 C420jpeg\n"
            source = BytesIO(header)
            source.seek(0, 2)
            for index in range(288):
                seed = b"TUS sample v1:" + code.encode() + index.to_bytes(2, "big")
                source.write(b"FRAME\n" + shake_256(seed).digest(4096) + b"\x80" * 2048)
            first = 24 * (int.from_bytes(sha256(code.encode()).digest(), "big") % 12)
            source.seek(len(header) + first * (6 + 6144))
            return sha256(header + source.read(24 * (6 + 6144))).hexdigest()

        def pair(self, machine):
            client = self.client()
            code = self.challenge(machine)
            data = dict(code=code, profile=self.preview()["profile"], sample_sha256=self.sample(code))
            response = client.post("/api/worker/pair", json=data)
            assert response.is_success, response.text
            assert client.post("/api/worker/pair", json=data).status_code == 403
            client.headers["Authorization"] = "Bearer " + response.json()["token"]
            return client

        def authorize(self, **changes):
            self.manifest = {**self.preview()["manifest"], **changes}
            command = self.body("batch.authorize", **self.manifest)
            result = self.confirm(command)
            if result.is_success:
                self.grant = command["request_id"]
            return result.status_code

        def claim_body(self, task, **extra):
            return self.body("job.claim", grant=self.grant, task_id=task, **extra)

        def claim(self, task, worker=0, **extra):
            return self.workers[worker].post("/api/commands", json=self.claim_body(task, **extra)).status_code

        def race_claim(self, task):
            with ThreadPoolExecutor(2) as pool:
                return list(pool.map(lambda worker: self.claim(task, worker), (0, 1)))

        def restart(self):
            run.restart()
            self.owner = run.owner
            for index, old in enumerate(self.workers):
                self.workers[index] = self.client()
                self.workers[index].headers.update(old.headers)
                old.close()

        def reservations(self, task):
            with access_db(self.home) as db:
                return db.execute("SELECT count(*) FROM compute_attempt WHERE grant_id=? AND task_id=?",
                                  (self.grant, task)).fetchone()[0]

    trial = Batch()
    monkeypatch.setattr(impact, "utc_now", lambda: trial.now)
    for host in ("machine-one", "machine-two", "machine-three"):
        trial.register(host)
    trial.workers = [trial.pair("machine-one"), trial.pair("machine-two")]
    yield trial
    for client in trial.workers:
        client.close()


@pytest.fixture
def supervised_worker(batch, tmp_path, monkeypatch):
    """Independent supervised worker with a temporary grant and the batch clock."""
    from contextlib import closing
    from tus import worker

    root = tmp_path / "worker"
    root.mkdir(mode=0o700)
    monkeypatch.setattr(worker, "utc_now", lambda: batch.now)
    client = batch.client()
    with closing(client):
        host = worker.pair(client, batch.challenge("machine-three"), root)
        assert host == "machine-three"
        assert batch.authorize() == 200
        yield client, root
