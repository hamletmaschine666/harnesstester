# Agent instructions

Rules for coding agents working in this repository.

## Feature workflow: spec first, then wait for the go

1. **Every feature iteration needs a spec file.** Write it before any code, tests or config
   for the feature.
   - Location: `plans/<UTC timestamp>_<topic>.md`, e.g.
     `plans/2026-12-18T07-25-42Z_try-e2e-design.md`. The timestamp
     (`date -u +%Y-%m-%dT%H-%M-%SZ`) keeps the files in order.
   - Content:
     - the goal and non-goals;
     - what the user will see (commands, output, files);
     - the pieces to build;
     - how they fit ADR 0001 (`docs/adr/`);
     - the tests;
     - every decision that needs the user's review, as a numbered list.
   - `specs/` holds the product spec iterations from the user. Do not put feature specs there.
2. **After writing the spec, ask the user for the go and stop.** Do not start implementing until
   the user says go. Their review may change the spec. Update it, and ask again if the changes are
   substantial.
3. **Keep the spec current during implementation.** When the implementation differs from the
   spec, update the spec in the same commit. When done, set its status to "implemented
   <date>" and add notes on anything that came out differently.

This applies to small features too. A typo fix or a bug fix with no design choices needs no spec.
If unsure, write a short spec and ask.

## Quality gate

`uv run pre-commit run --all-files` must pass before every commit: ruff, mypy --strict,
import-linter, pytest with coverage >= 90 %. Never skip or bypass it.
