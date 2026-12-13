"""Owner administration and manual proposals. No command dispatches or spends."""

import json
import re
import sqlite3

from fastapi import HTTPException

from . import access
from .access import Principal, check
from .attempts import db_home
from .decisions import assess
from .devices import invalidate, machine_available
from .directory import DIVISIONS, RESIDENTS, SERVICES, TRIAL, appointments
from .evidence import verify_manifest


DIVISION_OPTIONS = sorted((DIVISIONS.keys() | SERVICES.keys()) - {"Inspector General"})
DEVICE_CHANGES = {"delegation.set", "device.set"}
INDEPENDENT = DEVICE_CHANGES | {"appointment.set"}
MANAGED = INDEPENDENT | {"budget.set", "pitch.submit", "pitch.pass", "oversight.report", "release.authorize"}
PRIVATE = {"oversight.report", "budget.set", "pitch.submit", "pitch.pass", "release.authorize"}


def _require(value, status=422, message="Invalid management request."):
    if not value:
        raise HTTPException(status, message)


def _text(value):
    return isinstance(value, str) and 0 < len(value) <= 4096 and value.strip() and not re.search(r"[\ud800-\udfff]", value)


def _money(value):
    return type(value) is int and 0 <= value < 2**53


def _strings(value):
    return isinstance(value, list) and all(map(_text, value)) and len(set(value)) == len(value)


def _limits(db, command):
    target, data = command["target"], command["payload"]
    row = db.execute("SELECT * FROM device WHERE id=?", (target,)).fetchone()
    now = access._now()
    _require(row and row["version"] == command["version"] and row["revoked_at"] is None
             and machine_available(db, row["machine"]) and row["expires_at"] > now, 409, "Device changed or unavailable.")
    scope = data.get("scope")
    _require(_strings(scope) and len(scope) <= 100 and all(access.LIVE_ID.fullmatch(k) for k in scope))
    if command["action"] == "delegation.set":
        actions, expiry = data.get("actions"), data.get("expires_at")
        _require(set(data) == {"actions", "expires_at", "scope"} and _strings(actions) and type(expiry) is int)
        ceiling = json.loads(row["ceiling"])
        _require(row["role"] == "operator" and now < expiry <= row["expires_at"]
                 and scope and set(scope) <= set(json.loads(row["scope"]))
                 and "read" in actions and set(actions) <= access.OPERATOR_ACTIONS | {"read"}
                 and (ceiling == ["*"] or set(actions) <= set(ceiling)), 403, "Outside device authority.")
        db.execute("INSERT OR REPLACE INTO role_grant VALUES (?,?,?,?,?)",
                   (target, "operator", json.dumps(actions), json.dumps(scope), expiry))
        db.execute("UPDATE device SET delegated=1, version=version+1 WHERE id=?", (target,))
        status = "delegated"
    else:
        ceiling = data.get("ceiling")
        _require(set(data) == {"ceiling", "scope"} and _strings(ceiling) and row["role"] in ("owner", "operator"))
        _require(ceiling == ["*"] or ("read" in ceiling and set(ceiling) <= access.ROLE_ACTIONS[row["role"]]))
        _require(row["role"] == "owner" or scope)
        if row["role"] == "owner":
            basic = {"read", "dispatch.stop"} | {a for a in access.OWNER_ACTIONS if a.startswith("decision.")}
            _require((ceiling == ["*"] and not scope) or (set(ceiling) <= basic and
                     (not scope or "dispatch.stop" not in ceiling)), 403, "Invalid companion limits.")
        if row["delegated"]:
            grant = db.execute("SELECT * FROM role_grant WHERE device=?", (target,)).fetchone()
            _require(grant and set(scope) >= set(json.loads(grant["scope"])) and
                     (ceiling == ["*"] or set(ceiling) >= set(json.loads(grant["actions"]))),
                     403, "Narrow the delegation first.")
        db.execute("UPDATE device SET scope=?, ceiling=?, version=version+1 WHERE id=?",
                   (json.dumps(scope), json.dumps(ceiling), target))
        status = "updated"
    invalidate(db, target)
    if row["role"] == "operator":
        db.execute("""UPDATE attempt SET interrupted=1 WHERE device=? AND current=1
                      AND state IN ('dispatch pending','dispatched','working','blocked','returned','received')""",
                   (target,))
    return status


