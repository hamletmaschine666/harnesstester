"""Start local services on demand and wait until they are healthy (FR-EV-SONAR-3, FR-STORE-3)."""

from __future__ import annotations

import socket
import subprocess
import time
import urllib.parse
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from harnesstester.errors import InfraError
from harnesstester.infra.http import Http, UrllibHttp

COMPOSE_FILE_VAR = "HARNESSTESTER_COMPOSE_FILE"
COMPOSE_PROJECT = "harnesstester"
COMPOSE_NETWORK = f"{COMPOSE_PROJECT}_default"
SONAR_URL_VAR = "HARNESSTESTER_SONAR_URL"
DEFAULT_SONAR_URL = "http://127.0.0.1:9000"
MONGO_URI_VAR = "HARNESSTESTER_MONGODB_URI"
DEFAULT_MONGO_URI = "mongodb://localhost:27017"

Check = Callable[[], bool]


def find_compose_file(environ: Mapping[str, str], start: Path) -> Path:
    """``$HARNESSTESTER_COMPOSE_FILE``, else ``infra/docker-compose.yml`` above ``start``,
    else the one in this source checkout."""
    if environ.get(COMPOSE_FILE_VAR):
        return Path(environ[COMPOSE_FILE_VAR])
    here = start.resolve()
    for folder in (here, *here.parents):
        candidate = folder / "infra" / "docker-compose.yml"
        if candidate.is_file():
            return candidate
    # Source checkout: src/harnesstester/infra/services.py -> repo root
    return Path(__file__).resolve().parents[3] / "infra" / "docker-compose.yml"


def sonar_url(environ: Mapping[str, str]) -> str:
    return environ.get(SONAR_URL_VAR, DEFAULT_SONAR_URL).rstrip("/")


def mongo_uri(environ: Mapping[str, str]) -> str:
    return environ.get(MONGO_URI_VAR, DEFAULT_MONGO_URI)


def sonar_is_up(url: str, http: Http | None = None) -> bool:
    try:
        resp = (http or UrllibHttp()).request("GET", f"{url}/api/system/status", timeout_s=5)
    except ConnectionError:
        return False
    return resp.ok and isinstance(body := resp.json(), dict) and body.get("status") == "UP"


def tcp_is_open(uri: str, default_port: int = 27017) -> bool:
    parsed = urllib.parse.urlsplit(uri)
    host = (parsed.hostname or "localhost").split(",")[0]
    try:
        port = parsed.port or default_port
    except ValueError:
        port = default_port
    try:
        with socket.create_connection((host, port), timeout=3):
            return True
    except OSError:
        return False


@dataclass(frozen=True)
class ServiceSpec:
    """A Compose service to start on demand."""

    name: str
    compose_file: Path
    timeout_s: float = 300


def ensure_service(
    spec: ServiceSpec,
    check: Check,
    *,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> None:
    """Return when ``check()`` passes; otherwise ``docker compose up -d <name>`` and wait.

    Raises ``InfraError`` (exit code 3) when the service cannot be started or stays unhealthy.
    """
    if check():
        return
    name, compose, timeout_s = spec.name, spec.compose_file, spec.timeout_s
    if not compose.is_file():
        raise InfraError(f"{name} is not reachable and {compose} does not exist")
    cmd = ["docker", "compose", "-f", str(compose), "up", "-d", name]
    try:
        proc = run(cmd, capture_output=True, text=True, check=False, timeout=600)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InfraError(f"could not start {name}: {exc}") from exc
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip()[-800:]
        raise InfraError(f"could not start {name} with docker compose: {tail}")
    deadline = clock() + timeout_s
    while clock() < deadline:
        if check():
            return
        sleep(5)
    raise InfraError(f"{name} did not become healthy within {int(timeout_s)} s")
