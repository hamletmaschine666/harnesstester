"""Shared test fakes: a container runner that scripts results and writes files."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from harnesstester.containers import ContainerResult, ContainerSpec, Mount


@dataclass
class Call:
    image: str
    cmd: list[str]
    mounts: list[Mount]
    workdir: str | None
    env: dict[str, str]
    network: str | None = None


Script = Callable[[Call, Path | None], ContainerResult]


@dataclass
class FakeRunner:
    """``script(call, workdir_on_host)`` decides the outcome and may write files."""

    script: Script = field(default=lambda call, host: ContainerResult(0, "ok"))
    calls: list[Call] = field(default_factory=list)
    builds: list[tuple[Path, str, str]] = field(default_factory=list)

    def run(self, spec: ContainerSpec) -> ContainerResult:
        call = Call(
            spec.image,
            list(spec.cmd),
            list(spec.mounts),
            spec.workdir,
            dict(spec.env),
            spec.network,
        )
        self.calls.append(call)
        host = next((Path(m.source) for m in spec.mounts if m.target == spec.workdir), None)
        return self.script(call, host)

    def build(self, context: Path, dockerfile: str, tag: str) -> ContainerResult:
        self.builds.append((context, dockerfile, tag))
        return ContainerResult(0, "built")

    def image_exists(self, tag: str) -> bool:
        return any(b[2] == tag for b in self.builds)


class Unused:
    """A service a test does not expect to be used: any call fails the test."""

    def __init__(self, what: str) -> None:
        self.what = what

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"unexpected use of the {self.what}: {name}")


def fake_services(runner: object = None, judge_client: object = None, sonar: object = None) -> Any:
    """``EvaluatorServices`` from fakes; services left out fail the test when used."""
    from harnesstester.evaluators.base import EvaluatorServices

    return EvaluatorServices(
        containers=runner if runner is not None else FakeRunner(),  # type: ignore[arg-type]
        judge=judge_client if judge_client is not None else Unused("judge client"),  # type: ignore[arg-type]
        sonar=sonar if sonar is not None else Unused("SonarQube server"),  # type: ignore[arg-type]
    )


def make_ctx(
    tmp_path: Path,
    evaluator: str,
    runner: FakeRunner | None = None,
    *,
    files: Mapping[str, str] | None = None,
    profile: str = "java-maven",
    task_dir: Path | None = None,
    judge_client: object = None,
    sonar: object = None,
) -> object:
    """A TrialContext over a tiny workspace in ``tmp_path``."""
    from harnesstester.config.models import AgentSpec
    from harnesstester.domain.records import TrialPaths, TrialRecord, TrialStatus
    from harnesstester.evaluators.base import TrialContext
    from harnesstester.profiles.loader import load_profile
    from tests.conftest import REPO_ROOT

    run_dir = tmp_path / "run"
    ws = run_dir / "trials" / "t__m__r1" / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    for rel, text in (files or {"src/Main.java": "class Main {}\n"}).items():
        (ws / rel).parent.mkdir(parents=True, exist_ok=True)
        (ws / rel).write_text(text)
    trial = TrialRecord(
        trial_id="t__m__r1",
        run_id="r",
        experiment="exp",
        profile=profile,
        agent=AgentSpec(harness="opencode", model="anthropic/m"),
        repeat=1,
        status=TrialStatus.SUCCEEDED,
        harbor_version="0",
        paths=TrialPaths(
            workspace=Path("trials/t__m__r1/workspace"),
            trajectory=Path("trials/t__m__r1/trajectory.json"),
            logs=Path("trials/t__m__r1/logs"),
        ),
    )
    return TrialContext(
        trial=trial,
        run_dir=run_dir,
        task_dir=task_dir or tmp_path / "task",
        profile=load_profile(REPO_ROOT / "profiles", profile),
        evaluator_name=evaluator,
        services=fake_services(runner, judge_client, sonar),
        experiment="exp",
    )
