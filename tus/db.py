"""Private local SQLite state and setup coordination."""

import fcntl
import os
import sqlite3
import stat
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


DEFAULT_HOME = Path.home() / "Library" / "Application Support" / "TUS"
SYNC_DIRECTORIES = {"cloudstorage", "mobile documents", "dropbox", "google drive", "onedrive"}

MIGRATIONS = (
    (
        """CREATE TABLE owner (
            id TEXT PRIMARY KEY CHECK (id = 'local-owner'),
            recovery_digest TEXT NOT NULL
        )""",
        """CREATE TABLE pair_challenge (
            code_digest TEXT PRIMARY KEY,
            expires_at REAL NOT NULL
        )""",
        """CREATE TABLE device (
            id TEXT PRIMARY KEY,
            owner_id TEXT NOT NULL REFERENCES owner(id),
            session_digest TEXT NOT NULL UNIQUE,
            expires_at REAL NOT NULL,
            revoked_at REAL
        )""",
        """CREATE TABLE audit (
            id INTEGER PRIMARY KEY,
            at TEXT NOT NULL,
            actor TEXT,
            device TEXT,
            action TEXT NOT NULL,
            target TEXT NOT NULL,
            revision TEXT,
            request_id TEXT NOT NULL,
            grant_name TEXT,
            outcome TEXT NOT NULL CHECK (outcome IN ('granted', 'denied'))
        )""",
    ),
    (
        """CREATE TABLE cl01_revision (
            source_id TEXT NOT NULL,
            revision TEXT NOT NULL,
            snapshot TEXT NOT NULL,
            PRIMARY KEY (source_id, revision)
        )""",
        """CREATE TABLE cl01_asset (
            source_id TEXT NOT NULL,
            revision TEXT NOT NULL,
            asset_id TEXT NOT NULL,
            source TEXT NOT NULL,
            logical_path TEXT NOT NULL,
            size INTEGER NOT NULL,
            sha256 TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            provenance TEXT NOT NULL,
            kind TEXT NOT NULL,
            PRIMARY KEY (source_id, revision, asset_id),
            FOREIGN KEY (source_id, revision) REFERENCES cl01_revision(source_id, revision)
        )""",
        """CREATE TABLE cl01_worker (
            source_id TEXT NOT NULL,
            revision TEXT NOT NULL,
            credit_id TEXT NOT NULL,
            worker_path TEXT NOT NULL,
            PRIMARY KEY (source_id, revision, credit_id),
            FOREIGN KEY (source_id, revision) REFERENCES cl01_revision(source_id, revision)
        )""",
    ),
    (
        "ALTER TABLE owner ADD COLUMN salt BLOB",
        "ALTER TABLE owner ADD COLUMN verifier BLOB",
        "ALTER TABLE owner ADD COLUMN failures INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE owner ADD COLUMN retry_at REAL NOT NULL DEFAULT 0",
        "ALTER TABLE device ADD COLUMN role TEXT NOT NULL DEFAULT 'owner'",
        "ALTER TABLE device ADD COLUMN label TEXT NOT NULL DEFAULT 'local'",
        "ALTER TABLE device ADD COLUMN scope TEXT NOT NULL DEFAULT '[]'",
        "ALTER TABLE pair_challenge ADD COLUMN issuer TEXT REFERENCES device(id)",
        "ALTER TABLE pair_challenge ADD COLUMN role TEXT NOT NULL DEFAULT 'owner'",
        "ALTER TABLE pair_challenge ADD COLUMN label TEXT NOT NULL DEFAULT 'local'",
        "ALTER TABLE pair_challenge ADD COLUMN scope TEXT NOT NULL DEFAULT '[]'",
        """CREATE TABLE cl01_mismatch (
            asset_id TEXT NOT NULL, source TEXT NOT NULL, PRIMARY KEY(asset_id, source)
        )""",
        "CREATE TABLE project (id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL)",
        """CREATE TABLE commission (
            id TEXT PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES project(id),
            brief TEXT NOT NULL, version INTEGER NOT NULL, status TEXT NOT NULL
        )""",
        """CREATE TABLE task (
            commission_id TEXT NOT NULL REFERENCES commission(id), id TEXT NOT NULL,
            resident TEXT NOT NULL, parent_id TEXT, deliverable TEXT NOT NULL,
            PRIMARY KEY(commission_id, id),
            FOREIGN KEY(commission_id, parent_id) REFERENCES task(commission_id, id)
        )""",
        """CREATE TABLE receipt (
            request_id TEXT PRIMARY KEY, actor TEXT NOT NULL, device TEXT NOT NULL REFERENCES device(id),
            digest TEXT NOT NULL, target TEXT NOT NULL, version INTEGER NOT NULL,
            action TEXT NOT NULL, status TEXT NOT NULL, UNIQUE(target, version)
        )""",
        """CREATE TABLE history (
            request_id TEXT PRIMARY KEY REFERENCES receipt(request_id), at TEXT NOT NULL,
            payload TEXT NOT NULL
        )""",
    ),
    (
        "CREATE TABLE dispatch_control (id INTEGER PRIMARY KEY CHECK(id=1), stop_id TEXT)",
        "INSERT INTO dispatch_control(id) VALUES (1)",
        """CREATE TABLE attempt (
            id TEXT PRIMARY KEY, commission_id TEXT NOT NULL, task TEXT NOT NULL,
            parent_attempt TEXT REFERENCES attempt(id), number INTEGER NOT NULL,
            reporter TEXT NOT NULL, device TEXT NOT NULL REFERENCES device(id),
            session TEXT NOT NULL, path TEXT, editor TEXT, recipient TEXT NOT NULL,
            observed_at TEXT NOT NULL, next_check TEXT NOT NULL,
            state TEXT NOT NULL, current INTEGER NOT NULL DEFAULT 1,
            interrupted INTEGER NOT NULL DEFAULT 0, revision INTEGER, inputs TEXT,
            FOREIGN KEY(commission_id,task) REFERENCES task(commission_id,id),
            UNIQUE(commission_id,task,number)
        )""",
        "CREATE UNIQUE INDEX active_task ON attempt(commission_id,task) WHERE current=1",
        """CREATE UNIQUE INDEX editor_lock ON attempt(editor)
           WHERE current=1 AND state NOT IN ('returned','received','reviewed')""",
        """CREATE TABLE attempt_event (
            request_id TEXT PRIMARY KEY REFERENCES receipt(request_id) DEFERRABLE INITIALLY DEFERRED,
            attempt TEXT NOT NULL REFERENCES attempt(id), acting TEXT NOT NULL,
            observed_at TEXT NOT NULL, late INTEGER NOT NULL
        )""",
        """CREATE TABLE evidence (
            id TEXT PRIMARY KEY, attempt TEXT NOT NULL REFERENCES attempt(id),
            device TEXT NOT NULL REFERENCES device(id),
            name TEXT NOT NULL, size INTEGER NOT NULL, sha256 TEXT NOT NULL,
            request_id TEXT REFERENCES attempt_event(request_id)
        )""",
        "CREATE INDEX attempt_events ON attempt_event(attempt)",
        "CREATE INDEX evidence_lookup ON evidence(request_id)",
    ),
    (
        """CREATE TABLE decision (
            request_id TEXT PRIMARY KEY REFERENCES receipt(request_id) DEFERRABLE INITIALLY DEFERRED,
            candidate TEXT
        )""",
    ),
    (
        """CREATE TABLE recovery_state (
            id INTEGER PRIMARY KEY CHECK(id=1), last_verified_backup TEXT,
            pending INTEGER NOT NULL DEFAULT 0, proof TEXT
        )""",
        "INSERT INTO recovery_state(id) VALUES (1)",
    ),
    (
        "CREATE TABLE machine (id TEXT PRIMARY KEY, lost_at REAL, version INTEGER NOT NULL DEFAULT 0)",
        "ALTER TABLE device ADD COLUMN machine TEXT REFERENCES machine(id)",
        "ALTER TABLE device ADD COLUMN version INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE device ADD COLUMN ceiling TEXT NOT NULL DEFAULT '[]'",
        "INSERT INTO machine(id) SELECT 'machine-' || substr(id,1,32) FROM device",
        "UPDATE device SET machine='machine-' || substr(id,1,32), ceiling='[\"*\"]'",
        "DELETE FROM pair_challenge",
        "ALTER TABLE pair_challenge ADD COLUMN machine TEXT REFERENCES machine(id)",
        "ALTER TABLE pair_challenge ADD COLUMN ceiling TEXT NOT NULL DEFAULT '[]'",
        "ALTER TABLE pair_challenge ADD COLUMN issuer_version INTEGER",
        """CREATE TABLE confirmation (
            device TEXT PRIMARY KEY REFERENCES device(id), version INTEGER NOT NULL,
            digest TEXT NOT NULL, expires_at REAL NOT NULL
        )""",
        """CREATE TABLE role_grant (
            device TEXT PRIMARY KEY REFERENCES device(id), role TEXT NOT NULL,
            actions TEXT NOT NULL, scope TEXT NOT NULL, expires_at REAL NOT NULL
        )""",
    ),
    (
        "ALTER TABLE device ADD COLUMN delegated INTEGER NOT NULL DEFAULT 0",
        """CREATE TABLE appointment (
            id TEXT PRIMARY KEY, division TEXT, version INTEGER NOT NULL
        )""",
        """CREATE TABLE budget (
            commission_id TEXT PRIMARY KEY REFERENCES commission(id),
            ceiling INTEGER NOT NULL CHECK(ceiling>=0), estimate INTEGER,
            committed INTEGER NOT NULL DEFAULT 0, actual INTEGER
        )""",
        "INSERT INTO budget(commission_id,ceiling) SELECT id,0 FROM commission",
        """CREATE TABLE pitch (
            id TEXT PRIMARY KEY REFERENCES receipt(request_id) DEFERRABLE INITIALLY DEFERRED,
            source TEXT NOT NULL REFERENCES commission(id), state TEXT NOT NULL,
            commission_id TEXT UNIQUE REFERENCES commission(id)
        )""",
    ),
    ("""CREATE INDEX service_events ON receipt(target,version)
        WHERE action IN ('service.record','service.check','service.link')""",),
    (
        """CREATE TABLE compute_host (
            machine TEXT PRIMARY KEY REFERENCES machine(id), profile TEXT NOT NULL,
            issuer TEXT NOT NULL REFERENCES device(id), issuer_version INTEGER NOT NULL,
            challenge TEXT UNIQUE, expires TEXT NOT NULL, credential TEXT UNIQUE,
            last_contact TEXT, paused INTEGER NOT NULL DEFAULT 0
        )""",
        """CREATE TABLE compute_receipt (
            request_id TEXT PRIMARY KEY, actor TEXT NOT NULL, device TEXT NOT NULL,
            digest TEXT NOT NULL, target TEXT NOT NULL REFERENCES commission(id),
            action TEXT NOT NULL, at TEXT NOT NULL, payload TEXT NOT NULL, result TEXT NOT NULL
        )""",
        """CREATE TABLE compute_grant (
            id TEXT PRIMARY KEY REFERENCES compute_receipt(request_id) DEFERRABLE INITIALLY DEFERRED,
            commission_id TEXT NOT NULL REFERENCES commission(id), manifest TEXT NOT NULL,
            revoked INTEGER NOT NULL DEFAULT 0
        )""",
        """CREATE UNIQUE INDEX current_grant ON compute_grant(commission_id) WHERE revoked=0""",
        """CREATE TABLE compute_attempt (
            id TEXT PRIMARY KEY, grant_id TEXT NOT NULL REFERENCES compute_grant(id),
            task_id INTEGER NOT NULL CHECK(task_id BETWEEN 1 AND 12),
            host TEXT NOT NULL REFERENCES compute_host(machine), number INTEGER NOT NULL CHECK(number=1),
            state TEXT NOT NULL, claimed_at TEXT NOT NULL, lease_expiry TEXT NOT NULL,
            reserved_cpu INTEGER NOT NULL, reserved_bytes INTEGER NOT NULL,
            reserved_cost INTEGER NOT NULL CHECK(reserved_cost=0),
            reserved INTEGER NOT NULL DEFAULT 1, UNIQUE(grant_id,task_id)
        )""",
        "CREATE UNIQUE INDEX compute_slot ON compute_attempt(host) WHERE reserved=1",
    ),
    (
        "ALTER TABLE compute_attempt ADD COLUMN started_at TEXT",
        """CREATE TABLE compute_output (
            attempt TEXT PRIMARY KEY REFERENCES compute_attempt(id),
            request_id TEXT UNIQUE NOT NULL REFERENCES compute_receipt(request_id) DEFERRABLE INITIALLY DEFERRED,
            id TEXT UNIQUE NOT NULL, name TEXT NOT NULL, size INTEGER NOT NULL, sha256 TEXT NOT NULL,
            usage TEXT NOT NULL, reason TEXT
        )""",
    ),
    ("""CREATE TABLE compute_exclusion (
        grant_id TEXT REFERENCES compute_grant(id), host TEXT REFERENCES compute_host(machine),
        PRIMARY KEY(grant_id,host)
    )""",),
    ("ALTER TABLE compute_host ADD COLUMN origin TEXT",),
)


