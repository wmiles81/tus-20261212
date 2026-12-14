"""Finite supervised clip trials. Only the service reads this registry."""

import base64
import hashlib
import os
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import HTTPException

from . import access, evidence, impact, leases, worker_access
from .access import Principal, access_db, check
from .attempts import CLOSED, stop_info
from .clips import HEADER
from .db import record_audit
from .devices import MACHINE_ID, command_digest, machine_available


ACTIONS = access.COMPUTE_OWNER | access.WORKER_ACTIONS
PROFILE = {
    "operation": "extract", "tool": "tus-y4m", "version": "1",
    "input_root": "inputs", "output_root": "attempts", "models": [],
    "hours_utc": [0, 24], "slots": 1, "cpu_seconds": 3, "memory_bytes": 256 * 1024**2,
    "battery": "AC only", "foreground": "yield", "unattended": False,
}
SETTINGS = {"frame_count": 24, "fps": 24, "width": 64, "height": 64, "format": "C420jpeg"}


def synthetic(first=0, count=288):
    chroma = bytes([128]) * 2048
    return HEADER + b"".join(b"FRAME\n" + bytes([n % 256]) * 4096 + chroma for n in range(first, first + count))


SOURCE = {"name": "synthetic.y4m", "revision": 1, "sha256": hashlib.sha256(synthetic()).hexdigest()}
LIMITS = {"cpu_seconds": PROFILE["cpu_seconds"], "memory_bytes": PROFILE["memory_bytes"],
          "output_bytes": len(synthetic(0, 24)), "paid_calls": 0, "max_cost": 0, "retries": 0}


def sample_digest(code):
    first = 24 * (int(access._digest(code), 16) % 12)
    # Compute just the expected slice. The worker generates and extracts
    # the entire challenge-specific input using its advertised tool.
    digest = hashlib.sha256(HEADER)
    for n in range(first, first + 24):
        seed = b"TUS sample v1:" + code.encode("ascii") + n.to_bytes(2, "big")
        digest.update(b"FRAME\n" + hashlib.shake_256(seed).digest(4096) + bytes([128]) * 2048)
    return digest.hexdigest()


def _require(valid, message="Outside the supervised clip grant.", status=403):
    if not valid:
        raise HTTPException(status, message)


def enroll(db, principal, command):
    data = command["payload"]
    host = data.get("machine")
    origin = data.get("origin")
    expected = dict(machine=host, profile=PROFILE)
    if origin is not None:
        _require(origin == worker_access.configured_origin(db), "Private origin unavailable.")
        expected["origin"] = origin
    _require(isinstance(host, str) and MACHINE_ID.fullmatch(host)
             and command_digest(data) == command_digest(expected))
    _require(machine_available(db, host) and db.execute(
        "SELECT 1 FROM device WHERE machine=?", (host,)).fetchone(), "Choose a registered machine.")
    _require(not db.execute("SELECT 1 FROM compute_attempt WHERE host=? AND reserved=1",
                            (host,)).fetchone(), "Reconcile this host before pairing again.", 409)
    now = impact.utc_now()
    code = access._token()
    saved = db.execute("""INSERT INTO compute_host(machine,profile,issuer,issuer_version,challenge,expires,origin)
                          VALUES (?,?,?,?,?,?,?) ON CONFLICT(machine) DO UPDATE SET
                          profile=excluded.profile, issuer=excluded.issuer, issuer_version=excluded.issuer_version,
                          challenge=excluded.challenge, expires=excluded.expires, origin=excluded.origin
                          WHERE credential IS NULL""",
                       (host, json.dumps(PROFILE), principal.device, principal.version, access._digest(code),
                        (now + timedelta(seconds=access.PAIR_SECONDS)).isoformat(), origin))
    _require(saved.rowcount, "Worker already enrolled.", 409)
    return code


