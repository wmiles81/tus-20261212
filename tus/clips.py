"""The supervised trial supports exactly one Y4M layout and slice length."""

import os
import stat
import sys
import time
from pathlib import Path

HEADER = b"YUV4MPEG2 W64 H64 F24:1 Ip A1:1 C420jpeg\n"

FRAME = 6 + 6144


if sys.platform == "darwin":
    import ctypes

    _mach = ctypes.CDLL(None)
    _mach.mach_continuous_time.restype = ctypes.c_uint64
    _base = (ctypes.c_uint32 * 2)()
    if _mach.mach_timebase_info(ctypes.byref(_base)) or not all(_base):
        raise RuntimeError("Suspend-inclusive clock unavailable.")


def continuous():
    """Cross-process seconds since boot, including system sleep."""
    if sys.platform == "darwin":
        return _mach.mach_continuous_time() * _base[0] / _base[1] / 1e9
    if hasattr(time, "CLOCK_BOOTTIME"):
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    raise ValueError("Suspend-inclusive clock unavailable.")


def extract(source: Path, first_frame: int, output: Path, *, check=lambda: None) -> None:
    if type(first_frame) is not int or first_frame not in range(0, 288, 24):
        raise ValueError("Invalid clip offset.")
    check()
    fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_size != len(HEADER) + 288 * FRAME
                or stream.read(len(HEADER)) != HEADER):
            raise ValueError("Invalid synthetic source.")
        stream.seek(first_frame * FRAME, 1)
        check()
        fd = os.open(output, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as clip:
            clip.write(HEADER)
            for _ in range(24):
                check()
                frame = stream.read(FRAME)
                if len(frame) != FRAME or not frame.startswith(b"FRAME\n"):
                    raise ValueError("Invalid source frame.")
                check()
                clip.write(frame)
            check()
            clip.flush()
            os.fsync(fd)


def _child():
    """Isolated stdlib process. The alarm survives loss of its supervisor."""
    import resource
    import signal
    import threading

    first, cpu, memory, size, deadline, baseline = sys.argv[1:]
    cutoff = float(deadline)
    limits = [(resource.RLIMIT_CPU, int(cpu)), (resource.RLIMIT_FSIZE, int(size))]
    if sys.platform != "darwin":
        limits.append((resource.RLIMIT_AS, int(memory)))
    for kind, bound in limits:
        resource.setrlimit(kind, (bound, bound))
        if resource.getrlimit(kind) != (bound, bound):
            raise RuntimeError("Limit not applied")

    def check():
        now = continuous()
        if now >= cutoff or abs(now - time.monotonic() - float(baseline)) > .5:
            os._exit(1)

    def arm(end):
        nonlocal cutoff
        check()  # A late update cannot revive an expired job.
        cutoff = float(end)
        check()
        signal.setitimer(signal.ITIMER_REAL, max(.001, cutoff - continuous()))

    def watch():
        while True:
            check()
            time.sleep(.02)

    def listen():
        with os.fdopen(os.dup(0), "rb", buffering=0) as updates:
            for line in updates:
                arm(line)
        os._exit(1)

    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    arm(deadline)
    threading.Thread(target=watch, daemon=True).start()
    threading.Thread(target=listen, daemon=True).start()
    extract(Path("input.y4m"), int(first), Path(f"clip-{int(first)//24 + 1:02}.y4m"), check=check)


if __name__ == "__main__":
    _child()
