---
name: ui-design-review
description: Review changed UI in a Harness review task. Use for iOS, iPadOS, macOS, web, and cross-platform screens when evaluating accessibility, interaction, and platform conventions from code, design artifacts, or authorized runtime evidence.
---

# UI design review

Use the prepared Harness request for `slot=review` and `operation=review_code`. Read the provided
acceptance, input reports and artifacts, or `review_context` for an existing diff. Review the
affected screens and the user's path through them. If the diff has no UI impact, explain the
scope you inspected and return an empty UI findings array. The stage still performs its normal
code review and verification.

## Choose the rules for each surface

- **Apple native UI:** Use the [Apple Human Interface Guidelines](https://developer.apple.com/design/human-interface-guidelines/) and the project's supported devices and OS versions. Check relevant system behaviors such as Dynamic Type, VoiceOver, appearance, navigation, safe areas, window sizing, and reduced motion. Check the affected user path in each required state.
- **Web UI:** Use the project's design system and accessibility requirements. For WCAG 2.2 AA, check [1.4.3 contrast](https://www.w3.org/TR/WCAG22/#contrast-minimum) and [keyboard access](https://www.w3.org/TR/WCAG22/#keyboard-accessible) where applicable. Ordinary text requires 4.5:1. The 3:1 threshold applies to qualifying large text. A 12 CSS px bold label does not qualify. Use CSS units and the applicable criterion's exceptions for target size.
- **Cross-platform or embedded UI:** Identify the surface and target OS separately. Apply native conventions to the host chrome and relevant platform controls. Apply web semantics and keyboard checks to hosted web content. Use the component and framework the project actually uses when proposing changes.

Keep platform requirements, project decisions, and visual preferences identifiable in the report.
Give concrete fixes at the relevant source or component. Link the authoritative rule and explain
which user action it protects. Prefer one finding for a cause shared by several screens.

## Match the claim to the evidence

Use source and design inputs for implementation and design findings. Inspect supplied screenshots
for visible layout, clipping, hierarchy and text. Use known rendered colors for contrast figures
and identify the state and background they represent. Confirm focus movement, screen-reader
behavior, and the terminal user action with the appropriate runtime observation. A provided image
can show that a button is clipped, while confirming that a user completed the task needs an
observation of that action and result.

Reuse current authorized evidence and the project's actual checks. Follow the task's GUI authorization
rules before inspecting or driving a browser, simulator, or device UI, including read-only inspection.
Keep required unexecuted runtime checks pending.
For each finding, record the criterion or accepted behavior, platform and state, source location or
artifact, evidence type, consequence, and the smallest fix or next check. For results that rely on
a run, also identify its environment and observable outcome.

## Return the professional result

Write the UI review Markdown in the request's `output_directory`. Return a Harness result body
with `status`, `summary`, `artifacts`, and an explicit `findings` array. List the report and the
local evidence files you relied on, such as supplied screenshots or runtime observations, under
`artifacts`. Use paths inside the consumer repository. A link inside Markdown alone does not
put the linked file in the Harness evidence snapshot. Each finding needs:

- `blocker` for a demonstrated failure of required acceptance or a required check that is still pending.
- `warning` for supported usability or consistency issues outside required acceptance.
- `suggestion` for optional improvements such as visual polish.

Use `status: blocked` while a blocker remains. After resolving a blocked result, use new report
and result filenames under `output_directory` and preserve previously recorded evidence as written.
If code changes after a capability result passed, reopen `review` and prepare a fresh invocation.

Use `resolved: true` only after checking the correction at the affected boundary. Cite real check
results in the report. Leave `tool_runs` empty unless supplying a receipt bound to this capability
invocation. Normal review checks belong to the stage result. Copy each full finding, including
`resolved: true` for a resolved blocker, into the main review report. Final acceptance, engineering
checks, and approval stay with the Harness stage.
