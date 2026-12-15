# Can the simulator distinguish two book pitches?

**R&D · RD-01 · 14 December 2026 · Proposed file exchange for internal review**

Marketing asks whether adding retaliation to a promise of restitution changes willingness to request a reading sample. **Unsupported.** Readers-FaTima has no demonstrated path from pitch wording to that choice. No experiment ran. The next useful test measures whether the model can first identify what each pitch promises.

## What exists

Static review of the separate Readers-FaTima project, using its README and these relative paths. The figures below come from its saved reports.

| Evidence | Limit |
| --- | --- |
| `readers.py` · `select`, `appraise`, `run`, `report` | The pilot displays the pitch. Genre affinity, motive tags and boundaries determine eligibility. Tagged events drive appraisal. Changing tags could select a different panel. Neither eligibility nor finishing measures a sample request. |
| `research/reader-population.md` and `reports/continuous.md` | Profiles cover possible differences. Reading order changed outcomes. Reusing profiles across orders does not increase the number of independent readers. |
| `reports/satisfaction.md`, `expectations.py` and `reports/expectations.md` | Completion and satisfaction differ. Editors supplied 20 questions, evidence weights and resolutions. Mean squared prediction error before resolution was 0.334 against 0.250 for a constant 50% guess. These observations cannot establish independent recognition of a pitch. |

## Request from the sponsor

Send a private JSON record with a unique request ID, commission, brief revision, attempt, sponsor, reviewer, hypothesis, intended use and required checks. Include the exact permitted texts, rights, spoiler limit, fixed facts, comparison and decision rule. Pin the panel IDs, starting snapshot, seed, method and model versions, order and input hashes before execution. Identify the grant, expiry, local resource and spending ceilings. Missing prerequisites block launch. A changed request needs a new ID.

## Smallest proposed test

1. Freeze age, betrayal and restitution. Compare A (restitution), B (same text plus retaliation), and P (A plus a neutral sentence matched to the addition’s length). Replay A under a fresh label. Keep tags, sample offer and presentation fixed. Hide the key and hypothesis from the model.
2. Start each exposure from an isolated copy of the same profile and history. Disable learning across arms. Ask for the expected outcome in free text and the exact supporting words. Score blind against a sealed key. For this fixture, require restitution in all four, retaliation only in B and agreement on the duplicate. A missed distinction, placebo response or unstable replay stops the test.
3. Only after that check and a separately authorized choice model exist, ask for the same sample decision from fresh copies without the recognition prompt. Count yes, no and unknown by arm. Compare paired switches for B against both A and P. Report ties and missing pairs separately. A failed control invalidates interpretation.

## Return to the reviewer

Bind the result to the request ID and digest. Include status, execution flag, check outcomes, reasons, usage, limitations and next action. Use `unsupported` for a missing capability, `blocked` for missing permission or inputs, `inconclusive` for failed controls and `simulated` for interpretable model results. Unmeasured fields stay null. For executions attach a verified private manifest with sizes and hashes, per-profile input and output traces, denominators, exclusions and replay instructions. Stop at the grant limit and preserve partial evidence.

[Marketing and R&D](Divisions.md) can use a simulation to refine a question. Demand requires independent market evidence. Predictive claims require held-out validation with consenting readers. The [Owner](Charter.md) retains creative and commercial decisions. Keep reader state separate from [County life](County.md), work records and approvals. This proposal enables no integration, reader contact, spending or social simulation.
