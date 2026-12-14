"""Private supervised synthetic trial. No registry access or automatic execution retries."""

import base64
import ctypes
import queue
import signal
import subprocess
import threading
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

from . import clips, leases
from .remote import private_origin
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


CHILD = Path(clips.__file__).resolve()
RESERVE = 1.0


def _guard(ack, sent, task):
    """Charge the entire round trip against the remaining server interval."""
    now = clips.continuous()
    issued = datetime.fromisoformat(ack["issued"])
    end = datetime.fromisoformat(ack["lease_expiry"])
    remaining = (end - issued).total_seconds()
    if (ack["attempt"] != task["attempt"] or ack["host"] != task["host"] or ack["status"] != "running"
            or not 0 < remaining <= leases.LEASE or end > datetime.fromisoformat(task["deadline"])
            or not 0 <= now - sent <= leases.CLOCK_TOLERANCE.total_seconds()
            or abs(utc_now() - issued) > leases.CLOCK_TOLERANCE
            or sent + remaining - RESERVE <= now):
        raise ValueError("Lease or clock uncertainty prevents execution.")
    return sent + remaining - RESERVE


def _resident(pid):
    if sys.platform == "darwin":
        # PROC_PIDTASKINFO, second uint64 is pti_resident_size in bytes.
        values = (ctypes.c_uint64 * 12)()
        if _proc_info(pid, 4, 0, ctypes.byref(values), ctypes.sizeof(values)) != ctypes.sizeof(values):
            raise OSError("RSS unavailable")
        return values[1]
    pages = Path(f"/proc/{pid}/statm").read_text().split()[1]
    return int(pages) * os.sysconf("SC_PAGE_SIZE")


if sys.platform == "darwin":
    _proc_info = ctypes.CDLL("/usr/lib/libproc.dylib").proc_pidinfo


def _supervise(client, task, path, identity, sent, cutoff, baseline, epoch):
    """The reaper never blocks on the service. A missed contact cannot renew again."""
    finished = threading.Event()
    updates = queue.SimpleQueue()
    paused = path.parents[1] / "paused"

    def contact():
        renewal = sent + leases.HEARTBEAT
        while not finished.wait(max(0, min(.5, renewal - clips.continuous()))):
            tick = clips.continuous()
            renew = tick >= renewal
            body = _command(task, "job.renew" if renew else "job.check", **identity)
            try:
                reply = _send(client, body)
                if reply["request_id"] != body["request_id"] or reply["status"] != "running":
                    raise ValueError("Invalid heartbeat.")
                if renew:
                    updates.put(("renew", _guard(reply, tick, task)))
                    renewal = tick + leases.HEARTBEAT
            except httpx.TransportError:
                updates.put(("offline", None))
                return
            except Exception:
                updates.put(("stop", None))
                return

    def unsafe():
        return (clips.continuous() >= cutoff or paused.exists()
                or abs(clips.continuous() - time.monotonic() - baseline) > .5
                or abs(time.time() - clips.continuous() - epoch) > .5)

    if not _resident(os.getpid()) or unsafe():
        raise ValueError("Worker paused, clock changed or lease expired.")
    args = [sys.executable, "-I", "-S", str(CHILD), str(task["task"]["first_frame"]),
            str(LIMITS["cpu_seconds"]), str(LIMITS["memory_bytes"]), str(LIMITS["output_bytes"]),
            str(cutoff), str(baseline)]
    monitor = threading.Thread(target=contact, daemon=True)
    child = subprocess.Popen(args, cwd=path, stdin=subprocess.PIPE, bufsize=0, start_new_session=True)
    reason = None
    offline = False
    unavailable = False
    try:
        monitor.start()
        while True:
            pid, status, usage = os.wait4(child.pid, os.WNOHANG)
            if pid:
                break
            try:
                if _resident(child.pid) > LIMITS["memory_bytes"]:
                    reason = "memory"
                unavailable = False
            except OSError:
                # A just-exited child can disappear from proc_pidinfo before
                # wait4 reports it. Allow one poll for the exit to arrive.
                if unavailable:
                    reason = "monitor unavailable"
                unavailable = True
            if unsafe():
                reason = "paused, wake or deadline"
            while not updates.empty() and not reason:
                event, value = updates.get()
                if event == "stop":
                    reason = "authority withdrawn"
                elif event == "offline":
                    offline = True
                else:
                    cutoff = value
                    try:
                        child.stdin.write(f"{cutoff}\n".encode())
                    except BrokenPipeError:
                        pass
            if reason:
                os.kill(child.pid, signal.SIGKILL)
                _, status, usage = os.wait4(child.pid, 0)
                break
            time.sleep(.01)
        child.returncode = os.waitstatus_to_exitcode(status)
    finally:
        finished.set()
        if child.returncode is None:
            os.kill(child.pid, signal.SIGKILL)
            child.wait()
        child.stdin.close()
    by_expiry = clips.continuous() < cutoff + RESERVE
    # A final request can still fail after wait4 reports a clean child exit.
    # Bound the wait even if a transport fails to respect its own timeout.
    monitor.join(timeout=1)
    if monitor.is_alive():
        offline = True
    while not updates.empty():
        event, _ = updates.get()
        if event == "offline":
            offline = True
        elif event == "stop":
            reason = reason or "authority withdrawn"
    if offline:
        reason = reason or "contact unconfirmed"
    measured = dict(cpu_ns=int((usage.ru_utime + usage.ru_stime) * 1e9),
                    memory_bytes=usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024),
                    paid_calls=0, cost=0)
    record = dict(pid=child.pid, terminated=True, exit=child.returncode, reason=reason, usage=measured,
                  by_expiry=by_expiry, observed=utc_now().isoformat(), attempt=task["attempt"])
    _write(path / "process.json", record)
    return measured, (not reason and not offline and child.returncode == 0 and by_expiry and not unsafe()), offline


