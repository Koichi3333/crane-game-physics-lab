# Shared rules for development agents

- `docs/specification.md` is the authoritative design. Also follow the first
  tasks and constraints in `CLAUDE.md`.
- Before working, read `docs/PROGRESS.md` and check what is already done.
- After working, append the changes, the test commands and their results,
  open problems and the next tasks to `docs/PROGRESS.md`.
- If the specification needs to change, record the reason and the impact in
  `docs/decisions.md`; confirm significant scope changes with the user.
- The claw has three fingers on every stage. Never make a two-finger arm the default.
- The game is one coin, one play. Reject coins when none is due or a play is
  in progress, and keep the physics result separate from coin management.
  Experiment mode is free.
- All repository content (code, comments, docs, UI text) is written in English.
  The one exception is `README.ja.md`, a Japanese translation of `README.md`
  requested by the owner; update it when `README.md` changes.