def _appointment(db, command):
    key, data = command["target"], command["payload"]
    _require(key.removeprefix("resident-") in RESIDENTS and set(data) == {"division"}
             and (data["division"] is None or data["division"] in DIVISION_OPTIONS))
    row = db.execute("SELECT version FROM appointment WHERE id=?", (key,)).fetchone()
    _require((row[0] if row else 0) == command["version"], 409, "Appointment changed.")
    db.execute("INSERT OR REPLACE INTO appointment VALUES (?,?,?)", (key, data["division"], command["version"] + 1))
    return "appointed" if data["division"] else "unassigned"


def assignments(db, payload):
    """The existing chief task is the lead slot. Freeze its actual resident at intake."""
    staff = {a["resident"]: a["division"] for a in appointments(db)}
    if "route" not in payload:
        _require(all(staff[k] == division for k, division in TRIAL.items()), 422, "Trial team unavailable.")
        return [(key, key, value) for key, value in payload["contributions"].items()]
    resident, division, route = (payload[k] for k in ("resident", "division", "route"))
    kind = payload["deliverable"]
    _require(_text(resident) and division in DIVISION_OPTIONS and staff.get(resident) == division
             and route in ("direct", "lead") and payload["lead"] == (resident if route == "direct" else "chief"))
    if division in ("Last Light Studios", "Major Studio"):
        _require(kind == ("trailer" if division == "Last Light Studios" else "adaptation"))
    else:
        _require(kind == "assessment")
    if route == "direct":
        return []
    _require(resident != "chief" and staff["chief"] == TRIAL["chief"])
    return [(resident, resident, payload["purpose"])]


def _verify_pitch(db, source, data):
    row = db.execute("""SELECT e.* FROM evidence e JOIN attempt a ON a.id=e.attempt
                        JOIN task t ON t.commission_id=a.commission_id AND t.id=a.task
                        JOIN attempt_event v ON v.request_id=e.request_id AND v.attempt=a.id AND v.acting=t.resident
                        WHERE e.id=? AND a.commission_id=? AND t.resident=? AND v.late=0""",
                     (data["evidence"], source, data["resident"])).fetchone()
    _require(row and not verify_manifest(db_home(db), [dict(row)]), 409, "Resident evidence unavailable.")


def authorize_pitch(db, target, data):
    key = data["pitch_id"]
    _require(_text(key))
    row = db.execute("""SELECT p.source,h.payload FROM pitch p JOIN history h ON p.id=h.request_id
                        WHERE p.id=? AND p.state='proposed'""", (key,)).fetchone()
    _require(row, 409, "Proposal unavailable.")
    proposal = json.loads(row["payload"])
    _require(data["purpose"] == proposal["test"], 422, "Commission the proposed test exactly.")
    _verify_pitch(db, row["source"], proposal)
    db.execute("UPDATE pitch SET state='queued', commission_id=? WHERE id=?", (target, key))


