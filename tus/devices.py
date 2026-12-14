"""Device administration and short-lived, command-specific Owner confirmation."""

import hashlib
import json
import re
import secrets
import sqlite3

from fastapi import HTTPException

from . import access
from .access import Principal, access_db, check, confirm_passphrase
from .db import record_audit


DEVICE_ID = re.compile(r"[A-Za-z0-9_-]{43}")
MACHINE_ID = re.compile(r"machine-[A-Za-z0-9_-]{1,32}")
DEVICE_ACTIONS = {"device.revoke", "machine.lost"}


CONFIRMED = access.COMPUTE_OWNER | DEVICE_ACTIONS | {"device.set", "delegation.set", "appointment.set", "budget.set", "release.authorize"}


def session_view(db: sqlite3.Connection, principal: Principal) -> dict:
    actions, scope = access.permissions(db, principal)
    return {"actor": principal.actor, "role": principal.role, "device": principal.device,
            "allowed_actions": sorted(actions), "scope": scope, "version": principal.version}


def inventory(db, principal):
    check(db, principal, "enroll", "device")
    rows = db.execute("""SELECT id,role,label,machine,scope,ceiling,version,expires_at,revoked_at
                         FROM device ORDER BY rowid""")
    grants = {g["device"]: dict(g, actions=json.loads(g["actions"]), scope=json.loads(g["scope"]))
              for g in db.execute("SELECT * FROM role_grant")}
    return {"devices": [dict(r, scope=json.loads(r["scope"]), ceiling=json.loads(r["ceiling"]),
                             grant=grants.get(r["id"])) for r in rows],
            "roles": {k: sorted(access.ROLE_ACTIONS[k]) for k in ("operator", "owner")},
            "machines": [dict(r) for r in db.execute("SELECT * FROM machine ORDER BY rowid")]}


def machine_available(db, machine):
    return bool(db.execute("SELECT 1 FROM machine WHERE id=? AND lost_at IS NULL", (machine,)).fetchone())


def invalidate(db, device):
    """Rescind outstanding authority when a device changes, even if later reinstated."""
    db.execute("DELETE FROM pair_challenge WHERE issuer=?", (device,))
    db.execute("UPDATE compute_host SET challenge=NULL WHERE issuer=? AND challenge IS NOT NULL", (device,))
    db.execute("DELETE FROM confirmation WHERE device=?", (device,))


def revoke(db, device, now):
    invalidate(db, device)
    db.execute("DELETE FROM role_grant WHERE device=?", (device,))
    db.execute("""UPDATE device SET revoked_at=?, version=version+1
                  WHERE id=? AND revoked_at IS NULL""", (now, device))
    db.execute("""UPDATE attempt SET interrupted=1 WHERE current=1 AND device=?
                  AND state IN ('dispatch pending','dispatched','working','blocked','returned','received')""", (device,))


def administer(db, principal, command):
    action, target, version = (command[k] for k in ("action", "target", "version"))
    if command["payload"]:
        raise HTTPException(422, "Expected empty payload.")
    now = access._now()
    if action == "machine.lost":
        updated = db.execute("""UPDATE machine SET lost_at=?, version=version+1
                                WHERE id=? AND version=? AND lost_at IS NULL""", (now, target, version))
        if not updated.rowcount:
            raise HTTPException(409, "Machine unavailable or changed.")
        from .leases import revoke_host
        if db.execute("SELECT 1 FROM compute_host WHERE machine=?", (target,)).fetchone():
            revoke_host(db, target)
        db.execute("DELETE FROM pair_challenge WHERE machine=?", (target,))
        for row in db.execute("SELECT id FROM device WHERE machine=?", (target,)).fetchall():
            revoke(db, row["id"], now)
        return "lost"
    if action != "device.revoke" or not db.execute(
        "SELECT 1 FROM device WHERE id=? AND version=? AND revoked_at IS NULL", (target, version)
    ).fetchone():
        raise HTTPException(409, "Device unavailable or changed.")
    revoke(db, target, now)
    return "revoked"


def command_digest(command):
    try:
        data = json.dumps(command, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except ValueError:
        raise HTTPException(422, "Invalid command.") from None
    return hashlib.sha256(data.encode()).hexdigest()


def confirm(home, principal, body):
    command, phrase = body.get("command"), body.get("passphrase")
    approved = False
    with access_db(home) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM confirmation WHERE device=?", (principal.device,))
        try:
            if (set(body) == {"command", "passphrase"} and isinstance(command, dict)
                    and set(command) == {"action", "target", "request_id", "payload", "version"}
                    and isinstance(command["action"], str) and command["action"] in CONFIRMED
                    and isinstance(command["target"], str) and isinstance(phrase, str) and len(phrase) <= 512
                    and not re.search(r"[\ud800-\udfff]", phrase)):
                check(db, principal, command["action"], command["target"])
                digest = command_digest(command)
                if confirm_passphrase(db, principal, phrase):
                    check(db, principal, command["action"], command["target"])
                    db.execute("""INSERT INTO confirmation SELECT id,version,?,? FROM device WHERE id=?""",
                               (digest, access._now() + 60, principal.device))
                    approved = True
        except HTTPException:
            pass
        record_audit(db, "confirm", "command", "granted" if approved else "denied",
                     actor=principal.actor, device=principal.device, grant="owner-proof" if approved else None)
    if not approved:
        raise HTTPException(403, "Owner confirmation denied.")
    return {"confirmed": True}


def consume(db, principal, digest):
    row = db.execute("""SELECT c.digest FROM confirmation c JOIN device d
                        ON c.device=d.id AND c.version=d.version WHERE d.id=? AND c.expires_at>?""",
                     (principal.device, access._now())).fetchone()
    db.execute("DELETE FROM confirmation WHERE device=?", (principal.device,))
    if not row or not secrets.compare_digest(row["digest"], digest):
        raise HTTPException(403, "Fresh Owner confirmation required.")
