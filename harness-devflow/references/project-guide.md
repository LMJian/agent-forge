## Harness Devflow

When the user selects Harness or asks to resume saved project work, check ownership
first. For a named task, look for `.harness/runs/<id>/state.json` directly because ordinary
searches may omit it. Skip Harness for other owners, general questions and standalone edits.

For a Harness task, read the installed `harness-devflow:flow` Skill before investigating
the code. For inspection use `doctor` for setup or `status --brief` for the saved goal
and current action. Omit the ID only for a unique active task on this branch and
only with `status --brief`. If uncertain, clarify. Check a bounded question against
the saved agreement. Use `status --packet` only for a missing input. Stop after answering.
Even on resume, `next` writes task state and requires authorization to advance.
