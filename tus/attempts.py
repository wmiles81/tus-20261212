"""Manual operator observations. An intent is the only grant to launch one attempt."""

import json
import os
import re
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException

from .access import Principal, access_db, check, scope_for
from .db import record_audit
from .evidence import _store, preserve, read_preserved, verify_manifest


PENDING = "dispatch pending"
ACTIVE = {PENDING, "dispatched", "working", "blocked"}
CLOSED = {"cancelled", "canceled", "accepted"}
TRANSITIONS = {
    "dispatch": ({PENDING}, "dispatched"),
    "ack": ({"dispatched"}, "working"),
    "return": ({"working"}, "returned"),
    "receipt": ({"returned"}, "received"),
    "review": ({"received"}, "reviewed"),
    "decline": ({"dispatched", "working"}, "declined"),
    "block": (ACTIVE, "blocked"),
    "reconcile": (ACTIVE | {"returned", "received"}, "reconciled"),
}


def _require(condition, code=422, message="Invalid attempt details or missing evidence."):
    if not condition:
        raise HTTPException(code, message)


def _time(value):
    try:
        date = datetime.fromisoformat(value.removesuffix("Z") + ("+00:00" if value.endswith("Z") else ""))
        if date.utcoffset() is not None:
            return date.astimezone(timezone.utc)
    except (AttributeError, ValueError, OverflowError):
        pass
    raise HTTPException(422, "Supply an ISO timestamp with timezone.")


def _text(value):
    return isinstance(value, str) and 0 < len(value.strip()) <= 4096


def db_home(db):
    return Path(db.execute("PRAGMA database_list").fetchone()["file"]).parent


def _owned(db, principal, target, attempt, *, recovery=False):
    _require(_text(attempt))
    row = db.execute("SELECT * FROM attempt WHERE commission_id=? AND id=?", (target, attempt)).fetchone()
    # After a restore or device loss a new scoped operator can attest to
    # termination. This exception grants no launch or handoff authority.
    if row and recovery and row["current"] and row["interrupted"]:
        unavailable = db.execute("""SELECT 1 FROM device WHERE id=? AND
                                    (revoked_at IS NOT NULL OR expires_at<=?)""",
                                 (row["device"], time.time())).fetchone()
        if unavailable:
            return row
        # A narrower, expired or withdrawn delegation can strand an interrupted attempt.
        device = db.execute("SELECT * FROM device WHERE id=?", (row["device"],)).fetchone()
        try:
            previous = Principal("local-operator", "operator", row["device"], device["version"])
            check(db, previous, "attempt.reconcile", target)
            check(db, previous, "evidence.upload", target)
        except HTTPException:
            return row
    _require(row and row["device"] == principal.device, 403, "Attempt unavailable.")
    return row


def upload(home, principal, target, attempt, name, data):
    with access_db(home) as db:
        db.execute("BEGIN IMMEDIATE")
        check(db, principal, "evidence.upload", target)
        _owned(db, principal, target, attempt, recovery=True)
        try:
            item, = preserve(home, {name: data})
        except (OSError, ValueError):
            raise HTTPException(422, "Invalid file or unavailable private storage.") from None
        db.execute("""INSERT INTO evidence(id,attempt,name,size,sha256,device)
                      VALUES (:id,:attempt,:name,:size,:sha256,:device)""", dict(item, attempt=attempt, device=principal.device))
        try:
            check(db, principal, "evidence.upload", target)
        except HTTPException:
            # The session expired while writing this new, still uncommitted file.
            with _store(home) as directory:
                os.unlink(item["id"], dir_fd=directory)
            raise
        record_audit(db, "evidence.store", target, "granted", actor=principal.actor,
                     device=principal.device, request_id=item["id"], grant=principal.role)
        return item


def download(db, principal, target, key):
    db.execute("BEGIN")
    check(db, principal, "read", target)
    row = db.execute("""SELECT e.* FROM evidence e JOIN attempt a ON a.id=e.attempt
                        WHERE a.commission_id=? AND e.id=? AND e.request_id IS NOT NULL""", (target, key)).fetchone()
    _require(row, 404, "Evidence unavailable.")
    try:
        return read_preserved(db_home(db), row)
    except (ValueError, OSError):
        raise HTTPException(409, "Evidence missing or changed.") from None


def interrupt(db: sqlite3.Connection, commission: str | None) -> None:
    from .leases import stop
    stop(db, commission=commission)
    db.execute("UPDATE compute_grant SET revoked=1 WHERE ? IS NULL OR commission_id=?", (commission, commission))
    # Retain current reservations until the operator confirms termination.
    db.execute("""UPDATE attempt SET interrupted=1 WHERE current=1
                  AND state IN ('dispatch pending','dispatched','working','blocked','returned','received')
                  AND (? IS NULL OR commission_id=?)""", (commission, commission))