def pair(home, body, origin):
    code = body.get("code")
    with access_db(home) as db:
        db.execute("BEGIN IMMEDIATE")
        valid = isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_-]{43}", code)
        row = valid and db.execute("SELECT * FROM compute_host WHERE challenge=? AND origin IS ?",
                                   (access._digest(code), origin)).fetchone()
        now = impact.utc_now()
        if row and row["expires"] > now.isoformat() and machine_available(db, row["machine"]):
            issuer = Principal(access.OWNER, "owner", row["issuer"], row["issuer_version"])
            db.execute("UPDATE compute_host SET challenge=NULL WHERE machine=?", (row["machine"],))
            try:
                actions, _ = access.permissions(db, issuer)
                expected = dict(code=code, profile=PROFILE, sample_sha256=sample_digest(code))
                if ("worker.enroll" in actions and command_digest(body) == command_digest(expected)
                        and json.loads(row["profile"]) == PROFILE):
                    token = access._token()
                    db.execute("UPDATE compute_host SET credential=?,last_contact=? WHERE machine=?",
                               (access._digest(token), now.isoformat(), row["machine"]))
                    record_audit(db, "worker.pair", row["machine"], "granted", device=row["machine"])
                    return {"token": token, "host": row["machine"]}
            except HTTPException:
                pass
        record_audit(db, "worker.pair", "worker", "denied")
    raise HTTPException(403, "Worker pairing failed.")


def hosts(db):
    configured = worker_access.configured_origin(db)
    for row in db.execute("""SELECT h.*,m.lost_at,a.id,a.task_id,a.state,a.lease_expiry FROM compute_host h
                             JOIN machine m ON m.id=h.machine
                             LEFT JOIN compute_attempt a ON h.machine=a.host AND a.reserved=1 ORDER BY machine"""):
        reason = None
        if row["lost_at"] is not None:
            reason = "lost"
        elif not row["credential"] or json.loads(row["profile"]) != PROFILE:
            reason = "awaiting verification" if row["challenge"] and row["expires"] > impact.utc_now().isoformat() else "unverified"
        elif row["origin"] and row["origin"] != configured:
            reason = "private route unavailable"
        elif row["paused"]:
            reason = "paused"
        yield dict(machine=row["machine"], origin=row["origin"], reason=reason, available=int(not reason and not row["id"]),
                   last_contact=row["last_contact"], task_id=row["task_id"],
                   state=leases.visible(row["state"], impact.utc_now(), row["last_contact"], row["lease_expiry"]),
                   lease_expiry=row["lease_expiry"])


def manifest(principal, target, version, machines, deadline):
    return dict(issuer=principal.actor, device=principal.device, commission=target, version=version,
                source=SOURCE, profile=PROFILE, settings=SETTINGS, hosts=machines, deadline=deadline,
                tasks=[dict(task_id=n, first_frame=24 * (n - 1), destination=f"clip-{n:02}.y4m")
                       for n in range(1, 13)], count=12, per_task=LIMITS,
                aggregate={k: 12 * v for k, v in LIMITS.items()}, paid_calls=0, retries=0, max_cost=0)


def _queued(db, target, grants, attempts):
    """Derive waiting tasks from refusals. Only an explicit new claim can reserve work."""
    grant = next((g for g in grants if not g["revoked"]), None)
    if (not grant or impact.utc_now() >= datetime.fromisoformat(grant["manifest"]["deadline"])
            or not _active(db, dict(target=target, version=grant["manifest"]["version"]))):
        return []
    claimed = {a["task_id"] for a in attempts if a["grant_id"] == grant["id"]}
    waiting = {}
    for row in db.execute("""SELECT result,at FROM compute_receipt
                             WHERE target=? AND action='job.claim' AND json_extract(result,'$.status')='queued'
                             AND json_extract(result,'$.grant')=?
                             AND device NOT IN (SELECT host FROM compute_exclusion WHERE grant_id=?)
                             ORDER BY rowid""", (target, grant["id"], grant["id"])):
        result = json.loads(row["result"])
        if result["task_id"] not in claimed:
            waiting[result["task_id"]] = dict(result, at=row["at"])
    return list(waiting.values())


