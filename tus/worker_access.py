"""Service-only checks for supervised workers. TLS terminates at the private proxy."""

import json
import re
import sqlite3
from pathlib import Path

from fastapi import HTTPException

from . import access, impact
from .db import record_audit
from .devices import machine_available
from .remote import private_origin


def configured_origin(db):
    return private_origin(Path(db.execute("PRAGMA database_list").fetchone()["file"]).parent)


def authenticate(request):
    headers = request.headers.getlist("Authorization")
    match = len(headers) == 1 and re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})", headers[0])
    with access.access_db(request.app.state.home) as db:
        if match:
            digest = access._digest(match[1])
            row = db.execute("SELECT machine FROM compute_host WHERE credential=? AND origin IS ?",
                             (digest, request.state.private_origin)).fetchone()
            if row and machine_available(db, row[0]):
                return access.Principal(row[0], "worker", row[0], credential=digest)
        record_audit(db, "worker.auth", "worker", "denied")
    raise HTTPException(403, "Worker access denied.")


def eligible(db: sqlite3.Connection, host_id: str, task_id: str) -> bool:
    """Check execution under a reservation. The attempt ID identifies a task across grants."""
    from .batches import _active, _current

    row = db.execute("""SELECT a.*,g.manifest,g.revoked,g.commission_id FROM compute_attempt a
        JOIN compute_grant g ON a.grant_id=g.id
        WHERE a.id=? AND a.host=? AND a.reserved=1 AND a.state IN ('pending','running')
        AND NOT EXISTS (SELECT 1 FROM compute_exclusion e WHERE e.grant_id=g.id AND e.host=a.host)""",
        (task_id, host_id)).fetchone()
    if not row:
        return False
    grant = json.loads(row["manifest"])
    return bool(host_id in grant["hosts"] and
                _active(db, dict(target=row["commission_id"], version=grant["version"])) and
                _current(db, row, impact.utc_now()))
