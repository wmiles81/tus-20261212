"""Offline recovery from Owner-controlled encrypted storage.

The manifest detects damage. Its provenance depends on custody of the volume.
Only the separately held secret can establish fresh local authority.
"""

import hashlib
import json
import os
import sqlite3
import stat
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from . import impact
from .access import recovery_proof
from .attempts import interrupt
from .db import (DEFAULT_HOME, MIGRATIONS, SYNC_DIRECTORIES, _system_path, connect, directory_lock, home_lock, migrate,
                 record_audit, validate_home)
from .evidence import commission_detail, read_preserved, verify_manifest


def _storage(path: Path, home: Path) -> Path:
    path = _system_path(path.expanduser().absolute())
    if (path.resolve() != path or path.is_relative_to(home) or home.is_relative_to(path)
            or any(part.casefold() in SYNC_DIRECTORIES for part in path.parts)
            or any((p / ".git").exists() for p in (path, *path.parents))):
        raise ValueError("Use separate private encrypted storage outside Git, sync folders and TUS.")
    if home == DEFAULT_HOME and path.parent.stat().st_dev == Path.home().stat().st_dev:
        raise ValueError("Use an Owner-encrypted external volume.")
    return path


def _write(path: Path, data: bytes):
    fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(fd)


def _read(path: Path) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o077:
            raise ValueError("Expected a private regular backup file.")
        return stream.read()


def _validate(db):
    if (db.execute("PRAGMA user_version").fetchone()[0] != len(MIGRATIONS)
            or db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
            or db.execute("PRAGMA foreign_key_check").fetchone()
            or db.execute("""SELECT 1 FROM receipt r LEFT JOIN history h USING(request_id)
                             LEFT JOIN commission c ON c.id=r.target LEFT JOIN appointment a ON a.id=r.target
                             LEFT JOIN device d ON d.id=r.target LEFT JOIN machine m ON m.id=r.target
                             WHERE h.request_id IS NULL OR CASE r.action
                             WHEN 'device.revoke' THEN d.id IS NULL
                             WHEN 'device.set' THEN d.id IS NULL
                             WHEN 'delegation.set' THEN d.id IS NULL
                             WHEN 'appointment.set' THEN a.id IS NULL
                             WHEN 'pitch.submit' THEN NOT EXISTS (SELECT 1 FROM pitch WHERE id=r.request_id AND source=c.id)
                             WHEN 'machine.lost' THEN m.id IS NULL ELSE c.id IS NULL END""").fetchone()
            or db.execute("SELECT 1 FROM commission c LEFT JOIN budget b ON b.commission_id=c.id WHERE b.ceiling IS NULL").fetchone()
            or not db.execute("SELECT 1 FROM dispatch_control WHERE id=1").fetchone()
            or not db.execute("SELECT 1 FROM recovery_state WHERE id=1").fetchone()):
        raise ValueError("Invalid registry or relationships.")
    # Foreign keys cannot catch a deleted attachment. Reconcile each set with
    # the original receipt before treating a smaller manifest as complete.
    for key, payload in db.execute("SELECT request_id,payload FROM attempt_event JOIN history USING(request_id)"):
        files = db.execute("SELECT id FROM evidence WHERE request_id=?", (key,))
        if set(json.loads(payload).get("evidence", [])) != {r[0] for r in files}:
            raise ValueError("Evidence differs from its receipt.")


    for result, key, name, size, digest in db.execute("""
        SELECT r.result,o.id,o.name,o.size,o.sha256 FROM compute_receipt r
        LEFT JOIN compute_output o USING(request_id) WHERE r.action='job.return'"""):
        if not key or json.loads(result).get("file") != dict(id=key, name=name, size=size, sha256=digest):
            raise ValueError("Job output differs from its receipt.")


def _manifest(db, path):
    items = [dict(r) for r in db.execute("SELECT id,size,sha256,name FROM evidence ORDER BY id")]
    originals = [dict(r) for r in db.execute("SELECT asset_id,size,sha256 FROM cl01_asset ORDER BY asset_id")]
    jobs = {}
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='compute_output'").fetchone():
        jobs["jobs"] = [dict(r) for r in db.execute("SELECT id,size,sha256,name FROM compute_output ORDER BY id")]
    return {**jobs, "verified_at": db.execute("SELECT last_verified_backup FROM recovery_state").fetchone()[0],
            "sha256": hashlib.sha256(_read(path)).hexdigest(), "evidence": items, "external": originals}


def _copy_evidence(source, destination, items):
    (destination / "evidence").mkdir(mode=0o700)
    for item in items:
        data = read_preserved(source, item)
        _write(destination / "evidence" / item["id"], data)
    if verify_manifest(destination, items):
        raise ValueError("Evidence verification failed.")


def _copy_jobs(source, destination, items, *, restoring=False):
    if not items:
        return
    root = source / "jobs"
    if root.is_symlink() or (root / "evidence").is_symlink():
        raise ValueError("Invalid job directory.")
    if restoring and set(os.listdir(root / "evidence")) != {item["id"] for item in items}:
        raise ValueError("Incomplete job directory.")
    (destination / "jobs").mkdir(mode=0o700)
    _copy_evidence(root, destination / "jobs", items)


def _suspend(db):
    db.execute("UPDATE compute_host SET credential=NULL, challenge=NULL")
    db.execute("DELETE FROM pair_challenge")
    db.execute("DELETE FROM confirmation")
    db.execute("DELETE FROM role_grant")
    db.execute("""UPDATE device SET revoked_at=coalesce(revoked_at,?), scope='[]', ceiling='[]',
                  session_digest=lower(hex(randomblob(32)))""", (time.time(),))
    db.execute("UPDATE owner SET salt=NULL, verifier=NULL, recovery_digest='', failures=0, retry_at=0")
    interrupt(db, None)
    db.execute("UPDATE dispatch_control SET stop_id=?", ("restore-" + uuid4().hex,))
    db.execute("UPDATE recovery_state SET pending=1")


