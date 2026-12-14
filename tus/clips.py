"""The supervised trial supports exactly one Y4M layout and slice length."""

import os
import stat
from pathlib import Path

HEADER = b"YUV4MPEG2 W64 H64 F24:1 Ip A1:1 C420jpeg\n"

FRAME = 6 + 6144


def extract(source: Path, first_frame: int, output: Path) -> None:
    if type(first_frame) is not int or first_frame not in range(0, 288, 24):
        raise ValueError("Invalid clip offset.")
    fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_size != len(HEADER) + 288 * FRAME
                or stream.read(len(HEADER)) != HEADER):
            raise ValueError("Invalid synthetic source.")
        stream.seek(first_frame * FRAME, 1)
        fd = os.open(output, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as clip:
            clip.write(HEADER)
            for _ in range(24):
                frame = stream.read(FRAME)
                if len(frame) != FRAME or not frame.startswith(b"FRAME\n"):
                    raise ValueError("Invalid source frame.")
                clip.write(frame)
            clip.flush()
            os.fsync(fd)


def _child():
    """Isolated stdlib process. The alarm survives loss of its supervisor."""
    import resource
    import signal
    import sys
    import threading
    import time

    first, cpu, memory, size, deadline = sys.argv[1:]
    limits = [(resource.RLIMIT_CPU, int(cpu)), (resource.RLIMIT_FSIZE, int(size))]
    if sys.platform != "darwin":
        limits.append((resource.RLIMIT_AS, int(memory)))
    for kind, bound in limits:
        resource.setrlimit(kind, (bound, bound))
        if resource.getrlimit(kind) != (bound, bound):
            raise RuntimeError("Limit not applied")

    def arm(end):
        left = float(end) - time.monotonic()
        if left <= 0:
            os._exit(1)
        signal.setitimer(signal.ITIMER_REAL, left)

    def listen():
        with os.fdopen(os.dup(0), "rb", buffering=0) as updates:
            for line in updates:
                arm(line)
        os._exit(1)

    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    arm(deadline)
    threading.Thread(target=listen, daemon=True).start()
    extract(Path("input.y4m"), int(first), Path(f"clip-{int(first)//24 + 1:02}.y4m"))


if __name__ == "__main__":
    _child()
