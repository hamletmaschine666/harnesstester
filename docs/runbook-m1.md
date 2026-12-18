# Runbook: M1 experiment on a workstation

Step by step for the M1 acceptance checks that need API keys (AC-M1-1, -3, -4, -5, -9 on a real
run), plus the key-free checks that could not run in the cloud sandbox. Each step lists what you
should see.

Target experiment: [`experiments/stock-events-m1.yaml`](../experiments/stock-events-m1.yaml),
Java, 3 harnesses (OpenCode, goose, OpenHands) × 2 models × 3 repeats = 18 trials, 2 judges.

## 0. What was already verified in the cloud sandbox

Key-free, with real Docker, Harbor 0.28.0, SonarQube 26.12 and MongoDB 8.0:

| Check | Result |
| --- | --- |
| AC-M1-6 `stock-events` reference solution via oracle | acceptance 8/8, build ok, 4 tests, line coverage 0.62 |
| AC-M1-8 `smoke-java-maven`, `smoke-typescript-npm` | build ok, tests ≥ 1, coverage > 0, acceptance 3/3, SonarQube 7/7 ok |
| AC-M1-2 non-compiling trial | `build_ok = 0` (ok), SonarQube error scores, good trial unaffected, exit 2 |
| AC-M1-9 MongoDB counts | equal to the JSON tree |
| AC-M1-3 path with scripted judges | `evaluate --config ... --evaluator arch_judge --force` replaces scores; prompt and reply per judge in artifacts |
| SonarQube token bootstrap | password change on a fresh server, token created, stored 0600, reused |
| `arch_rules`, `command`, `trajectory_stats` | real runs on the oracle trial |

Not verified there (do these here):

- **`smoke-python-uv`**: its image `ghcr.io/astral-sh/uv:python3.12-bookworm` could not be pulled in
  the sandbox (registry blocked). Step 3 covers it.
- **Real agents and real judges**: no API keys in the sandbox. Steps 4–8.
- **goose version pin**: GitHub was unreachable from the sandbox, so goose is not pinned
  (`HARNESS_VERSIONS["goose"] = None` in `src/harnesstester/executors/harbor_defaults.py`); Harbor
  installs its latest release. The installed version is recorded in `run.json`
  (`harness_versions.goose.installed`). To pin it, add `args: { version: "<x.y.z>" }` to the goose
  agents or set the default in `harbor_defaults.py`.