def preview(db, principal, target):
    check(db, principal, "batch.authorize", target)
    row = db.execute("SELECT version FROM commission WHERE id=?", (target,)).fetchone()
    _require(row, "Commission unavailable.", 404)
    machines = list(hosts(db))
    verified = [h["machine"] for h in machines if not h["reason"]]
    deadline = (impact.utc_now() + timedelta(hours=1)).isoformat()
    grants = [dict(g, manifest=json.loads(g["manifest"])) for g in db.execute(
        "SELECT * FROM compute_grant WHERE commission_id=? ORDER BY rowid DESC", (target,))]
    attempts = [dict(a) for a in db.execute("""SELECT a.*,o.id AS file_id,o.name,o.sha256,o.size,o.reason,o.usage FROM compute_attempt a
                                              JOIN compute_grant g ON g.id=a.grant_id
                                              LEFT JOIN compute_output o ON a.id=o.attempt
                                              WHERE g.commission_id=? ORDER BY a.rowid DESC""", (target,))]
    contacts = {h["machine"]: h["last_contact"] for h in machines}
    for attempt in attempts:
        if attempt["reserved"]:
            attempt["state"] = leases.visible(attempt["state"], impact.utc_now(),
                                              contacts[attempt["host"]], attempt["lease_expiry"])
    registered = [dict(m) for m in db.execute("""
        SELECT m.id,group_concat(DISTINCT d.label) AS labels FROM machine m JOIN device d ON d.machine=m.id
        LEFT JOIN compute_host h ON h.machine=m.id
        WHERE m.lost_at IS NULL AND h.credential IS NULL
        AND NOT EXISTS (SELECT 1 FROM compute_attempt a WHERE a.host=m.id AND a.reserved=1)
        GROUP BY m.id ORDER BY m.id""")]
    return dict(**stop_info(db), private_origin=worker_access.configured_origin(db),
                profile=PROFILE, hosts=machines, grants=grants, attempts=attempts, registered=registered,
                queued=_queued(db, target, grants, attempts),
                manifest=manifest(principal, target, row["version"], verified, deadline))


def authorize(db: sqlite3.Connection, principal: Principal, command: dict) -> str:
    data, target = command["payload"], command["target"]
    try:
        deadline = datetime.fromisoformat(data.get("deadline"))
    except (TypeError, ValueError):
        raise HTTPException(403, "UTC deadline required.") from None
    now = impact.utc_now()
    _require(deadline.tzinfo == timezone.utc and now < deadline <= now + timedelta(hours=1))
    verified = [h["machine"] for h in hosts(db) if not h["reason"]]
    expected = manifest(principal, target, command["version"], verified, deadline.isoformat())
    _require(verified and command_digest(data) == command_digest(expected))
    previous = db.execute("SELECT * FROM compute_grant WHERE commission_id=? AND revoked=0", (target,)).fetchone()
    if previous:
        prior = json.loads(previous["manifest"])
        _require(prior["version"] != command["version"] or prior["deadline"] <= now.isoformat(),
                 "An active grant already covers this commission.", 409)
        db.execute("UPDATE compute_grant SET revoked=1 WHERE id=?", (previous["id"],))
    _require(not db.execute("""SELECT 1 FROM compute_attempt a JOIN compute_grant g ON g.id=a.grant_id
                               WHERE commission_id=? AND a.reserved=1""", (target,)).fetchone(),
             "Reconcile existing reservations first.", 409)
    db.execute("INSERT INTO compute_grant(id,commission_id,manifest) VALUES (?,?,?)",
               (command["request_id"], target, json.dumps(expected)))
    return "authorized"


