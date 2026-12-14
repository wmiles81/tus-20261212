# TUS · System architecture

**Design for review · 13 December 2026** · **[View both diagrams](Diagrams.md)** · [Company directory](Directory.md) · [Corporate charter](Charter.md)

**[TUS application design](../docs/superpowers/specs/2026-12-13-tus-design.md)** covers the Mac, browser and mobile apps sharing one company service on Coltrane. Open the Executive Desk to run the portfolio, or visit a division and brief a resident directly. Both routes open the same work record. The Owner can follow the brief from the person who accepted it to the revision awaiting a decision, even after the original conversation closes.

Start with a read-only demonstration using the [existing Last Light commission](../Last-Light/Claire-and-Lucy/README.md). Keep working files in their existing project folders. For the first usable release, the Owner can issue a brief and decide on the result with Codex closed. An operator coordinates real subagents during a live Codex session. Finishing a specific authorized batch between visits requires separate controls.

## What the Owner sees

| At the desk | The question it answers | Available action |
| --- | --- | --- |
| Decisions | What needs me, and what happens if I wait? | Inspect the exact revision, compare alternatives and dissent, approve, send back, defer or cancel |
| Work | Who accepted each assignment, and when did we last hear from them? | Expand a division’s tasks, inspect a handoff or ask the lead for an update |
| Opportunities | What did a resident discover without being asked? | Review evidence and cost, authorize a bounded investigation or pass |
| Risks and costs | What is blocked, what can continue, and what have we committed? | Trace affected decisions, inspect the last check and separate estimates from actuals |
| People and places | Who can do this job, and what have they done before? | Visit a resident, inspect relevant work history or issue a direct brief |

An activity label always carries its source and time. A report from a worker yesterday cannot establish that the worker is running today. A queued task with no worker should say exactly that.

## How the pieces fit

![Proposed local Commons service connecting the Owner’s two views, private registry and file references to an operator coordinating real Codex subagents.](Architecture.svg)

The operator exchanges briefs and handoffs through the service. Only the service writes the business database. The Inspector General’s dotted line is a direct reporting relationship. The solid-line manager remains unassigned.

**Transition from today’s workflow.** A private project index can hold a manual queue until the service exists. Import its history once, verify the references and retain the original as evidence. From then on the desk and the index display the same registry. Importing a historical entry never launches a worker.

### One process to start

Start the Commons service on Coltrane with authenticated loopback access. Add private encrypted remote access after testing device enrollment, revocation and recovery. Check role and device permissions on each request. Give workers only the inputs and output locations for their task. A chat transcript, a role name or a file in a shared folder cannot establish authority.

Keep the live database, permissions and private work history outside the public repository and outside synchronized folders. File references point to the Owner’s chosen libraries. Store just enough information to verify an exact revision after a move. Back up the records and their referenced material together. Other Macs may contribute computing resources under separate authorization. Only Coltrane holds the writable company database.

| Design detail | Responsibility |
| --- | --- |
| [Records and recovery](Records.md) | Durable identities, revisions, authorization, costs, history and restart behavior |
| [Agent runtime](Agent-Runtime.md) | How a resident gets a real assignment, returns work and resumes after an interruption |
| [Connections](Connections.md) | How each division uses existing applications, identifies stale evidence and recovers |
| [County life](County.md) | How private social experiences can inspire a pitch while keeping professional records separate |

### One project, several commitments

A **project** groups related work. Each **commission** names one deliverable and accountable lead. A **task** describes one piece of the brief. An **attempt** records one dispatch request and its outcome. A **handoff** supplies the result and evidence. A **decision** applies to a particular revision.

| What the desk says | Evidence required |
| --- | --- |
| Queued | A task exists and is waiting for capacity or a prerequisite. |
| Dispatch pending | A lead reserved the task and saved a unique request before launch. |
| Dispatched | Codex returned an actual worker identity for this attempt. |
| Working | The worker acknowledged this assignment. Show the most recent verified progress separately. |
| Blocked or unknown | A known obstacle names the dependency and next action. A missed worker check shows unknown and the last confirmed time. |
| Handed off | The worker returned a revision and evidence. The reviewer’s verdict and the Owner’s decision each follow separately. |

