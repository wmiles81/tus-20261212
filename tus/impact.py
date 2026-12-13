"""Required service inputs. Receipts are the immutable observation and link log."""

import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timezone

from fastapi import HTTPException

from .access import LIVE_ID
from .attempts import CLOSED, _time, db_home
from .evidence import verify_manifest


def utc_now():
    return datetime.now(timezone.utc)


def _artifact(db, target, key):
    row = db.execute("""SELECT e.*, h.payload FROM evidence e JOIN attempt a ON a.id=e.attempt
                        JOIN attempt_event v ON v.request_id=e.request_id AND v.attempt=a.id
                        JOIN receipt r ON r.request_id=v.request_id JOIN history h ON h.request_id=r.request_id
                        WHERE e.id=? AND a.commission_id=? AND a.current=1 AND a.state='reviewed'
                        AND v.late=0 AND r.action='attempt.return'""", (key, target)).fetchone()
    if row and not verify_manifest(db_home(db), [dict(row)]):
        payload = json.loads(row["payload"])
        if key in payload["evidence"]:
            return payload["handoff"], {k: row[k] for k in ("id", "name", "size", "sha256")}


def _obligation(db, target):
    # A check changes only the monitor. A replacement sample or a changed
    # upstream pin creates a new revision that consumers must explicitly adopt.
    events = db.execute("""SELECT version,action,at,payload FROM receipt JOIN history USING(request_id)
                           WHERE target=? AND action IN ('service.record','service.check','service.link')
                           ORDER BY version""", (target,))
    links, sample, revision = {}, None, None
    for event in events:
        data = json.loads(event["payload"])
        if event["action"] != "service.check":
            revision = event["version"]
        if event["action"] == "service.link":
            if "replaces" in data:
                del links[data["replaces"]["source"]]
            links[data["source"]] = data["revision"]
        else:
            if event["action"] == "service.record":
                sample = dict(data, source=target, sample_revision=event["version"])
            sample.update(observed_at=event["at"], next_check=data["next_check"], check_revision=event["version"])
    return sample, links, revision


def impact(db: sqlite3.Connection, target: str, now: datetime) -> dict:
    """Inspect each reachable source once, checking *every* incoming pin."""
    pending, visited, samples, changed = [(target, None)], {}, [], False
    while pending:
        source, pinned = pending.pop()
        if source not in visited:
            sample, links, revision = _obligation(db, source)
            if source == target:
                direct = links
            visited[source] = revision
            pending.extend(links.items())
            if sample:
                handoff, sample["file"] = _artifact(db, source, sample["artifact"]) or (None, None)
                expiry = _time(sample["expires_at"])
                if handoff and handoff.get("expires_at"):
                    expiry = min(expiry, _time(handoff["expires_at"]))
                sample.update(revision=revision, expires_at=expiry.isoformat(),
                              evidence="missing" if not handoff else "stale" if now >= expiry else "current",
                              monitor="unknown" if now >= _time(sample["next_check"]) else "current")
                samples.append(sample)
        if pinned is not None and visited[source] != pinned:
            changed = True
    states = {s["evidence"] for s in samples}
    evidence = monitor = "current" if samples else "none"
    if "missing" in states or (changed and not samples):
        evidence = "missing"
    elif changed or "stale" in states:
        evidence = "stale"
    if any(s["monitor"] == "unknown" for s in samples):
        monitor = "unknown"
    result = dict(sources=samples, evidence=evidence, monitor=monitor, changed=changed,
                  blocked=changed or evidence in ("stale", "missing") or monitor == "unknown")
    if samples or changed:
        result["digest"] = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
        # Direct pins are already covered by the consumer command version.
        for sample in samples:
            if sample["source"] in direct:
                sample["pinned_revision"] = direct[sample["source"]]
    return result


def visible(result, scope):
    if scope is None:
        return result
    sources = [s for s in result["sources"] if s["source"] in scope]
    return dict(result, sources=sources, restricted=len(sources) != len(result["sources"]))


def validate_service(db, command, current, now):
    """Validate inside the writer. The normal command receipt records the change."""
    action, target, data = command["action"], command["target"], command["payload"]
    if not current or (current["status"] in CLOSED and action != "service.check"):
        raise HTTPException(409, "An open commission is required.")
    if action == "service.link":
        source = data.get("source")
        fields = {"source", "revision"}
        if "replaces" in data:
            fields |= {"replaces", "impact_digest", "successor_digest"}
        if not (set(data) == fields and isinstance(source, str)
                and LIVE_ID.fullmatch(source) and type(data["revision"]) is int):
            raise HTTPException(422, "Select a service revision.")
        sample, _, revision = _obligation(db, source)
        if not sample or revision != data["revision"]:
            raise HTTPException(409, "Reload the current service revision.")
        upstream = impact(db, source, now)
        if source == target or any(s["source"] == target for s in upstream["sources"]):
            raise HTTPException(409, "Circular service link.")
        if "replaces" in data:
            old = data["replaces"]
            if not (isinstance(old, dict) and set(old) == {"source", "revision"}
                    and isinstance(old["source"], str) and type(old["revision"]) is int):
                raise HTTPException(422, "Name the exact required source to replace.")
            _, pins, _ = _obligation(db, target)
            if (source == old["source"] or pins.get(old["source"]) != old["revision"]
                    or upstream["blocked"] or upstream["digest"] != data["successor_digest"]
                    or impact(db, target, now)["digest"] != data["impact_digest"]):
                raise HTTPException(409, "Review the current pin and verified replacement evidence.")
    else:
        sample, _, _ = _obligation(db, target)
        fields = {"next_check"}
        if action == "service.record":
            fields |= {"provider", "marketplace", "query", "collected", "estimate", "artifact", "fallback", "expires_at"}
        if set(data) != fields or not all(isinstance(v, str) and v.strip() and len(v) <= 4096
                                          and not re.search(r"[\ud800-\udfff]", v) for v in data.values()):
            raise HTTPException(422, "Supply complete KDSPY evidence and monitoring details.")
        if _time(data["next_check"]) <= now:
            raise HTTPException(422, "Schedule a future check.")
        if action == "service.check":
            if not sample:
                raise HTTPException(409, "No recorded obligation.")
        else:
            try:
                collected = date.fromisoformat(data["collected"])
            except ValueError:
                raise HTTPException(422, "Supply a collection date.") from None
            if collected > now.date() or _time(data["expires_at"]).date() < collected:
                raise HTTPException(422, "Check the collection and expiry dates.")
            if not _artifact(db, target, data["artifact"]):
                raise HTTPException(409, "Select a verified, reviewed return file.")
            previous = db.execute("""SELECT payload FROM receipt JOIN history USING(request_id)
                                     WHERE target=? AND action='service.record'""", (target,))
            for (payload,) in previous:
                prior = json.loads(payload)
                if prior["artifact"] == data["artifact"] and (
                    data["collected"] != prior["collected"] or _time(data["expires_at"]) > _time(prior["expires_at"])
                ):
                    raise HTTPException(409, "Refresh evidence with a new return file.")
    return current["status"]
