# TUS · Running the Creative County

**System design for Owner review · 13 December 2026**

[Clients and workflows](tus/Clients.md) · [Access and recovery](tus/Security.md) · [Computing resources](tus/Execution.md)

Open TUS while VS Code and Codex are closed. Find the work waiting for you, inspect what the team actually delivered, and make a decision that survives closing the app. Return through the Executive Desk or visit the people who made it. Either way, you see the same record.

The **first usable release** ends with a real recommendation sent back for revision and decided from the standalone app. The first demonstration comes earlier, using an existing trailer commission. Neither milestone has shipped. This document and its three linked sections are one design. The release order and mechanics below are proposals unless identified as Owner choices.

## Owner choices and approaches

| Approach considered | Tradeoff | Decision |
| --- | --- | --- |
| Run the company from a Codex session | Quick to start, but checking progress requires reopening the operator's tools and reconstructing context. | Keep Codex for actual assignments. |
| Independent application with bounded execution | Requires a persistent service, device permissions and recovery. The Owner can work independently and let a specific approved batch finish overnight. | **Build this first.** |
| Company initiates new work between visits | Could pursue opportunities faster. It would need wider controls over scope, creative direction and costs. | Outside this design. No automatic transition to autonomy. |

The Owner chose a **hybrid** of a Mac app and browser access, then added installed apps for iPhone, iPad, Android phones and Android tablets. A desktop-only approach would tie oversight to a Mac. A website alone would leave the requested installed clients undelivered. Every client can support companion use and full management subject to role and device limits. One human Owner uses the system for now.

**Coltrane holds the one authoritative company.** Authorized devices can reach it remotely over a private encrypted connection. Other Macs can also contribute computing resources. The Owner can close all clients while a bounded, expressly authorized batch finishes. That authority ends at the specified work. No resident may invent the next job, grant themselves access or spend on the Owner's behalf.

## What the first demonstration should show

```text
Executive Desk                                      Last Light › Lamp House
Awaiting Owner decision                              CL01 · Performance v4
Perry Nance recommends Cast 1 A                      Owner selection open

Compare voices       Cast 1 A ↔ Cast 2 A             Open review and evidence
Compare reaction     Cast 1 A ↔ Cast 1 B             Inspect continuity finding
Work history         6 residents · previous work      Live activity unknown
```

Use the current local commission index at `Last-Light/Claire-and-Lucy/README.md`. Preserve the distinction between Perry's review, Roz's extract, Kit's direction, Sol's voice auditions, Inez's edit, Della's check of the second cup and the operator's contributions. Open the FilmCraft project and identify the selected sequence. The LTX timeline holds camera takes. It cannot establish which dialogue cut the Owner chose. When the editor is unavailable, show the verified review material and explain what requires the original Mac.

This is a read-only historical import. It leaves the actual choice open. Show Discovery separately with KDSPY listed in Chrome and a live Amazon analytics query still unverified. A directory entry, installed tool or old handoff supplies no evidence of current activity.

## How the company works

The Owner can give a brief directly to a resident or ask the Chief of Staff to coordinate. Both routes record the requested result, authority, lead and review criteria. A lead can decline or explain a missing capability. A resident can propose a new opportunity with supporting evidence, a counterargument, the smallest useful test and its cost. Only an authorized commission enters the work queue.

| Where the work goes | Responsibility |
| --- | --- |
| Discovery, Book Development, Publishing | Establish the market case, develop the work and prepare an edition under separate briefs. |
| Major Studio, Last Light Studios, Audio & Music | Route full productions and adaptations to the major studio. Last Light makes trailers only. Commission audio or music separately when it has its own deliverable. |
| Marketing, Audience Development | Distinguish a campaign from the continuing relationship with readers. |
| Software Development, Research & Development | Build products and test uncertain methods respectively. Technology Services operates shared infrastructure. |
| Executive Office and Commons | Coordinate priorities, scheduling, library and institutional memory, finance, intelligence, technology, personnel, quality and rights. Each service names an accountable provider, consumers, promised evidence, next check and fallback. |

The Inspector General has a dotted line directly to the Owner. The solid-line manager remains unassigned. Give the office an independent reporting route. Leave compulsory intervention powers ungranted. Keep the major studio's name and the studios' formal reporting relationship open.

