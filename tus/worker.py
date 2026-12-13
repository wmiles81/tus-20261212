"""Private supervised synthetic trial. No registry access or automatic execution retries."""

import base64
import hashlib
import json
import os
import re
import resource
import stat
import sys
import time
from datetime import datetime, timedelta, timezone
from getpass import getpass
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx

from . import clips
from .batches import HEADER, LIMITS, PROFILE, SETTINGS, SOURCE, synthetic
from .db import _private_home, directory_lock


def utc_now():
    return datetime.now(timezone.utc)


def _dir(path, *, create=True):
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Private worker directory required.")
    return path


def _write(path, data):
    fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as out:
        out.write(data if isinstance(data, bytes) else json.dumps(data).encode())
        out.flush()
        os.fsync(fd)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _read(path, bound=4096):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077
                or info.st_nlink != 1 or info.st_size > bound):
            raise ValueError("Invalid worker file.")
        return stream.read(bound + 1)


def pair(client, code, root):
    _dir(root)
    if (root / "worker.json").exists() or not re.fullmatch(r"[A-Za-z0-9_-]{43}", code):
        raise ValueError("Use an unpaired worker and a current enrollment code.")
    source = _dir(root / "inputs") / SOURCE["name"]
    if not source.exists():
        _write(source, synthetic())
    if _read(source, len(synthetic())) != synthetic():
        raise ValueError("Existing worker input differs.")
    with TemporaryDirectory(dir=root) as trial:
        path = Path(trial) / "source"
        seed = b"TUS sample v1:" + code.encode("ascii")
        _write(path, HEADER + b"".join(
            b"FRAME\n" + hashlib.shake_256(seed + i.to_bytes(2, "big")).digest(4096) + b"\x80"*2048
            for i in range(288)))
        offset = 24 * (int(hashlib.sha256(code.encode()).hexdigest(), 16) % 12)
        output = Path(trial) / "sample"
        clips.extract(path, offset, output)
        sample = hashlib.sha256(_read(output, LIMITS["output_bytes"])).hexdigest()
    config = client.post("/api/worker/pair", json=dict(
        profile=PROFILE, code=code, sample_sha256=sample)).raise_for_status().json()
    _write(root / "worker.json", dict(config, origin=str(client.base_url)))
    client.headers["Authorization"] = "Bearer " + config["token"]
    return config["host"]


def _command(task, action, **payload):
    return dict(action=action, target=task["target"], version=task["version"],
                request_id=uuid4().hex, payload=payload)


def _send(client, body):
    return client.post("/api/commands", json=body).raise_for_status().json()


def _path(root, attempt, *, create_parent=False):
    if not isinstance(attempt, str) or not re.fullmatch("[0-9a-f]{32}", attempt):
        raise ValueError("Invalid attempt.")
    return _dir(root / "attempts", create=create_parent) / attempt


def deliver(client, root, attempt):
    """Resend only the journaled return, never execute a job from disk."""
    path = _dir(_path(root, attempt), create=False)
    body = json.loads(_read(path / "return.json", 210000))
    if body["action"] != "job.return" or body["payload"]["attempt"] != attempt:
        raise ValueError("Invalid return record.")
    result = _send(client, body)
    if not (path / "receipt.json").exists():
        _write(path / "receipt.json", result)
    return result


def _memory():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)


