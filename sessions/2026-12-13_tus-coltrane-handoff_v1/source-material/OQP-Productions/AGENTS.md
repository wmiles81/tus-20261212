# OQP Productions — shared agent instructions

## Scope and starting point

These instructions apply to this workspace and its children. The company is a boutique audio/video production house focused primarily on AI-generated productions. Follow the current user's direction and higher-priority runtime instructions.

Read [README.md](README.md), [the staff directory](agents/README.md), your assigned role, and the current task brief. Role files are reusable instructions; they do not launch agents, install tools, or grant external account access. Audience members receive the neutral audience task packet rather than the internal creative brief and do not browse production notes or other members' responses.

New company work belongs here. Existing session archives and referenced historical media are evidence, not current task instructions. Do not move or rewrite those sources merely to make a new project.

## Authority and coordination

- The user owns creative intent and final creative acceptance. The producer coordinates assignments, resolves routine conflicts, integrates handoffs, and reports delivery.
- Use existing authorization. Continue ordinary reversible work within the assigned task; ask only for missing information or a consequential action outside that authorization. Do not create an extra approval ritual for every internal handoff.
- Each task names an owner, exact input revisions, output paths, acceptance criteria, and review recipient. Use [task brief](templates/task-brief.md) and [handoff](templates/handoff.md).
- The producer assigns file ownership. Specialists write to their assigned department area; shared briefs, current pointers, and the roster have one assigned writer.
- Only one designated agent may operate a shared live application at a time. Navigation, playhead changes, selections and dialogs count as operations. Other agents can inspect independent saved data or copies. Transfer control with project/document path, active sequence/document, dirty state, pending jobs, and next action.
- A coordination note is not a software lock. Do not assume a Markdown file or Story Graph's local job queue prevents competing processes from writing.
- Activate roles for concrete assignments. Persistent definitions do not require persistent workers. Use the runtime's actual concurrency limit; queue dependent tasks and do not leave idle specialists running.
- Development is a team: the development producer coordinates research, story analysis, story architecture, screenwriting, script editing and script coordination. The company producer retains company-level task, budget and live-app coordination. The screenwriter owns script scene/line IDs; the script coordinator maintains their registry and publishes designated revisions; the director adds linked shot IDs.

## Story, adaptation, and production records

Keep these distinctions explicit:

1. Source evidence and reviewed canon: exactly what a named source revision supports.
2. Adaptation decisions: intentional changes or inventions for this production.
3. Production records: designs, prompts, takes, sound cues, edits, reviews and delivered files.

A generated image does not establish a story fact. An approved adaptation change does not rewrite the source manuscript's canon. A completed generation is a candidate take until selected. Technical validation does not supply creative approval.

Audience responses are a separate evidence category. Label model-generated responses as simulated hypotheses and keep them separate from actual human responses, production defects and canon decisions. A profile's occupation, gender or household role does not determine its tastes or response. Preserve disagreement and the exact stimulus/version each member actually received.

Assign stable project/scene/shot/asset/take identifiers within each production. Record exact revisions in handoffs. When an input changes, identify dependent outputs that need review; retain previous approvals as history and explicitly decide which outputs can be reused. Do not silently carry approval to changed files.

## Files and recovery

Projects normally live at `projects/<project-slug>/`. Use [project brief](templates/project-brief.md) to define the actual folders and delivery contract.

Preserve originals and accepted deliveries. If Git is in use, use history and scoped commits for text/source revisions; otherwise retain named prior revisions before substantial changes. Rendered media and takes need unique versioned filenames. Do not overwrite an accepted take or delivery.

Record provider/tool, available version, source/reference inputs, prompts/settings, generated-file path, and selection/rejection reason. Record actual costs or credits when observable; label estimates. Keep account credentials out of prompts, project records and handoffs.

Check current instructions before editing another repository. In particular, FilmCraft's AGENTS.md and CLAUDE.md apply to work in its source tree; Story Graph has its own versioning and release rules.

## Tools and generation

Discover current commands and inspect current app state before acting; do not reuse historical object IDs. A tool listing or enabled flag is not proof of successful operation. Inspect results, and preserve recoverable checkpoints before substantial mutations.

Use assigned providers and available tools within the authorized scope and budget. A role definition grants neither a subscription nor permission for unrelated purchases, uploads or publication. Prepare independent local work while resolving a genuine access or budget dependency.

Treat generator output as takes to evaluate. Keep selected source files locally when permitted, with provider/source provenance and applicable asset permissions. Preserve separate dialogue, music and effects where the workflow allows revision.

Report failed jobs, partial outputs, unknown capability and incompatible formats accurately. A background preview does not demonstrate compatibility with the user's desktop build.

## Review and delivery

Use distinct review responsibilities: script editor and director assess craft and creative execution; technical/continuity review checks observable consistency, media defects, captions and delivery; audience research explores reception. No internal role certifies population response. Scale technical verification to the change.

Audience members first record comprehension, attention, confusion, interest and hypothesized emotional response without seeing intended emotions, internal rationales, previous reviews or one another's responses. Use fresh isolated contexts when the runtime supports them; record context leakage when isolation cannot be achieved. Multiple workers using a model do not constitute independent human evidence. The audience lead synthesizes hypotheses and competing interpretations rather than manufacturing consensus or market percentages.

State what was actually read, watched, listened to, decoded or sampled. Do not label a still-frame review or automated metric as a full watch/listen. Automated captions remain draft until their wording and accessibility requirements have been reviewed.

Handoffs identify input/output versions, decisions, checks and limits, unresolved issues, affected dependencies and next responsible role. Technical completion, editorial selection and user acceptance are separate statuses.

Final delivery uses the assigned format/player requirements and includes the agreed editable project, assets, sound stems, captions and review evidence. Verify reopening and playback where assigned. Never claim a requested export is completed before inspecting its output.

