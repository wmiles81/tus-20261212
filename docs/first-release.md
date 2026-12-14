# TUS on Coltrane

Use **TUS** in your home Applications folder or open [the local Desk](http://127.0.0.1:8765/) on the same Mac. The app uses its own WebKit storage. Each browser profile needs its own code. Keep the checkout drive mounted and trusted. The service runs this checkout directly and the clients share one registry in `~/Library/Application Support/TUS`. Keep that directory private and outside sync. Never forward the port or expose it remotely.

[Historical trailer review](local-desk.md) · [Private access](private-access.md) · [Phones and tablets](mobile.md) · [Supervised computing](compute.md)

## First setup

In Terminal, change to the checkout root. On Coltrane run

```sh
cd "/Volumes/OQP-Mirror/Software/TUS/tus-20261212"
```

If the app is already installed with the milestone 1 Python environment, skip the build. On a new Mac use macOS 13 or later, Xcode with Swift 5.9 or later and Python 3.10 or later. Create a dedicated environment if missing, then install dependencies and the local ad hoc signed app.

```sh
python3 -m venv "$HOME/.venvs/tus"
~/.venvs/tus/bin/python -m pip install -r requirements-dev.txt
bash clients/mac/package.sh
```

**Upgrading from milestone 1 with a paired Owner** · If you have never set an Owner confirmation passphrase, stop the service and use a private terminal. Run these commands one at a time. Supply the offline recovery secret at the prompt and choose a distinct 12–512 character passphrase. Existing sessions remain paired. Skip `pair`.

```sh
bash clients/mac/package.sh stop
~/.venvs/tus/bin/python -m tus passphrase
bash clients/mac/package.sh start
```

**If you already have a working Owner session and confirmation passphrase**, use **Access** from that Desk. Choose **owner** for full management, enter a distinct device name and reuse the registered **Machine ID** on the same Mac. Enter the Owner confirmation passphrase and select **Create pairing code**. Enter the code in the new client within five minutes. Skip terminal pairing. Terminal recovery replaces existing sessions.

**For a new Owner only**, keep the service stopped and use a private terminal without recording. Run the commands one at a time.

```sh
~/.venvs/tus/bin/python -m tus pair
~/.venvs/tus/bin/python -m tus passphrase
bash clients/mac/package.sh start
open "$HOME/Applications/TUS.app"
```

1. Save the recovery secret offline, separate from backups. Keep the five-minute pairing code handy.
2. At the passphrase prompts, enter the recovery secret and choose a separate confirmation passphrase of 12–512 characters. Never put secrets in shell commands, logs or chat.
3. Wait for the ready message. In **Pair this browser** enter only the pairing code and choose **Open Executive Desk**. In the app this pairs the app itself. Use **Setup and pairing** in its toolbar for help.
4. Use **Access** to pair a separate Owner browser. After issuing a brief, pair an operator in another profile with just that commission selected. Keep the Owner passphrase private.

If the initial code expires before first use, stop the service, repeat `pair`, then start again. If all trusted sessions are lost, stop, run `pair` with the offline recovery secret, start, redeem the code and enroll the other profiles again. To replace a forgotten passphrase, use `passphrase` while stopped with the recovery secret. Keep these operations on Coltrane.

## Start, stop and remove

Run `bash clients/mac/package.sh status` from the checkout to check the login job. The `start` command installs and loads `~/Library/LaunchAgents/local.tus.service.plist` for the current user. It also runs at subsequent logins. Quit TUS freely. You can reopen it from Finder without Codex, VS Code or a terminal. Operator dispatch still requires a separate active session.

Run `bash clients/mac/package.sh stop` to unload the service and remove its login job before backup, recovery, moving the checkout, upgrading or uninstalling. Check `lsof -nP -iTCP:8765 -sTCP:LISTEN` for any remaining listener. Wait for shutdown. Investigate unexpected listeners before connecting. Never enter a code in an unknown service.

If login startup fails, check that the drive and environment are available and background items are enabled. Run `stop` before trying the foreground alternative, `~/.venvs/tus/bin/python -m tus serve`. Leave that terminal open, then press Control-C to stop it. After fixing the cause, use `start` to restore login startup. Click **Reconnect** in TUS.

To remove the client, quit and move `~/Applications/TUS.app` to Trash. To update, quit, move the old bundle aside, rebuild, start and verify before discarding the old bundle. Removing the app leaves the registry and WebKit storage intact. To retire one client, use **Access** on another management device and choose **Revoke device** under **Enrolled clients**. Confirm the selected client. Preserve a verified backup and the corresponding recovery secret.

## Work and decisions

Use **New commission** to write the project and question, check all four assignments and issue the zero-cost brief. Open **Agents** for the lead and specialists. Expand a worker for the actual path, attempt, latest evidence and revision. A queued task waits for an operator. The Desk never starts a Codex session. An expired check-in leaves the current state unknown.

In the scoped profile use **Operator log**. Record intent, verify the receipt and refresh immediately before launching in Codex. The open commission checks for changes on focus and every 15 seconds while visible. A change can occur between checks. If launch is blocked, copy unsent notes before refreshing to see the latest log. If the lead leaves, reconcile unfinished specialists before a replacement starts. Record actual dispatch, acknowledgment, return, receipt and review with original evidence, timing, risks, dissent and gaps. Keep one item per line. Review the four specialist returns before the lead recommendation. For a stop, interrupt external work manually and document termination. Retain late returns separately.

Read the exact candidate, variant and linked evidence. Use the browser for binary downloads. **Send back** requests a focused revision. Preserve earlier versions. In a paired Owner session, acknowledge each advisory and confirm the selected revision, variant and purpose. A verdict uses the authenticated session. The confirmation passphrase is for issuing pairing codes in **Access**. If the Desk shows **Disconnected**, restore the connection and select **Retry**. Use **Check receipt** for an unconfirmed action. Check history before any new submission. Nothing queues offline. Approval records a decision only. CL01 stays historical.

## Backup and isolated recovery

Stop the service. Choose a new destination on a separate encrypted external filesystem you control. Verify encryption and access yourself. Preserve CL01 originals separately. Keep the applicable recovery secret for each backup.

```sh
~/.venvs/tus/bin/python -m tus backup "/Volumes/Encrypted/TUS-backup-01"
```

Replace the example volume and directory with your own. Check the verified UTC timestamp. Restart normally after backup. Hashes detect corruption but cannot authenticate a hostile replacement.

For recovery, first isolate the original host and any external workers. Never activate two writers. On the replacement Mac, use a fresh absent destination. For a drill use a separate private temporary destination and keep the live service off during any drill that uses its port.

```sh
fresh="$HOME/Library/Application Support/TUS"
~/.venvs/tus/bin/python -m tus --home "$fresh" restore "/Volumes/Encrypted/TUS-backup-01"
```

For a drill, use this alternative on the stopped Mac. Use a private, unsynced temporary location. Create only the parent so the destination is absent. Stop if any command fails. Use an isolated browser profile so pairing cannot replace your regular browser credentials.

```sh
drill=$(mktemp -d "${TMPDIR:-/tmp}/tus-drill.XXXXXXXX")
fresh="${drill:?}/registry"
~/.venvs/tus/bin/python -m tus --home "$fresh" restore "/Volumes/Encrypted/TUS-backup-01"
```

Inspect the report before proceeding. For a drill requiring login, use the backup’s recovery secret at the first prompt and the newly rotated drill secret for the second command. Keep the original secret for the live registry. Run each command separately.

```sh
~/.venvs/tus/bin/python -m tus --home "$fresh" pair --old-host-isolated
~/.venvs/tus/bin/python -m tus --home "$fresh" passphrase
~/.venvs/tus/bin/python -m tus --home "$fresh" serve
```

Stop the drill with Control-C before restarting normal service. Protect the drill copy as private data.

Read the report for missing, changed or unverified sources, dependent work, interrupted assignments and dispatch blocks. Recheck originals. For replacement, run `pair --old-host-isolated` only after confirming isolation of the old authority. Supply the original recovery secret and retain the rotated secret. Set a fresh passphrase with it, start the service and pair again. Use the same explicit `--home` before each CLI command for a drill, including foreground `serve`. Login startup always uses the default home. Old sessions and grants remain invalid. Enroll a new scoped operator, reconcile interrupted attempts with termination evidence and have the Owner confirm **Resume dispatch** before fresh intents.

## Private acceptance exercise

Use isolated records. Keep the [release exercise](superpowers/specs/2026-12-13-tus-design.md#first-usable-release-exercise) open until an Owner witnesses it. First interrupt a real test assignment, restart and check that the stop persists, termination is acknowledged and a late return leaves the candidate intact. Restore a verified trial backup to an absent home and inspect the gap report.

1. Close Codex. In TUS ask “Should we investigate a five-book revenge series for older readers?” Commission one recommendation from the Chief of Staff using existing evidence only. Verify queued status.
2. In a separate session dispatch the Chief and four actual specialists in waves. Inspect an acknowledgment and a waiting task in **Agents**. Discovery records KDSPY marketplace, query or category, collection date, source and clearly labeled estimates, or flags unavailable or stale evidence. Book Development tests one premise, Marketing identifies readers and Finance explains forecast limits. Check that the Chief links sources and retains dissent.
3. Close Codex and restart TUS. Via keyboard and VoiceOver follow the Desk and County directory to the same revision ID. Request one change in the browser. Verify waiting status. In a later operator session return a reviewed revision and retain the original. In a test copy verify a superseded late return leaves the candidate unchanged.
4. Close Codex again. Compare both versions in TUS and decide on the exact revision. Refresh the browser and verify the same verdict, one matching receipt and no assignment, charge, message or publication. Record private evidence and mark unwitnessed steps open.
