"""Verify the historical pins against their original files before use."""

import hashlib
import os
import re
import stat
from contextlib import contextmanager
from uuid import uuid4
from pathlib import Path

from .cl01 import CAMERA, LINKED_MEDIA, PROJECT, REPORTS, evidence_metadata, open_original, read_cl01


PREVIEW_TYPES = {
    **{asset_id: "video/mp4" for asset_id in CAMERA},
    **{asset_id: "text/plain" for asset_id in REPORTS},
    **{
        asset_id: {"video": "video/mp4", "audio": "audio/wav"}[kind]
        for asset_id, (_, kind) in LINKED_MEDIA.items()
    },
}
WORKER_IDS = {"/root/perry_nance"} | {
    f"/root/perry_nance/{name.lower().replace(' ', '_')}"
    for name, _ in REPORTS.values()
    if name != "Perry Nance"
}


def _safe_report(contents: bytes) -> bytes:
    lines = []
    for line in contents.decode("utf-8", errors="replace").splitlines(keepends=True):
        scan = line
        for worker_id in WORKER_IDS:
            scan = scan.replace(f"`{worker_id}`", "[worker ID]")
        if "/" in scan or "\\" in scan:
            # A bare path can contain spaces. Withhold the whole line rather
            # than exposing the suffix after a guessed end of the path.
            line = "[line withheld because it may contain a local path]\n"
        lines.append(line)
    return "".join(lines).encode()


def _observe(home: Path, asset_id: str, *, capture: bool) -> tuple[str, bytes]:
    pinned = evidence_metadata(home, asset_id)
    if pinned is None:
        return "unverified", b""
    digest = hashlib.sha256()
    contents = bytearray()
    try:
        with open_original(Path(pinned["source"]), pinned["logical_path"]) as stream:
            before = os.fstat(stream.fileno())
            if before.st_size != pinned["size"]:
                return "changed", b""
            size = 0
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                size += len(block)
                if size > pinned["size"]:
                    return "changed", b""
                digest.update(block)
                if capture:
                    contents.extend(block)
            after = os.fstat(stream.fileno())
    except FileNotFoundError:
        return "missing", b""
    except (OSError, ValueError):
        return "changed", b""
    if (
        size != pinned["size"]
        or digest.hexdigest() != pinned["sha256"]
        or before.st_mtime_ns != after.st_mtime_ns
        or before.st_ctime_ns != after.st_ctime_ns
    ):
        return "changed", b""
    return "verified", bytes(contents)


def verify(home: Path, asset_id: str) -> str:
    """Return verified, missing or changed. An absent pin is missing here."""
    status, _ = _observe(home, asset_id, capture=False)
    return "missing" if status == "unverified" else status


def read_preview(home: Path, asset_id: str) -> tuple[str, bytes]:
    status, contents = _observe(home, asset_id, capture=True)
    if status == "verified" and asset_id in REPORTS:
        contents = _safe_report(contents)
    return status, contents


def _current_status(home: Path, item: dict) -> str:
    status, _ = _observe(home, item["id"], capture=False)
    return item["status"] if status == "unverified" else status


def _variant_statuses(variants, statuses):
    common = ["project", "01", "02", "03", "04", "05", "06"]
    variants_media = {"38": (1, "07A"), "138": (2, "07A"), "13": (1, "07B")}
    result = {}
    for variant in variants:
        cast, plate = variants_media[variant]
        required = [*common, plate, *(f"Cast{cast}-L{line:02}" for line in range(1, 7))]
        observed = {statuses.get(asset_id, "unverified") for asset_id in required}
        result[variant] = next(
            (status for status in ("changed", "missing", "unverified") if status in observed),
            "verified",
        )
    return result


