"""Local Owner pairing, browser sessions and authorization."""

import hashlib
import secrets
import sys
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException, Request

from .db import connect, home_lock, migrate, record_audit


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


def issue_pair(home: Path, *, recovery: str | None = None) -> str:
    """Create a local pairing challenge and reveal recovery at first setup."""
    with home_lock(home):
        with access_db(home) as db:
            db.execute("BEGIN IMMEDIATE")
            owner = db.execute("SELECT recovery_digest FROM owner WHERE id = ?", (OWNER,)).fetchone()
            enrolled = db.execute("SELECT 1 FROM device LIMIT 1").fetchone() is not None
            allowed = not enrolled or (
                recovery is not None
                and secrets.compare_digest(owner["recovery_digest"], _digest(recovery))
            )
            recovery_secret = None
            if allowed:
                if owner is None:
                    recovery_secret = _token()
                    db.execute("INSERT INTO owner VALUES (?, ?)", (OWNER, _digest(recovery_secret)))
                code = _token()
                db.execute("DELETE FROM pair_challenge")
                db.execute(
                    "INSERT INTO pair_challenge VALUES (?, ?)",
                    (_digest(code), _now() + PAIR_SECONDS),
                )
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


def _session_digest(cookie: str, proof: str) -> str:
    # Bind the host-wide cookie to a separate origin-scoped capability.
    return _digest(f"tus session {cookie}.{proof}")


def redeem_pair(home: Path, code: str) -> tuple[str, str]:
    """Consume a challenge and revoke the previous device in one commit."""
    with access_db(home) as db:
        db.execute("BEGIN IMMEDIATE")
        now = _now()
        consumed = db.execute(
            "DELETE FROM pair_challenge WHERE code_digest = ? AND expires_at > ?",
            (_digest(code), now),
        ).rowcount
        if consumed:
            session, proof = _token(), _token()
            device = _token()
            db.execute("UPDATE device SET revoked_at = ? WHERE revoked_at IS NULL", (now,))
            db.execute(
                "INSERT INTO device (id, owner_id, session_digest, expires_at) VALUES (?, ?, ?, ?)",
                (device, OWNER, _session_digest(session, proof), now + SESSION_SECONDS),
            )
            record_audit(db, "pair", OWNER, "granted", actor=OWNER, device=device, grant="pair-code")
            return session, proof
        record_audit(db, "pair", OWNER, "denied")
    raise HTTPException(status_code=403, detail="Pairing code is invalid or expired.")


def csrf_for(session: str) -> str:
    return _digest("tus csrf " + session)


def require(request: Request, action: str, target: str) -> Principal:
    cookie = request.cookies.get(COOKIE, "")
    proofs = request.headers.getlist("X-TUS-Proof")
    proof = proofs[0] if len(proofs) == 1 else ""
    with access_db(request.app.state.home) as db:
        row = db.execute(
            """SELECT id, owner_id FROM device
               WHERE session_digest = ? AND revoked_at IS NULL AND expires_at > ?""",
            (_session_digest(cookie, proof), _now()),
        ).fetchone()
        principal = Principal(row["owner_id"], "owner", row["id"]) if row else None
        needs_csrf = request.method not in SAFE_METHODS
        csrf = request.headers.getlist("X-TUS-CSRF")
        csrf_ok = len(csrf) == 1 and secrets.compare_digest(
            csrf[0].encode("utf-8"), csrf_for(cookie).encode("ascii"),
        )
        if principal is None:
            status = 401
        elif action != "read":
            status = 403
        elif needs_csrf and not csrf_ok:
            status = 403
        else:
            status = 200
        record_audit(
            db, action, target, "granted" if status == 200 else "denied",
            actor=principal.actor if principal else None,
            device=principal.device if principal else None,
            grant="owner-read" if status == 200 else None,
        )
    if status != 200:
        raise HTTPException(status_code=status, detail="Access denied.")
    return principal
