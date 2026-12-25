## Harness Devflow

Use the installed `harness-devflow:flow` Skill first when the user selects Harness
or resumes a task owned by Harness. For a named project task, check
`.harness/runs/<id>/state.json` directly. Normal file searches can omit hidden
or ignored runs. Skip Harness for other workflows, unrelated questions, writing,
translations and standalone edits.

For Harness inspection, proposals or read-only requests, use `doctor` for setup or
`status --packet` for a saved task. Report the result and stop. Even on resume,
`next` writes state and requires permission to advance. Respect the user's file scope.
