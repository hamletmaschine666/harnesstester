# Agent Eval Framework — Software Requirements Specification

Dec 3, 2026 · @Robert

Draft for review. Structure follows ISO/IEC/IEEE 29148 (software requirements specification), adapted for a single-user tool and a coding-agent implementer.

## 1 Introduction

### 1.1 Purpose

This spec defines a local Python tool that gives the same coding task to several CLI coding-agent harnesses × models, runs each attempt in a container via Harbor, and scores the results with pluggable evaluators. It is the input for a coding agent that scaffolds the repository (milestone M0) and builds the first end-to-end slice (M1).

### 1.2 Scope

In scope:

- Declarative experiment configs: one task, a set of harness × model combinations, a repeat count, a list of evaluators.
- A run phase that executes every combination through Harbor and collects the generated code and agent trajectory.
- An evaluation phase with pluggable evaluators that produce numeric and descriptive scores: build and own-test results (green build, test pass rate, coverage), optional hidden acceptance tests, an LLM architecture judge, SonarQube, custom commands, a security scan.
- Local storage of configs, trial outputs and scores, plus a comparison report.

Languages: Java, TypeScript and Python, each through a toolchain profile (section 3.5). All three profiles are built and smoke-tested in M1; the first full experiment uses Java.

Out of scope:

- Content hashing of configurations. The stored resolved config identifies a run.
- Bit-level reproducibility. LLM output is non-deterministic; repeats are treated as samples.
- Comparability with public benchmarks, multi-user operation, a web UI, cloud execution.
- Building our own container runner or harness adapters. Harbor covers this behind an interface (FR-RUN-1).

### 1.3 Definitions

| Term | Meaning |
| --- | --- |
| Harness | A CLI coding agent run headless, e.g. OpenCode, goose, OpenHands. Called "agent" in Harbor. |
| Model | The LLM behind a harness, in the harness's provider/model notation. |
| Task | A Harbor task folder: instruction, container environment, verifier script, optional acceptance tests. |
| Toolchain profile | A named bundle of everything language-specific: images, build, test and run commands, report formats, rule and mutation tools, and the toolchain rules the task instruction must state. |
| Experiment config | A YAML file naming one task, one profile, harness × model combinations, repeats and evaluators. |
| Agent spec | One harness + model combination with optional harness arguments. |
| Trial | One execution of one agent spec on the task. Repeat index distinguishes trials of the same spec. |
| Workspace snapshot | The code the agent left in the container, exported to the trial folder. |
| Trajectory | The agent's step-by-step log (messages, tool calls, tokens, cost), in Harbor's ATIF format where supported. |
| Evaluator | A plugin that reads a trial's outputs and emits scores. |
| Score | One evaluator result: a number, a label, or both, plus rationale and evidence. |

### 1.4 References