def claim(db: sqlite3.Connection, principal: Principal, command: dict) -> dict:
    data, host, now = command["payload"], principal.device, impact.utc_now()
    task_id = data.get("task_id")
    _require(set(data) == {"grant", "task_id"} and type(task_id) is int and 1 <= task_id <= 12
             and isinstance(data["grant"], str))
    row = db.execute("SELECT * FROM compute_grant WHERE id=? AND commission_id=? AND revoked=0",
                     (data["grant"], command["target"])).fetchone()
    _require(row)
    grant = json.loads(row["manifest"])
    _require(host in grant["hosts"] and grant["version"] == command["version"]
             and grant["issuer"] == access.OWNER and grant["profile"] == PROFILE
             and grant["source"] == SOURCE and grant["settings"] == SETTINGS)
    _require(not db.execute("SELECT 1 FROM compute_exclusion WHERE grant_id=? AND host=?",
                            (row["id"], host)).fetchone())
    expiry = leases.limit(now, grant)
    _require(now < expiry)
    machine = next(h for h in hosts(db) if h["machine"] == host)
    _require(not machine["reason"])
    totals = db.execute("""SELECT count(*),coalesce(sum(reserved_cpu),0),coalesce(sum(reserved_bytes),0),
                           coalesce(sum(reserved_cost),0),max(task_id=?) FROM compute_attempt WHERE grant_id=?""",
                        (task_id, row["id"])).fetchone()
    limits = grant["aggregate"]
    _require(not totals[4] and totals[0] < grant["count"]
             and totals[1] + LIMITS["cpu_seconds"] <= limits["cpu_seconds"]
             and totals[2] + LIMITS["output_bytes"] <= limits["output_bytes"]
             and totals[3] + LIMITS["max_cost"] <= limits["max_cost"], "Task or budget reserved.", 409)
    if not machine["available"]:
        return dict(status="queued", task_id=task_id, grant=row["id"], host=host)
    attempt = uuid4().hex
    db.execute("""INSERT INTO compute_attempt(id,grant_id,task_id,host,number,state,claimed_at,lease_expiry,
                  reserved_cpu,reserved_bytes,reserved_cost) VALUES (?,?,?,?,1,'pending',?,?,?,?,0)""",
               (attempt, row["id"], task_id, host, now.isoformat(), expiry.isoformat(),
                LIMITS["cpu_seconds"], LIMITS["output_bytes"]))
    db.execute("UPDATE compute_host SET last_contact=? WHERE machine=?", (now.isoformat(), host))
    _require(worker_access.eligible(db, host, attempt))
    task = dict(grant["tasks"][task_id - 1], source=SOURCE, settings=SETTINGS, profile=PROFILE, limits=LIMITS)
    return dict(attempt=attempt, number=1, task=task, grant=row["id"], host=host, lease_expiry=expiry.isoformat(),
                issued=now.isoformat(), deadline=grant["deadline"], status="pending")


def _active(db, command):
    target = command["target"]
    current = db.execute("SELECT version,status FROM commission WHERE id=?", (target,)).fetchone()
    return (current and current["version"] == command["version"] and current["status"] not in CLOSED
            and not stop_info(db)["stop"] and not db.execute("SELECT pending FROM recovery_state").fetchone()[0]
            and not impact.impact(db, target, impact.utc_now())["blocked"])


def _assignment(db, principal, command):
    data = command["payload"]
    _require(data.get("host") == principal.device and isinstance(data.get("attempt"), str))
    row = db.execute("""SELECT a.*, g.manifest,g.revoked FROM compute_attempt a
                        JOIN compute_grant g ON g.id=a.grant_id
                        WHERE a.id=? AND a.host=? AND g.commission_id=? AND a.reserved=1""",
                     (data["attempt"], principal.device, command["target"])).fetchone()
    _require(row and data.get("grant") == row["grant_id"]
             and json.loads(row["manifest"])["version"] == command["version"])
    return row


def _current(db, row, now):
    return (not row["revoked"] and now < datetime.fromisoformat(row["lease_expiry"])
            and now < datetime.fromisoformat(json.loads(row["manifest"])["deadline"])
            and any(h["machine"] == row["host"] and not h["reason"] and h["state"] != "unknown"
                    for h in hosts(db)))


def _update(db, row, state, now, *, release):
    db.execute("UPDATE compute_host SET last_contact=? WHERE machine=?", (now.isoformat(), row["host"]))
    db.execute("UPDATE compute_attempt SET state=?,reserved=? WHERE id=?", (state, int(not release), row["id"]))
    return dict(status=state, attempt=row["id"], host=row["host"])