- **Model IDs**: `anthropic/claude-sonnet-5-5` and `openai/gpt-5.6-terra` (the middle tiers in
  LiteLLM's model map on 2026-12-10), with `reasoning_effort: medium` for agents and judges.
  Check both IDs exist for your accounts (step 4).

## 1. Prerequisites

```bash
docker version && docker compose version
uv sync
cp .env.example .env   # if not done yet
```

In `.env`: `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, and `SONAR_ADMIN_PASSWORD` (or `SONAR_TOKEN`).
On Linux: `sudo sysctl -w vm.max_map_count=524288`.

## 2. Services

```bash
docker compose -f infra/docker-compose.yml up -d
docker compose -f infra/docker-compose.yml ps
```

Expected: `sonarqube` and `mongodb` become `healthy` (SonarQube takes about a minute). `run`
would also start them itself.

## 3. Key-free checks (about 10–15 minutes)

```bash
uv run pytest -m integration
```

Expected: all integration tests pass, including the `python-uv` case of
`test_ac_m1_8_smoke_tasks_and_ac_m1_9_mongo_counts` (it is skipped only when its image cannot be
pulled). Each run writes to a temporary folder.

Then the hello-world end-to-end check, first with the reference solution, then with a real small
model (a fraction of a cent; needs `ANTHROPIC_API_KEY`):

```bash
uv run harnesstester try --oracle
uv run harnesstester try
```

Expected: `PASS` and `acceptance: 1/1 cases passed` for both, exit code 0. In the cloud sandbox the
oracle run could not start (its image is on ghcr.io, see above); the task's solution passed its
acceptance test when run locally with uv.

## 4. Check the model IDs (a few cents)

```bash
uv run python - <<'EOF'
import litellm
from harnesstester.compose import HostEnvironment
env = HostEnvironment.capture().merged
for model, key in [("anthropic/claude-sonnet-5-5", "ANTHROPIC_API_KEY"),
                   ("openai/gpt-5.6-terra", "OPENAI_API_KEY")]:
    r = litellm.completion(model=model, api_key=env[key], max_tokens=16,
                           messages=[{"role": "user", "content": "Say OK"}])
    print(model, "->", r.choices[0].message.content)
EOF
```

Expected: one short reply per model. If a model is not found, change its ID in
`experiments/stock-events-m1.yaml` (agents and `arch_judge.settings.judges`) and run
`uv run harnesstester validate experiments/stock-events-m1.yaml`.

## 5. Plan, then one trial first (AC-M1-1, small)

```bash
uv run harnesstester plan experiments/stock-events-m1.yaml
uv run harnesstester run --only opencode__anthropic-claude-sonnet-5-5 experiments/stock-events-m1.yaml
```

Expected: the plan shows 18 trials and 36 judge calls. The `--only` run (3 trials, below the
confirmation threshold of 6) creates `results/stock-events-m1/<run-id>/` with 3 trials, prints the
run folder and exits 0 (or 2 if a trial or evaluator failed; see `run.log` and
`trials/<id>/logs/`). Look at `report.md` after step 7 before spending on the full run.

## 6. Full run (AC-M1-1)

```bash
uv run harnesstester run experiments/stock-events-m1.yaml
```

Confirm with `y`. Expected: 18 folders under `trials/`, each with `trial.json`, `logs/`, and a
non-empty `workspace/` unless the trial failed. `run.json` lists every trial's status,
`harness_versions` (pinned and installed per harness) and `evaluator_errors`.

Cost and time depend on the models; with `concurrency: 2` expect a few hours. Interrupting is safe:
completed trials keep their folders, and `evaluate` can score them later.

## 7. Report (AC-M1-4)

```bash
uv run harnesstester report results/stock-events-m1/<run-id>
uv run harnesstester report --format csv results/stock-events-m1/<run-id>
```

Expected: `report.md` has one summary row per agent spec (6 rows) with mean (min..max, n) of
`build_ok`, `test_pass_rate`, `line_coverage`, `acceptance_pass_rate` and `code_smells`, the
style label distribution (e.g. `layered 4/6, event_sourcing 2/6` over 3 repeats × 2 judges) and
the evaluator error count; then all numeric metrics, label distributions, and a per-trial section
with each judge's verdict and rationale. `scores.csv` has one row per score.

## 8. Re-judge without new agent runs (AC-M1-3)

```bash
uv run harnesstester evaluate --evaluator arch_judge --force results/stock-events-m1/<run-id>
```

Expected: no Harbor activity; `Scores written: ...`; for every trial,
`trials/<id>/artifacts/arch_judge/` holds `<judge>.prompt.md`, `<judge>.reply.json` and
`input_manifest.json`, and `scores/arch_judge.json` has new `created_at` times. To try a changed
rubric or a new evaluator on the same trials, edit a copy of the experiment and pass it with
`--config`; the resolved copy is saved in the run folder as `experiment.resolved.eval-<time>.yaml`.

## 9. No API key in the results (AC-M1-5)

```bash
set -a; . ./.env; set +a
for v in "$ANTHROPIC_API_KEY" "$OPENAI_API_KEY"; do
  [ -n "$v" ] && grep -rlF -- "$v" results/stock-events-m1/<run-id> && echo "LEAK"
done; echo "scan done"
```

Expected: only `scan done`. (The run performs the same scan itself and exits 2 if it finds a key.)

## 10. MongoDB counts (AC-M1-9)

```bash
uv run python - results/stock-events-m1/<run-id> <<'EOF'
import json, sys, pathlib, pymongo
run = pathlib.Path(sys.argv[1])
rid = json.loads((run / "run.json").read_text())["run_id"]
trials = len(list(run.glob("trials/*/trial.json")))
scores = sum(len(json.loads(p.read_text())) for p in run.glob("trials/*/scores/*.json"))
db = pymongo.MongoClient("mongodb://localhost:27017")["harnesstester"]
print("json  ", trials, scores)
print("mongo ", db.trials.count_documents({"run_id": rid}), db.scores.count_documents({"run_id": rid}))
EOF
```

Expected: both lines equal. If MongoDB was down during part of the run, the run logged a warning;
`uv run harnesstester sync results/stock-events-m1/<run-id>` pushes everything again.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| exit 3 `MongoDB ... is not reachable` / `SonarQube ...` | `docker compose -f infra/docker-compose.yml ps`; logs with `docker compose ... logs sonarqube` |
| `SonarQube rejected the admin password` | the server's admin password differs from `SONAR_ADMIN_PASSWORD`; fix `.env`, or set `SONAR_TOKEN` |
| SonarQube container restarts | `vm.max_map_count` (Linux) or memory |
| a trial `infra_error` | `trials/<id>/logs/harbor.log` and `results/.../harbor/<trial>/` |
| judge `error` scores | `artifacts/arch_judge/<judge>.reply.json`; the message names the cause (quota, invalid JSON after retry, label outside the taxonomy) |
