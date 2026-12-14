# Supervise a twelve-clip trial

Use an isolated company and synthetic material. **Keep a person at each running terminal on AC power.** Closing the Desk leaves Coltrane running. Unattended execution is disabled. On macOS the supervisor samples resident memory and checks peak use afterward. A transient overrun is possible. No paid calls, retries, resident credit, creative approval or follow-up dispatch are authorized.

## Prepare the machines

1. Follow [Coltrane setup and recovery](first-release.md) for the local service, Owner pairing and confirmation passphrase. Keep the service running. In **New commission**, issue a zero-cost test brief. Open the resulting live commission and select **Compute**. CL01 is historical.
2. Start locally. In **Access**, identify the Owner registration on Coltrane. Record its machine ID privately. Register each additional physical Mac under a distinct machine ID by pairing a companion browser through [private access](private-access.md). Use the same ID for every browser or app on that Mac. Never copy the registry, recovery material, browser session or worker credential between Macs.
3. On each worker, open Terminal in the same trusted checkout. Use the host's Python environment locally. On a second Mac install Python 3.10+ and, if needed, run the following from the checkout. Skip the host setup, service and login job there.

   ```sh
   python3 -m venv "$HOME/.venvs/tus"
   ~/.venvs/tus/bin/python -m pip install -r requirements-dev.txt
   ```

4. Create a fresh private worker home for each trial enrollment. Keep the terminal open and record its path privately. Temporary storage may be purged. Preserve evidence on private encrypted storage before ending the trial.

   ```sh
   trial=$(mktemp -d "${TMPDIR:-/tmp}/tus-worker.XXXXXXXX")
   printf '%s\n' "${trial:?}"
   ```

5. For the second Mac only, first verify the encrypted network, proxy, isolation from public access and exact HTTPS address as in [private access](private-access.md). The proxy must preserve Authorization, Host and Origin, accept a 210000-byte body and forward to 127.0.0.1 without logging credentials or bodies. Use a certificate trusted by the Python HTTPX client. Never bypass certificate checks. In the worker home create a private regular file named `remote.json` (mode 600) with only the approved origin, matching Coltrane's file. Replace this example before use.

   ```json
   {"origin":"https://desk.example.test"}
   ```

The backend trusts the configured loopback proxy to enforce private TLS. A matching DNS name alone cannot verify the network. The Owner checks the physical machine. The service verifies possession of its independent credential and a challenge-specific sample extraction. There is no hardware attestation.

## Pair and authorize

In **Compute**, expand **Enroll a local worker** or **Enroll a worker**. Verify the machine ID and any connection choice. Select Coltrane loopback for local work or the exact private HTTPS origin for the second Mac. Inspect the extractor version, input and output roots and limits. Confirm **Issue worker code** with the Owner passphrase. Within five minutes run the matching command on that Mac and enter the single-use code at the hidden prompt. Keep codes and `worker/worker.json` out of chat, logs and source control.

On Coltrane use

```sh
~/.venvs/tus/bin/python -m tus --home "${trial:?}" worker pair
```

On the second Mac use

```sh
~/.venvs/tus/bin/python -m tus --home "${trial:?}" worker --private pair
```

Include `--private` immediately after `worker` for all other remote commands below. The worker checks the saved origin. If the route changes, revoke the old enrollment, reconcile reservations and use a new home and code. A lost pairing reply requires checking Compute before issuing another code.

Refresh Compute. Check each Mac's ID, connection, last contact and one available slot. An idle slot is capacity only. Verify reachability separately. Pause any unwanted workers before granting. Review the exact machine list, commission revision, twelve named destinations, input hash, 24 frames per clip, one concurrent job per host, 3 CPU seconds and 256 MiB per task, batch totals, zero cost and UTC deadline. Confirm **Authorize 12 clips**. Copy the grant ID and frozen revision from **Grant history**. A grant alone launches nothing.

## Run and inspect

Substitute the exact commission ID, revision and grant ID. For the closed-client exercise close the apps, browser and Codex after granting, keeping the service and supervised worker terminal open. Type RUN at its prompt.

```sh
~/.venvs/tus/bin/python -m tus --home "${trial:?}" worker run C1 1 GRANT_ID
```

For one task append `--task 1` to a fresh grant command. The default requests 1 through 12 serially. A refusal, blocked input or held return stops the sequence. Never restart a sequence blindly. Check Compute after a failure.

If a Mac was busy, **Queued work** shows the latest capacity refusal per unclaimed task. Nothing runs automatically. Check the grant and free slot before requesting that single task again with `--task`. The entry clears when a worker claims it or the grant expires or is revoked. Replaying the refused request ID always returns the same conflict.

