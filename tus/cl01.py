"""Import the historical CL01 review and pin its linked originals."""

import hashlib
import json
import os
import stat
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from .db import _system_path, connect, home_lock, migrate, record_audit


KEY = ("CL01", "v4")
PROJECT = "Last-Light_Claire-and-Lucy_Performance_v4.fcproj"
VARIANTS = {
    "38": ("Cast 1 | A +12f | Kore & Heart", "Cast 1 A"),
    "138": ("Cast 2 | A +12f | Aoede & Bella", "Cast 2 A"),
    "13": ("Cast 1 | B +24f | Kore & Heart", "Cast 1 B"),
}
REPORTS = {
    "Perry-Performance-Review": ("Perry Nance", "Producer"),
    "Roz-Extract": ("Roz Fine", "Adaptation screenwriter"),
    "Kit-Direction": ("Kit Varela", "Director"),
    "Sol-Audition": ("Sol Baca", "Sound director"),
    "Inez-Edit": ("Inez Bell", "Editor"),
    "Della-Continuity": ("Della Roy", "Continuity"),
}
PLATES = ("01", "02", "03", "04", "05", "06", "07A", "07B")
LINKED_MEDIA = {
    plate: (f"Performance-Media_v4/{plate}.mp4", "video")
    for plate in PLATES
}
for cast in (1, 2):
    for line in range(1, 7):
        person = "Claire" if line % 2 else "Lucy"
        LINKED_MEDIA[f"Cast{cast}-L{line:02}"] = (
            f"Voice-Auditions_v1/Cast{cast}/L{line:02}_{person}_v1.wav", "audio"
        )
CAMERA = {
    f"Claire-{take:02}": f"Performance-Media_v4/Camera/Claire-{take:02}.mp4"
    for take in range(1, 4)
}


@contextmanager
def open_original(source: Path, logical_path: str):
    """Open a regular original under its registered root without following symlinks."""
    relative = PurePosixPath(logical_path)
    if relative.is_absolute() or not relative.parts or ".." in relative.parts:
        raise ValueError("Invalid evidence path.")
    if not source.is_absolute() or ".." in source.parts:
        raise ValueError("Invalid evidence root.")
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(source.anchor, directory_flags)
    try:
        for part in (*source.parts[1:], *relative.parts[:-1]):
            child = os.open(part, directory_flags, dir_fd=fd)
            os.close(fd)
            fd = child
        with os.fdopen(
            os.open(relative.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd),
            "rb",
        ) as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError("Evidence must be a regular file.")
            yield stream
    finally:
        os.close(fd)


def _observe(source, path, retain_bytes):
    try:
        with open_original(source, path) as stream:
            before = os.fstat(stream.fileno())
            digest = hashlib.sha256()
            size = 0
            contents = bytearray()
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
                size += len(block)
                if retain_bytes:
                    contents.extend(block)
            after = os.fstat(stream.fileno())
            if (
                before.st_mtime_ns != after.st_mtime_ns
                or before.st_ctime_ns != after.st_ctime_ns
                or size != before.st_size
            ):
                raise ValueError("Evidence changed while it was being imported.")
            return (size, digest.hexdigest()), bytes(contents)
    except FileNotFoundError:
        return None, b""
    except OSError as exc:
        raise ValueError("Evidence must be accessible without symlinks.") from exc


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate project key.")
        result[key] = value
    return result


def _logical_media_path(raw):
    path = PurePosixPath(raw)
    if ".." in path.parts or "\\" in raw:
        raise ValueError("Project media path escapes its approved directory.")
    parts = path.parts
    folders = {"Performance-Media_v4", "Voice-Auditions_v1"}
    roots = [index for index, part in enumerate(parts) if part in folders]
    if len(roots) != 1 or (not path.is_absolute() and roots[0] != 0):
        raise ValueError("Project media path has no approved suffix.")
    return "/".join(parts[roots[0]:])


