"""Local Owner pairing, browser sessions and authorization."""

import hashlib
import json
import re
import sqlite3
import secrets
import sys
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException, Request

from .db import connect, home_lock, migrate, record_audit
from .remote import private_origin


COOKIE = "tus_session"
PAIR_SECONDS = 300
SESSION_SECONDS = 30 * 24 * 60 * 60
OWNER = "local-owner"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@dataclass(frozen=True)
class Principal:
    actor: str
    role: str
    device: str
    version: int = 0
    credential: str | None = None


class RecoveryRequired(ValueError):
    pass


def _now() -> float:
    return time.time()


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _token() -> str:
    return secrets.token_urlsafe(32)


@contextmanager
def access_db(home: Path):
    with closing(connect(home)) as db:
        migrate(db)
        with db:
            yield db


def _reveal_recovery(secret: str) -> None:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError("Owner setup requires a local terminal to display the recovery secret.")
    try:
        print(f"Recovery secret (retain offline): {secret}", file=sys.stdout, flush=True)
    except (OSError, ValueError):
        raise ValueError("Could not display the recovery secret on the terminal.") from None


def recovery_proof(digest: str) -> str:
    return _digest("TUS offline restore " + digest)


def issue_pair(home: Path, *, recovery: str | None = None, old_host_isolated: bool = False) -> str:
    """Create a local pairing challenge and reveal recovery at first setup."""
    with home_lock(home):
        with access_db(home) as db:
            db.execute("BEGIN IMMEDIATE")
            owner = db.execute("SELECT recovery_digest FROM owner WHERE id = ?", (OWNER,)).fetchone()
            enrolled = db.execute("SELECT 1 FROM device LIMIT 1").fetchone() is not None
            proof, pending = db.execute("SELECT proof,pending FROM recovery_state").fetchone()
            if proof is not None:
                allowed = (old_host_isolated and recovery is not None
                           and secrets.compare_digest(proof, recovery_proof(_digest(recovery))))
            elif enrolled or pending:
                allowed = recovery is not None and secrets.compare_digest(owner["recovery_digest"], _digest(recovery))
            else:
                allowed = True
            recovery_secret = None
            if allowed:
                if proof is not None:
                    recovery_secret = _token()
                    db.execute("UPDATE owner SET recovery_digest=?", (_digest(recovery_secret),))
                    db.execute("UPDATE recovery_state SET proof=NULL")
                elif owner is None:
                    recovery_secret = _token()
                    db.execute("INSERT INTO owner(id,recovery_digest) VALUES (?, ?)", (OWNER, _digest(recovery_secret)))
                code = _token()
                db.execute("DELETE FROM pair_challenge")
                machine = "machine-" + secrets.token_hex(16)
                db.execute("INSERT INTO machine(id) VALUES (?)", (machine,))
                db.execute("""INSERT INTO pair_challenge(code_digest,expires_at,machine,ceiling)
                              VALUES (?,?,?,?)""", (_digest(code), _now() + PAIR_SECONDS, machine, '["*"]'))
            record_audit(
                db, "issue-pair", OWNER, "granted" if allowed else "denied",
                actor=OWNER if allowed else None,
                grant="local-terminal" if allowed else None,
            )
            if recovery_secret is not None:
                _reveal_recovery(recovery_secret)
        if not allowed:
            raise RecoveryRequired("Recovery proof is required to replace the enrolled browser.")
        return code


def _pair_digest(code: str, origin: str | None) -> str:
    return _digest(f"{origin} {code}" if origin else code)


def _session_digest(cookie: str, proof: str, origin: str | None = None) -> str:
    # Bind the host-wide cookie to a separate origin-scoped capability.
    prefix = f"tus private {origin}" if origin else "tus session"
    return _digest(f"{prefix} {cookie}.{proof}")


LIVE_ID = re.compile(r"C[1-9][0-9]{0,15}")
ADMIN = {"enroll", "device.set", "device.revoke", "machine.lost", "delegation.set", "appointment.set"}
SERVICE_ACTIONS = {"service.record", "service.check", "service.link"}
COMPUTE_OWNER = {"worker.enroll", "batch.authorize", "worker.pause", "worker.resume",
                 "worker.revoke", "batch.revoke", "job.cancel", "job.reconcile"}