def _start(db, principal, command):
    row = _assignment(db, principal, command)
    _require(row["state"] == "pending")
    data, now = command["payload"], impact.utc_now()
    keys = {"host", "grant", "attempt"}
    if command["action"] == "job.block":
        _require(set(data) == keys | {"reason"} and data["reason"] in ("input", "memory"))
        return _update(db, row, "blocked", now, release=True)
    _require(set(data) == keys | {"claim", "digest"} and isinstance(data["claim"], str) and worker_access.eligible(db, row["host"], row["id"]))
    receipt = db.execute("SELECT result FROM compute_receipt WHERE action='job.claim' AND request_id=?",
                         (data["claim"],)).fetchone()
    _require(receipt and json.loads(receipt[0]).get("attempt") == row["id"]
             and hashlib.sha256(receipt[0].encode()).hexdigest() == data["digest"])
    db.execute("UPDATE compute_attempt SET started_at=? WHERE id=?", (now.isoformat(), row["id"]))
    return dict(_update(db, row, "running", now, release=False), issued=now.isoformat(),
                lease_expiry=row["lease_expiry"])


def _jobs(home):
    root = home / "jobs"
    root.mkdir(mode=0o700, exist_ok=True)
    _require(not root.is_symlink() and root.stat().st_uid == os.getuid() and not root.stat().st_mode & 0o077,
             "Invalid job storage.")
    return root


def reconcile_files(db, home):
    """Only under exclusive startup lock. Keep uncommitted files out of review."""
    if not (home / "jobs").exists():
        return
    root = _jobs(home)
    folder = root / "evidence"
    if folder.is_symlink() or not folder.is_dir():
        return
    registered = {r[0] for r in db.execute("SELECT id FROM compute_output")}
    for path in folder.iterdir():
        if path.name not in registered and re.fullmatch("[0-9a-f]{32}", path.name):
            path.rename(root / ("uncommitted-" + uuid4().hex))


def download(db, home, target, key):
    item = db.execute("""SELECT o.* FROM compute_output o JOIN compute_attempt a ON o.attempt=a.id
                         JOIN compute_grant g ON g.id=a.grant_id WHERE g.commission_id=? AND o.id=?""",
                      (target, key)).fetchone()
    _require(item, "File unavailable.", 404)
    try:
        return evidence.read_preserved(_jobs(home), item), item["name"]
    except (OSError, ValueError):
        raise HTTPException(409, "Stored clip failed verification.") from None


