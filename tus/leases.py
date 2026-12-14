"""Transactional interruption, heartbeat visibility and Owner accounting."""

import json
import re
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import HTTPException

from . import evidence as storage

HEARTBEAT = 5
LEASE = 15
CLOCK_TOLERANCE = timedelta(milliseconds=750)


def expiry(now: datetime, deadline: datetime, shift_end: datetime) -> datetime:
    return min(now + timedelta(seconds=LEASE), deadline, shift_end)


def limit(now, grant):
    tomorrow = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    return expiry(now, datetime.fromisoformat(grant["deadline"]), tomorrow)


def visible(state, now, contact, end):
    if state in ("pending", "running", "stop requested"):
        # One second of scheduling tolerance, never beyond the absolute end.
        if (not contact or now >= datetime.fromisoformat(end)
                or not 0 <= (now - datetime.fromisoformat(contact)).total_seconds() <= HEARTBEAT + 1):
            return "unknown"
    return state


def stop(db, *, commission=None, grant=None, host=None, attempt=None):
    return db.execute("""UPDATE compute_attempt SET state='stop requested'
        WHERE reserved=1 AND state IN ('pending','running','stop requested')
        AND (:host IS NULL OR host=:host) AND (:attempt IS NULL OR id=:attempt)
        AND (:grant IS NULL OR grant_id=:grant)
        AND grant_id IN (SELECT id FROM compute_grant WHERE :commission IS NULL OR commission_id=:commission)""",
        dict(commission=commission, grant=grant, host=host, attempt=attempt)).rowcount


def revoke_host(db, host):
    stop(db, host=host)
    # Re-pairing grants a new identity. Old grants never transfer to it.
    db.execute("""INSERT OR IGNORE INTO compute_exclusion(grant_id,host)
                  SELECT id,? FROM compute_grant WHERE revoked=0""", (host,))
    db.execute("UPDATE compute_host SET credential=NULL,challenge=NULL WHERE machine=?", (host,))


def valid_usage(usage):
    return (isinstance(usage, dict) and set(usage) == {"cpu_ns", "memory_bytes", "paid_calls", "cost"}
            and all(type(v) is int and 0 <= v < 2**63 for v in usage.values())
            and usage["paid_calls"] == usage["cost"] == 0)


def reconcile(db: sqlite3.Connection, attempt_id: str, evidence: dict) -> str:
    """Owner attests to a checked local process record. Unknown usage stays reserved."""
    row = db.execute("SELECT * FROM compute_attempt WHERE id=? AND reserved=1", (attempt_id,)).fetchone()
    invalid = HTTPException(409, "Check termination, file hashes and measured usage before releasing capacity.")
    if (not row or row["state"] not in ("held", "stop requested")
            or not isinstance(evidence, dict) or set(evidence) - {"local_files"} != {"terminated", "process", "files", "usage"}
            or evidence["terminated"] is not True or not isinstance(evidence["process"], str)
            or not 1 <= len(evidence["process"].strip()) <= 4096 or not valid_usage(evidence["usage"])):
        raise invalid
    item = db.execute("SELECT * FROM compute_output WHERE attempt=?", (attempt_id,)).fetchone()
    files = []
    if item:
        files.append(item["sha256"])
        home = Path(db.execute("PRAGMA database_list").fetchone()["file"]).parent
        if (json.loads(item["usage"]) != evidence["usage"]
                or storage.verify_manifest(home / "jobs", [dict(item)])):
            raise invalid
    # The fixed operation can leave at most one undelivered clip. A local
    # attestation never substitutes for verification of an existing upload.
    local = evidence.get("local_files", [])
    if (evidence["files"] != files or not isinstance(local, list)
            or len(local) > 1 or (item and local)
            or any(not isinstance(value, str) or not re.fullmatch("[a-f0-9]{64}", value) for value in local)):
        raise invalid
    db.execute("UPDATE compute_attempt SET reserved=0,state='reconciled' WHERE id=?", (attempt_id,))
    return "reconciled"