def _project_identity(content):
    try:
        data = json.loads(content, object_pairs_hook=_unique_object)
        items = data["project"]["items"]
        media = [
            _logical_media_path(item["kind"]["Media"]["media"]["File"]["path"])
            for item in items.values() if "Media" in item["kind"]
        ]
        if sorted(media) != sorted(path for path, _ in LINKED_MEDIA.values()):
            raise ValueError("Project media references do not match the CL01 v4 inventory.")
        verified = {}
        for item_id, (name, label) in VARIANTS.items():
            item = items[item_id]
            if (
                item["name"] != name
                or "Sequence" not in item["kind"]
                or item.get("id", int(item_id)) != int(item_id)
            ):
                raise ValueError("Project sequence identity does not match CL01 v4.")
            verified[item_id] = label
        active = data["view"]["active_sequence"]
        if active is not None and (type(active) is not int or str(active) not in verified):
            raise ValueError("Invalid project active sequence.")
    except (KeyError, TypeError, AttributeError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError("Invalid CL01 v4 project structure.") from exc
    return verified, active


def _empty_snapshot():
    return {
        "id": KEY[0], "title": "Claire and Lucy", "status": "unimported",
        "version": 1, "revision": KEY[1], "decision": None,
        "variants": {}, "active_sequence": None,
        "credits": [], "recommendations": [], "operator_work": [],
        "missing": ["project"], "changed": [], "unverified": [], "evidence": [],
    }


def _asset_pin(db, asset_id):
    return db.execute(
        "SELECT * FROM cl01_asset WHERE source_id=? AND revision=? AND asset_id=?",
        (*KEY, asset_id),
    ).fetchone()


def _record_asset(db, result, source, asset_id, path, kind, provenance, *, project_verified=True):
    pinned = _asset_pin(db, asset_id)
    if not project_verified and pinned is None:
        status = "unverified"
        result["unverified"].append(asset_id)
        content = None
    else:
        if not project_verified:
            source = Path(pinned["source"])
            path, kind, provenance = (pinned[key] for key in ("logical_path", "kind", "provenance"))
        observed, content = _observe(source, path, kind in {"project", "report", "index"})
        status = _save_observation(db, result, source, asset_id, path, kind, provenance, pinned, observed)
    result["evidence"].append({
        "id": asset_id, "kind": kind, "logical_path": path,
        "status": status, "provenance": provenance,
    })
    return content if status == "verified" else None


def _save_observation(db, result, source, asset_id, path, kind, provenance, pinned, observed):
    if observed is None:
        status = "missing"
        result["missing"].append(asset_id)
    elif pinned is not None and (pinned["size"], pinned["sha256"]) != observed:
        status = "changed"
        result["changed"].append(asset_id)
    else:
        status = "verified"
        if pinned is None:
            db.execute(
                """INSERT INTO cl01_asset
                   (source_id, revision, asset_id, source, logical_path, size, sha256, observed_at, provenance, kind)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (*KEY, asset_id, str(source), path, *observed,
                 datetime.now(timezone.utc).isoformat(), provenance, kind),
            )
        else:
            db.execute(
                "UPDATE cl01_asset SET source=? WHERE source_id=? AND revision=? AND asset_id=? AND source<>?",
                (str(source), *KEY, asset_id, str(source)),
            )
    return status


def _record_credits(db, result, source):
    for asset_id, (name, role) in REPORTS.items():
        report = _record_asset(db, result, source, asset_id, f"{asset_id}_v1.md", "report", "Commission handoff")
        slug = name.lower().replace(" ", "_")
        worker = "/root/perry_nance" if slug == "perry_nance" else f"/root/perry_nance/{slug}"
        verified = report is not None and f"`{worker}`".encode() in report
        if verified:
            db.execute(
                "INSERT OR IGNORE INTO cl01_worker VALUES (?, ?, ?, ?)",
                (*KEY, asset_id, worker),
            )
        result["credits"].append({
            "name": name, "role": role, "evidence_id": asset_id,
            "status": "verified" if verified else "unverified",
        })
        if asset_id == "Perry-Performance-Review" and report and b"Start with Cast 1, A." in report:
            result["recommendations"].append({
                "name": name, "variant": "Cast 1 A", "evidence_id": asset_id,
                "status": "verified" if verified and "38" in result["variants"] else "unverified",
            })


def import_cl01(home: Path, source: Path) -> str:
    """Take one offline observation, preserving prior pins and keeping the decision open."""
    source = _system_path(source.expanduser().absolute())
    if source != source.resolve() or (source.exists() and not source.is_dir()):
        raise ValueError("Source must be a directory without symlink aliases.")
    with home_lock(home), closing(connect(home)) as db:
        migrate(db)
        with db:
            prior_row = db.execute(
                "SELECT snapshot FROM cl01_revision WHERE source_id=? AND revision=?", KEY
            ).fetchone()
            prior = json.loads(prior_row["snapshot"]) if prior_row else None
            changes_before = db.total_changes
            if prior is None:
                db.execute("INSERT INTO cl01_revision VALUES (?, ?, '{}')", KEY)
            result = _empty_snapshot()
            result["missing"].clear()
            project = _record_asset(db, result, source, "project", PROJECT, "project", "FilmCraft v4")
            if project is not None:
                result["variants"], result["active_sequence"] = _project_identity(project)
            for asset_id, (path, kind) in LINKED_MEDIA.items():
                _record_asset(
                    db, result, source, asset_id, path, kind,
                    "FilmCraft v4 link", project_verified=project is not None,
                )
            _record_credits(db, result, source)
            for asset_id, path in CAMERA.items():
                _record_asset(db, result, source, asset_id, path, "video", "LTX camera take")
            index = _record_asset(db, result, source, "index", "README.md", "index", "Commission index")
            pinned_index = _asset_pin(db, "index")
            if index is not None and b"Codex operated LTX" in index:
                result["operator_work"].append({
                    "name": "Codex", "work": "Operated LTX and prepared the camera clips for editorial.",
                    "status": "historical", "evidence_id": "index",
                })
            elif index is None and pinned_index is not None and prior:
                result["operator_work"] = [
                    dict(credit, status="unverified") for credit in prior["operator_work"]
                ]

            # A later missing file cannot resolve a previously observed mismatch.
            unresolved = set(prior.get("import_changed", prior["changed"])) if prior else set()
            # A fallback observation is of the pinned original, not the candidate.
            for item in result["evidence"]:
                if item["id"] not in LINKED_MEDIA or project is None:
                    continue
                key = (item["id"], str(source))
                if item["status"] == "changed":
                    db.execute("INSERT OR IGNORE INTO cl01_mismatch VALUES (?, ?)", key)
                elif item["status"] == "verified":
                    db.execute("DELETE FROM cl01_mismatch WHERE asset_id=? AND source=?", key)
            outstanding = {row[0] for row in db.execute("SELECT asset_id FROM cl01_mismatch")}
            result["import_changed"] = [
                item["id"] for item in result["evidence"]
                if item["id"] in outstanding or item["status"] == "changed"
                or (item["id"] in unresolved and (
                    item["status"] != "verified" or (project is None and item["id"] in LINKED_MEDIA)
                ))
            ]
            required_missing = set(result["missing"]) - CAMERA.keys()
            if pinned_index is None:
                required_missing.discard("index")
            result["status"] = "historical"
            if result["import_changed"]:
                result["status"] = outcome = "discrepancy"
            elif required_missing:
                result["status"] = outcome = "incomplete"
            elif prior is None:
                outcome = "created"
            elif prior != result or db.total_changes != changes_before:
                outcome = "updated"
            else:
                outcome = "unchanged"
            db.execute("UPDATE cl01_revision SET snapshot=? WHERE source_id=? AND revision=?", (json.dumps(result), *KEY))
            record_audit(db, f"import-cl01.{outcome}", KEY[0], "granted", revision=KEY[1])
    return outcome


def read_cl01(home: Path) -> dict:
    """Return the public historical commission record without local roots or source contents."""
    with closing(connect(home)) as db:
        migrate(db)
        row = db.execute("SELECT snapshot FROM cl01_revision WHERE source_id=? AND revision=?", KEY).fetchone()
    if row is None:
        return _empty_snapshot()
    result = json.loads(row["snapshot"])
    result.setdefault("unverified", [])
    return result


def evidence_metadata(home: Path, asset_id: str) -> dict | None:
    """Return a pinned original for server-side verification only."""
    with closing(connect(home)) as db:
        migrate(db)
        row = _asset_pin(db, asset_id)
    return dict(row) if row is not None else None