def _return(db, principal, command, home):
    row = _assignment(db, principal, command)
    _require(not db.execute("SELECT 1 FROM compute_output WHERE attempt=?", (row["id"],)).fetchone(),
             "Already delivered.", 409)
    p = command["payload"]
    _require(row["started_at"] and set(p) == {
        "host", "grant", "attempt", "tool", "version", "started", "finished", "usage", "checks", "file", "data"})
    usage = p["usage"]
    _require(leases.valid_usage(usage))
    _require(isinstance(p["data"], str) and len(p["data"]) <= 4 * ((LIMITS["output_bytes"] + 2) // 3))
    try:
        content = base64.b64decode(p["data"], validate=True)
        started = datetime.fromisoformat(p["started"])
        finished = datetime.fromisoformat(p["finished"])
    except (ValueError, TypeError):
        raise HTTPException(422, "Malformed clip return.") from None
    _require(0 < len(content) <= LIMITS["output_bytes"] and started.tzinfo == finished.tzinfo == timezone.utc)
    spec = json.loads(row["manifest"])["tasks"][row["task_id"]-1]
    expected = dict(name=spec["destination"], size=len(content), sha256=hashlib.sha256(content).hexdigest())
    checks = dict(source=SOURCE["sha256"], terminated=True, frames=True)
    _require(isinstance(p["checks"], dict) and p["checks"].get("terminated") is True)
    root = _jobs(home)
    item, = evidence.preserve(root, {spec["destination"]: content})
    _require(not evidence.verify_manifest(root, [item]), "Stored clip failed verification.", 409)
    reason = None
    if (command_digest(p["file"]) != command_digest(expected) or content != synthetic(spec["first_frame"], 24)
            or command_digest(p["checks"]) != command_digest(checks)
            or (p["tool"], p["version"]) != (PROFILE["tool"], PROFILE["version"])):
        reason = "Clip, manifest or checks differ"
    elif not (0 < usage["cpu_ns"] <= LIMITS["cpu_seconds"] * 10**9
              and 0 < usage["memory_bytes"] <= LIMITS["memory_bytes"]):
        reason = "Usage outside limits"
    now = impact.utc_now()
    if not (row["state"] == "running" and worker_access.eligible(db, row["host"], row["id"])
            and datetime.fromisoformat(row["started_at"]) - leases.CLOCK_TOLERANCE <= started <= finished
            and finished <= now + leases.CLOCK_TOLERANCE):
        reason = "Late, interrupted or unauthorized"
    db.execute("""INSERT INTO compute_output(attempt,request_id,id,name,size,sha256,usage,reason)
                  VALUES (?,?,?,?,?,?,?,?)""", (row["id"], command["request_id"], item["id"], item["name"],
                                                item["size"], item["sha256"], json.dumps(usage), reason))
    state = "held" if reason else "awaiting review"
    return dict(_update(db, row, state, now, release=not reason), file=item, reason=reason)


def _heartbeat(db, principal, command):
    row = _assignment(db, principal, command)
    now = impact.utc_now()
    _require(set(command["payload"]) == {"attempt", "host", "grant"}
             and row["state"] == "running" and worker_access.eligible(db, row["host"], row["id"]))
    if command["action"] == "job.check":
        return dict(status="running", attempt=row["id"])
    end = leases.limit(now, json.loads(row["manifest"])).isoformat()
    db.execute("UPDATE compute_attempt SET lease_expiry=? WHERE id=?", (end, row["id"]))
    return dict(_update(db, row, "running", now, release=False), issued=now.isoformat(), lease_expiry=end)


def _control(db, principal, command):
    action, target, data = command["action"], command["target"], command["payload"]
    _require(db.execute("SELECT 1 FROM commission WHERE id=?", (target,)).fetchone())
    if action in ("worker.pause", "worker.resume", "worker.revoke", "job.pause"):
        host = data.get("machine")
        _require(set(data) == {"machine"} and isinstance(host, str)
                 and (action != "job.pause" or host == principal.device)
                 and db.execute("SELECT 1 FROM compute_host WHERE machine=?", (host,)).fetchone())
        if action == "worker.revoke":
            leases.revoke_host(db, host)
            return "revoked"
        paused = action != "worker.resume"
        if paused:
            leases.stop(db, host=host)
        db.execute("UPDATE compute_host SET paused=? WHERE machine=?", (paused, host))
        return "paused" if paused else "resumed"
    if action == "batch.revoke":
        grant = data.get("grant")
        _require(set(data) == {"grant"} and isinstance(grant, str)
                 and db.execute("UPDATE compute_grant SET revoked=1 WHERE id=? AND commission_id=?",
                                (grant, target)).rowcount)
        leases.stop(db, grant=grant)
        return "revoked"
    attempt = data.get("attempt")
    _require(isinstance(attempt, str) and db.execute("""SELECT 1 FROM compute_attempt a
        JOIN compute_grant g ON a.grant_id=g.id WHERE a.id=? AND g.commission_id=?""",
        (attempt, target)).fetchone())
    if action == "job.cancel":
        _require(set(data) == {"attempt"} and leases.stop(db, attempt=attempt))
        return "stop requested"
    _require(action == "job.reconcile" and set(data) == {"attempt", "evidence"})
    return leases.reconcile(db, attempt, data["evidence"])


def apply(db, principal, command, home):
    action = command["action"]
    if action == "job.return":
        return _return(db, principal, command, home)
    if action in {"job.pause", "worker.pause", "worker.resume", "worker.revoke",
                  "batch.revoke", "job.cancel", "job.reconcile"}:
        return dict(status=_control(db, principal, command))
    _require(_active(db, command), "Compute authority unavailable.")
    if action in ("job.renew", "job.check"):
        return _heartbeat(db, principal, command)
    if action == "worker.enroll":
        return dict(status="pairing", code=enroll(db, principal, command))
    if action == "batch.authorize":
        return dict(status=authorize(db, principal, command))
    if action in ("job.start", "job.block"):
        return _start(db, principal, command)
    _require(action == "job.claim")
    return claim(db, principal, command)
