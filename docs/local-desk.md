# Open the local Executive Desk

Use a terminal on Coltrane, starting at the repository root. The Desk reads the historical Claire and Lucy trailer review. Only one local Owner browser can be paired at a time. The review cannot record a decision, dispatch work or spend money.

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

## Restart or reconnect

Stop with Control-C before importing or issuing another code. To check repeatability, run the same import and service commands with the same home. Expect `unchanged` after an identical complete import, one CL01 and the same paired browser. If the connection drops, restart the service and select **Retry**.

A session lasts up to 30 days. The Desk requires both its browser cookie and a separate pairing proof kept in local storage for `http://127.0.0.1:8765`. Browsers paired with the earlier cookie-only version must pair again. Clearing cookies or site data, closing a private browsing session or moving browsers may require pairing again. Stop the service, run the same pair command and provide the recovery secret at the terminal prompt when requested. Start the service and enter the fresh code. Redeeming it revokes the earlier session.

## Automated checks

```bash
python -m playwright install chromium
python -m pytest tests -q
```

Browser tests use synthetic evidence, temporary homes and isolated loopback ports. They exercise navigation and evidence handling without opening an editor.
