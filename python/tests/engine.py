"""Test-only engine discovery, process lifecycle, clusters, and HTTP mocks.

No SDK imports are needed. Use EngineServer/EngineCluster as context managers;
MockEngine.transport can be supplied to either kind of httpx client.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import queue
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any, TypeVar

import httpx

T = TypeVar("T")
TEST_TOKEN = "test-token"
_LISTENING = re.compile(r"listening on (http://\S+)\r?\n")


def engine_binary() -> str:
    """Use GRAFENO_BIN, a sibling debug build, then the executable on PATH."""
    if "GRAFENO_BIN" in os.environ:
        return os.environ["GRAFENO_BIN"]
    exe = "grafeno.exe" if os.name == "nt" else "grafeno"
    sibling = Path(__file__).resolve().parents[3] / "grafeno" / "target" / "debug" / exe
    return str(sibling) if sibling.is_file() else exe


def contract_binaries() -> list[str]:
    """An explicitly empty GRAFENO_CONTRACT_BINS means no real-engine cases."""
    value = os.environ.get("GRAFENO_CONTRACT_BINS")
    if value is None:
        return [engine_binary()]
    return [entry for entry in value.split(os.pathsep) if entry]


def binary_available(binary: str) -> bool:
    return bool(binary) and shutil.which(binary) is not None


def free_port() -> int:
    """Reserve an ephemeral loopback port briefly (release introduces a race)."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_for(
    what: str, check: Callable[[], T | None], timeout: float = 30.0,
) -> T:
    """Poll until check returns a non-None value, preserving the last failure."""
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            value = check()
            if value is not None:
                return value
        except Exception as exc:
            last_error = exc
        time.sleep(min(0.1, max(0.0, deadline - time.monotonic())))
    raise TimeoutError(f"timed out waiting for {what}") from last_error


class EngineServer:
    """One owned child process and temporary directory; start/stop are idempotent.

    token=None starts an open engine. Config is TOML text. The default standalone
    configuration enables events, as in the TypeScript client suite.
    """

    def __init__(
        self, binary: str | None = None, *, token: str | None = TEST_TOKEN,
        config: str = "[events]\nenabled = true\n", memory: bool = True,
        startup_timeout: float = 30.0, shutdown_timeout: float = 5.0,
    ) -> None:
        self.binary = engine_binary() if binary is None else binary
        self.token = token
        self.config = config
        self.memory = memory
        self.startup_timeout = startup_timeout
        self.shutdown_timeout = shutdown_timeout
        self.process: subprocess.Popen[str] | None = None
        self.url = ""
        self.directory: Path | None = None
        self._temp: tempfile.TemporaryDirectory[str] | None = None
        self._reader: threading.Thread | None = None
        self._lines: queue.Queue[str] = queue.Queue()
        self._output: list[str] = []

    @property
    def stderr(self) -> str:
        return "".join(self._output)

    @property
    def api(self) -> str:
        return self.url

    def _read_stderr(self) -> None:
        assert self.process is not None and self.process.stderr is not None
        for line in self.process.stderr:
            self._output.append(line)
            self._lines.put(line)

    def start(self, *, wait: bool = True) -> EngineServer:
        if self.process is not None:
            if wait:
                self.wait_ready()
            return self
        self._temp = tempfile.TemporaryDirectory(prefix="grafeno-python-")
        self.directory = Path(self._temp.name)
        config_path = self.directory / "grafeno.toml"
        args = [self.binary, "serve", "--config", str(config_path)]
        if self.memory:
            args.append("--memory")
        # Cluster configs specify their own API address and persistent data path.
        if self.memory:
            args.extend(["--addr", "127.0.0.1:0"])
        if self.token is not None:
            args.extend(["--token", self.token])
        try:
            config_path.write_text(self.config, encoding="utf-8")
            self.process = subprocess.Popen(
                args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
            )
            self._reader = threading.Thread(target=self._read_stderr, daemon=True)
            self._reader.start()
            if wait:
                self.wait_ready()
            return self
        except BaseException:
            self.stop()
            raise

    def wait_ready(self) -> str:
        if self.url:
            return self.url
        if self.process is None:
            raise RuntimeError("engine has not been started")
        deadline = time.monotonic() + self.startup_timeout
        try:
            while time.monotonic() < deadline:
                try:
                    line = self._lines.get(timeout=min(0.1, max(
                        0.001, deadline - time.monotonic(),
                    )))
                except queue.Empty:
                    if self.process.poll() is not None:
                        raise RuntimeError(
                            f"{self.binary} exited with {self.process.returncode}: {self.stderr}"
                        )
                    continue
                match = _LISTENING.search(line)
                if match:
                    self.url = match[1]
                    return self.url
            raise TimeoutError(f"{self.binary} startup timed out: {self.stderr}")
        except BaseException:
            self.stop()
            raise

    def stop(self) -> None:
        """Terminate and reap only this child, escalating if it is stuck."""
        process = self.process
        if process is not None:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=self.shutdown_timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=self.shutdown_timeout)
            if self._reader is not None:
                self._reader.join(timeout=self.shutdown_timeout)
            if process.stderr is not None:
                process.stderr.close()
        if self._temp is not None:
            self._temp.cleanup()
            self._temp = None

    def __enter__(self) -> EngineServer:
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()


