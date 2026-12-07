# Contributing

[← back to README](README.md)

Thanks for looking. This is an early, independent open-source experiment,
a one-person project so far, and contribution friction is deliberately low.

**The short version:** run a play, watch what the physics does, and tell us
where it looks wrong, by how much and how to reproduce it.

## Philosophy

Three rules shape how this project takes changes:

1. **Physics alone decides every win.** MuJoCo is the single source of physical
   truth. A change that decides a win by attachment, weld, forced movement or a
   probability roll will not be merged, however good the game feels with it.
2. **Honesty over polish.** A documented limitation is worth more than a
   flattering demo. If a document claims something the code or the tests do not
   support, that is a bug.
3. **Physics verification comes before detail.** Better models and a nicer UI
   are welcome, but not at the cost of the acceptance tests or the experiments
   in [`docs/decisions.md`](docs/decisions.md).

## What is especially welcome

- **Physics findings**: *"With these parameters the prize does X; I expected Y,
  because Z."* A seed, a scenario and a number make it reproducible. It has
  [its own template](.github/ISSUE_TEMPLATE/physics_finding.md).
- **Difficulty measurements**: win rates from `scripts/bridge_difficulty.py` or
  `scripts/plush_difficulty.py` on your machine, especially where they disagree
  with [`docs/PROGRESS.md`](docs/PROGRESS.md).
- **New stages and prize kinds**: a scenario YAML plus the experiment that shows
  it behaves (see D18 and D19 in [`docs/decisions.md`](docs/decisions.md)).
- **Bug reports**, including "the e2e tests broke with today's browser".
- **Documentation**: clarity fixes, corrections, translations.
- **Research feedback**: prior art on claw machines, grasping or contact
  simulation we should be building on or citing.

## What to open first

| You want to | Do this |
|---|---|
| Fix a typo, a broken link, a wrong claim | Open a PR directly |
| Report a bug | Open an [issue](https://github.com/Koichi3333/crane-game-physics-lab/issues) |
| Report physics that looks wrong | Open an issue with the physics finding template |
| Change the claw, the state machine, detection or the protocol | Open a [Discussion](https://github.com/Koichi3333/crane-game-physics-lab/discussions) **first** |
| Ask whether something is in scope | Open a Discussion; asking is free |

## Before you open a PR

```bash
uv sync
uv run pytest
(cd frontend && npm ci && npm test && npm run typecheck && npm run build)
```

- If you change the model generator or a scenario, regenerate `models/*.xml`
  (`uv run python -m crane_sim build-models`) and the assets
  (`scripts/build_assets.sh`). The tests check both.
- Client-side win effects fire only on the server's `prize_acquired` event.
- Record what you verified and what you did not. Reproduction commands, errors
  and anything unverified go in the PR description or in
  [`docs/PROGRESS.md`](docs/PROGRESS.md).
- **All code, comments, docstrings and documents are English.** The one
  exception is [`README.ja.md`](README.ja.md), the Japanese translation of
  `README.md`: if you change one, change the other.
- **Never commit credentials** or personal paths. The project needs none.

## Style

- Prefer concrete language over marketing language
- Prefer "experimental", "prototype", "currently supports", "planned"
- Avoid "revolutionary", "industry standard", "production-ready", "realistic"
  without a measurement behind it
- Short paragraphs, real numbers, figures where they help

## Licensing

Contributions are accepted under the [Apache License 2.0](LICENSE), matching the
repository's own license (inbound = outbound). There is no separate CLA.

If you contribute media, models or any third-party asset, say clearly what its
license is; see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md). Assets
without clear redistribution rights cannot be merged.

## Code of conduct

Be decent. Assume good faith, critique ideas rather than people, and remember
that many readers are working outside their primary field. Behaviour that makes
the project worse to participate in is not welcome, and maintainers will act on
it.