def retire(db, target, *, all_tasks=False):
    """Release reviewed tasks after a return. Keep all versions and their receipts."""
    db.execute("""UPDATE attempt SET current=0 WHERE commission_id=? AND current=1
                  AND state='reviewed' AND (task='chief' OR ?)""", (target, all_tasks))


def stop_info(db):
    key = db.execute("SELECT stop_id FROM dispatch_control").fetchone()[0]
    return {"stop_id": key, "stop": "stop requested" if key else None}


def _dispatch_control(db, command, status):
    data = command["payload"]
    if command["action"] == "dispatch.stop":
        _require(not data)
        interrupt(db, None)
        key = command["request_id"]
    else:
        _require(set(data) == {"stop_id"} and data["stop_id"] and data["stop_id"] == stop_info(db)["stop_id"],
                 409, "Reload the current stop before resuming dispatch.")
        key = None
    db.execute("UPDATE dispatch_control SET stop_id=?", (key,))
    # Preserve the commission's own status, including any completed verdict.
    return status


def _intent(db, principal, command, observed, next_check):
    data, target = command["payload"], command["target"]
    task, session, editor = data["task"], data.get("session"), data.get("editor")
    _require(set(data) <= {"task", "session", "editor", "next_check", "observed_at"} and _text(session))
    if editor is not None:
        _require(isinstance(editor, str) and re.fullmatch("[a-z0-9_-]{1,64}", editor))
    parent = None
    if task == "chief":
        unfinished = db.execute("""SELECT 1 FROM attempt WHERE commission_id=? AND task!='chief'
                                   AND current=1 AND state!='reviewed'""", (target,)).fetchone()
        _require(not unfinished, 409, "Reconcile unfinished specialists before replacing the lead.")
    else:
        lead = db.execute("""SELECT id FROM attempt WHERE commission_id=? AND task='chief'
                             AND current=1 AND interrupted=0 AND state='working'""", (target,)).fetchone()
        _require(lead, 409, "A working lead is required.")
        parent = lead["id"]
    number = db.execute("SELECT COUNT(*)+1 FROM attempt WHERE commission_id=? AND task=?", (target, task)).fetchone()[0]
    try:
        db.execute("""INSERT INTO attempt(id,commission_id,task,parent_attempt,number,reporter,device,
                      session,editor,recipient,observed_at,next_check,state)
                      VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                   (command["request_id"], target, task, parent, number, principal.actor, principal.device,
                    session, editor, "chief" if parent else "owner", observed, next_check, PENDING))
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Task or editor already reserved.") from None


def _attach(db, attempt, request_id, keys, device):
    _require(isinstance(keys, list) and keys and all(map(_text, keys)))
    items = []
    for key in keys:
        row = db.execute("SELECT * FROM evidence WHERE id=? AND attempt=? AND device=? AND request_id IS NULL",
                         (key, attempt, device)).fetchone()
        _require(row)
        db.execute("UPDATE evidence SET request_id=? WHERE id=?", (request_id, key))
        items.append(dict(row))
    _require(len({r["name"] for r in items}) == len(items))
    _require(not verify_manifest(db_home(db), items), 409, "Changed or missing receipt.")
    return {r["name"] for r in items}


def _events(db, attempt):
    rows = db.execute("""SELECT e.*,h.payload,h.at,r.action,r.actor,r.device FROM attempt_event e
                         JOIN history h USING(request_id) JOIN receipt r USING(request_id)
                         WHERE e.attempt=? ORDER BY r.version""", (attempt,))
    for row in rows:
        files = db.execute("SELECT id,name,size,sha256 FROM evidence WHERE request_id=?", (row["request_id"],))
        yield dict(row, late=bool(row["late"]), payload=json.loads(row["payload"]), manifest=[dict(f) for f in files])


def _result(db, row):
    result = {"attempt": row["id"], "revision": row["revision"], "manifest": []}
    actions = set()
    complete = True
    for event in _events(db, row["id"]):
        if event["late"]:
            continue
        actions.add(event["action"])
        # Compare against the immutable receipt too. A missing attachment
        # row would otherwise silently shrink the set of files to verify.
        expected = event["payload"].get("evidence", [])
        if set(expected) != {item["id"] for item in event["manifest"]}:
            complete = False
        result["manifest"].extend(event["manifest"])
        if event["action"] == "attempt.return":
            result["handoff"] = event["payload"]["handoff"]
            result["variant"] = result["handoff"]["variant"]
        if event["action"] == "attempt.review":
            result["review"] = event["payload"]["review"]
    required = {"attempt.dispatch", "attempt.ack", "attempt.return", "attempt.receipt", "attempt.review"}
    result["complete"] = complete and required <= actions
    return result


def _contributions(db, target):
    rows = db.execute("""SELECT * FROM attempt WHERE commission_id=? AND current=1
                         AND task!='chief' AND state='reviewed'""", (target,))
    return {r["task"]: _result(db, r) for r in rows}


def current_candidate(db, target):
    row = db.execute("""SELECT * FROM attempt WHERE commission_id=? AND current=1
                        AND task='chief' AND state='reviewed'""", (target,)).fetchone()
    if row:
        contributions = _contributions(db, target)
        if json.loads(row["inputs"]) == {k: v["attempt"] for k, v in contributions.items()}:
            return dict(_result(db, row), contributions=contributions)
    return None


def _handoff(data):
    item = data.get("handoff")
    _require(isinstance(item, dict) and _text(item.get("variant")) and isinstance(item.get("checks"), dict)
             and isinstance(item.get("gaps"), list) and isinstance(item.get("dependencies"), list)
             and (_text(item.get("usage")) or isinstance(item.get("usage"), dict)))
    if item.get("expires_at") is not None:
        _time(item["expires_at"])


def _verify_inputs(db, row, event):
    manifest = _result(db, row)["manifest"]
    if row["task"] == "chief":
        contributions = _contributions(db, row["commission_id"])
        required = {r[0] for r in db.execute("SELECT id FROM task WHERE commission_id=? AND parent_id IS NOT NULL",
                                             (row["commission_id"],))}
        _require(contributions.keys() == required, 409, "All assigned contributions require review.")
        inputs = {k: v["attempt"] for k, v in contributions.items()}
        if event == "return":
            db.execute("UPDATE attempt SET inputs=? WHERE id=?", (json.dumps(inputs), row["id"]))
        else:
            _require(inputs == json.loads(row["inputs"]), 409, "Contributions changed.")
        for contribution in contributions.values():
            manifest.extend(contribution["manifest"])
    _require(not verify_manifest(db_home(db), manifest), 409, "Missing or changed input evidence.")


def record_attempt(db: sqlite3.Connection, principal: Principal, command: dict) -> str:
    action, target, data = command["action"], command["target"], command["payload"]
    request_id = command["request_id"]
    check(db, principal, action, target)
    commission = db.execute("SELECT status FROM commission WHERE id=?", (target,)).fetchone()
    _require(commission, 404, "Commission unavailable.")
    status = commission["status"]
    if action.startswith("dispatch."):
        return _dispatch_control(db, command, status)
    task = data.get("task")
    _require(_text(task) and db.execute("SELECT 1 FROM task WHERE commission_id=? AND id=?", (target, task)).fetchone())
    now = datetime.now(timezone.utc)
    observed = _time(data["observed_at"]) if "observed_at" in data else now
    _require(observed <= now)
    observed = observed.isoformat()
    next_check = _time(data.get("next_check")).isoformat()
    event = action.removeprefix("attempt.")
    frozen = status in CLOSED or bool(stop_info(db)["stop"])
    if event == "intent":
        _require(not frozen, 409, "Dispatch unavailable.")
        _intent(db, principal, command, observed, next_check)
        db.execute("INSERT INTO attempt_event VALUES (?,?,?,?,0)", (request_id, request_id, "operator", observed))
        return PENDING

    row = _owned(db, principal, target, data.get("attempt"), recovery=event == "reconcile")
    _require(row["task"] == task)
    extras = {"dispatch": {"path"}, "return": {"handoff"}, "review": {"review"}}
    _require(set(data) <= {"task", "attempt", "evidence", "observed_at", "next_check"} | extras.get(event, set()))
    allowed, state = TRANSITIONS[event]
    # Check the exact parent too, including attempts created before cascading stops.
    orphan = task != "chief" and not db.execute(
        """SELECT 1 FROM attempt WHERE commission_id=? AND id=? AND task='chief'
           AND current=1 AND interrupted=0 AND state='working'""", (target, row["parent_attempt"])
    ).fetchone()
    held = frozen or row["interrupted"] or not row["current"] or orphan
    late = event == "return" and (held or row["state"] in {"returned", "received", "reviewed", "blocked"})
    if event == "reconcile" and row["state"] in {"returned", "received"}:
        _require(row["interrupted"] or orphan, 409, "Stop dispatch before retiring an unreviewed handoff.")
    if not late:
        _require(row["current"] and row["state"] in allowed and (not held or event == "reconcile"),
                 409, "Attempt cannot advance. Check interruption and previous receipts.")
        _require(observed >= row["observed_at"], 409, "Observation precedes previous receipt.")
    acting = db.execute("SELECT resident FROM task WHERE commission_id=? AND id=?", (target, task)).fetchone()[0]
    if event == "dispatch":
        path = data.get("path")
        _require(_text(path) and re.fullmatch(r"/root(?:/[A-Za-z0-9_-]+)+", path))
        used = db.execute("""SELECT 1 FROM attempt WHERE commission_id=? AND session=? AND path=? AND task!=?""",
                          (target, row["session"], path, task)).fetchone()
        _require(not used, 409, "Worker already credited to a different role.")
        db.execute("UPDATE attempt SET path=? WHERE id=?", (path, row["id"]))
        acting = "operator"
    elif event == "return":
        _handoff(data)
    elif event == "review":
        _require(_text(data.get("review")))
        acting = "chief" if task != "chief" else "operator"
    elif event in {"receipt", "reconcile", "block"}:
        acting = "operator"
    db.execute("INSERT INTO attempt_event VALUES (?,?,?,?,?)", (request_id, row["id"], acting, observed, late))
    names = _attach(db, row["id"], request_id, data.get("evidence"), principal.device)
    if event == "return":
        linked = data["handoff"].get("linked_media", [])
        _require(isinstance(linked, list) and all(_text(name) and name in names for name in linked),
                 422, "Attach each declared linked file.")
    if late:
        return status
    if event in {"return", "receipt", "review"}:
        _verify_inputs(db, row, event)
    if event == "return":
        db.execute("""UPDATE attempt SET revision=(SELECT COALESCE(MAX(revision),0)+1 FROM attempt
                      WHERE commission_id=? AND task=?) WHERE id=?""", (target, task, row["id"]))
    if task == "chief" and event in {"decline", "reconcile", "block"}:
        db.execute("""UPDATE attempt SET interrupted=1 WHERE parent_attempt=?
                      AND current=1 AND state!='reviewed'""", (row["id"],))
    current = event not in {"decline", "reconcile"}
    db.execute("UPDATE attempt SET state=?,observed_at=?,next_check=?,current=? WHERE id=?",
               (state, observed, next_check, current, row["id"]))
    if status in CLOSED:
        return status
    return state if task == "chief" else "working"


def attempts_for(db, target):
    result = []
    now = datetime.now(timezone.utc)
    residents = dict(db.execute("SELECT id,resident FROM task WHERE commission_id=?", (target,)))
    for row in db.execute("SELECT * FROM attempt WHERE commission_id=? ORDER BY rowid", (target,)):
        events = list(_events(db, row["id"]))
        active = row["current"] and row["state"] in ACTIVE
        needs_interruption = bool(row["current"] and row["interrupted"])
        status = "stop requested" if needs_interruption else row["state"]
        if active and _time(row["next_check"]) < now:
            status = "unknown"
        expiry = next((e["payload"]["handoff"].get("expires_at") for e in events
                       if not e["late"] and e["action"] == "attempt.return"), None)
        result.append(dict(row, current=bool(row["current"]), interrupted=bool(row["interrupted"]),
                           status=status, source="Operator-reported", resident=residents[row["task"]],
                           late=any(e["late"] for e in events), events=events,
                           deployed=bool(active and row["path"]), needs_interruption=needs_interruption,
                           freshness="stale" if expiry and _time(expiry) < now else None))
    return result


def agents(db, principal, commission):
    db.execute("BEGIN")
    scope = scope_for(db, principal)
    if commission:
        check(db, principal, "read", commission)
    attempts, queued = [], []
    for row in db.execute("SELECT id,status FROM commission WHERE (? IS NULL OR id=?)", (commission, commission)):
        target = row["id"]
        if scope is not None and target not in scope:
            continue
        rows = attempts_for(db, target)
        attempts.extend(rows)
        if row["status"] not in CLOSED:
            reserved = {a["task"] for a in rows if a["current"]}
            tasks = db.execute("SELECT * FROM task WHERE commission_id=? ORDER BY rowid", (target,))
            queued.extend(dict(t) for t in tasks if t["id"] not in reserved)
    return {**stop_info(db), "attempts": attempts, "queued": queued, "count": sum(a["deployed"] for a in attempts),
            "capacity": {"available": None, "source": "Manual operator", "editors": sorted({
                a["editor"] for a in attempts if a["editor"] and a["current"] and a["state"] in ACTIVE
            })}}
