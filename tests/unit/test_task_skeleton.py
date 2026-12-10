from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.conftest import REPO_ROOT

TASK = REPO_ROOT / "tasks" / "stock-events"
TEST_SH = TASK / "tests" / "test.sh"


def test_required_files_exist() -> None:
    for rel in ("task.toml", "instruction.md", "environment/Dockerfile", "tests/test.sh"):
        assert (TASK / rel).is_file(), rel
    assert (TASK / "acceptance").is_dir()


def test_environment_never_references_acceptance() -> None:
    for path in (TASK / "environment").rglob("*"):
        if path.is_file():
            assert "acceptance" not in path.read_text(encoding="utf-8").lower(), path


def test_instruction_states_profile_contract() -> None:
    instruction = (TASK / "instruction.md").read_text(encoding="utf-8")
    contract = (REPO_ROOT / "profiles" / "java-maven.yaml").read_text(encoding="utf-8")
    lines = contract.split("instruction_contract: |", 1)[1].strip().splitlines()
    for line in lines:
        assert line.strip() in instruction, line


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("tar") is None, reason="no bash")
def test_test_sh_exports_workspace(tmp_path: Path) -> None:
    app = tmp_path / "app"
    (app / "src").mkdir(parents=True)
    (app / "src" / "Main.java").write_text("class Main {}\n")
    (app / "AGENTS.md").write_text("notes\n")
    (app / "target" / "classes").mkdir(parents=True)
    (app / "target" / "app.jar").write_text("jar")
    (app / "web" / "node_modules" / "x").mkdir(parents=True)
    verifier = tmp_path / "logs" / "verifier"
    env = {**os.environ, "WORKDIR": str(app), "VERIFIER_DIR": str(verifier)}

    subprocess.run(["bash", str(TEST_SH)], env=env, check=True)

    ws = verifier / "workspace"
    assert (ws / "src" / "Main.java").is_file()
    assert (ws / "AGENTS.md").is_file()
    assert not (ws / "target").exists()
    assert not (ws / "web" / "node_modules").exists()
    assert (verifier / "reward.txt").read_text().strip() == "1"


@pytest.mark.skipif(shutil.which("bash") is None, reason="no bash")
def test_test_sh_reward_zero_on_failure(tmp_path: Path) -> None:
    verifier = tmp_path / "logs" / "verifier"
    env = {**os.environ, "WORKDIR": str(tmp_path / "missing"), "VERIFIER_DIR": str(verifier)}
    result = subprocess.run(["bash", str(TEST_SH)], env=env, check=False, capture_output=True)
    assert result.returncode != 0
    assert (verifier / "reward.txt").read_text().strip() == "0"