The County map and a searchable directory are ways to find the same people and projects. Home, workplace, appointment and reporting line are separate. Keep the resident's identity and professional record when a different worker resumes an assignment. Private social experiences have separate visibility and funding. A Friday gathering at The Last Straw could inspire a pitch. Social simulation, including any FAtiMA integration, stays off pending a separately costed trial.

## System boundaries

```text
Mac app · browser · iPhone/iPad · Android
                 │ authenticated requests
                 ▼
        Commons service on Coltrane ─── private registry and evidence
                 │                      verified references to project files
                 ├── active operator ↔ individual Codex subagents
                 └── finite job queue ↔ enrolled Mac workers
```

Start with one background service and a private local SQLite database outside Git and synchronized folders. This keeps a single writer and simplifies recovery. The local browser and Mac app share the interface and command rules. Start on loopback. Add private network access only after enrollment, revocation and recovery work. No public endpoint, shared writable database, offline approval queue or second active authority.

| Boundary | Required behavior |
| --- | --- |
| Owner clients | Read records, submit scoped commands, receive a durable receipt and refresh on conflict. Apply the same controls to every route, including opening a file or preview. See [Clients](tus/Clients.md) and [Security](tus/Security.md). |
| Operator | Retrieve the exact brief and record dispatch intent. Use real Codex subagents for separable work. Return observed receipts and files through the service. A manual exchange is sufficient initially. Keep Owner credentials out of the operator session. |
| Computing resources | Accept only named jobs under a finite grant. Closing a client leaves the service running. Losing Coltrane stops new claims and triggers the [worker recovery rules](tus/Execution.md). |
| Creative tools | Exchange checked files first. Record which application, machine and operation were verified. A linked local path alone cannot provide remote playback. Exclude manuscripts, private paths and evidence, session exports, operator receipt excerpts, credentials and third-party media without distribution clearance from public deliverables. |

## What survives a restart

1. **Intake.** A project groups commissions. Each commission has one deliverable, its brief revision, accountable lead, permitted inputs, limits and reviewer. Each task has one current attempt at most. Save a unique request before launch. Import prior records once by stable source ID and revision, retaining their origin and flagging mismatches. An import never dispatches work.
2. **Assignment.** Show queued, dispatch pending, dispatched and working separately. Record the worker path and session when observed. Require acknowledgment before showing working. Supply identity, role, prior work, exact inputs, output ownership, limits and recipient. Reuse the worker for revisions if available. Queue excess work. One operator controls a shared editor at a time.
3. **Handoff.** Store the attempt, sender, recipient, output revision, checks, gaps, usage and receipt time. Keep original files intact. Verify a manifest of logical paths, byte sizes and hashes including linked media. Preserve each candidate and variant. Record receipt and technical review separately. A late handoff stays with its attempt.
4. **Decision.** Show the current reviewed candidate, alternatives, dissent and risks. Require a direct authenticated Owner action. Accept applies to that exact revision, variant and stated purpose. Return records a requested change and awaits a new attempt. Defer leaves the decision open. Cancel closes the request and initiates reconciliation of outstanding work. No verdict launches production, publication, spending or messages.
5. **Consistency.** Each change carries an expected record version and unique request ID. Check current authority, then commit the change, actor, device, time, grant and history together. Repeating the identical request returns its receipt. Reject changed payloads under the same ID, obsolete screens or changed evidence. Reconcile uncertain attempts before retry. Keep original decisions visible after supersession.
6. **Impact.** Link each relied-on source or service to the outputs that used it. Mark missing inputs as blocked, overdue evidence as stale and unverifiable activity as unknown. Show the last observation and next action. A failed market check can hold a forecast while independent editorial work proceeds. Separate estimates, reserved amounts, actual charges and unknowns.

## Proposed delivery sequence and acceptance

Each row defines a reviewable outcome. Retain evidence of the run, failures and unresolved decisions. Test destructive cases in isolated copies. The earlier registry experiment is partial and combines two divisions. Start from the ten mandates above and verify all imported records.

