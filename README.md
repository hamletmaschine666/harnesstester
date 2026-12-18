# harnesstester

Gives the same coding task to several CLI coding-agent harnesses × models, runs each attempt in a
container via [Harbor](https://harborframework.com/docs), and scores the results with pluggable
evaluators (build and tests, hidden acceptance tests, an LLM architecture judge, SonarQube,
ArchUnit rules, custom commands). Generation and evaluation are separate phases, so evaluators can
be rerun on old trials without new agent runs.

- Requirements: [`specs/`](specs/) (current: [`2026-12-10_spec-v1-initial/spec.md`](specs/2026-12-10_spec-v1-initial/spec.md))
- Implementation plans: [`plans/`](plans/), one file per milestone, ordered by timestamp
- Running the M1 experiment on a workstation: [`docs/runbook-m1.md`](docs/runbook-m1.md)

**Status: milestone M1 (first end-to-end slice).** Harbor execution, all M1 evaluators, JSON +
MongoDB + DuckDB storage, `evaluate`, `report`, `list`, `sync` and `index` work. Profiles:
`java-maven`, `typescript-npm`, `python-uv`, each with an oracle smoke task.

## Prerequisites

- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- Linux or macOS with Docker Engine and Compose (Harbor runs every trial in a container;
  evaluators run builds, tests and scanners in containers too)
- Provider API keys for real agents and judges (not needed for oracle smoke runs)
- About 4 GB of RAM for SonarQube

## Setup

```bash
uv sync
cp .env.example .env      # fill in keys; .env is gitignored and never committed
```

`.env` holds `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` and either `SONAR_TOKEN` or
`SONAR_ADMIN_PASSWORD`. With the admin password, harnesstester creates a SonarQube analysis token
itself; on a fresh server it first sets the admin password to that value (SonarQube requires at
least 12 characters with upper and lower case, a digit and a symbol). The token is kept in
`~/.local/state/harnesstester/sonar.env` (mode 0600), never in the results.

SonarQube Community Build and MongoDB Community Edition run from
[`infra/docker-compose.yml`](infra/docker-compose.yml). harnesstester starts them when needed;
to start them yourself:

```bash
docker compose -f infra/docker-compose.yml up -d
```

On Linux, SonarQube needs `sudo sysctl -w vm.max_map_count=524288`.

## Quickstart (no API keys)

The smoke experiments use Harbor's `oracle` agent, which applies the task's reference solution:

```bash
uv run harnesstester run experiments/smoke-java-maven.yaml
uv run harnesstester report results/smoke-java-maven/<run-id>
```

## End-to-end check with a small model

`harnesstester try` is the quickest way to see the whole chain work with a real agent: one
small model (default `anthropic/claude-haiku-5-5` in `opencode`) gets the
[`hello-world`](tasks/hello-world) task ("print `Hello, World!`"), one trial, scored by
`acceptance` and `trajectory_stats` only (no judges, no SonarQube). It costs a fraction of a
cent and a few minutes, most of them building the image the first time.

```bash
uv run harnesstester try                                  # needs ANTHROPIC_API_KEY
uv run harnesstester try --model openai/<model>          # any provider/model; its key is forwarded
uv run harnesstester try --harness goose
uv run harnesstester try --oracle --no-mongo              # reference solution: no model, no key
```

The output looks like this (figures illustrative):

```
PASS  opencode x anthropic/claude-haiku-5-5
  trial: succeeded
  acceptance: 1/1 cases passed
  usage: 9 steps, $0.0012, 74s

Run folder: results/hello-world/<run-id>
Report:     results/hello-world/<run-id>/report.md
```

It runs [`experiments/hello-world.yaml`](experiments/hello-world.yaml) (from the project folder)
with its agents replaced by the one you chose; `--experiment` picks another config. The key the
model's provider needs is checked first (exit 1 with a hint when it is missing). Exit code 0
means the trial succeeded and every acceptance case passed, 2 that it did not, 3 an
infrastructure error. In the shell, `/try` opens the same experiment and runs it; `/edit agents`
changes the model.

## Interactive terminal

Started without a command in a terminal, `harnesstester` opens a shell (also: `harnesstester
shell`). It sets up an experiment step by step with suggested defaults, runs it and shows the
results:

```
> /new                       task, profile, harnesses x models, effort, repeats, concurrency,
                             evaluators, judges, name; then a summary with a rough cost and
                             "Write experiments/<name>.yaml? [Y/n]"
> /set repeats 1             change one field; Tab completes fields and values
> /run                       validate, confirm the trial count and cost, save, run
> /runs   /report   /evaluate
> /try                       the end-to-end check above, from the shell
```

Pickers take arrow keys, space (toggle) and Enter; Esc goes back one step, Ctrl-C leaves the
picker or the wizard and keeps the draft. `/help` lists every command.

Defaults are rules over facts the tool can check, each shown with its reason: the profile whose
`agent_base_image` matches the task Dockerfile's `FROM`, the medium-tier model of each provider
that has an API key (tiers by price from LiteLLM's local price table), evaluators that fit the
task and the running services, judge settings from the newest experiment on the same task.
Keys are only ever reported as present or missing. Recently used models and the last draft
(`/new --resume`) are kept in `$XDG_STATE_HOME/harnesstester/shell.json`, the command history
next to it.

## Commands

| Command | What it does |
| --- | --- |
| `validate <experiment.yaml>` | Validate config, profile, task and evaluator settings; errors with file, line and field |
| `plan <experiment.yaml>` | Print the trial list, trial count and judge calls |
| `run <experiment.yaml>` | Run all trials via Harbor, then the evaluators. `--only <agent-slug>`, `--concurrency N`, `--no-eval`, `--dry-run`, `--yes`, `--no-mongo` |
| `evaluate <run-dir>` | Run evaluators on existing trials. `--evaluator NAME`, `--trial ID` (repeatable), `--force` replaces scores, `--config <experiment.yaml>` takes the evaluators from a newer config, `--no-mongo` |
| `report <run-dir>` | Write `report.md` (`--format csv`: `scores.csv`) into the run folder and print its path |
| `list` | List runs under `results/` with status and trial counts |
| `sync <run-dir>` | Push a run's JSON documents to MongoDB again |
| `index <run-dir>` | Build `<run-dir>/index.duckdb` with `trials` and `scores` tables |
| `try` | End-to-end check: one small model on the hello-world task, then a pass/fail verdict. `--model`, `--harness`, `--oracle`, `--experiment`, `--no-mongo` |
| `shell` | The interactive terminal (also: `harnesstester` without a command, in a terminal) |

`run` asks for confirmation above 6 trials (`$HARNESSTESTER_CONFIRM_TRIALS`) unless `--yes`.
Before any agent runs, it checks that Docker, MongoDB and the services the evaluators need
(SonarQube) are reachable, and exits with code 3 if not.

Exit codes: 0 success, 1 validation error, 2 trials or evaluators failed, 3 infrastructure error.

## Evaluators

| Type | Scores |
| --- | --- |
| `build_test` | `build_ok`, `tests_run`, `tests_failed`, `tests_skipped`, `test_pass_rate`, `line_coverage`, `branch_coverage` |
| `acceptance` | `acceptance_passed`, `acceptance_total`, `acceptance_pass_rate` (hidden tests from the task's `acceptance/`; skipped without it) |
| `arch_judge` | per judge: `architecture_style` (label + confidence), `secondary_styles`, `decision.<key>`; `agreement` with two or more judges |
| `sonarqube` | `bugs`, `vulnerabilities`, `code_smells`, `duplicated_lines_density`, `cognitive_complexity`, `ncloc`, `sqale_rating` |
| `arch_rules` | `arch_rule.<rule>` (1 = violated) and `arch_violations_total` (Java/ArchUnit; other profiles in M2) |
| `trajectory_stats` | `steps`, `agent_steps`, `tool_calls`, `prompt_tokens`, `completion_tokens`, `cached_tokens`, `cost_usd`, `wall_time_s` |
| `command` | whatever the command prints, e.g. [`scripts/loc_by_package.py`](scripts/loc_by_package.py) |

Every evaluator works on a scratch copy of the exported workspace inside a container; the
workspace itself is never modified. Raw outputs (build logs, reports, judge prompts and replies,
SonarQube measures) go to `trials/<id>/artifacts/<evaluator>/`.

LLM judges are called through LiteLLM with a strict JSON schema, temperature 0 and one retry on
invalid JSON. Their input is the file tree plus source files up to `token_budget`; harness files
(`AGENTS.md`, `.opencode/`, `.goose/`, `.openhands/`, ...) are never shown to them. For a key-free
dry run of the judge path, set `HARNESSTESTER_JUDGE_REPLY=<file>` to a JSON verdict: every judge
then returns that file.

## Results

Per run: `results/<experiment>/<run-id>/` with `experiment.resolved.yaml`,
`profile.resolved.yaml`, `run.json`, `run.log`, `harbor/` (Harbor's job folders) and
`trials/<trial-id>/` holding `trial.json`, `workspace/`, `trajectory.json`, `logs/`,
`scores/<evaluator>.json` and `artifacts/<evaluator>/`. The JSON files are the source of truth;
MongoDB (`harnesstester` database: `runs`, `trials`, `scores`) receives every document as it is
written, and `index.duckdb` is rebuilt from the files on demand.

API key values never enter configs, Harbor job files, CLI arguments or results: configs name
environment variables only, values reach Harbor through its process environment, and every run
ends with a scan that masks and reports any key value found in the results tree.

## Repository layout

```
src/harnesstester/
  cli.py                 Typer CLI (parses options, builds requests)
  tui/                   interactive terminal: core/ (pure: state, update, commands, wizard
                         steps, suggestion rules), views/ (rich rendering), shell/ (the only
                         I/O: facts, pickers, effect performers, the loop)
  compose.py             composition root: reads the host environment, builds services
  fs.py                  atomic file writes (the only place that writes files)
  domain/                run/trial records, results-tree layout (pure)
  config/                experiment models, YAML I/O, trial expansion
  loading/               read an experiment and its profile, then validate (pure)
  profiles/              toolchain profile models and loader
  run/                   evaluation plan (pure), request/service bundles, run/evaluate/sync pipeline
  executors/             Executor interface, HarborExecutor, FakeExecutor
  evaluators/            one module per evaluator type, registry
  judges/                judge prompt builder and LLM clients
  parsers/               JUnit, JaCoCo and Cobertura parsers
  infra/                 Compose services, SonarQube API client
  storage/               JSON file store, MongoDB sink, DuckDB index
  report/                aggregation, Markdown and CSV, the `try` verdict
  containers.py          docker CLI wrapper used by evaluators
profiles/                java-maven, typescript-npm, python-uv
tasks/                   stock-events, stock-events-open, smoke-<profile>, hello-world
experiments/             stock-events-m1 (18 trials), stock-events-open-m1, smoke and oracle
                         configs, hello-world (the `try` check)
prompts/  scripts/       judge rubric and command-evaluator scripts
infra/docker-compose.yml SonarQube + MongoDB
tests/unit/              no Docker, no network
tests/architecture/      ADR 0001 checks (host access, writes, frozen models, no I/O in tui core)
tests/integration/       marked `integration`: Docker, SonarQube, MongoDB; no API keys
```

## Experiment configs

See [`experiments/stock-events-m1.yaml`](experiments/stock-events-m1.yaml) and spec Appendix A.
Relative paths resolve against the config file's directory. Configs reference environment variable
*names* only (`agents[].env`); values come from your shell or `.env`. `agents[].args` go to the
Harbor agent, e.g. `{ reasoning_effort: medium }` or `{ version: "1.19.6" }` to pin the harness
CLI (defaults in `src/harnesstester/executors/harbor_defaults.py`).

Profiles are found in this order: `--profiles-dir`, `$HARNESSTESTER_PROFILES_DIR`, the nearest
`profiles/` folder above the config file, `./profiles`.

## How to add a task

1. Create `tasks/<name>/` with Harbor's layout: `task.toml`, `instruction.md`,
   `environment/Dockerfile`, `tests/test.sh` (spec 3.3).
2. Start the Dockerfile `FROM` the profile's `agent_base_image`; never reference `acceptance/`.
3. Copy `tests/test.sh` from `tasks/stock-events/`: it only exports the workspace to
   `/logs/verifier/workspace/` and writes `reward.txt`. Build and tests run in evaluators.
   `task.toml` needs `[verifier] environment_mode = "shared"` so the script sees `/app`.
4. State the profile's `instruction_contract` lines word for word in `instruction.md`.
5. Optional: `acceptance/` with hidden black-box tests and `run.toml` (an `image` or a
   `dockerfile`, a `command`, and a `result_file` in JUnit or `{"passed": n, "total": m}` format;
   the command gets `/work` (the built app, read-only), `/acceptance` and `APP_CMD`);
   `solution/solve.sh` as a reference solution for the oracle agent; `arch_rules/` with ArchUnit
   test classes in package `harnesstester.archrules`.

`validate` checks the required files, `run.toml` and the contract lines.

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
Generated code only runs inside containers (`ctx.containers.run(...)` on a
`copy_workspace(...)` scratch copy). An evaluator that needs a service overrides `preflight()`
so a run fails fast before any agent starts.

For one-off metrics, the `command` evaluator is simpler: any script that prints a JSON list of
`{"metric": ..., "value": ...}` objects as its last line.

## How to add a profile

Add `profiles/<name>.yaml` (the `name` field must equal the file name); see
`profiles/java-maven.yaml` and spec 3.5 for the attributes. Add a smoke task and experiment
(copy `tasks/smoke-java-maven/`) and check it with an oracle run.

## Development

### Quality gate

Code quality is checked by tools, not by reviewers or AI agents. The rules are in
[ADR 0001](docs/adr/0001-functional-core-imperative-shell.md); the gate enforces them:

| Check | Tool |
|-------|------|
| Lint, function size limits, no flag parameters | `ruff check` |
| Formatting | `ruff format --check` |
| Types | `mypy --strict` |
| Layers, no import cycles | `lint-imports` (import-linter) |
| Host access only in `compose.py`, writes only via `fs.py`, frozen models | `tests/architecture/` |
| Unit tests, coverage ≥ 90 % | `pytest --cov` |

Install the git hook once per clone. After that, every commit runs the gate, and a failing check
stops the commit:

```bash
uv run pre-commit install
```

Run the whole gate by hand (no Docker needed):

```bash
uv run pre-commit run --all-files
```

The same hooks run in CI (`.github/workflows/quality.yml`) on every push and pull request.
In Claude Code sessions, `.claude/settings.json` installs the hook at session start and refuses
commits that skip it.

Integration tests need Docker, registry access and SonarQube credentials (`SONAR_TOKEN` or
`SONAR_ADMIN_PASSWORD`), but no API keys:

```bash
uv run pytest -m integration
```

Hosts that need special container networking (a proxy, custom CA) can set
`HARNESSTESTER_DOCKER_NETWORK`, `HARNESSTESTER_CONTAINER_ENV` (variable names to pass into
evaluator containers) and `HARNESSTESTER_CONTAINER_MOUNTS` (`src:dst[:ro]`, comma-separated).
