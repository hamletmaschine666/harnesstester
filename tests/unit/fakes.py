"""Shared test fakes: a container runner that scripts results and writes files."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from harnesstester.containers import ContainerResult, Mount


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

    def run(
        self,
        image: str,
        cmd: Sequence[str],
        *,
        mounts: Sequence[Mount] = (),
        workdir: str | None = None,
        env: Mapping[str, str] | None = None,
        timeout_s: float | None = None,
        network: str | None = None,
    ) -> ContainerResult:
        call = Call(image, list(cmd), list(mounts), workdir, dict(env or {}), network)
        self.calls.append(call)
        host = next((Path(m.source) for m in mounts if m.target == workdir), None)
        return self.script(call, host)

    def build(self, context: Path, dockerfile: str, tag: str) -> ContainerResult:
        self.builds.append((context, dockerfile, tag))
        return ContainerResult(0, "built")

    def image_exists(self, tag: str) -> bool:
        return any(b[2] == tag for b in self.builds)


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
        runner=runner,
        judge_client=judge_client,
        experiment="exp",
        sonar=sonar,
    )
