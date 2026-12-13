"""Finite supervised clip trials. Only the service reads this registry."""

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import HTTPException

from . import access, impact
from .access import Principal, access_db, check
from .attempts import CLOSED, stop_info
from .db import record_audit
from .devices import MACHINE_ID, command_digest, machine_available


ACTIONS = access.COMPUTE_OWNER | access.WORKER_ACTIONS
HEADER = b"YUV4MPEG2 W64 H64 F24:1 Ip A1:1 C420jpeg\n"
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
    _require(isinstance(host, str) and MACHINE_ID.fullmatch(host)
             and command_digest(data) == command_digest(dict(machine=host, profile=PROFILE)))
    _require(machine_available(db, host) and db.execute(
        "SELECT 1 FROM device WHERE machine=?", (host,)).fetchone(), "Choose a registered machine.")
    now = impact.utc_now()
    code = access._token()
    saved = db.execute("""INSERT INTO compute_host(machine,profile,issuer,issuer_version,challenge,expires)
                          VALUES (?,?,?,?,?,?) ON CONFLICT(machine) DO UPDATE SET
                          profile=excluded.profile, issuer=excluded.issuer, issuer_version=excluded.issuer_version,
                          challenge=excluded.challenge, expires=excluded.expires
                          WHERE credential IS NULL""",
                       (host, json.dumps(PROFILE), principal.device, principal.version, access._digest(code),
                        (now + timedelta(seconds=access.PAIR_SECONDS)).isoformat()))
    _require(saved.rowcount, "Worker already enrolled.", 409)
    return code


def pair(home, body):
    code = body.get("code")
    with access_db(home) as db:
        db.execute("BEGIN IMMEDIATE")
        valid = isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_-]{43}", code)
        row = valid and db.execute("SELECT * FROM compute_host WHERE challenge=?",
                                   (access._digest(code),)).fetchone()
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


def authenticate(request):
    headers = request.headers.getlist("Authorization")
    match = len(headers) == 1 and re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})", headers[0])
    with access_db(request.app.state.home) as db:
        if match and not request.state.private_origin and not request.cookies:
            row = db.execute("SELECT machine FROM compute_host WHERE credential=?",
                             (access._digest(match[1]),)).fetchone()
            if row and machine_available(db, row[0]):
                return Principal(row[0], "worker", row[0])
        record_audit(db, "worker.auth", "worker", "denied")
    raise HTTPException(403, "Worker access denied.")


def hosts(db):
    for row in db.execute("""SELECT h.*,m.lost_at,a.id,a.task_id,a.state,a.lease_expiry FROM compute_host h
                             JOIN machine m ON m.id=h.machine
                             LEFT JOIN compute_attempt a ON h.machine=a.host AND a.reserved=1 ORDER BY machine"""):
        reason = None
        if row["lost_at"] is not None:
            reason = "lost"
        elif not row["credential"] or json.loads(row["profile"]) != PROFILE:
            reason = "awaiting verification" if row["challenge"] and row["expires"] > impact.utc_now().isoformat() else "unverified"
        elif row["paused"]:
            reason = "paused"
        yield dict(machine=row["machine"], reason=reason, available=int(not reason and not row["id"]),
                   last_contact=row["last_contact"], task_id=row["task_id"], state=row["state"],
                   lease_expiry=row["lease_expiry"])


def manifest(principal, target, version, machines, deadline):
    return dict(issuer=principal.actor, device=principal.device, commission=target, version=version,
                source=SOURCE, profile=PROFILE, settings=SETTINGS, hosts=machines, deadline=deadline,
                tasks=[dict(task_id=n, first_frame=24 * (n - 1), destination=f"clip-{n:02}.y4m")
                       for n in range(1, 13)], count=12, per_task=LIMITS,
                aggregate={k: 12 * v for k, v in LIMITS.items()}, paid_calls=0, retries=0, max_cost=0)