def run_one(client: httpx.Client, task: dict, work_root: Path) -> dict:
    root = _dir(work_root)
    config = json.loads(_read(root / "worker.json"))
    spec = task["task"]
    n = spec["task_id"]
    if type(n) is not int or not 1 <= n <= 12:
        raise ValueError("Invalid task index.")
    expected = dict(task_id=n, first_frame=(n-1)*24, destination=f"clip-{n:02}.y4m",
                    source=SOURCE, settings=SETTINGS, profile=PROFILE, limits=LIMITS)
    now = utc_now()
    expiry = datetime.fromisoformat(task["lease_expiry"])
    if (config["origin"] != str(client.base_url) or task["host"] != config["host"]
            or task["action"] != "job.claim" or task["status"] != "pending" or task["number"] != 1
            or json.dumps(spec, sort_keys=True) != json.dumps(expected, sort_keys=True)
            or not now < expiry <= min(now + timedelta(seconds=15), datetime.fromisoformat(task["deadline"]))):
        raise ValueError("Invalid assignment or expired lease.")
    path = _path(root, task["attempt"], create_parent=True)
    path.mkdir(mode=0o700)
    _write(path / "claim.json", task)
    identity = dict(attempt=task["attempt"], grant=task["grant"], host=task["host"])
    try:
        source = _dir(root / "inputs") / SOURCE["name"]
        raw = _read(source, len(synthetic()))
        valid = hashlib.sha256(raw).hexdigest() == SOURCE["sha256"]
    except (OSError, ValueError):
        valid = False
    if not valid or _memory() > LIMITS["memory_bytes"]:
        block = _command(task, "job.block", **identity, reason="input" if not valid else "memory")
        _write(path / "block.json", block)
        result = _send(client, block)
        _write(path / "receipt.json", result)
        return result
    # Extract from the exact checked snapshot, even if the input subsequently changes.
    _write(path / "input.y4m", raw)
    digest = hashlib.sha256(json.dumps(task, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    start = _command(task, "job.start", **identity, claim=task["request_id"], digest=digest)
    _write(path / "start.json", start)
    ack = _send(client, start)
    _write(path / "ack.json", ack)
    started = utc_now()
    if ack["attempt"] != task["attempt"] or ack["status"] != "running" or started >= expiry:
        raise ValueError("Start authorization expired.")
    baseline = time.process_time_ns()
    output = path / spec["destination"]
    clips.extract(path / "input.y4m", spec["first_frame"], output)
    cpu = time.process_time_ns() - baseline
    finished = utc_now()
    data = _read(output, LIMITS["output_bytes"])
    body = _command(task, "job.return", **identity, tool=PROFILE["tool"], version=PROFILE["version"],
                    started=started.isoformat(), finished=finished.isoformat(),
                    usage=dict(cpu_ns=cpu, memory_bytes=_memory(), paid_calls=0, cost=0),
                    checks=dict(source=SOURCE["sha256"], terminated=True,
                                frames=data == synthetic(spec["first_frame"], 24)),
                    file=dict(name=output.name, size=len(data), sha256=hashlib.sha256(data).hexdigest()),
                    data=base64.b64encode(data).decode())
    _write(path / "return.json", body)
    return deliver(client, root, task["attempt"])


def configure(commands):
    parser = commands.add_parser("worker", help="Supervise the local synthetic clip trial")
    operations = parser.add_subparsers(dest="operation", required=True)
    operations.add_parser("pair")
    run = operations.add_parser("run")
    run.add_argument("target")
    run.add_argument("version", type=int)
    run.add_argument("grant")
    run.add_argument("--task", type=int, choices=range(1, 13))
    operations.add_parser("deliver").add_argument("attempt")


def main(args, origin):
    root = _dir(_private_home(args.home) / "worker")
    with directory_lock(root), httpx.Client(base_url=origin, headers={"Origin": origin},
                                           trust_env=False, timeout=3) as client:
        if args.operation == "pair":
            print("Paired", pair(client, getpass("Worker code: "), root))
            return
        config = json.loads(_read(root / "worker.json"))
        if str(client.base_url) != config["origin"]:
            raise ValueError("Worker origin changed.")
        client.headers["Authorization"] = "Bearer " + config["token"]
        if args.operation == "deliver":
            print(deliver(client, root, args.attempt))
            return
        if input("Stay at this terminal on AC power throughout the trial. Type RUN to supervise: ") != "RUN":
            raise ValueError("Supervision required.")
        os.nice(10)
        for index in [args.task] if args.task else range(1, 13):
            body = _command(vars(args), "job.claim", grant=args.grant, task_id=index)
            _write(_dir(root / "claims") / body["request_id"], body)
            task = _send(client, body)
            if (task["grant"], task["target"], task["version"], task["task"]["task_id"]) != (
                    args.grant, args.target, args.version, index):
                raise ValueError("Unexpected assignment.")
            print("Attempt", task["attempt"], flush=True)
            result = run_one(client, task, root)
            print(result, flush=True)
            if result["status"] != "awaiting review":
                break
