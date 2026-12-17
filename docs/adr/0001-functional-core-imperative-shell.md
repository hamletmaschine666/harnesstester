# ADR 0001: Functional core, imperative shell

- **Status:** Accepted (2026-12-17), with the clarifications in §2.1. The code was brought in line by
  the refactor in `plans/2026-12-17T20-32-56Z_adr0001-refactor-plan.md`; see the resolution table in the
  [review](0001-review-2026-12-17.md#5-resolution).
- **Scope:** all of `src/harnesstester`: runner, evaluators, storage, reports, CLI and the planned terminal (`plans/2026-12-17T09-00-00Z_tui-design.md`).
- **Replaces:** nothing. It generalises §5 and §11 of the terminal design to the whole codebase.

## 1. Context

harnesstester grows by adding variants: new evaluators, executors, profiles, sinks, report formats,
terminal commands and suggestion rules. Each of these touches slow, flaky or costly outside systems:
Docker, Harbor, SonarQube, MongoDB, LLM APIs and the file system.

M0 and M1 were built quickly, and the same pattern keeps appearing:

- A function reads a file, decides something, logs, writes a result and exits, all in one body.
  It can only be tested with a real file tree or with heavy patching.
- Parameter lists grow one flag at a time (`run_experiment` takes 7 parameters, `build_prompt` 8).
- Hidden inputs, such as reading `os.environ` deep inside a call, make the same call behave
  differently in tests and in production.
- Mutable objects carry state between calls (`MongoSink.run_id`, `MongoSink.failed`), so the
  order of calls matters, and the types do not show that.

The terminal design (§11) showed how quickly an interactive component turns into spaghetti under
these habits. Its fix, a pure core with an I/O shell, applies to the whole codebase.

## 2. Decision

### R1. Decide or perform, never both

Every function either **decides** or **performs**.

- A *decision* is pure. Its output depends only on its arguments. It does not read the clock,
  the environment, files or the network. It does not log, write or raise for anything but
  programming errors. It returns data: values, records, errors as values, or descriptions of work
  to do.
- A *performer* does I/O and contains as little logic as it can: at most one branch on the result
  of the I/O it just did.
- An *orchestrator* is a thin performer that calls decisions and performers in order. It reads
  like a recipe.

Example: an evaluator's `evaluate` is the orchestrator. It runs the container (performer) and passes
the output to `parse_*`/`score_*` functions (decisions), which are tested with plain strings.

### R2. Inputs are explicit

- Nothing reads `os.environ`, the clock, `Path.cwd()` or a global below the entry point
  (CLI command, terminal runtime, test). The entry point reads them once and passes values or
  a typed `Environment`/`Facts` object down.
- Services (Docker runner, judge client, HTTP, Sonar, sinks) are passed in as typed `Protocol`s.
  A function does not build its own collaborators from defaults. The composition root is the only
  place that picks concrete classes.
- A default argument may be a constant. It may not be a call that does I/O
  (`options or ContainerOptions.from_environ()` is not allowed below the entry point).

### R3. Immutable data, absolute operations

- Domain data is immutable: Pydantic models with `frozen=True`, or `@dataclass(frozen=True, slots=True)`,
  holding tuples and `Mapping`s, never lists or dicts that someone mutates later.
- A change is a new value (`model_copy(update=...)`, `dataclasses.replace`), produced by a pure
  function.
- State changes are **absolute** ("set X to V", "replace the scores of evaluator E on trial T"),
  never relative ("toggle", "append", "increment"). Applying the same operation twice gives the
  same state as applying it once.
- Objects with mutable fields are allowed only in the shell (a connection, a cache of a fetched
  token), and the mutation must not change the object's observable behaviour except for speed.

### R4. Idempotent, atomic side effects

- Every write that re-runs can repeat is idempotent: replace by key (`upsert`,
  `delete+insert` under one key), write the full file, never append.
- Files are written atomically: write a temp file in the same folder, then `os.replace`
  (`storage.jsonio.write_text_atomic`). A file whose content has not changed is not rewritten when
  that matters to the user (terminal drafts).
- Operations that are not idempotent by nature (creating a new run folder, starting a trial,
  calling a paid API) say so in their docstring, and the decision before them is guarded
  (confirmed fingerprint, `--force`, existing scores).

### R5. Effects as data where order matters

Where a workflow has several steps whose order, retry or cancellation matter (the terminal, the
run pipeline), the decision returns a description of the effects (`Effect` values) and a runtime
performs them. There is one performer per effect type. This makes "what would happen" testable
without doing it, and it makes dry runs and plan output free.

Simple sequential code does not need this. A plain orchestrator (R1) is enough.

### R6. Extension through registries, not `if` chains

- Variant behaviour (evaluator types, executors, sinks, report formats, terminal commands,
  suggestion rules, wizard steps) is a value in a registry keyed by name, with a `Protocol`
  describing the contract.
- Adding a variant means adding a module and one registration. No existing function grows a
  new branch.
- Registries are built explicitly, as an immutable mapping, by one function at the composition
  root. Import-time registration into a mutable module dict is allowed only while it stays
  write-once and is frozen before first use.
- Closed sets of cases (status classification, exit codes) use `match` or a lookup table rather
  than chains of `if ... return`.

### R7. Small functions with few parameters

Enforced by ruff (see §3):

| Rule | Limit |
|------|-------|
| Cyclomatic complexity (C901) | ≤ 8 |
| Parameters (PLR0913) | ≤ 5, keyword-only after the first two where meaning is not obvious |
| Branches (PLR0912) | ≤ 12 |
| Return statements (PLR0911) | ≤ 6 |
| Statements (PLR0915) | ≤ 40 |

- When a function needs more inputs, they belong together: group them into a frozen parameter
  object (`RunRequest`, `EvaluationRequest`, `PromptInputs`).
- One level of abstraction per function. Loops over items call a function for one item.

### R8. No flag parameters

- A boolean parameter that switches between two behaviours is two functions, or an `Enum`/`Literal`
  mode (FBT001, FBT002, FBT003).
- **Exception:** Typer command functions in `cli.py` and the terminal's command specs, where
  booleans are the user-facing options. They must pass a mode or a parameter object on to the core,
  not the raw flag.

### R9. Layering and dependency direction

Packages form layers. A layer may import only from layers below it:

```
entry points        cli, terminal (shell)
orchestration       run.pipeline, terminal runtime
adapters            executors, evaluators, storage, infra, judges.client, containers
domain (pure)       records, layout, config.models, profiles models, parsers, report.aggregate,
                    judges.prompt_builder, terminal core
foundation          errors, globs
```

- The domain layer imports nothing from the layers above it, does no I/O, and is where the
  property tests live.
- There are no package cycles.
- import-linter checks the layers and the absence of cycles in CI.

### R10. Types are precise

- mypy strict everywhere. `Any` is allowed only at the boundary where untyped data enters
  (parsed YAML/JSON, third-party clients) and must be validated into a model straight away.
- No `Any`-typed fields on domain types or service slots; use a `Protocol`.
- Errors that a caller is expected to handle are values or typed exceptions from `errors.py`,
  never bare `Exception`.

### 2.1 Clarifications made at acceptance

- **Clock reads (R2).** A performer may read the clock to timestamp what it observes (`started_at`,
  `finished_at`, a polling deadline). A *decision* that depends on time gets the time as a parameter
  (`new_run_id(now)`, `RunRequest.now`).
- **Adapter state (R3).** An adapter may keep one documented piece of internal state when it is a
  cache or a circuit breaker and does not change what callers must do or in which order:
  `SonarServer._token` (token cache) and `MongoSink.failed` (stop writing after the first outage).
  Everything else on adapters is set in the constructor and never rebound.
- **Evaluator registry (R6, review L9).** Import-time registration stays a plain module dict.
  It is write-once, duplicate names raise, and tests register and unregister test evaluators.
  Freezing it would only make those tests patch around it.
- **Composition root (R2).** Only `compose.py` (`HostEnvironment.capture()`) reads `os.environ`,
  the working directory, the home directory and the user id. `judges/client.py` may also touch
  `os.environ`, only to keep LiteLLM from reading keys from it. `cli.py` reads nothing itself.

## 3. Enforcement

The gate is run by tools, not by judgement: a change that breaks a rule cannot be committed or
merged. The settings live in `pyproject.toml`; each per-file ignore states its reason there.

```toml
[tool.ruff.lint]
select = ["E", "F", "W", "I", "B", "UP", "SIM", "RUF", "PTH", "N",
          "C90", "PLR0911", "PLR0912", "PLR0913", "PLR0915", "PLW0602", "PLW0603", "FBT"]

[tool.ruff.lint.mccabe]
max-complexity = 8

[tool.ruff.lint.pylint]
max-args = 5
max-branches = 12
max-returns = 6
max-statements = 40

[tool.ruff.lint.per-file-ignores]
"src/harnesstester/cli.py" = ["FBT001", "FBT002", "PLR0913"]   # R8 exception: Typer options
"tests/**" = ["FBT001", "FBT002", "FBT003", "PLR0913"]          # fixtures, parametrised cases
"tasks/**" = ["C90", "PLR0911", "PLR0912", "PLR0913", "PLR0915", "FBT"]  # experiment inputs
```

| Check | Tool | Rules |
|-------|------|-------|
| Lint, function limits, flag parameters | `ruff check` | R7, R8, R3 (no rebound globals) |
| Formatting | `ruff format --check` | – |
| Types | `mypy --strict` | R10 |
| Layers, no cycles | `lint-imports` (import-linter `layers` contract) | R9 |
| Host access only in the composition root | `tests/architecture/test_adr0001.py` (AST scan) | R2 |
| Writes only through `fs.py` | `tests/architecture/test_adr0001.py` (AST scan) | R4 |
| Every dataclass and Pydantic model frozen | `tests/architecture/test_adr0001.py` (imports every module) | R3 |
| Unit tests, coverage ≥ 90 % | `pytest --cov` | – |

Where it runs:

- **pre-commit hook** (`.pre-commit-config.yaml`): every check above, with the tool versions pinned
  in `uv.lock`. Install with `uv run pre-commit install`.
- **CI** (`.github/workflows/quality.yml`): the same hooks on every push and pull request.
- **Claude Code sessions** (`.claude/settings.json`): a SessionStart hook installs the pre-commit
  hook, and a PreToolUse hook (`.claude/hooks/guard_git_commit.sh`) refuses commits that skip
  hooks, so an agent cannot bypass the gate either.

R1, R5 and R6 have no tool check; the architecture tests and the limits catch most of their
symptoms (I/O in deep functions, long if-chains, large bodies).

## 4. Consequences

**Benefits**

- Decisions are tested with plain values, fast, without Docker, MongoDB or patching.
- Re-running any command is safe; crashes leave no half-written files.
- New evaluators, executors and terminal commands are additive.
- Hidden inputs disappear, so test and production behave the same.

**Costs**

- More small types (parameter objects, protocols, effect values) and more files.
- Some code moves from where it is used into a pure module, which can feel indirect.
- The existing code had to be refactored before the rules could be switched on
  (see the [review](0001-review-2026-12-17.md)). That is done; it changed no behaviour.

**Trade-offs accepted**

- R5 (effects as data) is applied only where sequencing matters. Elsewhere it would be ceremony.
- Typer's boolean options stay (R8 exception), because Typer requires that signature.
- Import-time evaluator registration stays for now (R6), because it is write-once and simple.

## 5. Alternatives considered

- **Leave it to code review only.** Rejected: the M1 code was reviewed and still drifted. Limits need
  a tool.
- **A dependency-injection framework.** Rejected: explicit constructor arguments at one composition
  root are enough at this size and keep the code plain Python.
- **Full effects-as-data everywhere.** Rejected: too much ceremony for linear code such as a single
  evaluator run.