def _system_path(path: Path) -> Path:
    if sys.platform == "darwin":
        for name in ("tmp", "var"):
            alias = Path("/") / name
            canonical = Path("/private") / name
            if path.is_relative_to(alias) and alias.resolve() == canonical:
                return canonical / path.relative_to(alias)
    return path


def _allowed_temp(path: Path) -> bool:
    # macOS mktemp and pytest use either /private/tmp or the user's
    # Darwin temporary directory under /private/var/folders/<a>/<b>/T.
    roots = [Path("/private/tmp")] if sys.platform == "darwin" else [Path("/tmp")]
    parts = path.parts
    if parts[:4] == ("/", "private", "var", "folders") and len(parts) > 7 and parts[6] == "T":
        roots.append(Path(*parts[:7]))
    return any(path != root and path.is_relative_to(root) for root in roots)


def validate_home(home: Path) -> Path:
    requested = _system_path(home.expanduser().absolute())
    resolved = requested.resolve()
    if requested != resolved:
        raise ValueError("TUS home must use its real path without aliases.")
    if any(part.casefold() in SYNC_DIRECTORIES for part in resolved.parts):
        raise ValueError("TUS home must be outside synchronized directories.")
    if resolved != DEFAULT_HOME and not _allowed_temp(resolved):
        raise ValueError("TUS home must be the private default or an isolated temporary directory.")
    if (resolved / "manifest.json").exists():
        raise ValueError("Restore the backup to a fresh TUS home before use.")
    for parent in (resolved, *resolved.parents):
        git = parent / ".git"
        if git.exists() or git.is_symlink():
            raise ValueError("TUS home must be outside Git working trees.")
    return resolved


