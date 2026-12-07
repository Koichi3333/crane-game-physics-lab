---
name: Physics finding
about: The simulation did something physically implausible, or a win/loss came out of something other than physics
title: "[physics] "
labels: physics
---

<!-- Physics alone decides every win in this project. If a prize moved, stuck,
     tunnelled or dropped in a way you do not believe, that is the most useful
     report you can send. -->

## What did you run?

<!-- Stage, scenario file, any experiment-mode parameters you changed,
     seed or the autoplay command. -->

```bash
uv run python -m crane_sim demo
```

## What did you see?

<!-- Be specific. "The plush slipped" is a start; "the plush slid 4 cm per
     second with the claw closed at 2.0 N" is a finding. -->

## What did you expect, and why?

## Numbers

<!-- Contact forces, penetration depth, win rate over N plays, timestep, ...
     Screenshots with the contact-force or centre-of-mass overlays help. -->

## Is it reproducible?

- [ ] Every time
- [ ] Sometimes (how often: )
- [ ] Once

## Which part do you think owns it?

- [ ] Scenario values (mass, friction, geometry)
- [ ] Model generation — `model_builder.py`
- [ ] Controller / state machine — `controller.py`
- [ ] Acquisition judgement — `detection.py`
- [ ] MuJoCo itself
- [ ] Not sure
