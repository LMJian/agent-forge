## Harness Devflow

When the user selects Harness or asks to resume a specific project task, check ownership
first. For a named task, look for `.harness/runs/<id>/state.json` directly because ordinary
searches may omit it. Skip Harness for other owners, general questions and standalone edits.

For a Harness task, read the installed `harness-devflow:flow` Skill before investigating
the code. For inspection use `doctor` for setup or `status --brief` for the saved goal
and current action. Use `status --packet` for full evidence. Stop after answering.
Even on resume, `next` writes task state and requires authorization to advance.