def backup_home(home: Path, destination: Path) -> Path:
    home = validate_home(home)
    destination = _storage(destination, home)
    if destination.exists():
        raise FileExistsError(destination)
    if not (home / "tus.sqlite3").is_file():
        raise ValueError("No existing TUS registry.")
    with home_lock(home), closing(connect(home)) as source, closing(sqlite3.connect(":memory:")) as copy:
        migrate(source)
        source.backup(copy)
        _validate(copy)
        owner = copy.execute("SELECT recovery_digest FROM owner").fetchone()
        if not owner or not owner[0]:
            raise ValueError("Establish local Owner recovery before backing up.")
        # Scrub in memory before any registry bytes reach the external volume.
        with copy:
            _suspend(copy)
            stamp = datetime.now(timezone.utc).isoformat()
            copy.execute("UPDATE recovery_state SET proof=?, last_verified_backup=?",
                         (recovery_proof(owner[0]), stamp))
        copy.execute("VACUUM")
        with TemporaryDirectory(dir=destination.parent) as staging:
            stage = Path(staging)
            path = stage / "tus.sqlite3"
            _write(path, b"")
            with closing(sqlite3.connect(path)) as db:
                db.row_factory = sqlite3.Row
                copy.backup(db)
                _validate(db)
                manifest = _manifest(db, path)
            _copy_evidence(home, stage, manifest["evidence"])
            _copy_jobs(home, stage, manifest["jobs"])
            _write(stage / "manifest.json", json.dumps(manifest, sort_keys=True).encode())
            if json.loads(_read(stage / "manifest.json")) != manifest:
                raise ValueError("Manifest verification failed.")
            destination.mkdir(mode=0o700)
            stage.rename(destination)
        with source:
            source.execute("UPDATE recovery_state SET last_verified_backup=?", (stamp,))
            record_audit(source, "backup", "registry", "granted", grant="local-terminal")
    return destination


def _unpack(backup, stage):
    manifest = json.loads(_read(backup / "manifest.json"))
    data = _read(backup / "tus.sqlite3")
    if not isinstance(manifest, dict) or hashlib.sha256(data).hexdigest() != manifest.get("sha256"):
        raise ValueError("Registry digest mismatch.")
    path = stage / "tus.sqlite3"
    _write(path, data)
    with closing(sqlite3.connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if manifest != _manifest(db, path) or not db.execute("SELECT proof FROM recovery_state").fetchone()[0]:
            raise ValueError("Inconsistent manifest.")
        # Check the original bytes before upgrading only the isolated staging copy.
        if 6 <= version < len(MIGRATIONS):
            migrate(db)
        _validate(db)
        evidence = backup / "evidence"
        if (evidence.is_symlink() or not evidence.is_dir()
                or set(os.listdir(evidence)) != {i["id"] for i in manifest["evidence"]}):
            raise ValueError("Incomplete evidence directory.")
        _copy_evidence(backup, stage, manifest["evidence"])
        _copy_jobs(backup, stage, manifest.get("jobs"), restoring=True)
        _suspend(db)
        record_audit(db, "restore", "registry", "granted", grant="local-terminal")
        return [r[0] for r in db.execute("""SELECT id FROM attempt WHERE current=1 AND interrupted=1
                                         UNION ALL SELECT id FROM compute_attempt WHERE reserved=1""")]


def restore(backup: Path, fresh_home: Path) -> dict:
    fresh_home = validate_home(fresh_home)
    if fresh_home.exists():
        raise FileExistsError(fresh_home)
    backup = _storage(backup, fresh_home)
    fresh_home.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=fresh_home.parent) as staging:
        stage = Path(staging)
        try:
            interrupted = _unpack(backup, stage)
        except (OSError, sqlite3.Error, ValueError, TypeError) as exc:
            raise ValueError("Damaged or inaccessible TUS backup.") from exc
        with directory_lock(stage):
            fresh_home.mkdir(mode=0o700)
            stage.rename(fresh_home)
            cl01 = commission_detail(fresh_home)
            gaps = {k: cl01[k] for k in ("missing", "changed", "unverified", "import_changed")}
            if cl01["status"] == "unimported":
                gaps["missing"] = []
            affected = {k: v for k, v in cl01["variant_status"].items() if v != "verified"}
            affected.update({item["evidence_id"]: item["status"] for item in cl01["credits"]
                             if item["status"] in ("missing", "changed", "unverified")})
            # A producer credit and a recommendation can share a single report.
            for item in cl01["recommendations"]:
                if item["status"] != "verified":
                    affected[f"recommendation/{item['name']}/{item['variant']}"] = item["status"]
            for item in cl01["operator_work"]:
                if item["status"] not in ("historical", "verified"):
                    affected[f"operator_work/{item['name']}/{item['work']}"] = item["status"]
            dependent = {"CL01": affected} if any(gaps.values()) else {}
            with closing(connect(fresh_home)) as db:
                now = impact.utc_now()
                for (target,) in db.execute("SELECT id FROM commission"):
                    state = impact.impact(db, target, now)
                    if state["blocked"]:
                        dependent[target] = {key: state[key] for key in ("evidence", "monitor")}
            return {**gaps, "dependent_work": dependent,
                    "interrupted": interrupted, "dispatch_blocked": True, "recovery_required": True}