Allow one current attempt per task. Reconcile an uncertain launch before retrying. Keep late results with their original attempts. Show the age of market evidence independently of the worker’s status.

The Owner can commission a book, its adaptation and a trailer independently. The major studio owns the adaptation. Last Light owns only the trailer. If a chapter changes, identify which treatments, scripts, audio passages and promotional excerpts actually used it. Flag those for review. A previously accepted design that used none of the changed material can continue.

### What each part can change

| Action | Who can initiate it | What the service must verify |
| --- | --- | --- |
| Submit a pitch | Any resident within delegated scope | Origin, evidence, requested test and estimated resources |
| Open a commission | Owner or authorized delegate | Purpose, lead, current source, permitted work and limits |
| Request dispatch | Lead through the operator | Current task, delegation, available capacity and absence of another current attempt |
| Return a result | Assigned worker through the operator | Attempt, exact revision, checks, limitations, costs and next reviewer |
| Decide on a candidate | Authenticated Owner | Current candidate, review and outstanding risks. Reject an outdated approval screen and show what changed. |
| Spend, send or publish | Authorized operator under a specific grant | Exact action, destination, revision and allowance. The first build has no external execution controls. |

Reviewers can accept a technical handoff. Operators can attach historical evidence. Only a direct, authenticated Owner action can set a new Owner verdict. The service controls its own records. A worker with independent desktop access may have wider capabilities. Keep separately authorized external actions with the designated operator until the corresponding tools can enforce those limits.

## First cross-division acceptance exercise

**Proposed internal brief** · Should we investigate a five-book revenge series for older readers? The deliverable is a recommendation. No book, adaptation, trailer, campaign or expenditure is commissioned by this exercise.

1. The Owner authorizes a research brief using existing sources. The Chief of Staff leads the commission. Discovery, Book Development, Marketing and Finance each receive a distinct task. The desk shows actual assignments, acknowledgments and any work still waiting for capacity.
2. Discovery supplies a dated market sample or identifies the missing source. Book Development proposes one premise. Marketing identifies an audience. Finance explains what the evidence supports and withholds any unsupported forecast. The Chief of Staff presents one recommendation, including any disagreement and its sources.
3. Close and reopen the desk. Recover the handoffs, costs and outstanding decision without starting another worker. A late return from an earlier attempt stays available for inspection and cannot replace the current candidate.
4. Send the recommendation back with one requested change. Reopen the revised candidate beside the first. Only a deliberate Owner action can accept that revision. Verify that approval starts no further production or external action.

**Pass condition.** The Owner can identify who did the work, open the evidence, see any gaps, weigh the recommendation and decide on a specific revision without reconstructing a chat. Run this with real subagents before claiming an operational connection.

**Follow-up during remote management testing.** In an isolated test workspace, expire a dated sample used by a forecast. Use clearly marked test data if the real exercise had no usable sample. The forecast should show a warning while the positioning draft remains available. Withhold the monitor’s own check. The Owner should see **unknown** for monitoring alongside **stale** for the sample. Neither test changes the business record.

## Build sequence

Use the [proposed delivery sequence and acceptance checks](../docs/superpowers/specs/2026-12-13-tus-design.md#proposed-delivery-sequence-and-acceptance) for dependencies and evidence required to advance.

The [registry trial](registry.sql) and [sample records](baseline.sql) are prior experiments. The [recall trial](../Last-Light/Lamp-House-Pilot/README.md) and [crew handoffs](../Last-Light/Claire-and-Lucy/README.md) (local v4 review in `Perry-Performance-Review_v1.md`) establish separate pieces. The [application guide](../docs/first-release.md) covers the installed Mac app and browser Desk. The [six implemented plans](../docs/superpowers/plans/README.md) distinguish isolated trials from outstanding Owner and hardware checks. Execution requires supervision.
