"""Bind Owner verdicts to the reviewed work inside the command transaction."""

import json
import sqlite3
from datetime import datetime, timezone

from fastapi import HTTPException

from . import impact
from .access import Principal, check
from .attempts import CLOSED, _time, current_candidate, db_home, interrupt, retire
from .directory import SPECIALISTS
from .evidence import verify_manifest


def _forecast_blockers(work):
    """Trace declared forecasts through the specialist reviews pinned by this lead."""
    now = datetime.now(timezone.utc)
    checked, blockers = set(), []

    def visit(task, path):
        if task in path:
            blockers.append(f"{task} has circular forecast dependencies.")
            return
        if task in checked:
            return
        checked.add(task)
        handoff = work[task].get("handoff", {})
        expiry = handoff.get("expires_at")
        if expiry and _time(expiry) <= now:
            blockers.append(f"{task} evidence has expired. Withdraw the forecast or refresh the evidence.")
        sources = handoff.get("dependencies")
        if not (isinstance(sources, list)
                and all(isinstance(key, str) and key in SPECIALISTS and key in work for key in sources)
                and len(set(sources)) == len(sources)
                and (sources or not handoff.get("forecast"))):
            blockers.append(f"{task} must identify valid specialist sources for the forecast.")
            return
        for source in sources:
            visit(source, path | {task})

    for task, item in work.items():
        if item.get("handoff", {}).get("forecast") is True:
            visit(task, set())
    return blockers


def assess(db, target, brief, state=None):
    candidate = current_candidate(db, target)
    if not candidate or "variant" not in candidate:
        return None

    blockers, advisories = [], []
    if state is None:
        state = impact.impact(db, target, impact.utc_now())
    if "digest" in state:
        candidate["impact_digest"] = state["digest"]
    if state.get("restricted"):
        blockers.append("Use a device with access to all required service evidence.")
    if state["blocked"]:
        blockers.append("Required service evidence or monitoring needs attention.")
    required = SPECIALISTS.keys()
    if "route" in brief:
        required = {brief["resident"]} if brief["route"] == "lead" else set()
    if candidate["contributions"].keys() != required:
        blockers.append("All assigned contributions require review.")
    work = {"chief": candidate, **candidate["contributions"]}
    blockers.extend(_forecast_blockers(work))
    home = db_home(db)
    for task, item in work.items():
        handoff = item.get("handoff")
        if not handoff or not item["complete"] or verify_manifest(home, item["manifest"]):
            blockers.append(f"{task} has missing or changed evidence or review.")
        if not handoff:
            continue
        for name in brief["required_checks"]:
            if handoff["checks"].get(name) is not True:
                blockers.append(f"{task} has not passed {name}.")
        if type(handoff.get("forecast", False)) is not bool:
            blockers.append(f"{task} must declare a forecast as true or false.")
        for kind in ("gaps", "dissent"):
            notes = handoff.get(kind, [])
            if not isinstance(notes, list) or not all(isinstance(n, str) and n.strip() for n in notes):
                blockers.append(f"{task} must document {kind}.")
                continue
            for number, text in enumerate(notes, 1):
                advisories.append({"id": f"{task}.{kind}.{number}", "task": task, "kind": kind, "text": text})
    return dict(candidate, purpose=brief["purpose"], advisories=advisories, blockers=blockers)


def decisions_for(db, target):
    rows = db.execute("""SELECT request_id,actor,device,at,action,status,version,payload,candidate
                         FROM decision JOIN receipt USING(request_id) JOIN history USING(request_id)
                         WHERE target=? ORDER BY version""", (target,))
    return [dict(row, payload=json.loads(row["payload"]),
                 candidate=json.loads(row["candidate"]) if row["candidate"] else None) for row in rows]


def _accept(candidate, acknowledged):
    if candidate["blockers"]:
        raise HTTPException(409, candidate["blockers"][0])
    expected = {note["id"] for note in candidate["advisories"]}
    if not (isinstance(acknowledged, list) and len(acknowledged) == len(expected)
            and all(isinstance(key, str) for key in acknowledged) and set(acknowledged) == expected):
        raise HTTPException(409, "Acknowledge all current gaps and dissent.")


def decide(db: sqlite3.Connection, principal: Principal, command: dict) -> str:
    target, action, data = command["target"], command["action"], command["payload"]
    check(db, principal, action, target)
    row = db.execute("SELECT brief,status FROM commission WHERE id=?", (target,)).fetchone()
    if not row or row["status"] in CLOSED:
        raise HTTPException(409, "An open commission is required.")
    state = impact.impact(db, target, impact.utc_now())
    if action == "decision.accept":
        for source in state["sources"]:
            check(db, principal, "read", source["source"])
    candidate = assess(db, target, json.loads(row["brief"]), state)
    if candidate:
        keys = {"revision", "variant", "purpose"}
        if type(data.get("revision")) is not int or any(data.get(k) != candidate[k] for k in keys):
            raise HTTPException(409, "Confirm the current reviewed revision, variant and purpose.")
        if action == "decision.accept" and "impact_digest" in candidate:
            if data.get("impact_digest") != candidate["impact_digest"]:
                raise HTTPException(409, "Review the latest service evidence before approval.")
            keys.add("impact_digest")
        extra = {"decision.return": {"change"}, "decision.accept": {"acknowledged"}}
        if set(data) - keys - extra.get(action, set()):
            raise HTTPException(422, "Unexpected decision fields.")
    elif action != "decision.cancel" or data:
        raise HTTPException(409, "Current review required.")

    if action == "decision.accept":
        _accept(candidate, data.get("acknowledged"))
        status = "accepted"
    elif action == "decision.return":
        change = data.get("change")
        if not isinstance(change, str) or not change.strip() or len(change) > 4096:
            raise HTTPException(422, "Describe the requested change.")
        retire(db, target)
        status = "returned"
    elif action == "decision.cancel":
        interrupt(db, target)
        status = "cancelled"
    elif action == "decision.defer":
        status = "deferred"
    else:
        raise HTTPException(403, "Unsupported decision.")

    db.execute("INSERT INTO decision(request_id,candidate) VALUES (?,?)",
               (command["request_id"], json.dumps(candidate) if candidate else None))
    return status
