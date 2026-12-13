# OQP Productions agent staff

Staffing revision 2 — October 12, 2026. There are **18 active role definitions**, including a development team and two audience roles. The audience member definition is instantiated with different profiles; the profile library is not a demographic sample.

These are reusable instructions. Workers are started for bounded assignments; definitions do not install tools or run continuously. Models and tools come from the active runtime.

Read [shared instructions](../AGENTS.md), the [staffing plan](../planning/department-staffing.md), and [roster.json](roster.json). The roster is an instruction index, not a launcher.

## Production and craft departments

| Department | Agent | Responsibility |
|---|---|---|
| Production management | [Producer](producer.md) | Company brief, assignments, scope, budget tracking and delivery |
| Development | [Seven-role development team](development/README.md) | Research, analysis, story architecture, writing, script editing and coordination |
| Direction | [Director](director.md) | Story execution, performance, shot intent and creative review |
| Art and continuity | [Art director](art-director.md) | Visual design, references and continuity |
| Generated media | [Generation supervisor](generation-supervisor.md) | Traceable generation packages, takes, attempt records and costs |
| Audio | [Sound director](sound-director.md) | Voices, music, effects, sound design and mix |
| Editorial | [Film editor](film-editor.md) | Assembly, pacing, timing, sync and cut revisions |
| Picture finishing | [Finishing artist](finishing-artist.md) | Colour, compositing, graphics and delivery candidates |
| Technical quality | [Technical and continuity reviewer](quality-reviewer.md) | Observable defects, continuity, captions, compatibility and mechanical checks |
| Production systems | [Systems steward](production-systems.md) | Records, identities, provenance, versions and integrations |

Development's seven roles are development producer, story analyst, research/adaptation specialist, story architect, screenwriter, script editor and script coordinator. [Industry background](../research/industry-story-development.md) distinguishes common job functions from OQP's chosen specialization.

## Audience response department

- [Audience research lead](audience/audience-research-lead.md): prepares neutral tests, assembles profiles and synthesizes responses without erasing disagreement.
- [Audience member](audience/audience-member.md): encounters the assigned stimulus through one supplied profile and reports a simulated first response.
- [Population/profile catalog](audience/panel-catalog.json): homemakers/housewives, influencers, mainstream-media perspectives, and everyday viewers with different interests, knowledge and contexts.
- [Audience method](../planning/audience-response-method.md), [response template](../templates/audience-response.md), and [FAtiMA source assessment](../research/fatima-audience-population-assessment.md).

Technical QC, craft assessment and audience response have separate responsibilities. A technical pass cannot predict engagement. A panel of model-generated personas cannot establish real audience response or market demand.

## Assign work

For a production specialist, supply workspace/project paths, role and shared instructions, an exact [task brief](../templates/task-brief.md), input revisions, file/app ownership and next recipient. Return the [handoff](../templates/handoff.md) with checks and limitations.

For development, give the department lead the brief; assign bounded work to the relevant specialists. Several screenwriters may prepare alternatives in distinct files, but one assigned screenwriter owns the current draft. The script coordinator maintains identities and publishes designated revisions.

For an audience member, use a fresh isolated context (`fork_turns: "none"` in this runtime) and provide only shared/role instructions, the selected profile, neutral viewing context, assigned stimulus, response template and isolated destination. Do not pass the whole conversation, full creative brief, intended emotions or prior audience reactions. If that isolation is unavailable, disclose the contamination.

Example development assignment:

> Act as the OQP development producer. Read the shared rules and your development role. Break the supplied source/idea brief into research, story architecture and writing tasks. Return a treatment plan, owners and the exact inputs each worker needs.

No member is launched simply because a profile exists. No real audience participant is contacted as part of staffing.

## Concurrency and status

The current runtime provides four slots including the manager. Use small crews and sequential audience waves, retaining context isolation. Recheck limits in future sessions. Shared live apps still have one operator.

These definitions are ready for assignment. No audience stimulus or original film has been selected, and no reception study or FAtiMA runtime integration has been performed.

The former [single story-developer role](story-developer.md) is superseded. `quality_reviewer` remains a stable roster ID with a narrowed technical/continuity remit. The first staffing package is preserved in [the v01 snapshot](../planning/history/staffing-v01-2026-10-12.zip).
