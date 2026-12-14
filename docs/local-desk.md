# Open the local Executive Desk

Use a terminal on Coltrane, starting at the repository root. The Desk reads the historical Claire and Lucy trailer review. Pair each app or browser profile separately. For additional clients, use **Access** on an enrolled management device with an [Owner confirmation passphrase](first-release.md#first-setup). The review cannot record a decision, dispatch work or spend money.

## First run

Use Python 3.10 or newer. Create an external environment once, then activate it in each new shell.

```bash
python3 -m venv "$HOME/.venvs/tus"
source "$HOME/.venvs/tus/bin/activate"
python -m pip install -r requirements-dev.txt
```

For a rehearsal, keep the same terminal and private temporary home throughout the run. First try a clean checkout. Then repeat with a **fresh** temporary home and the complete source on Coltrane.

```bash
desk_home="$(mktemp -d)"
python -m tus --home "$desk_home" import-cl01 --source Last-Light/Claire-and-Lucy
python -m tus --home "$desk_home" pair
python -m tus --home "$desk_home" serve
```

Keep the first recovery secret offline. Paste **only the pairing code** into [the Desk](http://127.0.0.1:8765/) within five minutes. The code works once. Keep the terminal running while you review. You can close Codex and VS Code when using an independent terminal.

For continued use, omit `--home "$desk_home"` from **all** commands to use the private default home under `~/Library/Application Support/TUS`. Keep this home outside version control and cloud sync. Never put codes or secrets in command arguments, screenshots, logs or support requests.

## Review CL01

- On a clean checkout expect **incomplete**, a missing v4 project and unverified links. No earlier cut is selected. Restore the original project, reports, `Performance-Media_v4` and `Voice-Auditions_v1` together. Keep the source in place after import. Only metadata and verification hashes are stored in the private home.
- Choose **Open review** or follow **Last Light → Lamp House → Perry Nance → CL01**. Check the revision, six resident reports, separate operator credit and open Owner selection. Review Della’s second-cup finding and the limits of the framing.
- The two portrait clips are silent reaction sources. Expand the opening shots, voice auditions or LTX camera takes separately. Use a browser with MP4 playback support. LTX holds camera takes only.
- For the complete dialogue edit on Coltrane, use **File → Open** inside FilmCraft and select `Last-Light_Claire-and-Lucy_Performance_v4.fcproj` in the commission folder. Confirm sequence **38 · Cast 1 A**. Use **»** beside the sequence name to compare Cast 1 B for Claire’s reaction and Cast 2 A for voices. Press Home, then Space. Avoid saving over the pinned original.
- If FilmCraft is unavailable, the Desk still shows verified material and historical records. Missing or changed originals cannot be previewed. Restore the pinned bytes before refreshing. If a reimport finds different bytes, the Desk shows the import mismatch alongside the current original’s availability. Import the matching original again to clear the discrepancy.

## Find work in the County

Open **Executive Desk → County** with an Owner profile that can read the full directory. Choose **Last Light** and expand **Perry Nance → CL01 · Historical review**. Compare the Performance v4 label and open Owner selection with **Open review** at the Desk. For the search route, type **Perry** in **Search County**. Search spans workplaces, residents, appointments, divisions and services. Choosing a workplace clears the search. **All workplaces** restores the full list.

Workplace determines where a resident appears. A recorded home appears separately. **County Seat** is The Commons. Studio City houses the major studio for adaptations and full productions. Last Light makes trailers only. The Last Straw is decorative.

The eight workplace buttons work with Tab and Enter. Selecting one moves focus to the resident count. Tab to a resident and press Enter to open their work record. On narrow screens or with enlarged text, the same buttons form a grid. Missing or changed art leaves the directory and grid available.

### Optional private illustration

If you have the approved `Illustrations/TUS-The-Creative-County_v2.png`, stop the service and use the same activated terminal and temporary home as above. The only installation path is `art/county.png` beneath the service home. For a continued installation, first set `desk_home="$HOME/Library/Application Support/TUS"`. The following verifies the SHA-256 digest before copying and refuses to replace an existing file.

```bash
python - "${desk_home:?Choose the existing TUS home first}" <<'PYTHON'
import hashlib, os, sys
from pathlib import Path
from tus.county import COUNTY_SHA256
from tus.db import validate_home

source = Path("Illustrations/TUS-The-Creative-County_v2.png").read_bytes()
if hashlib.sha256(source).hexdigest() != COUNTY_SHA256:
    raise SystemExit("Unexpected County illustration. No copy made.")
art = validate_home(Path(sys.argv[1])) / "art"
os.umask(0o077)
art.mkdir(exist_ok=True)
if art.is_symlink():
    raise SystemExit("Use a private art directory without links.")
with (art / "county.png").open("xb") as output:
    output.write(source)
PYTHON
```

Restart the service with the same home and reopen **County** on a wide screen. The service checks the artwork again on each request.

## Restart or reconnect

Stop with Control-C before importing or using terminal recovery. To check repeatability, run the same import and service commands with the same home. Expect `unchanged` after an identical complete import, one CL01 and the same paired browser. If the connection drops, restart the service and select **Retry**.

A session lasts up to 30 days. The Desk requires both its browser cookie and a separate pairing proof kept in local storage for `http://127.0.0.1:8765`. Browsers paired with the earlier cookie-only version must pair again. Clearing cookies or site data, closing a private browsing session or moving browsers may require pairing again. Use **Access** from another trusted management device if available. If all trusted sessions are lost, stop the service, run the same pair command and provide the recovery secret at the terminal prompt when requested. Start the service and enter the fresh code. Redeeming a terminal recovery code revokes all existing sessions.

## Automated checks

```bash
python -m playwright install chromium
python -m pytest tests -q
```

Browser tests use synthetic evidence, temporary homes and isolated loopback ports. They exercise navigation and evidence handling without opening an editor.