def commission_detail(home: Path) -> dict:
    record = read_cl01(home)
    record.setdefault("import_changed", record["changed"])
    import_status = {item["id"]: item["status"] for item in record["evidence"]}
    statuses = {item["id"]: _current_status(home, item) for item in record["evidence"]}
    project = statuses.get("project", "missing")
    statuses.setdefault("project", project)

    for status in ("missing", "changed", "unverified"):
        record[status] = [asset_id for asset_id, value in statuses.items() if value == status]
    if record["changed"] or record["import_changed"]:
        record["status"] = "discrepancy"
    elif record["status"] not in {"unimported", "incomplete"}:
        required = set(LINKED_MEDIA) | set(REPORTS) | {"project"}
        if record["operator_work"]:
            required.add("index")
        record["status"] = (
            "incomplete" if required.intersection(record["missing"] + record["unverified"])
            else "historical"
        )

    for item in record["evidence"]:
        asset_id = item["id"]
        item.pop("logical_path", None)
        item["import_status"] = import_status[asset_id]
        item["status"] = statuses[asset_id]
        item["url"] = (
            f"/api/evidence/{asset_id}"
            if item["status"] == "verified" and asset_id in PREVIEW_TYPES else None
        )
    for credit in [*record["credits"], *record["recommendations"], *record["operator_work"]]:
        status = statuses.get(credit["evidence_id"], "unverified")
        if status != "verified":
            credit["status"] = status

    record["variant_status"] = _variant_statuses(record["variants"], statuses)
    if project != "verified":
        record["active_sequence"] = None
    verified_workers = {c["evidence_id"] for c in record["credits"] if c["status"] == "verified"}
    for recommendation in record["recommendations"]:
        variant_status = record["variant_status"].get("38", "unverified")
        if recommendation["evidence_id"] not in verified_workers:
            variant_status = "unverified"
        if recommendation["status"] == "verified":
            recommendation["status"] = variant_status

    record["filmcraft"] = {
        "status": project,
        "import_status": import_status.get("project", "unverified"),
        "instructions": f"In FilmCraft, choose File → Open and select {PROJECT} on this Mac.",
    }
    record["read_only"] = True
    return record


def _logical(name):
    return (isinstance(name, str) and 0 < len(name) <= 512
            and not re.search(r"[\\:\x00-\x1f\ud800-\udfff]", name)
            and all(part.strip() and part.strip() not in (".", "..") for part in name.split("/")))


@contextmanager
def _store(home, *, create=False):
    directory = home / "evidence"
    if create:
        directory.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(directory, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Evidence directory is not private.")
        yield fd
    finally:
        os.close(fd)


def preserve(home: Path, files: dict[str, bytes]) -> list[dict]:
    """Store once under opaque keys. Logical names never enter a filesystem path."""
    if not files or not all(_logical(name) and isinstance(data, bytes) and data for name, data in files.items()):
        raise ValueError("Expected named, nonempty evidence.")
    manifest = []
    with _store(home, create=True) as directory:
        for name, data in files.items():
            key = uuid4().hex
            fd = os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(fd)
            manifest.append({"id": key, "name": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
        os.fsync(directory)
    if verify_manifest(home, manifest):
        raise ValueError("Could not verify stored evidence.")
    return manifest


def read_preserved(home: Path, item: dict) -> bytes:
    if not _logical(item["name"]) or not re.fullmatch("[0-9a-f]{32}", item["id"]):
        raise ValueError("Invalid evidence identifier.")
    with _store(home) as directory:
        fd = os.open(item["id"], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
                    or info.st_mode & 0o077 or info.st_size != item["size"]):
                raise ValueError("Invalid evidence file.")
            data = stream.read(info.st_size + 1)
            if len(data) != item["size"] or hashlib.sha256(data).hexdigest() != item["sha256"]:
                raise ValueError("Changed evidence.")
            return data


def verify_manifest(home: Path, manifest: list[dict]) -> list[str]:
    invalid = []
    for item in manifest:
        try:
            read_preserved(home, item)
        except (KeyError, OSError, TypeError, ValueError):
            invalid.append(item.get("name", "unknown"))
    return invalid
