# harnesstester

Gives the same coding task to several CLI coding-agent harnesses × models, runs each attempt in a
container via [Harbor](https://harborframework.com/docs), and scores the results with pluggable
evaluators (build and tests, hidden acceptance tests, an LLM architecture judge, SonarQube, custom
commands). Generation and evaluation are separate phases, so evaluators can be rerun on old trials
without new agent runs.

- Requirements: [`specs/`](specs/) (current: [`2026-12-10_spec-v1-initial/spec.md`](specs/2026-12-10_spec-v1-initial/spec.md))
- Implementation plans: [`plans/`](plans/), one file per milestone, ordered by timestamp

**Status: milestone M0 (scaffolding).** `validate` and `plan` work; config, profile and
evaluator-settings validation is complete; the run pipeline works end to end with a fake executor.
Harbor execution, the real evaluators, `evaluate`, `report` and `list` arrive in M1.

## Prerequisites

- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- Linux or macOS
- From M1 on: Docker Engine with Compose, provider API keys

## Setup

```bash
uv sync
cp .env.example .env      # fill in API keys; .env is gitignored and never committed
```

Local services (SonarQube Community Build, MongoDB Community Edition), needed from M1:

```bash
docker compose -f infra/docker-compose.yml up -d
```

On Linux, SonarQube needs `sudo sysctl -w vm.max_map_count=524288`.

## Quickstart

```bash
uv run harnesstester validate experiments/stock-events-m1.yaml
uv run harnesstester plan experiments/stock-events-m1.yaml
```

`validate` prints every error with file, line, column and field path and exits 1 on errors.
`plan` prints the trial IDs (`<harness>__<model-slug>__r<k>`), the trial count and the number of
judge calls.

`run` with Harbor arrives in M1. To exercise the pipeline and the results tree now, use the
hidden fake executor, which accepts any harness and writes synthetic trial outputs:

```bash
uv run harnesstester run --executor fake experiments/stock-events-m1.yaml
```

M1 evaluators are registered but not implemented yet, so a fake run records error scores for them
and exits with code 2. Exit codes: 0 success, 1 validation error, 2 trials or evaluators failed,
3 infrastructure error.

## Repository layout

```
src/harnesstester/
  cli.py                 Typer CLI
  config/                experiment models, YAML loading, validation, trial expansion
  profiles/              toolchain profile models, loader, settings resolution
  run/                   records (TrialRecord, Score, RunRecord), results-tree layout, pipeline
  executors/             Executor interface, HarborExecutor (M1), FakeExecutor
  evaluators/            Evaluator interface, registry, built-in evaluators, FakeEvaluator
  storage/               storage interfaces, JSON file store
profiles/                toolchain profiles (java-maven; typescript-npm and python-uv in M1)
tasks/                   Harbor task folders
experiments/             experiment configs
prompts/  scripts/       judge rubric and command-evaluator scripts
infra/docker-compose.yml SonarQube + MongoDB
tests/unit/              no Docker, no network
tests/integration/       marked `integration`, opt-in
results/                 run output (gitignored)
```

Results tree per run: `results/<experiment>/<run-id>/` with `experiment.resolved.yaml`,
`run.json`, `run.log` and `trials/<trial-id>/` holding `trial.json`, `workspace/`,
`trajectory.json`, `logs/`, `scores/<evaluator>.json` and `artifacts/<evaluator>/`.

## Experiment configs

See [`experiments/stock-events-m1.yaml`](experiments/stock-events-m1.yaml) and spec Appendix A.
Relative paths resolve against the config file's directory. Configs reference environment variable
*names* only (`agents[].env`); values come from your shell or `.env` and are never stored.

Profiles are found in this order: `--profiles-dir`, `$HARNESSTESTER_PROFILES_DIR`, the nearest
`profiles/` folder above the config file, `./profiles`.

## How to add a task

1. Create `tasks/<name>/` with Harbor's layout: `task.toml`, `instruction.md`,
   `environment/Dockerfile`, `tests/test.sh` (spec 3.3).
2. Start the Dockerfile `FROM` the profile's `agent_base_image`; never reference `acceptance/`.
3. Copy `tests/test.sh` from `tasks/stock-events/`: it only exports the workspace to
   `/logs/verifier/workspace/` and writes `reward.txt`. Build and tests run in evaluators.
4. State the profile's `instruction_contract` lines word for word in `instruction.md`.
5. Optional: `acceptance/` with hidden black-box tests and `run.toml` (spec 3.3);
   `solution/solve.sh` as a reference solution.

## How to add an evaluator

1. Create `src/harnesstester/evaluators/<name>.py` with a subclass of `Evaluator`:

   ```python
   from typing import Any
   from pydantic import BaseModel, ConfigDict
   from harnesstester.evaluators.base import Evaluator, TrialContext
   from harnesstester.evaluators.registry import register
   from harnesstester.profiles.models import ToolchainProfile
   from harnesstester.run.records import Score


   class LineCountSettings(BaseModel):
       model_config = ConfigDict(extra="forbid")
       glob: str


   @register
   class LineCountEvaluator(Evaluator):
       type = "line_count"  # key used in experiment configs
       version = "1.0.0"
       settings_model = LineCountSettings

       @classmethod
       def profile_defaults(cls, profile: ToolchainProfile) -> dict[str, Any]:
           return {"glob": "src/**/*"}  # language defaults; user settings override per field

       def evaluate(self, ctx: TrialContext, settings: BaseModel) -> list[Score]:
           assert isinstance(settings, LineCountSettings)
           n = sum(1 for p in ctx.workspace.glob(settings.glob) if p.is_file())
           return [self.score(ctx, "files", value=n)]
   ```

2. Add one import line to `src/harnesstester/evaluators/__init__.py`.

Evaluators read the workspace, trajectory and logs (never modify them), write raw output to
`ctx.artifacts_dir`, and raise on failure: the pipeline stores an error score and continues.
Generated code must only run inside containers.

## How to add a profile

Add `profiles/<name>.yaml` (the `name` field must equal the file name); see
`profiles/java-maven.yaml` and spec 3.5 for the attributes.

## Development

Quality gates (all must pass, no Docker needed):

```bash
uv run ruff check && uv run ruff format --check && uv run mypy --strict src/ && uv run pytest
```

Integration tests need Docker and are opt-in:

```bash
uv run pytest -m integration
```