| Milestone | Depends on | Evidence required to advance |
| --- | --- | --- |
| 1 · Local demonstration | Private service, Owner setup, verified import | With Codex closed, reopen CL01 in the browser, find all six contributions and the open decision. Repeat the import without duplicates. Remove a linked test file and show the gap. |
| 2 · First usable release | 1, Mac client, authenticated writes, recovery and operator exchange | Complete the exercise below. Open the same record through the Desk and County directory. Recover a backup. Reject a proxy approval and conflicting second decision. |
| 3 · Remote management | 2, private access and device enrollment | Reach the service from a second device, restrict it, revoke it mid-session and demonstrate denial. Trace stale research to two consumers while monitoring is unknown. |
| 4 · Mobile apps | 3 | Run the same review and management checks on installed iPhone, iPad, Android phone and tablet apps. Record platform results separately. |
| 5 · Authorized completion | 2 for Coltrane, 3 for additional Macs | Prove stop and reconciliation locally before adding another Mac. Complete twelve named test clips, refuse a thirteenth, interrupt a worker and prevent duplicate delivery. Repeat remote stop from an authorized mobile app after 4. |
| 6 · County expansion | 2 for navigation, separate approval for simulation | Navigate from the illustrated County and accessible list to identical records. If a social trial proceeds, stop at its allowance and verify that no work credit or authority was created. |

### Proposed limits for the first usable release

- **Coverage.** List all ten divisions and their remit. Allow repeatable internal recommendation briefs with a preconfigured Chief of Staff, Discovery, Book Development, Marketing and Finance, plus a scoped operator identity. Identify trial appointments explicitly. Show unstaffed routes as unavailable. Keep CL01 historical. Limit work to existing sources with no new paid commitments. Add editable appointments, delegation, budgets and additional commission types in milestone 3 before mobile management tests.
- **Agent evidence.** The designated operator may attest to a delegation, acknowledgment, return or technical review by attaching the relevant session evidence to the attempt. Show who reported it, who acted, when and what supports it. Label this operator-reported throughout the [Agents view](tus/Clients.md#proposed-agents-button). A missing receipt leaves the event unconfirmed. This permits a manual handoff without giving the operator an Owner vote or claiming independent runtime verification.
- **Approval.** The Owner sets required deliverables and checks when authorizing the brief. A missing or changed required artifact, failed mandatory check or unresolved required review blocks acceptance. The Owner can return, defer, cancel or issue a revised brief with a new review. Advisory dissent and gaps can accompany acceptance with an explicit acknowledgment. For this exercise require four contributions and the lead’s reviewed recommendation. Allow a documented absence of market data. A forecast relying on expired data fails its evidence check and must be withdrawn or supported before acceptance.
- **Interruption.** Cancellation blocks further dispatch for that commission. Emergency stop blocks it company-wide. Both revoke affected job grants and flag the operator to interrupt affected subagents and shared-editor work, preserve partial files and report the outcome. Keep an unacknowledged stop visible through restart. Manual dispatch cannot guarantee immediate interruption of an external tool. Hold any late results for reconciliation. Test this with an active assignment before enabling decisions on real work.

### First usable release exercise

**Should we investigate a five-book revenge series for older readers?** The requested output is one recommendation. This is a proposed test brief. It commissions no books or campaigns.

1. With Codex closed, create the brief in the Mac app, name the Chief of Staff as lead and permit use of existing evidence. Observe a queued brief waiting for an operator.
2. During an active session, assign the lead and four distinct specialists as real subagents, in waves if necessary. Use **Agents** below the brief input to expand the lead, inspect a specialist’s latest acknowledgment and distinguish a task still waiting for capacity. Discovery records marketplace, query or category, date, source and estimated sales or states what is missing. Book Development tests one premise. Marketing identifies an audience. Finance states what the evidence can support. The lead preserves dissent and links each claim to its source.
3. Close Codex and restart TUS. In the browser inspect the recommendation, request one change and verify that it waits. Have the operator bring back a reviewed revision in another session. Preserve the first version. Submit a late result from a superseded attempt in a test copy and confirm the candidate stays current.
4. With Codex closed again, compare the revisions and decide in the Mac app. Refresh the browser and verify the same verdict and one receipt. Confirm no additional assignment, charge or release followed.

**Left to the builder.** Choose language, UI toolkit, packaging, private transport, storage layout and test framework within these boundaries. Favor a shared interface where it reduces duplication. Prove platform-specific controls on each target. The first release excludes invitations, paid execution, public publishing, unattended creative dispatch and continuous background simulation.
