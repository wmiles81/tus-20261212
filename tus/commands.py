"""Authorize, apply and receipt a single local command in one writer transaction."""

import json
import re
import sqlite3
from pathlib import Path

from fastapi import HTTPException

from . import batches, impact
from .access import SERVICE_ACTIONS, LIVE_ID, OWNER_ACTIONS, OPERATOR_ACTIONS, Principal, access_db, check, scope_for
from .attempts import CLOSED, attempts_for, interrupt, record_attempt, retire, stop_info
from .db import record_audit
from .decisions import assess, decide, decisions_for
from .directory import SPECIALISTS
from .management import MANAGED, PRIVATE, INDEPENDENT, DEVICE_CHANGES, assignments, authorize_pitch, manage
from .devices import CONFIRMED, DEVICE_ACTIONS, DEVICE_ID, MACHINE_ID, administer, command_digest, consume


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
    routed = "route" in payload
    fields = {"project", "purpose", "lead", "reviewer", "source_ids", "deliverable", "required_checks", "cost_ceiling"}
    fields |= {"route", "resident", "division"} if routed else {"contributions"}
    if "pitch_id" in payload and not revise:
        fields.add("pitch_id")
    if not (
        set(payload) == fields
        and _text(payload["project"]) and _text(payload["purpose"])
        and payload["reviewer"] == "owner"
        and type(payload["cost_ceiling"]) is int and payload["cost_ceiling"] == 0
        and (routed or (payload["lead"] == "chief" and payload["deliverable"] == "recommendation"
             and isinstance(contributions, dict) and contributions.keys() == SPECIALISTS.keys()
             and all(map(_text, contributions.values()))))
        and isinstance(checks, list) and checks and all(map(_text, checks)) and len(set(checks)) == len(checks)
        and isinstance(sources, list) and sources
        and all(source in ("owner-brief", "discovery-inventory") for source in sources)
    ):
        raise HTTPException(422, "Only existing-source, zero-cost internal recommendations are supported.")
    staff = assignments(db, payload)
    db.execute("INSERT OR IGNORE INTO project(name) VALUES (?)", (payload["project"],))
    if revise:
        previous = json.loads(db.execute("SELECT brief FROM commission WHERE id=?", (target,)).fetchone()[0])
        if any(previous.get(k) != payload.get(k) for k in ("route", "resident", "division", "lead", "deliverable")):
            raise HTTPException(422, "Use a new commission to change the route.")
        if "pitch_id" in previous:
            payload = dict(payload, pitch_id=previous["pitch_id"])
        interrupt(db, target)
        retire(db, target, all_tasks=True)
        db.execute("""UPDATE commission SET project_id=(SELECT id FROM project WHERE name=?),
                      brief=? WHERE id=?""", (payload["project"], canonical(payload), target))
        db.executemany("UPDATE task SET deliverable=? WHERE commission_id=? AND id=?",
                       [(value, target, key) for key, _, value in staff])
        return "queued"

    db.execute("""INSERT INTO commission(id,project_id,brief,version,status)
                  SELECT ?,id,?,0,'queued' FROM project WHERE name=?""",
               (target, canonical(payload), payload["project"]))
    db.execute("INSERT INTO budget(commission_id,ceiling) VALUES (?,0)", (target,))
    if "pitch_id" in payload:
        authorize_pitch(db, target, payload)
    db.executemany("INSERT INTO task(commission_id,id,resident,parent_id,deliverable) VALUES (?,?,?,?,?)",
                   [(target, "chief", payload["lead"], None, payload["deliverable"]),
                    *((target, key, resident, "chief", value) for key, resident, value in staff)])
    return "queued"


def _receipt(row):
    return {key: row[key] for key in RECEIPT_FIELDS}


