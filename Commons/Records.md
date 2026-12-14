# TUS records and recovery

[System architecture](Architecture.md) · [Authority](Charter.md) · [Residents](Residents.md) · [Services](Services.md)

**Proposed design.** After a restart the Owner should see the last confirmed result, who produced it, which exact revision needs a decision, what it cost and which claims still need checking. Entering through a village or the Executive Office opens the same record.

During the [first queue trial](Agent-Runtime.md), leads send updates to one designated operator who records them in the private project index. At cutover, pause edits, import the entries and evidence once and reconcile outstanding attempts. Historical entries cannot trigger dispatch. The Commons service becomes the sole writer. The operator submits updates through it, and the index becomes a read-only view of the registry.

## Where information lives

- **One local service writes the registry.** The Owner interface submits commands. The operator passes scoped briefs to real subagents and returns their receipts and evidence to the service. The service authenticates the caller, checks authority and expected record version, then commits the change and its history together. Repeating a request ID with the same payload returns the original result. Reject reuse with different content.
- **SQLite holds relationships and history.** Keep the live database in private local application storage outside the public checkout and sync folders. Enable foreign keys on every connection. Give each record a stable ID. Record who changed what, when in UTC, under which authorization and for which request. Corrections preserve earlier evidence.
- **Files hold the work.** Preserve creative originals at their source. Register exact revisions by file ID, logical root, relative path, byte count, SHA-256 and visibility. Keep private evidence and approved snapshots in access-controlled local storage. Link credentials by reference to the system keychain. Exclude private paths, raw transcripts, manuscripts and secrets from public exports.

## What a record proves

| Record and key | Required links and rules |
| --- | --- |
| Project → commission → task | One project can have several commissions. Each commission names its remit, division, brief revision and accountable lead on acceptance. Each task belongs to one commission and records inputs, output rights, reviewer and due check. |
| Resident → appointment | Keep the person’s ID independent of home, employer and model. Date each position and grant. Distinguish administrative reporting from the Inspector General’s dotted line to the Owner. |
| Attempt · task ID + attempt number | Save a dispatch request before asking the runtime to start work. Record actual session, worker path, resident, provider, model, acknowledgment and outcome as observed. A retry gets a new attempt. A pending request earns no work credit. |
| Handoff · handoff ID | Link the attempt, recipient, exact outputs, checks, omissions and acknowledgment. Keep delivery, receipt and review as separate events. Credit operator contributions explicitly. |
| Revision · artifact ID + revision ID | Preserve the prior revision, source revision IDs and a manifest of file hashes, including linked media. A candidate identifies its commission, exact revision and any selectable variant. A new file at the same path cannot inherit approval. |
| Review · review ID | The designated reviewer signs off on a specific check against the exact revision. Record the reviewer, scope, findings and evidence. Technical acceptance leaves the Owner’s decision open. |
| Owner decision · decision ID | Each new verdict requires a direct, authenticated action by the Owner on the current candidate and variant. Record actor, scope, verdict, reason and evidence. Preserve prior decisions. The operator may attach receipts and evidence only. Release also requires the selected destination and permitted use. |
| Dependency · obligation ID + consumer ID | Each provider can serve many consumers. Link the source revision or service, next check, fallback and observations. Keep result, evidence, observation time and expiry. Show stale evidence and unknown monitoring separately. |
| Authorization → cost entry | Bind a grant to issuer, recipient, action, resources, period, ceiling and any parent grant. Check expiry, revocation and remaining authority before each action. Reserve authorized spend atomically. Record estimates, commitments and actual usage by attempt, unit and receipt. Missing charges stay unknown. |

Keep social memories and simulation checkpoints in a separate private store with participant visibility and their own cost allowance. Only an explicitly submitted proposal enters the work queue. It carries no approval or professional credit.

## Restart and recovery

1. **Save safely.** Stage returned files, verify their hashes and move them to unique durable locations before committing references. After interruption, reconcile unmatched files against the request history. Preserve uncertain material for review.
2. **Reconcile work.** Reload briefs, decisions, dependencies, grants and reservations. Check outstanding attempts against runtime receipts. An open application, live worker, permission to control a window or completed purchase cannot be inferred from a saved status. Hold uncertain actions for reconciliation before retrying or releasing funds.
3. **Verify the evidence.** Resolve logical roots on the current machine and recheck hashes. If an input is missing or changed, flag dependent outputs and retain their decision history. Recompute freshness using the current time. Show unknown when the monitor itself cannot be verified.
4. **Restore together.** Pair a consistent SQLite backup with the matching private file manifest and retained evidence. Include external originals in the project’s backup plan. Restore to an isolated location, validate database integrity, foreign keys and referenced hashes, then reconcile activity since the backup before resuming dispatch.

## Example and acceptance checks

In [CL01](../Last-Light/Claire-and-Lucy/README.md), Perry recommended Cast 1 A. Inez returned one FilmCraft project containing three sequences. The proposed record would identify v4, its media manifest and the selected sequence separately. The Owner’s choice remains open. A decision on Cast 1 A would cover neither Cast 1 B nor a later edit.

| Exercise | Expected result |
| --- | --- |
| Restart after dispatch but before acknowledgment. Replay the same request. | One pending attempt remains. Reconcile with the runtime before starting another worker. |
| Change one linked WAV while keeping its filename. | The affected sequence fails verification. The earlier decision and original hash remain visible. |
| Expire a shared research result, then interrupt the monitor. | Both consumers see stale evidence and unknown monitoring. Independent editorial work can continue. |
| Record a valid technical review, then attempt an Owner verdict through the operator. | The review stands. The service rejects the proxy verdict and leaves the candidate awaiting the Owner. |
| Request a charge exceeding its grant. | The service rejects the request and records the reason. No charge follows. |
| Restore on another machine with a missing private file. | The Owner sees the affected work and the recovery gap. Other users see only evidence they may access. |

## What the prototype covers

The [registry](registry.sql), [baseline](baseline.sql) and [in-memory tests](test_registry.py) explore routing, historical assignments, revision decisions and service freshness. The baseline combines Book Development and Publishing, and covers only part of the [division directory](Divisions.md). The prototype stores paths, allows one consumer per service and one verdict per commission revision. It lacks the proposed service, durable execution history, authorization checks, cost accounting, private evidence controls and recovery workflow. The exercises above are acceptance criteria for future implementation.

Run `python3 Commons/test_registry.py` from the checkout root. The test always checks the tracked [CL01 records](../Last-Light/Claire-and-Lucy/README.md) and six worker identities. The separate v4 check skips only when the local performance records and media folders are absent. A partial handoff fails the check. Keep those files together under `Last-Light/Claire-and-Lucy/` on the production Mac. Use the [Desk import](../docs/local-desk.md) to verify the linked media.
