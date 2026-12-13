# Access, oversight and recovery

**Owner decisions.** One human Owner runs one company on Coltrane. Desktop, browser, phone and tablet clients support both companion and full management use within role and device limits. Remote access requires a private encrypted network and an authorized device. TUS has no public endpoint, invitations or additional human accounts. Other Macs can contribute computing capacity separately.

## Proposed permissions

The Commons service checks each request, including reads and file downloads. Require a current authenticated session, active role, enrolled device, permitted resource and action, and any required delegation. Apply the narrowest limit. Reject missing or expired authority. Recheck the expected revision and permissions when committing a change. A hidden button alone offers no enforcement.

| Role | Permitted within assigned scope |
| --- | --- |
| Owner | Set strategy, appoint residents, allocate budgets, manage access, decide exact candidates, authorize release and stop work. |
| Executive | Coordinate approved commissions across named divisions and propose allocations. |
| Division Head | Assign work and allocate resources within the division’s mandate and grant. |
| Department Head | Route approved tasks to specialists and receive handoffs. |
| Specialist | Read assigned inputs, submit proposals and return work for the assigned attempt. |
| Reviewer | Inspect evidence and record a technical verdict on a specific revision. |
| Observer | Read permitted summaries and evidence. |
| Inspector General | Examine authorized records and report findings directly to the Owner. The dotted line leaves the solid-line manager unassigned. Divisions can respond but cannot suppress findings. |

Only the human Owner can issue an Owner verdict. A resident appointment, job title or chat message grants no access by itself. An operator records handoffs under its own identity. A compute service receives only the files and actions required by its authorized job. Neither can impersonate the Owner. Creative approval alone never starts production, spending or publication.

## Proposed device controls

1. Establish the Owner locally on Coltrane and retain a recovery credential separately. Pair each new app or browser with a single-use, expiring challenge approved on a trusted management device. Show the requested permissions before enrollment.
2. Start a companion with inspection rights. Explicitly enable individual controls such as deciding a revision or stopping work. Management can include commissioning, budgets, appointments and device administration. A device cannot raise its own limits. Require another authorized management device or local recovery.
3. Require fresh Owner authentication for access changes, increased financial limits, release authorization and recovery. Bind confirmation to the precise proposed change. Keep emergency stop immediately available to an authorized session.
4. Manage client and compute enrollment separately. Marking a machine lost revokes both, denying subsequent requests and job renewals. Show unconfirmed stops until reconciled. Avoid persistent private media caches by default. Revocation cannot recall previously downloaded files.

Record successful changes and denials with UTC time, actor, device, action, target, revision, request ID, applicable grant and outcome. Commit business changes and their history together. Preserve corrections as new entries. Exclude secrets, private text and raw media from logs.

## Proposed recovery and acceptance checks

Keep live records outside Git and synchronized folders. Back up a consistent registry, private evidence and matching hash manifest to encrypted storage off Coltrane. Identify separately backed-up originals and show the last verified backup time. Keep recovery material apart from the backup.

| Exercise | Required result |
| --- | --- |
| Request a budget increase from a review-only phone after fresh authentication. | Deny and record the attempt. A permitted management phone can make the same change after confirmation. |
| Revoke client access on a paired Mac during a job, then mark it lost. | The old session loses access first. Compute renewal fails after machine loss. A disconnected worker’s status remains unconfirmed. |
| Restore onto an isolated replacement Mac with one missing asset. | Verify database integrity, relationships and hashes. Flag dependent work and preserve past decisions. Suspend grants and reconcile attempts and reservations before any restart. |
| Transfer authority after loss or migration. | Isolate the previous host, rotate credentials and re-enroll devices before enabling one replacement authority. Restored sessions cannot reconnect or replay work. |