def receipt(db, principal, request_id):
    row = db.execute("SELECT * FROM receipt WHERE request_id=? AND actor=? AND device=?",
                     (request_id, principal.actor, principal.device)).fetchone()
    if not row:
        saved = db.execute("SELECT * FROM compute_receipt WHERE request_id=? AND actor=? AND device=?",
                           (request_id, principal.actor, principal.device)).fetchone()
        if not saved:
            raise HTTPException(404, "Receipt unavailable.")
        check(db, principal, saved["action"], saved["target"])
        return json.loads(saved["result"])
    check(db, principal, row["action"] if row["action"] in DEVICE_ACTIONS | MANAGED else "read", row["target"])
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
            if db.execute("""SELECT 1 FROM attempt WHERE current=1 AND interrupted=1
                             UNION ALL SELECT 1 FROM compute_attempt WHERE reserved=1""").fetchone():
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
    if action in SERVICE_ACTIONS:
        return impact.validate_service(db, command, current, impact.utc_now())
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
        if action in OWNER_ACTIONS | OPERATOR_ACTIONS | batches.ACTIONS:
            audit_action = action
        pattern = {"device.revoke": DEVICE_ID, "machine.lost": MACHINE_ID,
                   "appointment.set": re.compile(r"resident-[a-z-]{1,36}"),
                   **dict.fromkeys(DEVICE_CHANGES, DEVICE_ID)}.get(action, LIVE_ID)
        if target != "CL01" and not pattern.fullmatch(target):
            raise HTTPException(422, "Invalid target.")
        audit_target = target
        if action in ("read", "enroll", "management"):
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
            saved = db.execute("SELECT * FROM compute_receipt WHERE request_id=?", (request_id,)).fetchone()
            if saved:
                if (saved["actor"], saved["device"], saved["digest"]) != (principal.actor, principal.device, digest):
                    raise HTTPException(409, "Request ID already used.")
                return json.loads(saved["result"])
            started = False
            sensitive = action in CONFIRMED
            try:
                if sensitive:
                    consume(db, principal, digest)
                db.execute("SAVEPOINT mutation")
                started = True
                if action in batches.ACTIONS:
                    result = batches.apply(db, principal, command, home)
                    payload = command["payload"]
                    if action == "job.return":
                        payload = {k: v for k, v in payload.items() if k != "data"}
                    code = result.pop("code", None)
                    result.update(action=action, target=target, request_id=request_id, version=version)
                    db.execute("""INSERT INTO compute_receipt(request_id,actor,device,digest,target,action,at,payload,result)
                                  VALUES (?,?,?,?,?,?,?,?,?)""",
                               (request_id, principal.actor, principal.device, digest, target, action,
                                impact.utc_now().isoformat(), canonical(payload), canonical(result)))
                    check(db, principal, action, target)
                    outcome = "denied" if result["status"] == "queued" else "granted"
                    record_audit(db, action, target, outcome, grant=principal.role, **audit)
                    return dict(result, code=code) if code else result
                if action in DEVICE_ACTIONS:
                    status = administer(db, principal, command)
                elif action in MANAGED:
                    if db.execute("SELECT pending FROM recovery_state").fetchone()[0]:
                        raise HTTPException(409, "Restore pending. Reconcile and resume dispatch first.")
                    status = manage(db, principal, command)["status"]
                    if action not in INDEPENDENT:
                        db.execute("UPDATE commission SET version=version+1 WHERE id=?", (target,))
                else:
                    status = _apply(db, principal, command)
                version += 1
                if action not in DEVICE_ACTIONS | MANAGED:
                    db.execute("UPDATE commission SET status=?, version=? WHERE id=?", (status, version, target))
                db.execute("""INSERT INTO receipt(request_id,actor,device,digest,target,version,action,status)
                              VALUES (?,?,?,?,?,?,?,?)""",
                           (request_id, principal.actor, principal.device, digest, target, version, action, status))
                db.execute("INSERT INTO history(request_id,at,payload) VALUES (?,?,?)",
                           (request_id, impact.utc_now().isoformat(), canonical(command["payload"])))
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
    result = []
    now = impact.utc_now()
    for row in rows:
        if allowed is not None and row["id"] not in allowed:
            continue
        item = dict(row)
        state = impact.impact(db, row["id"], now)
        if "digest" in state:
            item["impact"] = impact.visible(state, allowed)
        result.append(item)
    return result


def detail(db, principal, target):
    db.execute("BEGIN")
    check(db, principal, "read", target)
    row = db.execute("SELECT * FROM commission WHERE id=?", (target,)).fetchone()
    if not row:
        raise HTTPException(404, "Commission not found.")
    allowed = scope_for(db, principal)
    state = impact.visible(impact.impact(db, target, impact.utc_now()), allowed)
    brief = json.loads(row["brief"])
    tasks = db.execute("SELECT * FROM task WHERE commission_id=? ORDER BY rowid", (target,))
    history = db.execute("""SELECT request_id,actor,device,at,action,status,version,payload
                            FROM history JOIN receipt USING(request_id) WHERE target=? ORDER BY version""", (target,))
    return {**dict(row), "title": brief["project"], "brief": brief, "tasks": [dict(t) for t in tasks],
            "history": [dict(h, payload=json.loads(h["payload"])) for h in history if h["action"] not in PRIVATE
                        and (allowed is None or h["action"] != "service.link")],
            "impact": state,
            **stop_info(db), "attempts": attempts_for(db, target), "candidate": assess(db, target, brief, state),
            "decisions": decisions_for(db, target)}