WORKER_ACTIONS = {"job.claim", "job.start", "job.return", "job.block", "job.renew", "job.check", "job.pause"}
OWNER_ACTIONS = COMPUTE_OWNER | ADMIN | SERVICE_ACTIONS | {
    "management", "budget.set", "pitch.pass", "release.authorize", "read", "commission.create", "commission.revise",
    "dispatch.stop", "dispatch.resume", "decision.accept", "decision.return", "decision.defer", "decision.cancel",
}
OPERATOR_ACTIONS = {
    "pitch.submit", "oversight.report",
    "attempt.intent", "attempt.dispatch", "attempt.ack", "attempt.return", "attempt.receipt",
    "attempt.review", "attempt.decline", "attempt.block", "attempt.reconcile", "evidence.upload",
}


def _verifier(phrase: str, salt: bytes) -> bytes:
    return hashlib.scrypt(phrase.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=64 * 1024**2)


def set_passphrase(home: Path, recovery: str, passphrase: str) -> None:
    """Offline only. The recovery secret is never accepted by an HTTP endpoint."""
    if len(passphrase.strip()) < 12 or len(passphrase) > 512 or recovery == passphrase.strip():
        raise ValueError("Use a distinct passphrase of 12 to 512 characters.")
    with home_lock(home), access_db(home) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT recovery_digest FROM owner").fetchone()
        allowed = row is not None and secrets.compare_digest(row[0], _digest(recovery))
        if allowed:
            salt = secrets.token_bytes(16)
            db.execute("UPDATE owner SET salt=?, verifier=?, failures=0, retry_at=0",
                       (salt, _verifier(passphrase, salt)))
            db.execute("DELETE FROM pair_challenge WHERE issuer IS NOT NULL")
            db.execute("DELETE FROM confirmation")
        record_audit(db, "passphrase", OWNER, "granted" if allowed else "denied",
                     actor=OWNER if allowed else None, grant="local-recovery" if allowed else None)
    if not allowed:
        raise RecoveryRequired("Owner recovery proof required.")


def confirm_passphrase(db: sqlite3.Connection, principal: Principal, phrase: str) -> bool:
    """Call inside a write transaction. Commit failed attempts to keep the rate limit."""
    row = db.execute("SELECT * FROM owner").fetchone()
    if principal.role != "owner" or not row["verifier"] or row["retry_at"] > _now():
        return False
    if secrets.compare_digest(row["verifier"], _verifier(phrase, row["salt"])):
        db.execute("UPDATE owner SET failures=0, retry_at=0")
        return True
    db.execute("UPDATE owner SET failures=failures+1, retry_at=?",
               (_now() + min(60, 2 ** min(row["failures"], 6)),))
    return False


def enroll(home: Path, principal: Principal, body: dict) -> str:
    from .devices import MACHINE_ID, machine_available

    role, label, scope, phrase = (body.get(k) for k in ("role", "device", "scope", "passphrase"))

    machine = body.get("machine", "machine-" + secrets.token_hex(16))
    valid = (
        set(body) - {"machine"} == {"role", "device", "scope", "passphrase"}
        and isinstance(machine, str) and MACHINE_ID.fullmatch(machine)
        and role in ("owner", "operator", "companion") and isinstance(label, str) and 0 < len(label.strip()) <= 80
        and isinstance(scope, list) and len(scope) <= 100 and (role == "companion" or (role == "owner") == (scope == []))
        and all(isinstance(cid, str) and LIVE_ID.fullmatch(cid) for cid in scope)
        and isinstance(phrase, str) and len(phrase) <= 512
        and not re.search(r"[\ud800-\udfff]", label + phrase)
    )
    try:
        with access_db(home) as db:
            db.execute("BEGIN IMMEDIATE")
            check(db, principal, "enroll", "device")
            confirmed = valid and confirm_passphrase(db, principal, phrase)
            if confirmed:
                check(db, principal, "enroll", "device")
                db.execute("INSERT OR IGNORE INTO machine(id) VALUES (?)", (machine,))
                confirmed = machine_available(db, machine)
            if confirmed:
                code = _token()
                ceiling = '["read"]' if role == "companion" else '["*"]'
                db.execute("""INSERT INTO pair_challenge(code_digest,expires_at,issuer,role,label,scope,
                              machine,ceiling,issuer_version) SELECT ?,?,id,?,?,?,?,?,version FROM device WHERE id=?""",
                           (_pair_digest(code, private_origin(home)), _now()+PAIR_SECONDS, "owner" if role == "companion" else role,
                            label.strip(), json.dumps(scope), machine, ceiling, principal.device))
            record_audit(db, "enroll", "device", "granted" if confirmed else "denied",
                         actor=principal.actor, device=principal.device, grant="owner-proof" if confirmed else None)
    except HTTPException:
        with access_db(home) as db:
            record_audit(db, "enroll", "device", "denied", actor=principal.actor, device=principal.device)
        raise
    if not confirmed:
        raise HTTPException(403, "Owner confirmation and valid enrollment required.")
    return code