def preview(db, principal, target):
    check(db, principal, "batch.authorize", target)
    row = db.execute("SELECT version FROM commission WHERE id=?", (target,)).fetchone()
    _require(row, "Commission unavailable.", 404)
    machines = list(hosts(db))
    verified = [h["machine"] for h in machines if not h["reason"]]
    deadline = (impact.utc_now() + timedelta(hours=1)).isoformat()
    grants = [dict(g, manifest=json.loads(g["manifest"])) for g in db.execute(
        "SELECT * FROM compute_grant WHERE commission_id=? ORDER BY rowid DESC", (target,))]
    attempts = [dict(a) for a in db.execute("""SELECT a.* FROM compute_attempt a JOIN compute_grant g ON g.id=a.grant_id
                                              WHERE g.commission_id=? ORDER BY a.rowid DESC""", (target,))]
    registered = [dict(m) for m in db.execute("""
        SELECT m.id,group_concat(DISTINCT d.label) AS labels FROM machine m JOIN device d ON d.machine=m.id
        LEFT JOIN compute_host h ON h.machine=m.id
        WHERE m.lost_at IS NULL AND h.credential IS NULL GROUP BY m.id ORDER BY m.id""")]
    return dict(profile=PROFILE, hosts=machines, grants=grants, attempts=attempts, registered=registered,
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
    expiry = min(now + timedelta(seconds=15), datetime.fromisoformat(grant["deadline"]),
                 now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1))
    _require(now < expiry)
    machine = next(h for h in hosts(db) if h["machine"] == host)
    _require(not machine["reason"])
    _require(machine["available"], "Queued. Worker at capacity.", 409)
    totals = db.execute("""SELECT count(*),coalesce(sum(reserved_cpu),0),coalesce(sum(reserved_bytes),0),
                           coalesce(sum(reserved_cost),0),max(task_id=?) FROM compute_attempt WHERE grant_id=?""",
                        (task_id, row["id"])).fetchone()
    limits = grant["aggregate"]
    _require(not totals[4] and totals[0] < grant["count"]
             and totals[1] + LIMITS["cpu_seconds"] <= limits["cpu_seconds"]
             and totals[2] + LIMITS["output_bytes"] <= limits["output_bytes"]
             and totals[3] + LIMITS["max_cost"] <= limits["max_cost"], "Task or budget reserved.", 409)
    attempt = uuid4().hex
    db.execute("""INSERT INTO compute_attempt(id,grant_id,task_id,host,number,state,claimed_at,lease_expiry,
                  reserved_cpu,reserved_bytes,reserved_cost) VALUES (?,?,?,?,1,'pending',?,?,?,?,0)""",
               (attempt, row["id"], task_id, host, now.isoformat(), expiry.isoformat(),
                LIMITS["cpu_seconds"], LIMITS["output_bytes"]))
    db.execute("UPDATE compute_host SET last_contact=? WHERE machine=?", (now.isoformat(), host))
    task = dict(grant["tasks"][task_id - 1], source=SOURCE, settings=SETTINGS, profile=PROFILE, limits=LIMITS)
    return dict(attempt=attempt, number=1, task=task, grant=row["id"], host=host, lease_expiry=expiry.isoformat(),
                deadline=grant["deadline"], status="pending")


def apply(db, principal, command):
    action, target = command["action"], command["target"]
    current = db.execute("SELECT version,status FROM commission WHERE id=?", (target,)).fetchone()
    _require(current and current["version"] == command["version"] and current["status"] not in CLOSED
             and not stop_info(db)["stop"] and not db.execute("SELECT pending FROM recovery_state").fetchone()[0]
             and not impact.impact(db, target, impact.utc_now())["blocked"], "Compute authority unavailable.")
    if action == "worker.enroll":
        return dict(status="pairing", code=enroll(db, principal, command))
    if action == "batch.authorize":
        return dict(status=authorize(db, principal, command))
    return claim(db, principal, command)