def manage(db: sqlite3.Connection, principal: Principal, command: dict) -> dict:
    action, target, data = (command[k] for k in ("action", "target", "payload"))
    check(db, principal, action, target)
    if action in DEVICE_CHANGES:
        return {"status": _limits(db, command)}
    if action == "appointment.set":
        return {"status": _appointment(db, command)}
    row = db.execute("SELECT * FROM commission WHERE id=?", (target,)).fetchone()
    _require(row and row["version"] == command["version"], 409, "Commission version changed.")
    if action == "budget.set":
        _require(set(data) == {"ceiling", "estimate"} and _money(data["ceiling"])
                 and (data["estimate"] is None or _money(data["estimate"])))
        updated = db.execute("""UPDATE budget SET ceiling=?, estimate=?
                                WHERE commission_id=? AND committed<=? AND coalesce(actual,0)<=?""",
                             (data["ceiling"], data["estimate"], target, data["ceiling"], data["ceiling"]))
        _require(updated.rowcount, 409, "Budget unavailable or below obligations.")
        return {"status": "allocated"}
    if action == "oversight.report":
        _require(set(data) == {"finding", "evidence"} and all(map(_text, data.values())))
        return {"status": "reported to Owner"}
    if action == "pitch.submit":
        fields = {"resident", "origin", "counterargument", "test", "evidence"}
        _require(set(data) == fields | {"estimate"} and all(_text(data[k]) for k in fields) and _money(data["estimate"]))
        _verify_pitch(db, target, data)
        db.execute("INSERT INTO pitch(id,source,state) VALUES (?,?,'proposed')", (command["request_id"], target))
        return {"status": "proposed"}
    if action == "pitch.pass":
        _require(set(data) == {"pitch_id"} and _text(data["pitch_id"]))
        updated = db.execute("UPDATE pitch SET state='passed' WHERE id=? AND source=? AND state='proposed'",
                             (data["pitch_id"], target))
        _require(updated.rowcount, 409, "Proposal unavailable.")
        return {"status": "passed"}
    if action == "release.authorize":
        candidate = assess(db, target, json.loads(row["brief"]))
        _require(row["status"] == "accepted" and candidate and not candidate["blockers"]
                 and type(data.get("revision")) is int and data == {k: candidate[k] for k in ("revision", "variant")}
                 and not db.execute("SELECT 1 FROM receipt WHERE target=? AND action=?", (target, action)).fetchone(),
                 409, "An accepted, verified and unreleased candidate is required.")
        return {"status": "authorization recorded"}
    raise HTTPException(403, "Unsupported command.")


def overview(db, principal):
    check(db, principal, "management", "management")
    history = [dict(r, payload=json.loads(r["payload"])) for r in db.execute(
        """SELECT request_id,target,actor,device,action,version,at,payload FROM receipt JOIN history USING(request_id)
           WHERE action IN ('appointment.set','oversight.report','release.authorize','budget.set',
                            'device.set','delegation.set','device.revoke','machine.lost') ORDER BY receipt.rowid DESC""")]
    pitches = db.execute("""SELECT p.*,h.payload,r.actor,h.at FROM pitch p JOIN history h ON h.request_id=p.id
                            JOIN receipt r USING(request_id) ORDER BY p.rowid""")
    proposals = []
    for pitch in pitches:
        payload = json.loads(pitch["payload"])
        evidence = db.execute("SELECT id,name,size,sha256 FROM evidence WHERE id=?", (payload["evidence"],)).fetchone()
        proposals.append(dict(pitch, payload=payload, evidence=dict(evidence) if evidence else None))
    budgets = db.execute("""SELECT b.*,c.version,c.status,p.name FROM budget b JOIN commission c ON c.id=b.commission_id
                            JOIN project p ON p.id=c.project_id ORDER BY c.id""")
    return {"appointments": list(appointments(db)), "divisions": DIVISION_OPTIONS,
            "history": [r for r in history if r["action"] != "oversight.report"],
            "reports": [r for r in history if r["action"] == "oversight.report"],
            "budgets": [dict(r, id=r["commission_id"], remaining=r["ceiling"]-r["committed"]) for r in budgets],
            "pitches": proposals,
            "denials": [dict(r) for r in db.execute("""SELECT at,actor,device,action,target,revision,request_id FROM audit
                        WHERE outcome='denied' ORDER BY id DESC LIMIT 50""")]}
