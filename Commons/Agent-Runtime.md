# How residents take assignments

[System architecture](Architecture.md) · [Corporate charter](Charter.md) · [Resident records](Residents.md)

**Operator-assisted dispatch.** A designated operator coordinates a live Codex session. A queue entry alone cannot launch a worker. No background dispatcher, automatic status feed or cross-session worker recovery has been demonstrated.

## What the Owner sees

**Before the service exists**, trial one manual queue in a private project index, readable in VS Code and kept outside public Git and synchronized folders. Leads supply updates to one designated operator who records them. Show decisions and stalled work first. Retain a history of attempts under each task.

**At cutover**, pause edits, import the entries and evidence once and reconcile outstanding attempts. Historical entries cannot trigger dispatch. Replace the manual table with a read-only view of the [registry](Records.md). The Commons service becomes the sole writer. The operator submits updates through it. The Executive Desk and the project index show the same queue.

| Queue entry | Information to display |
| --- | --- |
| Project and commission | Purpose, authorized result, accountable lead, limits and brief link |
| Task | Requested outcome, assigned resident, dependencies, reviewer and next action |
| Attempt | Attempt ID, actual session and worker path when available, acknowledgment, last verified status, timestamp and next check |
| Handoff | Exact revision, link, checks, omissions, cost or unknown, and recipient |
| Decision | Reviewer, scope, verdict, evidence and revision. Show the Owner’s decision separately. |

A project may have several commissions. Each task belongs to one commission. Retrying a task adds an attempt. Revising an output adds a revision. Preserve the earlier handoff and decision even when the same resident returns.

## Dispatch and return

1. **Queue.** The primary agent handles company-wide choices, conflicts and integration. Delegate every separable assignment to a subagent, including testing and independent review. A commission lead may delegate within the authorized scope. Mark the task **queued** until a worker is available.
2. **Record intent.** Check authority and capacity. Save a pending dispatch request with task ID, attempt number, intended resident and brief revision before any launch. A repeated request for that attempt returns the existing record. Pending intent earns no work credit.
3. **Dispatch.** Use Codex’s subagent controls to start the resident or send a follow-up to an available prior worker. Provide the resident ID, field guide, role instructions, relevant work history, task and attempt IDs, exact inputs, owned outputs, limits and reviewer. Record the actual session and worker path once known. Mark **working** only after the worker acknowledges this assignment.
4. **Coordinate.** With four active slots including the primary agent and a producer, two specialists can work concurrently. Queue the next specialist until a slot opens. Assign separate outputs. Only the designated operator controls a shared application at a time. Record the saved state and release control before another worker takes over.
5. **Review.** The worker returns evidence to the lead. Mark **handed off** and open the returned revision. Record acceptance for a stated purpose or send back a specific correction. Keep release and spending decisions within the [delegated limits](Charter.md#entrepreneurial-authority). Scripted checks and simulated memories cannot serve as worker receipts.

## Re-entry and failure

On return, reconcile pending requests with session receipts, reachable workers, saved files and running jobs. A launch may have succeeded just before an interruption. Attach any matching worker to the original attempt. If launch is uncertain or the worker misses a check, show **unknown** with the last confirmed time. Check status before another dispatch. Separately mark overdue [service evidence](Connections.md) **stale**. If a missing input prevents work, mark the task **blocked**, name the person who can resolve it and continue independent work.

Before retrying, establish whether the prior attempt can still write, spend or deliver. Reconcile partial outputs and any charges. Hold conflicting actions if the outcome remains uncertain. Record the failure or interruption, then open a new attempt within the remaining authority. Never repeat an external delivery merely because its acknowledgment is missing.

**Late return.** Match the handoff to its original attempt, retain the revision and reconcile costs there. Flag it for review by the lead. A superseded worker’s return cannot replace the current candidate, change an existing decision or restart dependent work.

If the original worker is unavailable, give a replacement the same resident ID and permitted context, record its new path and recheck provider access and costs. Ask it to identify the current revision, scope and outstanding decision before resuming. A matching display name alone cannot establish continuity.

## Recorded example · Claire and Lucy

On 13 December 2026, Perry Nance [acknowledged commission CL01](../Last-Light/Claire-and-Lucy/Perry-Brief_v1.md) at 18:40:06 UTC. He assigned the six-line extract to Roz Fine. Her [handoff](../Last-Light/Claire-and-Lucy/Roz-Extract_v1.md) records worker `/root/perry_nance/roz_fine`, one draft and work from 18:40:18 to 18:41:26. At 18:42:04 Perry [accepted revision v1](../Last-Light/Claire-and-Lucy/Perry-Review_v1.md) for direction and voice planning.

Perry then assigned Kit and Sol separate outputs in the local `Perry-Performance-Brief_v1.md`. The local v4 review (`Perry-Performance-Review_v1.md`) recommends a cast and reaction. The Owner’s selection remains open. These records establish real delegation and review. The first queue trial should also show a second session recovering a blocked task without duplicating its work.
