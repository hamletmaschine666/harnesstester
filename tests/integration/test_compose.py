from __future__ import annotations

import shutil
import subprocess

import pytest

from tests.conftest import REPO_ROOT

pytestmark = pytest.mark.integration


@pytest.mark.skipif(shutil.which("docker") is None, reason="docker not installed")
def test_compose_file_is_valid() -> None:
    compose = REPO_ROOT / "infra" / "docker-compose.yml"
    subprocess.run(["docker", "compose", "-f", str(compose), "config", "-q"], check=True)
