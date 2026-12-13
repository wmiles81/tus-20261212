"""Authorize, apply and receipt a single local command in one writer transaction."""

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException

from .access import LIVE_ID, OWNER_ACTIONS, OPERATOR_ACTIONS, Principal, access_db, check, scope_for
from .attempts import CLOSED, attempts_for, interrupt, record_attempt, retire, stop_info
from .db import record_audit
from .decisions import assess, decide, decisions_for
from .directory import SPECIALISTS
from .devices import DEVICE_ACTIONS, DEVICE_ID, MACHINE_ID, administer, command_digest, consume


REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{1,96}")
RECEIPT_FIELDS = ("request_id", "target", "version", "action", "status")


def canonical(body: dict) -> str:
    return json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _text(value):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= 4096 and not re.search(r"[\ud800-\udfff]", value)


def _brief(db, target, payload, *, revise):
    contributions = payload.get("contributions")
    checks = payload.get("required_checks")
    sources = payload.get("source_ids")
    if not (
        set(payload) == {"project", "purpose", "lead", "reviewer", "source_ids",
                         "deliverable", "contributions", "required_checks", "cost_ceiling"}
        and _text(payload["project"]) and _text(payload["purpose"])
        and payload["lead"] == "chief" and payload["reviewer"] == "owner"
        and payload["deliverable"] == "recommendation"
        and type(payload["cost_ceiling"]) is int and payload["cost_ceiling"] == 0
        and isinstance(contributions, dict) and contributions.keys() == SPECIALISTS.keys()
        and all(map(_text, contributions.values()))
        and isinstance(checks, list) and checks and all(map(_text, checks)) and len(set(checks)) == len(checks)
        and isinstance(sources, list) and sources
        and all(source in ("owner-brief", "discovery-inventory") for source in sources)
    ):
        raise HTTPException(422, "Only existing-source, zero-cost internal recommendations are supported.")
    db.execute("INSERT OR IGNORE INTO project(name) VALUES (?)", (payload["project"],))
    if revise:
        interrupt(db, target)
        retire(db, target, all_tasks=True)
        db.execute("""UPDATE commission SET project_id=(SELECT id FROM project WHERE name=?),
                      brief=? WHERE id=?""", (payload["project"], canonical(payload), target))
        db.executemany("UPDATE task SET deliverable=? WHERE commission_id=? AND id=?",
                       [(value, target, key) for key, value in contributions.items()])
        return "queued"

    db.execute("""INSERT INTO commission(id,project_id,brief,version,status)
                  SELECT ?,id,?,0,'queued' FROM project WHERE name=?""",
               (target, canonical(payload), payload["project"]))
    db.executemany("INSERT INTO task(commission_id,id,resident,parent_id,deliverable) VALUES (?,?,?,?,?)",
                   [(target, "chief", "chief", None, payload["deliverable"]),
                    *((target, key, key, "chief", contributions[key]) for key in SPECIALISTS)])
    return "queued"


def _receipt(row):
    return {key: row[key] for key in RECEIPT_FIELDS}


def receipt(db, principal, request_id):
    row = db.execute("SELECT * FROM receipt WHERE request_id=? AND actor=? AND device=?",
                     (request_id, principal.actor, principal.device)).fetchone()
    if not row:
        raise HTTPException(404, "Receipt unavailable.")
    check(db, principal, row["action"] if row["action"] in DEVICE_ACTIONS else "read", row["target"])
    return _receipt(row)


def _apply(db: sqlite3.Connection, principal: Principal, command: dict) -> str:
    action, target = command["action"], command["target"]
    current = db.execute("SELECT version,status FROM commission WHERE id=?", (target,)).fetchone()
    if command["version"] != (current["version"] if current else 0):
        raise HTTPException(409, "Commission version changed.")
    if db.execute("SELECT pending FROM recovery_state").fetchone()[0]:
        if action == "dispatch.resume":
            if not db.execute("SELECT 1 FROM owner WHERE verifier IS NOT NULL").fetchone():
                raise HTTPException(409, "Set a new confirmation passphrase before resuming.")
            if db.execute("SELECT 1 FROM attempt WHERE current=1 AND interrupted=1").fetchone():
                raise HTTPException(409, "Reconcile interrupted attempts before resuming.")
            db.execute("UPDATE recovery_state SET pending=0")
        elif action not in ("dispatch.stop", "attempt.reconcile", "commission.create"):
            raise HTTPException(409, "Restore pending. Reconcile and resume dispatch first.")
    if action == "commission.create":
        if current:
            raise HTTPException(409, "Commission exists.")
        return _brief(db, target, command["payload"], revise=False)
    if action == "commission.revise":
        if not current or current["status"] in CLOSED:
            raise HTTPException(409, "An open commission is required.")
        return _brief(db, target, command["payload"], revise=True)
    if action.startswith("decision."):
        return decide(db, principal, command)
    if action.startswith(("attempt.", "dispatch.")):
        return record_attempt(db, principal, command)
    raise HTTPException(403, "Unsupported command.")


