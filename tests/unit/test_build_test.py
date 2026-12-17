from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from harnesstester.containers import ContainerResult
from harnesstester.domain.records import Score, ScoreStatus
from harnesstester.evaluators.base import TrialContext
from harnesstester.evaluators.build_test import BuildTestEvaluator
from harnesstester.loading.settings import resolve_settings
from tests.conftest import FIXTURES
from tests.unit.fakes import Call, FakeRunner, make_ctx

REPORTS = FIXTURES / "reports"


def _place(host: Path, rel: str, fixture: str) -> None:
    (host / rel).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(REPORTS / fixture, host / rel)


def _evaluate(tmp_path: Path, runner: FakeRunner, **settings: Any) -> dict[str, Score]:
    ctx = make_ctx(tmp_path, "build_test", runner)
    assert isinstance(ctx, TrialContext)
    ev = BuildTestEvaluator()
    resolved = resolve_settings(BuildTestEvaluator, ctx.profile, settings)
    scores = ev.evaluate(ctx, resolved)
    assert not (ctx.run_dir / ".scratch" / "t__m__r1" / "build_test").exists()  # cleaned up
    return {s.metric: s for s in scores}


def test_green_build_with_reports(tmp_path: Path) -> None:
    def script(call: Call, host: Path | None) -> ContainerResult:
        assert host is not None
        _place(host, "target/surefire-reports/TEST-a.xml", "surefire-TEST-app.MainTest.xml")
        _place(host, "target/site/jacoco/jacoco.xml", "jacoco.xml")
        return ContainerResult(0, "BUILD SUCCESS")

    runner = FakeRunner(script)
    scores = _evaluate(tmp_path, runner)
    assert scores["build_ok"].value == 1.0
    assert scores["tests_run"].value == 2.0
    assert scores["test_pass_rate"].value == 1.0
    assert 0 < (scores["line_coverage"].value or 0) < 1
    call = runner.calls[0]
    assert call.image == "maven:3.9-eclipse-temurin-21"
    assert "org.jacoco:jacoco-maven-plugin:prepare-agent" in call.cmd
    assert call.workdir == "/work"
    assert any(m.target == "/root/.m2" for m in call.mounts)  # dependency cache volume
    artifacts = tmp_path / "run" / "trials" / "t__m__r1" / "artifacts" / "build_test"
    assert (artifacts / "build.log").read_text() == "BUILD SUCCESS"
    assert (artifacts / "coverage" / "target" / "site" / "jacoco" / "jacoco.xml").is_file()


def test_failing_tests_are_not_a_build_failure(tmp_path: Path) -> None:
    def script(call: Call, host: Path | None) -> ContainerResult:
        assert host is not None
        _place(host, "target/surefire-reports/TEST-v.xml", "junit-nested-vitest.xml")
        return ContainerResult(1, "There are test failures")

    scores = _evaluate(tmp_path, FakeRunner(script))
    assert scores["build_ok"].value == 1.0
    assert scores["tests_failed"].value == 1.0
    assert scores["tests_failed"].evidence == ["src/add.test.ts.broken"]
    assert scores["line_coverage"].value == 0.0  # no report produced


def test_compile_failure(tmp_path: Path) -> None:
    scores = _evaluate(tmp_path, FakeRunner(lambda c, h: ContainerResult(1, "COMPILATION ERROR")))
    assert scores["build_ok"].value == 0.0
    assert scores["build_ok"].status == ScoreStatus.OK
    assert scores["tests_run"].status == ScoreStatus.SKIPPED
    assert scores["line_coverage"].status == ScoreStatus.SKIPPED


def test_no_tests_is_zero_not_error(tmp_path: Path) -> None:
    scores = _evaluate(tmp_path, FakeRunner(lambda c, h: ContainerResult(0, "No tests to run.")))
    assert scores["build_ok"].value == 1.0
    assert scores["tests_run"].value == 0.0
    assert scores["test_pass_rate"].status == ScoreStatus.SKIPPED
    assert scores["line_coverage"].value == 0.0


def test_docker_failure_raises(tmp_path: Path) -> None:
    import pytest

    from harnesstester.containers import ContainerError

    with pytest.raises(ContainerError):
        _evaluate(tmp_path, FakeRunner(lambda c, h: ContainerResult(125, "no such image")))


def test_settings_override_image(tmp_path: Path) -> None:
    runner = FakeRunner(lambda c, h: ContainerResult(0, ""))
    _evaluate(tmp_path, runner, image="custom:1")
    assert runner.calls[0].image == "custom:1"


def test_coverage_without_branch_data_skips_branch_metric(tmp_path: Path) -> None:
    def script(call: Call, host: Path | None) -> ContainerResult:
        assert host is not None
        _place(host, "reports/junit.xml", "vitest-junit.xml")
        _place(host, "coverage/cobertura-coverage.xml", "vitest-cobertura.xml")
        return ContainerResult(0, "ok")

    scores = _evaluate(
        tmp_path,
        FakeRunner(script),
        junit_reports="reports/junit.xml",
        coverage_report="coverage/cobertura-coverage.xml",
        coverage_format="cobertura",
    )
    assert scores["line_coverage"].value == 1.0
    assert scores["branch_coverage"].status is ScoreStatus.SKIPPED
    assert scores["branch_coverage"].value is None


def test_docker_run_args_keep_env_values_out_of_argv() -> None:
    from harnesstester.containers import ContainerOptions, ContainerSpec, Mount, docker_run_args

    options = ContainerOptions.from_environ(
        {
            "HARNESSTESTER_DOCKER_NETWORK": "host",
            "HARNESSTESTER_CONTAINER_ENV": "HTTPS_PROXY, MISSING",
            "HTTPS_PROXY": "http://proxy:3128",
            "HARNESSTESTER_CONTAINER_MOUNTS": "/ca.pem:/etc/ca.pem:ro,bogus",
        },
        host_user="1000:1000",
    )
    spec = ContainerSpec(
        image="img",
        cmd=["mvn", "test"],
        mounts=[Mount("/scratch", "/work")],
        workdir="/work",
        env={"SONAR_TOKEN": "secret-value"},
    )
    args, env = docker_run_args("docker", spec, options)
    assert env == {"HTTPS_PROXY": "http://proxy:3128", "SONAR_TOKEN": "secret-value"}
    assert "secret-value" not in " ".join(args)
    assert args[:6] == ["docker", "run", "--rm", "--init", "--network", "host"]
    assert args[6:8] == ["-v", "/ca.pem:/etc/ca.pem:ro"]
    assert args[-3:] == ["sh", "mvn", "test"]  # chown wrapper for the non-root host user
    assert "chown -R 1000:1000 /work" in args[-4]


def test_no_chown_wrapper_as_root() -> None:
    from harnesstester.containers import Mount, with_chown

    assert with_chown(["ls"], "/work", [Mount("/s", "/work")], None) == ["ls"]
    assert with_chown(["ls"], "/work", [Mount("/s", "/work", read_only=True)], "1:1") == ["ls"]
