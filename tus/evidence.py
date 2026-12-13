"""Verify the historical pins against their original files before use."""

import hashlib
import os
import re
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
PRIVATE_PATH = re.compile(
    r"`(?:file://)?/(?!root(?:/|\b))[^`\n]+`|"
    r"(?<![\w./])(?:file://)?/(?!root(?:/|\b))[^\s`<>)|]+"
    r"|(?:\.\./)+[^\s`<>)|]+|[A-Za-z]:\\[^\s`<>)|]+"
)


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
    """Verify a pinned asset or indicate that it has never been pinned."""
    return _observe(home, asset_id, capture=False)[0]


def read_preview(home: Path, asset_id: str) -> tuple[str, bytes]:
    status, contents = _observe(home, asset_id, capture=True)
    if status == "verified" and asset_id in REPORTS:
        report = contents.decode("utf-8", errors="replace")
        contents = PRIVATE_PATH.sub("[local path withheld]", report).encode()
    return status, contents


def _current_status(home: Path, item: dict) -> str:
    status = verify(home, item["id"])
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
    statuses = {item["id"]: _current_status(home, item) for item in record["evidence"]}
    project = statuses.get("project", "missing")
    statuses.setdefault("project", project)

    for status in ("missing", "changed", "unverified"):
        record[status] = [asset_id for asset_id, value in statuses.items() if value == status]
    if record["changed"]:
        record["status"] = "discrepancy"
    elif record["status"] != "unimported":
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
    for recommendation in record["recommendations"]:
        variant_status = record["variant_status"].get("38", project)
        if recommendation["status"] == "verified":
            recommendation["status"] = variant_status

    record["filmcraft"] = {
        "status": project,
        "instructions": f"In FilmCraft, choose File → Open and select {PROJECT} on this Mac.",
    }
    record["read_only"] = True
    return record
