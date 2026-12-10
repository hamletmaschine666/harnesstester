"""SonarQube Web API: token bootstrap, compute-engine tasks and measures.

Token resolution (M1 plan §10 Q10), first hit wins:
1. ``SONAR_TOKEN`` in the environment or ``.env``;
2. a token this tool created earlier, kept in ``<state dir>/sonar.env`` (never in results);
3. a new analysis token created with the admin account. ``SONAR_ADMIN_PASSWORD`` is the
   password to use; on a fresh server whose admin still has the default password, the
   password is first changed to ``SONAR_ADMIN_PASSWORD``.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harnesstester.errors import InfraError
from harnesstester.infra.http import Http, UrllibHttp
from harnesstester.infra.services import (
    COMPOSE_NETWORK,
    DEFAULT_SONAR_URL,
    ensure_service,
    sonar_is_up,
    sonar_url,
)

STATE_DIR_VAR = "HARNESSTESTER_STATE_DIR"
ADMIN = "admin"
DEFAULT_ADMIN_PASSWORD = "admin"
CE_DONE = {"SUCCESS", "FAILED", "CANCELED"}


def state_dir(environ: Mapping[str, str] | None = None) -> Path:
    env = os.environ if environ is None else environ
    if env.get(STATE_DIR_VAR):
        return Path(env[STATE_DIR_VAR])
    base = env.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "harnesstester"


def _read_env_file(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and not line.lstrip().startswith("#"):
            out[key.strip()] = value.strip()
    return out


class SonarServer:
    def __init__(
        self,
        environ: Mapping[str, str],
        *,
        http: Http | None = None,
        url: str | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.environ = environ
        self.http = http or UrllibHttp()
        self.url = (url or sonar_url(environ)).rstrip("/")
        self.sleep = sleep
        self._token: str | None = None

    # --- service -------------------------------------------------------------------------
    def ensure_up(self) -> None:
        if self.url != DEFAULT_SONAR_URL:  # a server we don't manage: just check it
            if not sonar_is_up(self.url, self.http):
                raise InfraError(f"SonarQube at {self.url} is not up")
            return
        ensure_service("sonarqube", lambda: sonar_is_up(self.url, self.http), timeout_s=600)

    def scanner_endpoint(self, container_network: str | None) -> tuple[str | None, str]:
        """(docker network, server URL) as seen from a scanner container."""
        if self.url != DEFAULT_SONAR_URL or container_network == "host":
            return container_network, self.url
        return COMPOSE_NETWORK, "http://sonarqube:9000"

    # --- token ---------------------------------------------------------------------------
    @property
    def state_file(self) -> Path:
        return state_dir(self.environ) / "sonar.env"

    def token(self) -> str:
        if self._token is None:
            self._token = self._resolve_token()
        return self._token

    def _resolve_token(self) -> str:
        if self.environ.get("SONAR_TOKEN"):
            return self.environ["SONAR_TOKEN"]
        stored = _read_env_file(self.state_file)
        token = stored.get("SONAR_TOKEN")
        if token and stored.get("SONAR_URL") == self.url and self._valid((token, "")):
            return token
        return self._create_token()

    def _valid(self, auth: tuple[str, str]) -> bool:
        resp = self.http.request("GET", f"{self.url}/api/authentication/validate", auth=auth)
        return resp.ok and bool(resp.json().get("valid"))

    def _create_token(self) -> str:
        password = self.environ.get("SONAR_ADMIN_PASSWORD")
        if not password:
            raise InfraError(
                "no SonarQube token: set SONAR_TOKEN, or SONAR_ADMIN_PASSWORD so that "
                "harnesstester can create one (see README)"
            )
        admin = (ADMIN, password)
        if not self._valid(admin):
            default = (ADMIN, DEFAULT_ADMIN_PASSWORD)
            if password == DEFAULT_ADMIN_PASSWORD or not self._valid(default):
                raise InfraError("SonarQube rejected the admin password in SONAR_ADMIN_PASSWORD")
            resp = self.http.request(
                "POST",
                f"{self.url}/api/users/change_password",
                params={
                    "login": ADMIN,
                    "previousPassword": DEFAULT_ADMIN_PASSWORD,
                    "password": password,
                },
                auth=default,
            )
            if not resp.ok:
                rules = "at least 12 characters with upper and lower case, a digit and a symbol"
                raise InfraError(
                    f"could not set the SonarQube admin password ({rules}): {_errors(resp.json())}"
                )
        name = "harnesstester-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
        resp = self.http.request(
            "POST",
            f"{self.url}/api/user_tokens/generate",
            params={"name": name, "type": "GLOBAL_ANALYSIS_TOKEN"},
            auth=admin,
        )
        if not resp.ok:
            raise InfraError(f"could not create a SonarQube token: {_errors(resp.json())}")
        token = str(resp.json()["token"])
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.touch(mode=0o600, exist_ok=True)
        self.state_file.write_text(f"SONAR_URL={self.url}\nSONAR_TOKEN={token}\n", encoding="utf-8")
        self.state_file.chmod(0o600)
        return token

    # --- analysis results ----------------------------------------------------------------
    def wait_for_task(self, task_id: str, timeout_s: float = 600) -> dict[str, Any]:
        waited = 0.0
        while True:
            resp = self.http.request(
                "GET", f"{self.url}/api/ce/task", params={"id": task_id}, auth=(self.token(), "")
            )
            if not resp.ok:
                raise RuntimeError(f"SonarQube task {task_id}: HTTP {resp.status}")
            task: dict[str, Any] = resp.json()["task"]
            if task.get("status") in CE_DONE:
                return task
            if waited >= timeout_s:
                raise TimeoutError(f"SonarQube task {task_id} not done after {int(timeout_s)} s")
            self.sleep(2)
            waited += 2

    def measures(self, component: str, metrics: list[str]) -> dict[str, Any]:
        resp = self.http.request(
            "GET",
            f"{self.url}/api/measures/component",
            params={"component": component, "metricKeys": ",".join(metrics)},
            auth=(self.token(), ""),
        )
        if not resp.ok:
            raise RuntimeError(f"SonarQube measures for {component}: HTTP {resp.status}")
        result: dict[str, Any] = resp.json()
        return result


def _errors(body: Any) -> str:
    if isinstance(body, dict) and isinstance(body.get("errors"), list):
        return "; ".join(str(e.get("msg", e)) for e in body["errors"])
    return str(body)[:300]
