"""Optional County artwork, pinned to the approved v2 illustration."""

import hashlib
import os
from pathlib import Path

from .cl01 import open_original
from .db import validate_home


COUNTY_SHA256 = "15120cd1eaf3e377645ecadfe9cf9d569842f95a39826642e7dddf99a17db729"
_MAX_BYTES = 4_353_822


def county_png(home: Path) -> bytes | None:
    try:
        with open_original(validate_home(home), "art/county.png") as stream:
            if os.fstat(stream.fileno()).st_size > _MAX_BYTES:
                return None
            # Bound the read even if the file grows after fstat.
            content = stream.read(_MAX_BYTES + 1)
    except (OSError, ValueError):
        return None
    if len(content) > _MAX_BYTES or hashlib.sha256(content).hexdigest() != COUNTY_SHA256:
        return None
    return content
