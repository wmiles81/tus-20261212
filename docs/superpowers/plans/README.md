# TUS · Build sequence

**Six approved plans implemented through `fd07895` · Owner acceptance open**

Start with the [Mac and browser guide](../../first-release.md). The original plans below preserve the intended sequence and checks. Their checkboxes describe the work as assigned. The table summarizes what the trials established.

| Plan | Evidence | Still open |
| --- | --- | --- |
| [1 · Local Desk](2026-12-13-tus-01-desk.md) | The [historical review](../../local-desk.md) shows the Last Light contributions and candidate sequences. | Owner walkthrough with Codex closed and a creative decision on the trailer. |
| [2 · Work and decisions](2026-12-13-tus-02-work.md) | The Mac app is installed. Real subagents returned a recommendation. An isolated copy recorded approval of a revision. | The original recommendation awaits the Owner. Witness the [release exercise](../../first-release.md#private-acceptance-exercise) with Codex closed for the Owner steps. |
| [3 · Private management](2026-12-13-tus-03-access.md) | Isolated trials verified TLS and access revocation. A second Mac paired over [private HTTPS](../../private-access.md) as a read-only companion restricted to C1. | Independently verify denial from outside the private network. Test app and browser revocation separately on the second Mac. |
| [4 · Installed mobile apps](2026-12-13-tus-04-mobile.md) | iPhone and iPad simulators and Android phone and tablet emulators ran the apps. The iPad simulator passed the Dynamic Type recheck. | Verify [all four physical device classes](../../mobile.md), decisions, VoiceOver and TalkBack. |
| [5 · Computing resources](2026-12-13-tus-05-compute.md) | [Supervised runs](../../compute.md) over HTTP and private TLS loopback on one Mac produced twelve matching clips. An Android tablet emulator requested a stop during a connection failure. | Repeat across Macs and verify stop from a physical device. Unattended operation remains disabled. |
| [6 · Illustrated County](2026-12-13-tus-06-county.md) | Verified the v2 artwork and matching revisions through the Desk, directory and workplaces. | Witness accessible navigation with the Owner. Social simulation stays off. |

## Operational checks · 14 December 2026

- **Operator log** in `6bc32ce` guides the operator to the next step after a confirmed receipt. Use **Refresh before launch** after recording intent. The operator still launches workers and submits each event manually.
- **Live C1** has five reviewed attempts and no Owner decision. At verification, the host had recorded 26 successful reads from the second Mac’s companion enrollment. The isolated trial’s approval applies only to that trial. The [Owner walkthrough](../../first-release.md#private-acceptance-exercise), cross-Mac compute and physical mobile checks remain open.
- **Separate division checks** cover a [private full-length reading proof](../../../Commons/Divisions.md#publishing) and [one manual KDSPY query](../../../Commons/Services.md#worked-example--discovery-and-kdspy). Neither changed C1 or authorized release. [Reader experiments](../../../Commons/Reader-Experiments.md) remain a proposal.

## Engineering choices

Use a single Python service with FastAPI and SQLite on Coltrane. Share the browser interface across the Mac and installed mobile clients so that the same record and permission checks govern every route. Start with loopback access. Require private encrypted transport and device enrollment before extending access off the host. These are implementation choices within the approved design.

Keep source material separate from the application. A fresh checkout can exercise the software with synthetic fixtures. The real CL01 demonstration requires the local v4 project, linked media and handoff records. The illustrated County requires the current v2 artwork. Missing evidence must stay visible. Exclude private material from commits and from public test reports.

## How to run the work

Give each task to an actual subagent with the approved design, its plan and the interfaces it relies on. Keep review independent. Record the changed paths, exact test results, limitations and commit for each task. The primary agent coordinates shared files and verifies the integrated result. Keep the benchmark cleanup, personal annotations and other unrelated edits out of implementation commits.

Use isolated data for interruption, authorization and restore tests. Keep acceptance receipts outside the repository. Distinguish automated tests, witnessed device checks and real subagent work. A skipped device check remains open. The five-book research question is an internal acceptance exercise. It grants no authority to produce books, buy services or publish.

**Design references** · [Approved system design](../specs/2026-12-13-tus-design.md) · [Clients](../specs/tus/Clients.md) · [Security](../specs/tus/Security.md) · [Computing](../specs/tus/Execution.md)