def run_one(client: httpx.Client, task: dict, work_root: Path) -> dict:
    root = _dir(work_root)
    config = json.loads(_read(root / "worker.json"))
    spec = task["task"]
    n = spec["task_id"]
    if type(n) is not int or not 1 <= n <= 12:
        raise ValueError("Invalid task index.")
    expected = dict(task_id=n, first_frame=(n-1)*24, destination=f"clip-{n:02}.y4m",
                    source=SOURCE, settings=SETTINGS, profile=PROFILE, limits=LIMITS)
    issued = datetime.fromisoformat(task["issued"])
    expiry = datetime.fromisoformat(task["lease_expiry"])
    if (config["origin"] != str(client.base_url) or task["host"] != config["host"]
            or task["action"] != "job.claim" or task["status"] != "pending" or task["number"] != 1
            or json.dumps(spec, sort_keys=True) != json.dumps(expected, sort_keys=True)
            or not issued < expiry <= min(issued + timedelta(seconds=leases.LEASE), datetime.fromisoformat(task["deadline"]))):
        raise ValueError("Invalid assignment or expired lease.")
    # Reject clearly stale claims before creating a journal. Only a fresh
    # server acknowledgment can authorize launch, even within this margin.
    if not issued - leases.CLOCK_TOLERANCE <= utc_now() < expiry + leases.CLOCK_TOLERANCE:
        raise ValueError("Expired claim or clock uncertainty.")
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
    if (root / "paused").exists():
        raise ValueError("Worker paused.")
    baseline = clips.continuous() - time.monotonic()
    epoch = time.time() - clips.continuous()
    sent = clips.continuous()
    ack = _send(client, start)
    _write(path / "ack.json", ack)
    started = utc_now()
    if ack["request_id"] != start["request_id"] or datetime.fromisoformat(ack["lease_expiry"]) != expiry:
        raise ValueError("Invalid start receipt.")
    cutoff = _guard(ack, sent, task)
    usage, clean, offline = _supervise(client, task, path, identity, sent, cutoff, baseline, epoch)
    output = path / spec["destination"]
    finished = utc_now()
    if not clean and (not output.exists() or not output.stat().st_size):
        raise ValueError("Child interrupted without output. Check process.json and reconcile in Compute.")
    data = _read(output, LIMITS["output_bytes"])
    body = _command(task, "job.return", **identity, tool=PROFILE["tool"], version=PROFILE["version"],
                    started=started.isoformat(), finished=finished.isoformat(),
                    usage=usage,
                    checks=dict(source=SOURCE["sha256"], terminated=True,
                                frames=clean and data == synthetic(spec["first_frame"], 24)),
                    file=dict(name=output.name, size=len(data), sha256=hashlib.sha256(data).hexdigest()),
                    data=base64.b64encode(data).decode())
    _write(path / "return.json", body)
    if offline:
        raise httpx.ReadError("Contact lost. Inspect process.json before explicit delivery.")
    return deliver(client, root, task["attempt"])


def configure(commands):
    parser = commands.add_parser("worker", help="Supervise the local synthetic clip trial")
    parser.add_argument("--private", action="store_true", help="Use the approved HTTPS origin in this home’s remote.json")
    operations = parser.add_subparsers(dest="operation", required=True)
    operations.add_parser("pair")
    operations.add_parser("pause").add_argument("target")
    operations.add_parser("resume-local")
    run = operations.add_parser("run")
    run.add_argument("target")
    run.add_argument("version", type=int)
    run.add_argument("grant")
    run.add_argument("--task", type=int, choices=range(1, 13))
    operations.add_parser("deliver").add_argument("attempt")


def main(args, origin):
    root = _dir(_private_home(args.home) / "worker")
    marker = root / "paused"
    if args.operation == "pause":
        if not marker.exists():
            _write(marker, {"paused": utc_now().isoformat()})
    if getattr(args, "private", False):
        origin = private_origin(root.parent)
        if not origin:
            raise ValueError("A private HTTPS origin in remote.json is required.")
    if args.operation == "pause":
        config = json.loads(_read(root / "worker.json"))
        if config["origin"] != origin:
            raise ValueError("Worker origin changed.")
        with httpx.Client(base_url=origin, trust_env=False, timeout=3, headers={
                "Origin": origin, "Authorization": "Bearer " + config["token"]}) as client:
            print(_send(client, _command(dict(target=args.target, version=0), "job.pause", machine=config["host"])))
        return
    with directory_lock(root), httpx.Client(base_url=origin, headers={"Origin": origin},
                                           trust_env=False, timeout=3) as client:
        if args.operation == "resume-local":
            marker.unlink(missing_ok=True)
            print("Local pause cleared. Owner must also resume the host in Compute.")
            return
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
            if marker.exists():
                raise ValueError("Worker paused.")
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
