from __future__ import annotations

import json
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from harnesstester.errors import InfraError
from harnesstester.infra.http import HttpResponse
from harnesstester.infra.services import (
    ServiceSpec,
    ensure_service,
    find_compose_file,
    tcp_is_open,
)
from harnesstester.infra.sonar import SonarServer
from tests.conftest import REPO_ROOT

URL = "http://127.0.0.1:9000"


class FakeSonarHttp:
    """Just enough of the SonarQube Web API for the token bootstrap."""

    def __init__(self, admin_password: str = "admin") -> None:
        self.admin_password = admin_password
        self.tokens: list[str] = []
        self.requests: list[tuple[str, str, dict[str, str]]] = []

    def request(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        auth: tuple[str, str] | None = None,
        timeout_s: float = 30,
    ) -> HttpResponse:
        p = dict(params or {})
        self.requests.append((method, url.removeprefix(URL), p))
        path = url.removeprefix(URL)
        if path == "/api/authentication/validate":
            valid = auth in {("admin", self.admin_password)} or (
                auth is not None and auth[1] == "" and auth[0] in self.tokens
            )
            return _json(200, {"valid": valid})
        if path == "/api/users/change_password":
            assert auth == ("admin", self.admin_password)
            if len(p["password"]) < 12:
                return _json(400, {"errors": [{"msg": "Password too short"}]})
            self.admin_password = p["password"]
            return HttpResponse(204, b"")
        if path == "/api/user_tokens/generate":
            assert auth == ("admin", self.admin_password)
            token = f"sqa_{len(self.tokens)}_xxxxxxxx"
            self.tokens.append(token)
            return _json(200, {"token": token})
        raise AssertionError(path)


def _json(status: int, body: Any) -> HttpResponse:
    return HttpResponse(status, json.dumps(body).encode())


def server(tmp_path: Path, http: FakeSonarHttp, **env: str) -> SonarServer:
    return SonarServer(
        {"HARNESSTESTER_SONAR_URL": URL, **env},
        state_file=tmp_path / "sonar.env",
        compose_file=tmp_path / "docker-compose.yml",
        http=http,
    )


def sonar_at(url: str) -> SonarServer:
    environ = {"HARNESSTESTER_SONAR_URL": url}
    return SonarServer(environ, state_file=Path("s"), compose_file=Path("c"), http=FakeSonarHttp())


def test_sonar_token_from_environment_wins(tmp_path: Path) -> None:
    http = FakeSonarHttp()
    assert server(tmp_path, http, SONAR_TOKEN="given").token() == "given"
    assert http.requests == []


def test_fresh_server_password_change_and_token_reuse(tmp_path: Path) -> None:
    http = FakeSonarHttp()
    pw = "Strong-Passw0rd!"
    token = server(tmp_path, http, SONAR_ADMIN_PASSWORD=pw).token()
    assert http.admin_password == pw
    state = tmp_path / "sonar.env"
    assert state.read_text() == f"SONAR_URL={URL}\nSONAR_TOKEN={token}\n"
    assert state.stat().st_mode & 0o777 == 0o600
    again = server(tmp_path, http, SONAR_ADMIN_PASSWORD=pw).token()
    assert again == token and len(http.tokens) == 1


def test_stale_stored_token_is_replaced(tmp_path: Path) -> None:
    http = FakeSonarHttp(admin_password="Strong-Passw0rd!")
    (tmp_path / "sonar.env").write_text(f"SONAR_URL={URL}\nSONAR_TOKEN=revoked\n")
    token = server(tmp_path, http, SONAR_ADMIN_PASSWORD="Strong-Passw0rd!").token()
    assert token == "sqa_0_xxxxxxxx"


def test_token_errors(tmp_path: Path) -> None:
    with pytest.raises(InfraError, match="SONAR_ADMIN_PASSWORD"):
        server(tmp_path, FakeSonarHttp()).token()
    with pytest.raises(InfraError, match="rejected"):
        server(
            tmp_path, FakeSonarHttp("other-Passw0rd!"), SONAR_ADMIN_PASSWORD="wrong-Passw0rd!"
        ).token()
    with pytest.raises(InfraError, match="Password too short"):
        server(tmp_path, FakeSonarHttp(), SONAR_ADMIN_PASSWORD="short").token()


def test_scanner_endpoint() -> None:
    local = sonar_at(URL)
    assert local.scanner_endpoint(None) == ("harnesstester_default", "http://sonarqube:9000")
    assert local.scanner_endpoint("host") == ("host", URL)
    remote = sonar_at("https://sonar.example.com")
    assert remote.scanner_endpoint(None) == (None, "https://sonar.example.com")


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


def test_ensure_service_already_up() -> None:
    def run(*a: Any, **k: Any) -> Any:
        raise AssertionError("must not start anything")

    ensure_service(ServiceSpec("x", Path("unused.yml")), lambda: True, run=run)


def test_ensure_service_starts_and_waits(tmp_path: Path) -> None:
    compose = tmp_path / "docker-compose.yml"
    compose.write_text("services: {}\n")
    clock, checks, cmds = Clock(), iter([False, False, True]), []

    def run(cmd: list[str], **k: Any) -> subprocess.CompletedProcess[str]:
        cmds.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    ensure_service(
        ServiceSpec("sonarqube", compose),
        lambda: next(checks),
        run=run,
        sleep=clock.sleep,
        clock=clock,
    )
    assert cmds == [["docker", "compose", "-f", str(compose), "up", "-d", "sonarqube"]]


def test_ensure_service_failures(tmp_path: Path) -> None:
    compose = tmp_path / "docker-compose.yml"
    compose.write_text("services: {}\n")

    def failing(cmd: list[str], **k: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 1, "", "no such service")

    with pytest.raises(InfraError, match="no such service"):
        ensure_service(ServiceSpec("x", compose), lambda: False, run=failing)

    def ok(cmd: list[str], **k: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 0, "", "")

    clock = Clock()
    with pytest.raises(InfraError, match="did not become healthy"):
        ensure_service(
            ServiceSpec("x", compose, timeout_s=30),
            lambda: False,
            run=ok,
            sleep=clock.sleep,
            clock=clock,
        )
    with pytest.raises(InfraError, match="does not exist"):
        ensure_service(ServiceSpec("x", tmp_path / "missing.yml"), lambda: False)


def test_find_compose_file(tmp_path: Path) -> None:
    assert (
        find_compose_file({}, start=REPO_ROOT / "src") == REPO_ROOT / "infra" / "docker-compose.yml"
    )
    environ = {"HARNESSTESTER_COMPOSE_FILE": "/x.yml"}
    assert find_compose_file(environ, start=REPO_ROOT) == Path("/x.yml")


def test_tcp_closed_port() -> None:
    assert tcp_is_open("mongodb://127.0.0.1:1") is False
