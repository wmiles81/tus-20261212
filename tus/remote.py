"""Optional TLS proxy destination. A DNS name does not prove network privacy."""

import json
import os
import re
import stat
from pathlib import Path


_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_ORIGIN = re.compile(rf"https://((?:{_LABEL}\.)+[a-z]{{2,63}})(?::([1-9][0-9]{{0,4}}))?/?")


def private_origin(home: Path) -> str | None:
    """Read a single origin without following links or waiting for a FIFO."""
    try:
        fd = os.open(home / "remote.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            raw = os.read(fd, 4097)
        finally:
            os.close(fd)
        if len(raw) > 4096:
            return None
        # Keep duplicate keys visible. A JSON array cannot manufacture a tuple.
        pairs = json.loads(raw.decode(), object_pairs_hook=list)
        if not isinstance(pairs, list) or len(pairs) != 1 or not isinstance(pairs[0], tuple):
            return None
        key, value = pairs[0]
        match = _ORIGIN.fullmatch(value) if key == "origin" and isinstance(value, str) else None
        if not match:
            return None
        host, port = match.groups()
        if len(host) > 253 or host.endswith(".localhost") or (port and int(port) > 65535):
            return None
        return "https://" + host + (":" + port if port and port != "443" else "")
    except (OSError, ValueError, RecursionError):
        return None