class EngineCluster:
    """Three real members with temporary persistent databases and loopback ports."""

    def __init__(self, binary: str | None = None, *, token: str = "cluster-test-token"):
        self.binary = engine_binary() if binary is None else binary
        self.token = token
        self.members: list[EngineServer] = []
        self._temp: tempfile.TemporaryDirectory[str] | None = None

    @property
    def urls(self) -> list[str]:
        return [member.url for member in self.members]

    def start(self) -> EngineCluster:
        if self.members:
            return self
        self._temp = tempfile.TemporaryDirectory(prefix="grafeno-python-cluster-")
        directory = Path(self._temp.name)
        # Keep all reservations open until six distinct ports have been selected.
        sockets: list[socket.socket] = []
        try:
            for _ in range(6):
                sock = socket.socket()
                sockets.append(sock)
                sock.bind(("127.0.0.1", 0))
            ports = [int(sock.getsockname()[1]) for sock in sockets]
        except BaseException:
            self.stop()
            raise
        finally:
            for sock in sockets:
                sock.close()
        peers = ", ".join(
            f'{{ id = {i + 1}, addr = "127.0.0.1:{ports[i]}", '
            f'api = "127.0.0.1:{ports[i + 3]}" }}' for i in range(3)
        )
        try:
            for i in range(3):
                config = "\n".join([
                    f"db = {json.dumps((directory / f'member-{i + 1}.redb').as_posix())}",
                    f'addr = "127.0.0.1:{ports[i + 3]}"',
                    f"token = {json.dumps(self.token)}", "studio = false", "",
                    "[cluster]", f"id = {i + 1}", f'addr = "127.0.0.1:{ports[i]}"',
                    'secret = "python-test-cluster-secret"', "voters = [1, 2, 3]",
                    "tick_ms = 20", f"peers = [{peers}]", "",
                ])
                member = EngineServer(self.binary, token=None, config=config, memory=False)
                self.members.append(member)
                member.start(wait=False)
            for member in self.members:
                member.wait_ready()
            self.leader()
            return self
        except BaseException:
            self.stop()
            raise

    def status(self, member: EngineServer) -> dict[str, Any]:
        with httpx.Client(trust_env=False, timeout=1.0) as client:
            response = client.get(
                member.url + "/v1/cluster",
                headers={"Authorization": f"Bearer {self.token}"},
            )
            response.raise_for_status()
            return response.json()

    def leader(self, timeout: float = 30.0) -> EngineServer:
        def check() -> EngineServer | None:
            for member in self.members:
                if member.process is None or member.process.poll() is not None:
                    continue
                try:
                    if self.status(member).get("role") == "leader":
                        return member
                except httpx.HTTPError:
                    continue
            return None
        return wait_for("a cluster leader", check, timeout)

    def follower_first_urls(self) -> list[str]:
        """Identify a live follower from status instead of assuming member order."""
        for member in self.members:
            if member.process is not None and member.process.poll() is None:
                if self.status(member).get("role") == "follower":
                    return [member.url] + [url for url in self.urls if url != member.url]
        raise RuntimeError("no live cluster follower found")

    def stop(self) -> None:
        try:
            for member in reversed(self.members):
                member.stop()
        finally:
            if self._temp is not None:
                self._temp.cleanup()
                self._temp = None

    def __enter__(self) -> EngineCluster:
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()


Route = tuple[int, Any] | Callable[[httpx.Request], httpx.Response]


class MockEngine:
    """Path or (method, path) routes, with the TypeScript fake engine's 404.

    Callables can model headers, raw/empty bodies, streams, and transport failures.
    Requests are retained in order; sync and async httpx clients can share this
    synchronous MockTransport handler.
    """

    def __init__(self, routes: Mapping[str | tuple[str, str], Route] | None = None):
        self.routes = dict(routes or {})
        self.requests: list[httpx.Request] = []
        self.url = "http://engine.test"
        self.transport = httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        route = self.routes.get(
            (request.method, request.url.path),
            self.routes.get(request.url.path),
        )
        if callable(route):
            return route(request)
        status, body = route if route is not None else (
            404, {"error": {"code": "not_found", "message": "no route"}},
        )
        return httpx.Response(status, json=body, request=request)


def fake_engine(routes: Mapping[str | tuple[str, str], Route]) -> httpx.MockTransport:
    """Small transport-only equivalent of TypeScript fakeEngine."""
    return MockEngine(routes).transport