def redeem_pair(home: Path, code: str, *, origin: str | None = None) -> tuple[str, str, str]:
    """Only an offline recovery challenge replaces existing sessions."""
    with access_db(home) as db:
        db.execute("BEGIN IMMEDIATE")
        now = _now()
        row = db.execute("""SELECT c.* FROM pair_challenge c JOIN machine m ON c.machine=m.id
                            WHERE c.code_digest IN (?,?) AND c.expires_at>? AND m.lost_at IS NULL""",
                         (_pair_digest(code, origin), _pair_digest(code, origin or private_origin(home)), now)).fetchone()
        # Only an enrolled management device may issue a private challenge.
        if origin and row and row["issuer"] is None:
            row = None
        if row and row["issuer"]:
            issuer = Principal(OWNER, "owner", row["issuer"], row["issuer_version"])
            try:
                check(db, issuer, "enroll", "device")
            except HTTPException:
                row = None
        elif row and db.execute("""SELECT 1 FROM recovery_state,owner WHERE pending=1
                                   AND (proof IS NOT NULL OR verifier IS NULL)""").fetchone():
            row = None
        if row:
            session, proof, device = _token(), _token(), _token()
            if row["issuer"] is None:
                from .devices import revoke

                for old in db.execute("SELECT id FROM device WHERE revoked_at IS NULL").fetchall():
                    revoke(db, old["id"], now)
                db.execute("UPDATE device SET session_digest=lower(hex(randomblob(32)))")
                db.execute("DELETE FROM pair_challenge")
            else:
                db.execute("DELETE FROM pair_challenge WHERE code_digest=?", (row["code_digest"],))
            db.execute("""INSERT INTO device(id,owner_id,session_digest,expires_at,role,label,scope,machine,ceiling)
                          VALUES (?,?,?,?,?,?,?,?,?)""",
                       (device, OWNER, _session_digest(session, proof, origin), now + SESSION_SECONDS,
                        row["role"], row["label"], row["scope"], row["machine"], row["ceiling"]))
            record_audit(db, "pair", row["role"], "granted", actor=_actor(row), device=device, grant="pair-code")
            return session, proof, row["role"]
        record_audit(db, "pair", OWNER, "denied")
    raise HTTPException(403, "Pairing code is invalid or expired.")


def csrf_for(session: str) -> str:
    return _digest("tus csrf " + session)


ROLE_ACTIONS = {
    "owner": OWNER_ACTIONS,
    "operator": OPERATOR_ACTIONS | {"read"},
    "executive": {"read", "commission.coordinate", "budget.propose"},
    "division-head": {"read", "task.assign", "budget.allocate"},
    "department-head": {"read", "task.route", "handoff.receive"},
    "specialist": {"read", "proposal.submit", "work.return"},
    "reviewer": {"read", "review.record"},
    "observer": {"read"},
    "inspector-general": {"read", "oversight.report"},
}
MANAGEMENT = COMPUTE_OWNER | ADMIN | SERVICE_ACTIONS | {"management", "budget.set", "pitch.pass", "release.authorize"}
GLOBAL = MANAGEMENT | {"commission.create", "dispatch.stop", "dispatch.resume"}


def _actor(row) -> str:
    return {"owner": OWNER, "operator": "local-operator"}.get(row["role"], row["role"])