Keep both clocks synchronized. Coltrane sets the lease interval. The worker subtracts the full round trip and reserves one second for shutdown. A start or renewal with more than 750 ms of clock difference or round-trip time fails. The service allows the same clock difference for ordered worker timestamps while enforcing its own expiry without grace.

Reopen the Desk and refresh **Compute**. Inspect the grant, hosts, attempts, last contact and files. Expect twelve distinct **awaiting review** entries. Download each file in a browser, compare `shasum -a 256` with its verified hash and inspect the 64×64 Y4M frames. Match each attempt ID to `worker/attempts/ID/` in the trial home. Preserve claim, start, acknowledgment, process, return and final receipts when present. A held file has no review credit. The CLI rejects task 13. Service-side scope denials are tested separately.

## Stop and recover

* To pause on a worker, open another terminal in the checkout, set `trial` to that same private path and run `~/.venvs/tus/bin/python -m tus --home "${trial:?}" worker pause C1`. The pause marker persists even when contact fails. Before accepting fresh work use `worker resume-local` and resume the worker separately in Compute.
* In Compute pause a host, revoke a grant or revoke worker enrollment as needed. Revoking a browser in Access leaves paired compute independent. Reporting the machine lost from another trusted device revokes both. Keep the old evidence. A revoked worker cannot deliver.
* **Emergency stop all dispatch** invalidates grants company-wide. Refresh to distinguish **stop requested** from **unknown** after contact loss. Neither confirms shutdown. Workers check cancellation, renew every five seconds and enforce leases of at most fifteen seconds with one second reserved for shutdown. Earlier limits win. Never resume a saved process after disconnect, sleep or service restart.
* If a reply disappeared and `return.json` exists with valid credentials, use `~/.venvs/tus/bin/python -m tus --home "${trial:?}" worker deliver ATTEMPT_ID`. This resends only the saved return. Expect one receipt and one file or a held result. Preserve local partials if delivery is impossible.
* In **Grant history** expand **Interruption and accounting**. Request cancellation for active or unknown work. Inspect `process.json`, process exit, timing, hashes, measured CPU nanoseconds and peak memory bytes. Verify no launch separately if there is no process receipt. Match any stored output and record a local partial hash if necessary. Release the reservation only after confirming termination or no launch, checked files, known usage and zero cost. Uncertainty keeps the reservation. After a restore follow [isolated recovery](first-release.md#backup-and-isolated-recovery). Reconcile before resuming dispatch, re-enroll workers as necessary and authorize a fresh grant.

## Witness record

Keep timestamps, host IDs, versions, grant and attempt IDs, result hashes and observations outside the repository. Exclude secrets. Use new isolated grants for each exercise. A fast clip can finish before interruption. Record a missed timing window as unverified.

| Exercise | Required observation | Evidence here |
| --- | --- | --- |
| Local and remote authorization | Wrong route, credential, host or sample refused. Browser revocation allows renewal. Machine loss denies renewal and claims. | Loopback and private HTTPS passed on one Mac. Physical network isolation unverified. |
| Two Macs request the same task simultaneously with `--task 1` | One reservation. Interrupt Coltrane between claim and start acknowledgment, restart the same home and inspect that attempt before any new work. No duplicate launch. | Physical pair unverified |
| Disconnect an active worker and issue emergency stop | Observe uncertainty, local shutdown by expiry, preserved partials and no automatic restart. Reconnect and check any late result stays held. | Physical disconnect and sleep unverified |
| Stop from a permitted installed mobile client | Verify the stop receipt, worker shutdown and fresh-grant requirement independently per platform. | Installed Android tablet emulator passed. Physical devices and iOS remain unverified. |
| Close all clients and Codex during supervised work | Twelve verified outputs, no additional task or spend. | CLI completed with clients disconnected. Codex stayed open. A human witness with Codex closed is still needed. |

### Isolated observations on December 13, 2026

At `86fa8d4`, the supervised CLI ran once over loopback HTTP and once using `--private` through a TLS 1.3 proxy on the same Mac. The temporary worker process used a test CA and DNS mapping. Both runs verified all 288 frames across twelve files and refused a thirteenth task and a paid call. Certificate checks rejected an untrusted CA and a mismatched name. The service denied a wrong Origin, a private token presented over loopback HTTP and a worker request for the Desk. A separate forced worker timeout left a partial file that was held and reconciled.

At `718a289`, the installed Android app on an Android 15 (API 35) tablet emulator issued an emergency stop during an artificial worker connection failure. A test extractor stalled under the real CLI supervisor. The Desk showed **stop requested**, then **unknown**. The child exited before lease expiry, as verified locally. Resuming dispatch left the old grant revoked and a new claim under it failed.