def submit(home: Path, principal: Principal, command: dict) -> dict:
    request_id, action, target, version = (command.get(k) for k in ("request_id", "action", "target", "version"))
    audit = {"actor": principal.actor, "device": principal.device}
    audit_action, audit_target = "command", "unknown"
    try:
        if not (
            set(command) == {"request_id", "action", "target", "version", "payload"}
            and isinstance(request_id, str) and REQUEST_ID.fullmatch(request_id)
            and isinstance(action, str) and isinstance(target, str)
            and type(version) is int and 0 <= version < 2**63 - 1 and isinstance(command["payload"], dict)
        ):
            raise HTTPException(422, "Invalid command.")
        audit.update(request_id=request_id, revision=str(version))
        if action in OWNER_ACTIONS | OPERATOR_ACTIONS:
            audit_action = action
        pattern = {"device.revoke": DEVICE_ID, "machine.lost": MACHINE_ID}.get(action, LIVE_ID)
        if target != "CL01" and not pattern.fullmatch(target):
            raise HTTPException(422, "Invalid target.")
        audit_target = target
        if action in ("read", "enroll"):
            raise HTTPException(403, "Unsupported command.")
        with access_db(home) as db:
            db.execute("BEGIN IMMEDIATE")
            check(db, principal, action, target)
            digest = command_digest(command)
            prior = db.execute("SELECT * FROM receipt WHERE request_id=?", (request_id,)).fetchone()
            if prior:
                if (prior["actor"], prior["device"], prior["digest"]) != (principal.actor, principal.device, digest):
                    raise HTTPException(409, "Request ID already used.")
                return _receipt(prior)
            started = False
            sensitive = action in DEVICE_ACTIONS
            try:
                if sensitive:
                    consume(db, principal, digest)
                db.execute("SAVEPOINT mutation")
                started = True
                status = (administer if sensitive else _apply)(db, principal, command)
                version += 1
                if not sensitive:
                    db.execute("UPDATE commission SET status=?, version=? WHERE id=?", (status, version, target))
                db.execute("""INSERT INTO receipt(request_id,actor,device,digest,target,version,action,status)
                              VALUES (?,?,?,?,?,?,?,?)""",
                           (request_id, principal.actor, principal.device, digest, target, version, action, status))
                db.execute("INSERT INTO history(request_id,at,payload) VALUES (?,?,?)",
                           (request_id, datetime.now(timezone.utc).isoformat(), canonical(command["payload"])))
                check(db, principal, action, target)
                audit.update(revision=str(version))
                record_audit(db, action, target, "granted", grant=principal.role, **audit)
                return receipt(db, principal, request_id)
            except HTTPException:
                # A failed mutation cannot resurrect a one-use confirmation.
                if sensitive:
                    if started:
                        db.execute("ROLLBACK TO mutation")
                    db.commit()
                raise
    except HTTPException:
        with access_db(home) as db:
            record_audit(db, audit_action, audit_target, "denied", **audit)
        raise


def summaries(db, principal):
    allowed = scope_for(db, principal)
    rows = db.execute("""SELECT commission.id,project.name AS title,status,version
                         FROM commission JOIN project ON project.id=commission.project_id ORDER BY commission.id""")
    return [dict(row) for row in rows if allowed is None or row["id"] in allowed]


def detail(db, principal, target):
    db.execute("BEGIN")
    check(db, principal, "read", target)
    row = db.execute("SELECT * FROM commission WHERE id=?", (target,)).fetchone()
    if not row:
        raise HTTPException(404, "Commission not found.")
    brief = json.loads(row["brief"])
    tasks = db.execute("SELECT * FROM task WHERE commission_id=? ORDER BY rowid", (target,))
    history = db.execute("""SELECT request_id,actor,device,at,action,status,version,payload
                            FROM history JOIN receipt USING(request_id) WHERE target=? ORDER BY version""", (target,))
    return {**dict(row), "title": brief["project"], "brief": brief, "tasks": [dict(t) for t in tasks],
            "history": [dict(h, payload=json.loads(h["payload"])) for h in history],
            **stop_info(db), "attempts": attempts_for(db, target), "candidate": assess(db, target, brief),
            "decisions": decisions_for(db, target)}