def _private_home(home: Path) -> Path:
    resolved = validate_home(home)
    resolved.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(resolved, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if os.fstat(fd).st_uid != os.getuid():
            raise ValueError("TUS home must belong to the local user.")
        os.fchmod(fd, 0o700)
    finally:
        os.close(fd)
    return resolved


def _open_private(path: Path) -> int:
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
            raise ValueError("TUS state files must be private regular files owned by the local user.")
        os.fchmod(fd, 0o600)
    except BaseException:
        os.close(fd)
        raise
    return fd


@contextmanager
def home_lock(home: Path):
    """Exclude a running service or another offline setup for this home."""
    with directory_lock(_private_home(home)):
        yield


@contextmanager
def directory_lock(directory: Path):
    """Also used to hold the home lock across publication of a staged restore."""
    fd = _open_private(directory / ".setup.lock")
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def connect(home: Path) -> sqlite3.Connection:
    path = _private_home(home) / "tus.sqlite3"
    fd = _open_private(path)
    os.close(fd)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def migrate(db: sqlite3.Connection) -> None:
    latest = len(MIGRATIONS)
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == latest:
        return
    with db:
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > latest:
            raise ValueError("TUS home needs a newer service version.")
        for index in range(version, latest):
            for statement in MIGRATIONS[index]:
                db.execute(statement)
            db.execute(f"PRAGMA user_version = {index + 1}")


def record_audit(
    db: sqlite3.Connection, action: str, target: str, outcome: str, *,
    actor: str | None = None, device: str | None = None,
    revision: str | None = None, grant: str | None = None, request_id: str | None = None,
) -> None:
    """Add audit metadata to the caller's transaction."""
    db.execute(
        """INSERT INTO audit
           (at, actor, device, action, target, revision, request_id, grant_name, outcome)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (datetime.now(timezone.utc).isoformat(), actor, device, action, target, revision,
         request_id or str(uuid4()), grant, outcome),
    )