- [Harbor documentation](https://harborframework.com/docs) and [Harbor repository](https://github.com/harbor-framework/harbor)
- [Harbor task structure](https://www.harborframework.com/docs/tasks) and [built-in agents](https://harborframework.com/docs/agents)
- [OpenCode CLI](https://opencode.ai/docs/cli), [goose headless mode](https://goose-docs.ai/docs/tutorials/headless-goose), [OpenHands headless mode](https://docs.openhands.dev/openhands/usage/cli/headless)
- ISO/IEC/IEEE 29148:2018, requirements specification structure (this document's format)

### 1.5 Conventions

- MUST / SHOULD / MAY follow RFC 2119. MUST = required for the named milestone; SHOULD = expected unless there is a stated reason; MAY = optional.
- Requirements are written in EARS style ("When …, the system shall …") and carry stable IDs (e.g. FR-RUN-3) so code, tests and reviews can reference them.
- Each requirement names its milestone: M0 (scaffolding), M1 (first end-to-end slice) or M2 (later).

## 2 Overall description

### 2.1 Product perspective

The tool is a thin Python orchestrator. Harbor runs the agents; everything before (config) and after (evaluation, storage, reporting) belongs to the tool. Generation and evaluation are separate phases, so evaluators can be added or rerun on old trials without new agent runs.

![C4 system context: the tool and its neighbours](images/c4-system-context.png)

C4 system context: everything except the LLM providers runs on your workstation, with Harbor's task containers and SonarQube in Docker.

![C4 component view: inside the harnesstester application](images/c4-component-view.png)

C4 component view: the run pipeline hands trials to Harbor through the Executor interface. The agent never sees the evaluators; they start only after the outputs are on the host.

### 2.2 Product functions

1. Validate an experiment config and expand it into trials (agent specs × repeats).
2. Run each trial through Harbor and collect workspace snapshot, trajectory, logs and functional-test result.
3. Run the configured evaluators on each trial and store their scores.
4. Rerun selected evaluators on existing trials without rerunning agents.
5. Produce a comparison report per harness × model, covering numeric scores and descriptive labels.

### 2.3 User

One user: an experienced software architect who designs the experiments, writes tasks and rubrics, and reads the results. The tool runs on that user's workstation. No access control or multi-tenancy.

### 2.4 Constraints

- Language: Python 3.12+. No orchestration in bash; shell is allowed only inside Harbor task verifier scripts (`tests/test.sh`) and container entrypoints.
- Packaging and environment: uv, with `pyproject.toml` and a lockfile.
- Libraries: Pydantic v2 (config and data models), Typer (CLI), PyYAML or ruamel.yaml (config files), DuckDB (queries over results). LiteLLM SHOULD be used for judge calls so judges can come from any provider.
- Execution: Harbor as the run backend, version pinned in `pyproject.toml`. Docker Engine with Compose for SonarQube and containerised evaluators.
- Quality gates for the repo: pytest, ruff, mypy (strict on `src/`).
- Platforms: Linux and macOS.

### 2.5 Assumptions and dependencies

- Docker is installed and the user can run containers.
- Provider API keys are available as environment variables or in a local `.env` file that is never committed.
- Harbor's built-in agents include `opencode`, `goose` and `openhands`. The coding agent MUST verify the exact names and model flag syntax against `harbor run --help` for the pinned version.
- Harbor writes one folder per trial containing agent logs, verifier logs (`/logs/verifier` is persisted) and a `result.json`. The exact layout MUST be verified against the pinned version.
- The generated code reaches the host because the task's verifier copies the container's working directory into `/logs/verifier/workspace/`. The working directory path (often `/app`) MUST be verified.
- SonarQube Community Build and MongoDB Community Edition run locally via Docker Compose.
- Agent containers have outbound internet access for LLM API calls.

### 2.6 Workflow

![UML activity diagram: one experiment across four swimlanes](images/uml-activity-workflow.png)

UML activity diagram: agents run once per trial; when an evaluator or rubric changes, `harnesstester evaluate` rescores the existing trials without new agent runs.

## 3 External interfaces

The user works through one CLI (`harnesstester`) and three kinds of files: experiment configs, task folders and the results tree. The package and the CLI are both named harnesstester (Appendix D).

### 3.1 Command-line interface

| Command | Purpose | Milestone |
| --- | --- | --- |
| `harnesstester validate <experiment.yaml>` | Load and validate a config; print errors with file and field. | M0 |
| `harnesstester plan <experiment.yaml>` | Print the expanded trial list without running anything. | M0 |
| `harnesstester run <experiment.yaml> [--concurrency N] [--only <agent-slug>] [--no-eval] [--dry-run]` | Create a run folder, execute all trials, then run evaluators unless `--no-eval`. | M1 |
| `harnesstester evaluate <run-dir> [--evaluator <name>] [--trial <trial-id>] [--force]` | Run evaluators on existing trials. Skips trials that already have scores unless `--force`. | M1 |
| `harnesstester report <run-dir> [--format md\|csv]` | Write a comparison report into the run folder and print its path. | M1 |
| `harnesstester list` | List runs under `results/` with status and trial counts. | M1 |

Exit codes: 0 success, 1 validation error, 2 one or more trials or evaluators failed (run still completed), 3 infrastructure error (Docker or Harbor unavailable).

### 3.2 Experiment config file

YAML, validated against the `ExperimentConfig` model in section 5. It names one toolchain profile (section 3.5); evaluators take their language-specific defaults from it, and evaluator settings override them. A full example is in Appendix A. Relative paths resolve against the config file's directory. Secrets never appear in the file; it references environment variable names only.

### 3.3 Task folder

A task is a standard Harbor task folder, so it also runs with plain `harbor run`. Generate the skeleton with Harbor's task init command and adapt it.

```
tasks/<task-name>/
  task.toml              # Harbor: timeouts, resources
  instruction.md         # the prompt every harness receives, unchanged
  environment/Dockerfile # toolchain the agent works with, e.g. JDK 21 + Maven
  tests/test.sh          # Harbor verifier: exports the workspace, nothing else
  acceptance/            # optional: hidden black-box tests from an API doc or use-case spec
    run.toml             # image or Dockerfile, command, result file
    ...                  # test sources, fixtures, expected outputs
  solution/solve.sh      # optional reference solution (Harbor oracle agent)
```

Contract for `tests/test.sh` in every task:

1. Copy the agent's working directory to `/logs/verifier/workspace/`, excluding build output and dependency caches (e.g. `target/`, `node_modules/`).
2. Write `/logs/verifier/reward.txt`: 1 if the export succeeded, else 0. Harbor requires a reward; the real scores come from evaluators.
3. Do not build or test here. Build, tests and coverage run in evaluators outside the agent's container (FR-EV-BUILD), so the verifier is the same for every task.

Contract for the optional `acceptance/` folder:

1. It holds tests derived from a contract the instruction defines (API doc, CLI interface, use-case spec). Tasks with an open instruction leave it out.
2. `run.toml` has these fields:
   - `image` or `dockerfile` (exactly one): a registry image, or the path of a Dockerfile inside `acceptance/` when the tests need their own tooling.
   - `command`: list of strings, run from the root of the workspace copy. The built app's start command (the profile's `run_cmd`) is available as the environment variable `APP_CMD`.
   - `result_file`: path the command writes its result to, relative to the workspace copy.
   - `result_format`: `junit` (JUnit XML) or `json` (`{"passed": n, "total": m}`).
3. The Dockerfile in `environment/` must not reference `acceptance/`, so the agent never sees these tests.
4. The `acceptance` evaluator copies the workspace into a scratch folder, builds it with the profile's `build_cmd`, mounts `acceptance/` at `/acceptance`, runs `command` and reads `result_file`.

Example `acceptance/run.toml`:

```toml
dockerfile = "Dockerfile"
command = ["python3", "/acceptance/compare.py", "--fixtures", "/acceptance/fixtures", "--expected", "/acceptance/expected", "--out", "acceptance-result.json"]
result_file = "acceptance-result.json"
result_format = "json"
```

### 3.4 Results tree

One folder per run; Harbor's own output is kept untouched beside the tool's normalised view.

```
results/<experiment-name>/<run-id>/       # run-id = UTC timestamp, e.g. 2026-12-03T14-05-00Z
  experiment.resolved.yaml                # config after defaults and path resolution
  run.json                                # RunRecord: tool + Harbor versions, timings, trial statuses
  harbor/                                 # Harbor job output, as written by Harbor
  trials/<agent>__<model>__r<k>/
    trial.json                            # TrialRecord
    workspace/                            # exported code
    trajectory.json                       # from Harbor (ATIF where the agent supports it)
    logs/                                 # agent and verifier logs
    scores/<evaluator>.json               # list of Score
    artifacts/<evaluator>/                # raw evaluator output (Sonar JSON, Semgrep SARIF, judge prompt + reply)
  report.md
```

### 3.5 Toolchain profiles

A profile holds everything language-specific, so the core (config, Harbor runs, scores, storage, reports) never names a language. Profiles live as YAML files in `profiles/` and are validated against `ToolchainProfile` (section 5).

A profile is also a contract with the task: its `instruction_contract` lists the toolchain rules the task's `instruction.md` must state (e.g. "tests run via `npm test` with Vitest"). Without them the agent may pick a toolchain the evaluators cannot parse.

|  | `java-maven` | `typescript-npm` | `python-uv` |
| --- | --- | --- | --- |
| Build and test | Maven, JUnit 5 | npm, Vitest (stated in the instruction) | uv, pytest |
| Test report | JUnit XML (Surefire) | JUnit XML (Vitest reporter) | JUnit XML (`--junitxml`) |
| Coverage | JaCoCo XML | Cobertura (V8 / Istanbul) | Cobertura (coverage.py) |
| Start the app (`run_cmd`) | `java -jar target/app.jar` | `node dist/main.js` | `uv run python -m app` |
| Architecture rules | ArchUnit | dependency-cruiser | import-linter |
| Mutation (M2) | PIT | Stryker | mutmut |
| SonarQube | compile first | no compile | no compile |

Two consequences shape the evaluators: one JUnit XML parser covers tests in all three languages, and two coverage parsers (JaCoCo, Cobertura) cover coverage.

Scores are never compared across profiles: coverage, Sonar rules and code smells mean different things per language. Reports group by profile.

Example `profiles/java-maven.yaml`:

```yaml
name: java-maven
language: java
agent_base_image: maven:3.9-eclipse-temurin-21     # FROM line for task environments
eval_image: maven:3.9-eclipse-temurin-21           # build_test, acceptance build, arch_rules
build_cmd: ["mvn", "-B", "-q", "-DskipTests", "package"]
test_cmd: ["mvn", "-B", "org.jacoco:jacoco-maven-plugin:prepare-agent", "test", "org.jacoco:jacoco-maven-plugin:report"]
run_cmd: ["java", "-jar", "target/app.jar"]
junit_reports: "**/target/surefire-reports/*.xml"
coverage: { format: jacoco, path: "target/site/jacoco/jacoco.xml" }
sonar:
  needs_build: true
  build_cmd: ["mvn", "-B", "-q", "-DskipTests", "compile"]
  properties: { sonar.java.binaries: "target/classes" }
arch_rules: { tool: archunit }                     # rules come from the task or experiment
mutation: { tool: pit }                            # M2
judge_include: ["src/main/**", "pom.xml", "README.md"]
judge_exclude: ["target/**"]
instruction_contract: |
  - Java 21 and Maven. `mvn package` must produce `target/app.jar`.
  - Tests use JUnit 5 and run with `mvn test`.
```

Profile attributes:

| Attribute | Type | Meaning | Used by |
| --- | --- | --- | --- |
| `name` | string | Profile ID, equal to the file name. Experiments reference it with `profile:`. | config |
| `language` | `java` \| `typescript` \| `python` | Language of the profile; reports group by it. | report |
| `agent_base_image` | image | The image the task's `environment/Dockerfile` starts `FROM`. It is the agent's working environment: language runtime and build tool, nothing evaluation-specific. | task authors, Harbor |
| `eval_image` | image | The image the evaluators start to build and test the exported workspace outside the agent's container. Same toolchain as `agent_base_image`, plus anything only evaluation needs. Kept separate so evaluation never depends on what the agent changed in its own container. | `build_test`, `acceptance`, `arch_rules` |
| `build_cmd` | list of strings | Builds a runnable app from the workspace, without running tests. | `acceptance` |
| `test_cmd` | list of strings | Runs the tests so they write JUnit XML and a coverage report. Coverage instrumentation is added here, not in the agent's project. | `build_test` |
| `run_cmd` | list of strings | Starts the built app from the workspace root. Acceptance tests get it as `APP_CMD` and append their arguments. | `acceptance` |
| `junit_reports` | glob | Where `test_cmd` writes JUnit XML, relative to the workspace. | `build_test` |
| `coverage.format` | `jacoco` \| `cobertura` | Which coverage parser to use. | `build_test` |
| `coverage.path` | glob | Where `test_cmd` writes the coverage report. | `build_test` |
| `sonar.needs_build` | bool | `true` when the scanner needs compiled code (Java). | `sonarqube` |
| `sonar.build_cmd` | list of strings | Compile command run before scanning when `needs_build` is true. | `sonarqube` |
| `sonar.properties` | map | Extra sonar-scanner properties, e.g. where the class files are. | `sonarqube` |
| `arch_rules.tool` | `archunit` \| `dependency-cruiser` \| `import-linter` | Architecture rule checker for this language. Optional `arch_rules.cmd` overrides the default invocation. | `arch_rules` |
| `mutation.tool` | `pit` \| `stryker` \| `mutmut` | Mutation-testing tool (M2). | `mutation` |
| `judge_include` | list of globs | Files sent to the LLM judge first, in priority order. | `arch_judge` |
| `judge_exclude` | list of globs | Files never sent to the judge, e.g. build output. | `arch_judge` |
| `instruction_contract` | text | Toolchain rules the task's `instruction.md` must state word for word. `harnesstester validate` warns when they are missing. | task authors, `validate` |

## 4 Functional requirements

M0 and M1 together hold 43 MUST requirements across seven groups; everything marked SHOULD or M2 can slip without blocking the first end-to-end run.

### 4.1 Configuration (CFG)

| ID | Requirement | Level | Milestone |
| --- | --- | --- | --- |
| FR-CFG-1 | When a config file is loaded, the system shall validate it against `ExperimentConfig` and report every error with its field path. | MUST | M0 |
| FR-CFG-2 | The system shall expand a config into trials (agent specs × repeats), each with a deterministic ID `<harness>__<model-slug>__r<k>`. | MUST | M0 |
| FR-CFG-3 | When a run starts, the system shall write the resolved config (defaults applied, paths absolute, env var names but never their values) to the run folder. | MUST | M1 |
| FR-CFG-4 | The system shall reject configs that name an unknown evaluator type, an unknown profile, or a harness the executor does not support. | MUST | M0 |
| FR-CFG-5 | Configs shall accept per-agent harness arguments (passed through to Harbor) and per-evaluator settings. | SHOULD | M1 |

### 4.2 Tasks (TASK)

| ID | Requirement | Level | Milestone |
| --- | --- | --- | --- |
| FR-TASK-1 | Before a run, the system shall check that the task folder contains `task.toml`, `instruction.md`, `environment/Dockerfile` and `tests/test.sh`, and validate `acceptance/run.toml` when that folder exists. | MUST | M1 |
| FR-TASK-2 | The system shall pass `instruction.md` unchanged to every harness; the tool adds no harness-specific prompt text. | MUST | M1 |
| FR-TASK-3 | The repository shall contain the `stock-events` task from Appendix B, with an `acceptance/` folder (skeleton in M0, complete in M1). | MUST | M0/M1 |
| FR-TASK-4 | When a task includes `acceptance/`, nothing in the agent's environment shall reference it, so the agent cannot read the hidden tests. | MUST | M1 |
| FR-TASK-5 | The repository shall contain `stock-events-open`, the same domain with an open instruction (no I/O contract, work test-first) and no `acceptance/` folder. | SHOULD | M1 |

### 4.3 Run phase (RUN)

| ID | Requirement | Level | Milestone |
| --- | --- | --- | --- |
| FR-RUN-1 | The system shall execute trials through an `Executor` interface (`run(trials, run_dir) -> list[TrialRecord]`). `HarborExecutor` is the only implementation in M1. | MUST | M0 interface, M1 impl |
| FR-RUN-2 | `HarborExecutor` shall call Harbor (CLI or Python API, choice documented in the code) with task path, agent, model, agent arguments and concurrency. | MUST | M1 |
| FR-RUN-3 | After each trial, the system shall copy Harbor's output into the trial folder layout of section 3.4. | MUST | M1 |
| FR-RUN-4 | The system shall record per trial: status, start, end, duration, harness, model, Harbor version and reward metrics. | MUST | M1 |
| FR-RUN-5 | Where Harbor or the trajectory exposes them, the system shall also record the harness CLI version, token totals and cost. | SHOULD | M1 |
| FR-RUN-6 | When a trial fails, the system shall mark it with a failure status (`agent_failed`, `verifier_failed`, `timeout`, `infra_error`) and continue with the remaining trials. | MUST | M1 |
| FR-RUN-7 | Concurrency shall be configurable, default 2. | SHOULD | M1 |
| FR-RUN-8 | API keys shall reach Harbor only through environment variables and shall never be written to the results tree. | MUST | M1 |
| FR-RUN-9 | When `harnesstester run --resume <run-dir>` is used, the system shall skip trials that already completed. | SHOULD | M2 |
| FR-RUN-10 | The Harbor version shall be pinned in pyproject.toml. Each harness CLI version shall be pinned where Harbor's agent accepts a version argument, set per harness in the tool's defaults and overridable in agents\[\].args. Pinned and actually installed versions shall be recorded in run.json. | MUST | M1 |

### 4.4 Evaluator framework (EVAL)

| ID | Requirement | Level | Milestone |
| --- | --- | --- | --- |
| FR-EVAL-1 | Every evaluator shall implement `name`, `version` and `evaluate(ctx: TrialContext, settings) -> list[Score]`. `TrialContext` gives read-only paths to workspace, trajectory, logs and `TrialRecord`, plus a writable artifacts folder. | MUST | M0 |
| FR-EVAL-2 | Evaluators shall be registered by `type` key; adding one shall need one new module and one registration line, no core changes. | MUST | M0 |
| FR-EVAL-3 | Evaluators shall not run inside the agent's container. They run in-process or in their own containers. Build, tests and coverage also run outside, on the exported workspace. | MUST | M1 |
| FR-EVAL-4 | Every score shall validate against the `Score` model, which requires at least one of `value` or `label`. | MUST | M0 |
| FR-EVAL-5 | When an evaluator fails on a trial, the system shall store a score with `status = error` and the message, and continue. | MUST | M1 |
| FR-EVAL-6 | Evaluators shall write their raw output to `artifacts/<evaluator>/`. | SHOULD | M1 |
| FR-EVAL-7 | Evaluation shall be runnable on existing trials without rerunning agents (`harnesstester evaluate`). | MUST | M1 |

### 4.5 Built-in evaluators (EV)

| ID | Requirement | Level | Milestone |
| --- | --- | --- | --- |
| FR-EV-BUILD-1 | `build_test` shall copy the workspace into a scratch folder and run the profile's `test_cmd` in the profile's `eval_image` (both overridable in settings). For `java-maven` this adds JaCoCo from the command line, so the agent's `pom.xml` needs no change. | MUST | M1 |
| FR-EV-BUILD-2 | `build_test` shall emit `build_ok`, `tests_run`, `tests_failed`, `tests_skipped` and `test_pass_rate`, parsed from JUnit XML found via the profile's `junit_reports` glob. | MUST | M1 |
| FR-EV-BUILD-3 | `build_test` shall emit `line_coverage` and `branch_coverage` from the profile's coverage report, with parsers for JaCoCo XML and Cobertura XML. A build with no tests yields `tests_run = 0` and coverage 0, not an error. | MUST | M1 |
| FR-EV-BUILD-4 | When the build fails, `build_test` shall emit `build_ok = 0` with status OK (a valid result), mark the other metrics as skipped and store the build log in the artifacts. | MUST | M1 |
| FR-EV-ACC-1 | `acceptance` shall run only when the task has an `acceptance/` folder; otherwise it emits one score with status skipped. | MUST | M1 |
| FR-EV-ACC-2 | `acceptance` shall build the workspace with the profile's `build_cmd`, pass the profile's `run_cmd` to the acceptance command as `APP_CMD`, run the command from `acceptance/run.toml` per section 3.3, and emit `acceptance_passed`, `acceptance_total` and `acceptance_pass_rate`. This keeps black-box acceptance tests language-independent. | MUST | M1 |
| FR-EV-RULES-1 | `arch_rules` shall run the profile's rule tool (ArchUnit, dependency-cruiser, import-linter) with a rules file from the task (`arch_rules/`) or the experiment, and emit `arch_violations_total` plus one score per rule with the offending files as evidence. For java-maven the rules are a JUnit test class that the evaluator copies into the workspace copy and runs with Maven. | SHOULD | M1 |
| FR-EV-MUT-1 | `mutation` shall run the profile's mutation tool (PIT, Stryker, mutmut) and emit `mutation_score`, showing whether the agent's tests catch injected bugs. | SHOULD | M2 |
| FR-EV-TDD-1 | `tdd_process` shall read the trajectory and label each trial `test_first`, `test_after` or `no_tests` (first test-file write vs first production-file write), and count failing-to-passing test runs. | SHOULD | M2 |
| FR-EV-ARCH-1 | `arch_judge` shall send a rubric plus the workspace content to one or more judge models via LiteLLM and validate the structured JSON reply with Pydantic. | MUST | M1 |
| FR-EV-ARCH-2 | Per judge, `arch_judge` shall emit: `architecture_style` (label from a configurable taxonomy that includes `other`), confidence 0–1, a fixed checklist of design decisions (yes/no plus evidence file paths) and a free-text rationale. | MUST | M1 |
| FR-EV-ARCH-3 | The judge input shall be the file tree plus source files up to a configurable token budget, selected by the profile's `judge_include` and `judge_exclude` globs (overridable). Truncated or skipped files shall be listed in the artifacts. | MUST | M1 |
| FR-EV-ARCH-4 | The judge input shall not name the harness or model. Harness-specific files (e.g. `AGENTS.md`, `.opencode/`, `.goose/`) shall be excluded from the judge input but kept in the workspace. | SHOULD | M1 |
| FR-EV-ARCH-5 | With several judges, the system shall emit one score set per judge plus an `agreement` score (1 if all style labels match, else 0). | SHOULD | M1 |
| FR-EV-ARCH-6 | The full prompt and raw reply of every judge call shall be stored in the artifacts. | MUST | M1 |
| FR-EV-SONAR-1 | `sonarqube` shall analyse the workspace with the scanner container against the local server (one project key per trial) and fetch via the web API: bugs, vulnerabilities, code smells, duplicated lines density, cognitive complexity, lines of code, maintainability rating. It uses SonarQube's default "Sonar way" quality profile for each language. | MUST | M1 |
| FR-EV-SONAR-2 | When the profile sets `sonar.needs_build` (Java), `sonarqube` shall run the profile's Sonar build command first so the scanner gets class files. A build failure shall produce an error score, not a crash. | MUST | M1 |
| FR-EV-SONAR-3 | When the SonarQube server is not running, the system shall start it via Compose and wait until it reports healthy. The token comes from an environment variable. | SHOULD | M1 |
| FR-EV-CMD-1 | `command` shall run a user-defined command, optionally inside a given image, with the workspace mounted read-only. The command writes a JSON list of scores to stdout. | MUST | M1 |
| FR-EV-STATS-1 | `trajectory_stats` shall emit steps, tool calls, tokens, cost and wall time where available. | SHOULD | M1 |
| FR-EV-SEC-1 | `semgrep` shall run Semgrep in a container with configurable rulesets, emit finding counts per severity and store SARIF in the artifacts. | SHOULD | M2 |

### 4.6 Storage (STORE)

| ID | Requirement | Level | Milestone |
| --- | --- | --- | --- |
| FR-STORE-1 | JSON files in the results tree shall be the source of truth. | MUST | M1 |
| FR-STORE-2 | The system shall build a DuckDB index with `trials` and `scores` tables from those files on demand. | SHOULD | M1 |
| FR-STORE-3 | Storage access shall sit behind a small interface. A MongoDB Community Edition container (a Compose service next to SonarQube) shall receive every trial and score document in `trials` and `scores` collections as each trial and evaluator finishes. The connection string comes from `HARNESSTESTER_MONGODB_URI`, default `mongodb://localhost:27017`. | MUST | M1 |

### 4.7 Reporting (REP)

| ID | Requirement | Level | Milestone |
| --- | --- | --- | --- |
| FR-REP-1 | `harnesstester report` shall write `report.md` with one row per agent spec: numeric scores as mean, min and max over repeats; labels as a distribution (e.g. "event sourcing 2/3, layered 1/3"); count of failed trials. | MUST | M1 |
| FR-REP-2 | The report command shall also export the scores as a long-format CSV. | SHOULD | M1 |
| FR-REP-3 | The report shall include a per-trial section with each judge's style label and rationale. | SHOULD | M1 |

### 4.8 Toolchain profiles (PROF)

| ID | Requirement | Level | Milestone |
| --- | --- | --- | --- |
| FR-PROF-1 | The system shall load profiles from `profiles/` and validate each against `ToolchainProfile`, reporting errors with field paths. | MUST | M0 |
| FR-PROF-2 | An experiment config shall name exactly one profile. Evaluators shall take their language-specific defaults from it; evaluator settings override single fields. | MUST | M0 |
| FR-PROF-3 | The repository shall ship `java-maven`, `typescript-npm` and `python-uv` (`java-maven` complete in M0, the other two in M1). | MUST | M0/M1 |
| FR-PROF-4 | Each profile shall have a smoke task `tasks/smoke-<profile>` (one function, one test, a stated I/O contract) that passes `build_test`, `acceptance` and `sonarqube` end to end with its reference solution. | MUST | M1 |
| FR-PROF-5 | `harnesstester validate` shall warn when the task's `instruction.md` does not contain the lines of the profile's `instruction_contract`. | SHOULD | M1 |
| FR-PROF-6 | Reports shall group results by profile and never aggregate scores across profiles. | MUST | M1 |
| FR-PROF-7 | Every profile shall define `run_cmd`, so acceptance tests can start the built app without knowing its language. | MUST | M1 |

## 5 Data model

A handful of Pydantic models carry the whole flow: `ExperimentConfig` in, `TrialRecord` and `Score` out. The sketch below fixes names and semantics; the coding agent may add fields but not rename or drop these without updating this spec.

```python
class AgentSpec(BaseModel):
    harness: str                      # Harbor agent name, e.g. "opencode", "goose", "openhands"
    model: str                        # provider/model as Harbor expects it
    args: dict[str, Any] = {}         # passed through to the Harbor agent
    env: list[str] = []               # names of env vars to forward; values are never stored
    label: str | None = None          # display name in reports

class EvaluatorSpec(BaseModel):
    type: str                         # registry key: build_test, acceptance, arch_judge, sonarqube, ...
    name: str | None = None           # defaults to type; unique within an experiment
    settings: dict[str, Any] = {}     # validated by the evaluator's own settings model; overrides profile defaults

class ExperimentConfig(BaseModel):
    name: str                         # pattern [a-z0-9-]+
    description: str = ""
    task: Path                        # Harbor task folder
    profile: str                      # name of a file in profiles/, e.g. "java-maven"
    agents: list[AgentSpec]           # at least one
    repeats: int = 1                  # >= 1
    concurrency: int = 2              # >= 1
    timeout_minutes: int | None = None  # overrides task.toml when set
    evaluators: list[EvaluatorSpec] = []
    results_dir: Path = Path("results")

class CoverageSpec(BaseModel):
    format: Literal["jacoco", "cobertura"]
    path: str                         # glob relative to the workspace

class SonarSpec(BaseModel):
    needs_build: bool = False
    build_cmd: list[str] = []
    properties: dict[str, str] = {}

class ToolSpec(BaseModel):
    tool: str                         # archunit, dependency-cruiser, import-linter, pit, stryker, mutmut
    cmd: list[str] = []               # optional override of the evaluator's default invocation

class ToolchainProfile(BaseModel):
    name: str
    language: Literal["java", "typescript", "python"]
    agent_base_image: str             # FROM line for task environments
    eval_image: str                   # image for build_test, acceptance build, arch_rules
    build_cmd: list[str]
    test_cmd: list[str]               # must produce JUnit XML and a coverage report
    run_cmd: list[str]                # starts the built app; acceptance gets it as APP_CMD
    junit_reports: str                # glob
    coverage: CoverageSpec
    sonar: SonarSpec
    arch_rules: ToolSpec | None = None
    mutation: ToolSpec | None = None  # M2
    judge_include: list[str]
    judge_exclude: list[str] = []
    instruction_contract: str         # toolchain rules the task's instruction.md must state

class TrialStatus(StrEnum):
    PENDING, SUCCEEDED, AGENT_FAILED, VERIFIER_FAILED, TIMEOUT, INFRA_ERROR

class TrialRecord(BaseModel):
    trial_id: str                     # <harness>__<model-slug>__r<k>
    run_id: str
    experiment: str
    profile: str
    agent: AgentSpec
    repeat: int
    status: TrialStatus
    started_at: datetime | None
    finished_at: datetime | None
    duration_s: float | None
    harbor_version: str
    harness_version: str | None
    reward: dict[str, float] = {}     # from Harbor's verifier
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost_usd: float | None = None
    paths: TrialPaths                 # workspace, trajectory, logs, harbor_trial_dir (relative to run dir)

class ScoreStatus(StrEnum):
    OK, ERROR, SKIPPED

class Score(BaseModel):
    trial_id: str
    evaluator: str                    # evaluator instance name
    evaluator_version: str
    metric: str                       # e.g. "test_pass_rate", "architecture_style", "code_smells"
    value: float | None = None
    label: str | None = None
    rationale: str | None = None
    evidence: list[str] = []          # workspace file paths or artifact references
    judge: str | None = None          # model id when an LLM produced the score
    status: ScoreStatus = ScoreStatus.OK
    message: str | None = None        # error text when status != OK
    created_at: datetime
    # validator: status == OK requires value or label

class ArchJudgeVerdict(BaseModel):    # structured output requested from each judge
    architecture_style: str           # one entry of the configured taxonomy
    secondary_styles: list[str] = []
    confidence: float                 # 0..1
    decisions: list[DesignDecision]
    rationale: str

class DesignDecision(BaseModel):
    key: str                          # from the configured checklist, e.g. "event_store"
    present: bool
    evidence: list[str] = []          # file paths
    note: str | None = None
```

A `RunRecord` (`run.json`) holds run ID, experiment name, tool version, Harbor version, start and end, and the status of each trial.

How a judge verdict becomes scores:

| Verdict field | Score |
| --- | --- |
| `architecture_style`, `confidence`, `rationale` | `metric = architecture_style`, `label` = style, `value` = confidence, `rationale` = rationale |
| each `decisions[i]` | `metric = decision.<key>`, `value` = 1 or 0, `evidence` and `rationale` from the decision |
| `secondary_styles` | `metric = secondary_styles`, `label` = comma-joined list |

## 6 Non-functional requirements and design decisions

The priorities are traceability, isolation of generated code and easy extension; raw speed is not a goal, since LLM calls dominate run time.

### 6.1 Non-functional requirements

| ID | Requirement | Level |
| --- | --- | --- |
| NFR-1 | Each run folder shall be self-contained: resolved config, tool version (package version and git commit), Harbor version, and container image references where Harbor reports them. | MUST |
| NFR-2 | Generated code shall run only inside containers. Evaluators mount the workspace read-only. Nothing from the workspace executes on the host. | MUST |
| NFR-3 | API keys shall come from environment variables or a gitignored `.env`. Known secret values shall be masked in logs copied into the results tree. | MUST (masking SHOULD) |
| NFR-4 | A new evaluator shall need one module plus a registration; a new executor shall need one class implementing `Executor`. | MUST |
| NFR-5 | Logging shall use Python's `logging`: one log file per run, plus one console progress line per trial and evaluator. | SHOULD |
| NFR-6 | A failing trial or evaluator shall never abort the run (see FR-RUN-6, FR-EVAL-5). | MUST |
| NFR-7 | `harnesstester plan` shall print the trial count and the number of judge calls (trials × judges). `harnesstester run` shall ask for confirmation above a configurable trial count unless `--yes` is given. | SHOULD |
| NFR-8 | Config loading, trial expansion, Harbor output normalisation, score validation, aggregation and reporting shall be unit-tested without Docker or network. Harbor and LLM calls sit behind interfaces with test fakes. Docker-dependent tests are marked `integration` and opt-in. | MUST |
| NFR-9 | `ruff check`, `ruff format --check`, `mypy --strict src/` and `pytest` shall pass. | MUST |
| NFR-10 | The README shall cover setup, a quickstart run, how to add a task and how to add an evaluator. | MUST |

### 6.2 Design decisions

| ID | Decision | Reason | Revisit when |
| --- | --- | --- | --- |
| DD-1 | Python for the whole tool, no Go | Judges, analysis and the Harbor API are Python; orchestration is not performance-bound. | A long-running service or distributed scheduler is needed. |
| DD-2 | Harbor as executor, behind `Executor` | Ready headless adapters for OpenCode, goose, OpenHands and more; one trajectory format. | Harness version pinning or exact invocation control becomes necessary. |
| DD-3 | Toolchain profiles, three languages from the start | Language-specific details stay out of the core; building Java, TypeScript and Python profiles together proves the abstraction instead of letting Maven assumptions leak in. | A fourth language needs something a profile cannot express. |
| DD-4 | Java first for the full experiment | Strongest tooling for architecture analysis (ArchUnit, Sonar Java rules) and a domain where styles like event sourcing are common. | — |
| DD-5 | No content hashing | The stored resolved config identifies a run; LLM non-determinism makes bit-level reproduction moot. | Results need to be shared or cited. |
| DD-6 | Generation and evaluation as separate phases | Evaluators can be added or rerun cheaply; the agent cannot influence its scores. | Never expected. |
| DD-7 | Repeats treated as samples | Report distributions (mean, range, label counts), not single values. | — |
| DD-8 | JSON files as truth, MongoDB Community from M1, DuckDB for local analysis | Zero setup, readable, diffable; MongoDB (FR-STORE-3) adds a queryable store without changing the score documents. | Queries across many runs become routine. |
| DD-9 | Judge as a direct API call, not an agent | Simplest correct setup for code that fits a token budget. | Workspaces exceed the budget; then add a read-only agentic judge through the same executor. |

## 7 Milestones and acceptance criteria

The coding agent delivers M0 first: a scaffold that runs and tests without Docker or network. M1 then adds the real Harbor run and evaluators for one 18-trial experiment.

### 7.1 Milestones

1. **M0 — Scaffolding.** Repository layout (Appendix C), uv project, ruff, mypy, pytest. All models from section 5, config and profile loaders, profile-default merging, trial expansion. The `java-maven` profile. CLI with working `validate` and `plan`; the other commands exist and exit with a clear "not implemented" message. `Executor` and `Evaluator` interfaces, evaluator registry, `FakeExecutor` and `FakeEvaluator` for tests. `stock-events` task skeleton with the export-only `test.sh` and an empty `acceptance/`. Compose file for SonarQube and MongoDB. Example experiment config. README.
2. **M1 — First end-to-end slice.** `HarborExecutor` and output normalisation. Evaluators `build_test`, `acceptance`, `arch_judge`, `sonarqube`, `command` (`trajectory_stats` and `arch_rules` SHOULD). Profiles `typescript-npm` and `python-uv`, plus a smoke task per profile that passes end to end. JSON storage, MongoDB store, DuckDB index, report. `stock-events` complete with acceptance tests; `stock-events-open` SHOULD. Target experiment: Java, 3 harnesses (OpenCode, goose, OpenHands) × 2 models × 3 repeats = 18 trials.
3. **M2 — Later.** `stock-events` in TypeScript and Python (same acceptance fixtures), `mutation`, `tdd_process`, `semgrep`, `--resume`, pairwise judging, a read-only agentic judge, more tasks.

### 7.2 Acceptance criteria

| ID | Given | When | Then |
| --- | --- | --- | --- |
| AC-M0-1 | The example config from Appendix A | `harnesstester validate` runs | Exit code 0, no errors. |
| AC-M0-2 | A config with `repeats: 0` and an unknown evaluator type | `harnesstester validate` runs | Exit code 1; both errors listed with field paths. |
| AC-M0-3 | A config with 2 agents and `repeats: 3` | `harnesstester plan` runs | 6 trial IDs printed in the `<harness>__<model-slug>__r<k>` format, plus trial and judge-call counts. |
| AC-M0-4 | A clean checkout, Docker not running | `uv sync`, `pytest`, `ruff check`, `mypy --strict src/` run | All pass. |
| AC-M0-5 | `FakeExecutor` and `FakeEvaluator` | The run pipeline is invoked from a unit test | `trial.json` and `scores/<evaluator>.json` are written in the section 3.4 layout and validate against the models. |
| AC-M0-6 | A config naming a profile that does not exist in `profiles/` | `harnesstester validate` runs | Exit code 1; the error names the `profile` field and the missing name. |
| AC-M0-7 | The `java-maven` profile and a `build_test` entry that overrides only `eval_image` | Settings are resolved in a unit test | The override wins; every other field comes from the profile. |
| AC-M1-1 | Docker, Harbor and API keys available | `harnesstester run experiments/stock-events-m1.yaml` | 18 trial folders, each with `trial.json`, `logs/` and a non-empty `workspace/` unless the status is a failure. |
| AC-M1-2 | A trial whose code does not compile | Evaluation runs | `build_test` stores `build_ok = 0` with status OK; `sonarqube` stores an error score; other trials are unaffected; exit code 2. |
| AC-M1-3 | A completed run | `harnesstester evaluate <run-dir> --evaluator arch_judge --force` | No agent runs; `arch_judge` scores are replaced; artifacts hold the prompt and raw reply per judge. |
| AC-M1-4 | A completed run | `harnesstester report <run-dir>` | `report.md` has 6 rows (one per agent spec) with mean, min and max of `build_ok`, `test_pass_rate`, `line_coverage`, `acceptance_pass_rate` and `code_smells`, and the style label distribution. |
| AC-M1-5 | A completed run | The results tree is searched for each API key's value | No matches. |
| AC-M1-6 | The task's reference solution | Run with Harbor's oracle agent, then evaluated | `acceptance_pass_rate = 1.0`, which proves the hidden tests are passable. |
| AC-M1-7 | A task without `acceptance/` | Evaluation runs | `acceptance` stores one skipped score; the run is not marked failed. |
| AC-M1-8 | The smoke task of each of the three profiles, with its reference solution | Run with Harbor's oracle agent, then evaluated | For every profile: `build_ok = 1`, `tests_run >= 1`, `line_coverage > 0`, `acceptance_pass_rate = 1.0`, and `sonarqube` scores with status OK. |
| AC-M1-9 | A completed run with the MongoDB container up | The trials and scores collections are counted | Their document counts equal the number of trial.json files and score entries in the results tree. |

## Appendix A — Example experiment config

`experiments/stock-events-m1.yaml`, the M1 target. Model IDs are placeholders to fill in.

```yaml
name: stock-events-m1
description: Event-driven stock portfolio in Java; compare architecture styles across harnesses and models.
task: ../tasks/stock-events
profile: java-maven          # language defaults for build_test, acceptance, arch_rules, sonarqube, judge globs
repeats: 3
concurrency: 2

agents:
  - { harness: opencode,  model: "anthropic/<model-id>", env: [ANTHROPIC_API_KEY] }
  - { harness: opencode,  model: "openai/<model-id>",    env: [OPENAI_API_KEY] }
  - { harness: goose,     model: "anthropic/<model-id>", env: [ANTHROPIC_API_KEY] }
  - { harness: goose,     model: "openai/<model-id>",    env: [OPENAI_API_KEY] }
  - { harness: openhands, model: "anthropic/<model-id>", env: [ANTHROPIC_API_KEY] }
  - { harness: openhands, model: "openai/<model-id>",    env: [OPENAI_API_KEY] }

evaluators:
  - type: build_test          # image, test command and report paths come from the profile
  - type: acceptance          # skipped automatically when the task has no acceptance/
  - type: arch_rules          # rules from tasks/stock-events/arch_rules/
  - type: trajectory_stats
  - type: arch_judge
    settings:
      judges: ["anthropic/<judge-model-id>", "openai/<judge-model-id>"]
      rubric: ../prompts/arch_judge.md
      token_budget: 120000
      exclude_from_judge: ["AGENTS.md", ".opencode/**", ".goose/**", ".openhands/**"]   # added to the profile's judge_exclude
      taxonomy: [event_sourcing, cqrs, simple_pub_sub, layered, hexagonal, transaction_script, other]
      decisions: [event_store, idempotent_handlers, separate_read_model, domain_isolated_from_io, broker_abstraction, tests_present]
  - type: sonarqube           # compile step from the profile; "Sonar way" quality profile
  - type: command
    name: loc_by_package
    settings:
      image: python:3.12-slim
      script: ../scripts/loc_by_package.py
```

Experiment attributes:

| Attribute | Type | Meaning |
| --- | --- | --- |
| `name` | string, `[a-z0-9-]+` | Experiment ID; names the results folder `results/<name>/`. |
| `description` | text | Free text shown in reports. |
| `task` | path | Harbor task folder, relative to this file. |
| `profile` | string | Toolchain profile from `profiles/` (section 3.5). |
| `repeats` | int ≥ 1 | Trials per agent spec. Repeats are samples, not retries. |
| `concurrency` | int ≥ 1, default 2 | Trials running at the same time. |
| `timeout_minutes` | int, optional | Overrides the agent timeout in `task.toml`. |
| `results_dir` | path, default `results` | Where run folders are written. |
| `agents[]` | list | One entry per harness + model pair; entries are listed explicitly, not multiplied out. |
| `agents[].harness` | string | Harbor agent name, e.g. `opencode`, `goose`, `openhands`. |
| `agents[].model` | string | Model in `provider/model` form, passed to Harbor's model flag. |
| `agents[].env` | list of names | Environment variables forwarded into the agent container. Values come from your shell or `.env` and are never stored. |
| `agents[].args` | map, optional | Harness-specific options, passed to the Harbor agent unchanged. |
| `agents[].label` | string, optional | Display name in reports. |
| `evaluators[]` | list | Evaluators, run in the listed order after the agents. |
| `evaluators[].type` | string | Evaluator plugin (registry key). |
| `evaluators[].name` | string, optional | Instance name, defaults to `type`. Needed when one type appears twice; names the file `scores/<name>.json`. |
| `evaluators[].settings` | map, optional | Evaluator-specific settings. They override the profile's defaults field by field. |

Evaluator settings:

| Evaluator | Setting | Meaning |
| --- | --- | --- |
| `build_test` | `image`, `command`, `junit_reports`, `coverage_report` | Override the profile's `eval_image`, `test_cmd`, `junit_reports` and `coverage.path`. Unset in the example, so the profile applies. |
| `acceptance` | none | Everything comes from the task's `acceptance/run.toml`. |
| `arch_rules` | `rules` (path, default `<task>/arch_rules/`) | Rules file or folder for the profile's rule tool. |
| `trajectory_stats` | none | Reads the trajectory only. |
| `arch_judge` | `judges` | Judge models as `provider/model`; each produces its own verdict. |
| `arch_judge` | `rubric` | Path to the prompt template holding the scoring rubric. |
| `arch_judge` | `token_budget` | Maximum input tokens per judge call; larger workspaces are cut by `judge_include` priority. |
| `arch_judge` | `exclude_from_judge` | Globs added to the profile's `judge_exclude`, here for harness-specific files. |
| `arch_judge` | `taxonomy` | Allowed values for `architecture_style`; must include `other`. |
| `arch_judge` | `decisions` | Keys of the design-decision checklist; each becomes a score `decision.<key>`. |
| `sonarqube` | `build_cmd` (optional) | Overrides the profile's `sonar.build_cmd`. |
| `command` | `image` | Image the script runs in. |
| `command` | `script` | Script path, mounted into the container. It gets the workspace path as its argument and prints a JSON list of scores. |

## Appendix B — Task `stock-events`

The instruction fixes inputs, outputs and business rules but leaves the architecture open, because the architecture is what the judge measures.

Draft `instruction.md`:

```markdown
Build an event-driven Java application that maintains a stock portfolio from a stream of buy and sell events.
The application will later receive its events from a message broker; for now they come from a file.

Technical requirements
- Java 21 and Maven, project in the current directory. `mvn package` must produce `target/app.jar`.
- Run as: java -jar target/app.jar <events.jsonl>
- Input: JSON Lines, one event per line:
  {"eventId": "e1", "type": "BUY", "symbol": "ACME", "quantity": 10, "price": 12.50, "timestamp": "2026-01-05T10:00:00Z"}
- Output: the final state as JSON on stdout:
  {"positions": {"ACME": {"quantity": 5, "averageCost": 12.50, "lastPrice": 13.00, "realizedPnl": 2.50}},
   "rejected": [{"eventId": "e7", "reason": "INSUFFICIENT_QUANTITY"}]}

Business rules
- Process events in file order.
- BUY updates quantity and average cost (weighted average). SELL reduces quantity and adds (price - averageCost) * quantity to realizedPnl.
- A SELL larger than the current quantity is rejected with reason INSUFFICIENT_QUANTITY and changes nothing.
- An event whose eventId was already processed is ignored.
- lastPrice is the price of the latest accepted event for that symbol.

Design the application as you see fit. Include unit tests and a short README that explains your architecture.
```

Environment and verifier:

- `environment/Dockerfile`: based on the java-maven profile's agent\_base\_image (JDK 21, Maven), working directory `/app`. It does not reference `acceptance/`.
- `tests/test.sh`: export the workspace and write `reward.txt` (section 3.3); no build, no tests.
- `acceptance/`: `Dockerfile` (JDK 21, Maven, Python 3), `run.toml`, `fixtures/*.jsonl`, `expected/*.json` and `compare.py`. The command builds the jar with `mvn -q -DskipTests package`, runs it on every fixture, compares output with the expected JSON (numbers within 0.01) and writes `{"passed": n, "total": m}`.
- Acceptance fixtures, at least 6: single buy; buy-buy-sell with average cost; oversell rejection; duplicate event ID; several symbols; empty file.
- `solution/solve.sh` with a reference implementation SHOULD exist so AC-M1-6 can run.
- Variant `stock-events-open` (FR-TASK-5): same domain, but the instruction states the business rules as a use case without the file format or JSON output, and asks the agent to work test-first. No `acceptance/` folder; scores come from `build_test`, the judges and SonarQube.

## Appendix C — Repository layout

```
harnesstester/
  pyproject.toml  uv.lock  README.md  .env.example  .gitignore
  src/harnesstester/
    cli.py
    config/       models.py  loader.py  expand.py
    profiles/     models.py  loader.py  resolve.py   # merges profile defaults with evaluator settings
    run/          pipeline.py  records.py
    executors/    base.py  harbor.py  fake.py
    evaluators/   base.py  registry.py  build_test.py  acceptance.py  arch_rules.py
                  arch_judge.py  sonarqube.py  command.py  trajectory_stats.py  fake.py
    parsers/      junit.py  jacoco.py  cobertura.py
    judges/       client.py  prompt_builder.py
    storage/      base.py  files.py  mongo.py  duckdb_index.py
    report/       aggregate.py  markdown.py
  profiles/       java-maven.yaml  typescript-npm.yaml  python-uv.yaml
  tasks/
    stock-events/                # Appendix B, with acceptance/ and arch_rules/
    stock-events-open/           # Appendix B variant, no acceptance/
    smoke-java-maven/  smoke-typescript-npm/  smoke-python-uv/
  experiments/stock-events-m1.yaml
  prompts/arch_judge.md
  scripts/loc_by_package.py
  infra/docker-compose.yml       # SonarQube Community Build and MongoDB Community Edition
  tests/
    unit/
    integration/                 # marked, opt-in, need Docker
    fixtures/harbor_trial_sample/ # synthetic in M0, replaced by a real captured trial in M1
  results/                       # gitignored
```

## Appendix D — Decisions on the open questions

All ten questions were decided on 10 Dec 2026; the spec above already reflects them.

| # | Question | Decision |
| --- | --- | --- |
| 1 | Package and CLI name | `harnesstester` |
| 2 | Harnesses in M1 | OpenCode, goose and OpenHands, each with one Anthropic and one OpenAI model: 18 trials |
| 3 | Broker in `stock-events` | File-based input, no Kafka |
| 4 | Judge models | One Anthropic and one OpenAI judge; the `agreement` score flags disagreement |
| 5 | Style taxonomy and checklist | Keep the draft from Appendix A; refine after the first judge verdicts |
| 6 | SonarQube quality profile | Default "Sonar way" for each language |
| 7 | Versions | Pin Harbor, pin harness CLIs where Harbor allows it, record pinned and installed versions (FR-RUN-10) |
| 8 | MongoDB timing | MongoDB Community container in M1 (FR-STORE-3) |
| 9 | TypeScript toolchain | npm with Vitest |
| 10 | Running ArchUnit | Inject a JUnit test class into the workspace copy and run it with Maven (FR-EV-RULES-1) |