def permissions(db, principal):
    now = _now()
    row = db.execute("""SELECT d.*,m.lost_at FROM device d JOIN machine m ON d.machine=m.id
                        WHERE d.id=? AND d.expires_at>?""", (principal.device, now)).fetchone()
    if not row or (_actor(row), row["role"]) != (principal.actor, principal.role):
        raise HTTPException(401, "Session unavailable.")
    if row["revoked_at"] is not None or row["lost_at"] is not None or row["version"] != principal.version:
        raise HTTPException(403, "Session unavailable.")
    actions = ROLE_ACTIONS.get(principal.role, set()).copy()
    ceiling = json.loads(row["ceiling"])
    if ceiling != ["*"]:
        actions.intersection_update(ceiling)
        # Only unrestricted management may create another unrestricted client.
        if not OWNER_ACTIONS <= actions:
            actions.difference_update(MANAGEMENT)
    scope = json.loads(row["scope"])
    if principal.role == "owner" and not scope:
        scope = None
    else:
        actions.difference_update(GLOBAL)
    if principal.role == "operator" and not row["delegated"]:
        actions.discard("oversight.report")
    elif principal.role != "owner":
        grant = db.execute("""SELECT * FROM role_grant WHERE device=? AND role=? AND expires_at>?""",
                           (principal.device, principal.role, now)).fetchone()
        if not grant:
            raise HTTPException(403, "Delegation unavailable.")
        actions.intersection_update(json.loads(grant["actions"]))
        scope = sorted(set(scope).intersection(json.loads(grant["scope"])))
    if "read" not in actions or scope == []:
        raise HTTPException(403, "Access denied.")
    return actions, scope


def scope_for(db: sqlite3.Connection, principal: Principal) -> list[str] | None:
    return permissions(db, principal)[1]


def check(db: sqlite3.Connection, principal: Principal, action: str, target: str) -> None:
    from .devices import MACHINE_ID, DEVICE_ID

    if principal.role == "worker":
        host = db.execute("""SELECT 1 FROM compute_host h JOIN machine m ON m.id=h.machine
                             WHERE h.machine=? AND h.credential=? AND m.lost_at IS NULL""",
                          (principal.device, principal.credential)).fetchone()
        if host and principal.actor == principal.device and action in WORKER_ACTIONS and LIVE_ID.fullmatch(target):
            return
        raise HTTPException(403, "Worker access denied.")
    actions, scope = permissions(db, principal)
    if action not in actions:
        raise HTTPException(403, "Action denied.")
    if action == "read":
        if target in ("session", "desk", "receipt", "commands"):
            return
        if scope is None and target in ("directory", "evidence-preview", "CL01", "unknown-commission"):
            return
        if LIVE_ID.fullmatch(target) and (scope is None or target in scope):
            return
    elif action == "enroll" and target == "device":
        return
    elif action == "management" and target == "management":
        return
    elif action == "appointment.set" and re.fullmatch(r"resident-[a-z-]{1,36}", target):
        return
    elif action in {"device.revoke", "device.set", "delegation.set"} and DEVICE_ID.fullmatch(target) and target != principal.device:
        return
    elif action == "machine.lost" and MACHINE_ID.fullmatch(target):
        if not db.execute("SELECT 1 FROM device WHERE id=? AND machine=?", (principal.device, target)).fetchone():
            return
    elif action not in ADMIN and LIVE_ID.fullmatch(target):
        if scope is None or target in scope:
            return
    raise HTTPException(403, "Access denied.")


def require(request: Request, action: str, target: str) -> Principal:
    cookie = request.cookies.get(COOKIE, "")
    proofs = request.headers.getlist("X-TUS-Proof")
    proof = proofs[0] if len(proofs) == 1 else ""
    with access_db(request.app.state.home) as db:
        row = db.execute("SELECT id, role, version FROM device WHERE session_digest=?",
                         (_session_digest(cookie, proof, request.state.private_origin),)).fetchone()
        principal = Principal(_actor(row), row["role"], row["id"], row["version"]) if row else None
        csrf = request.headers.getlist("X-TUS-CSRF")
        status = 200
        try:
            if not principal:
                raise HTTPException(401)
            if request.method not in SAFE_METHODS and (
                len(csrf) != 1 or not secrets.compare_digest(csrf[0].encode(), csrf_for(cookie).encode())
            ):
                raise HTTPException(403)
            check(db, principal, action, target)
        except HTTPException as exc:
            status = exc.status_code
        record_audit(
            db, action, target, "granted" if status == 200 else "denied",
            actor=principal.actor if principal else None, device=principal.device if principal else None,
            grant=f"{principal.role}-{action}" if status == 200 else None,
        )
    if status != 200:
        raise HTTPException(status, "Access denied.")
    return principal
