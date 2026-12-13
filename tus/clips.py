"""The supervised trial supports exactly one Y4M layout and slice length."""

import os
import stat
from pathlib import Path

from .batches import HEADER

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
