"""Opt-in server fixtures; importing this file never starts an engine.

engine_server / accounts_server / open_server are isolated per test. Use
engine_factory(binary=..., token=..., config=...) for additional owned children.
contract_server is parametrized by GRAFENO_CONTRACT_BINS (an empty value skips
real contract cases). mock_engine needs no executable and records all requests.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from engine import (
    EngineCluster,
    EngineServer,
    MockEngine,
    binary_available,
    contract_binaries,
    engine_binary as discover_engine_binary,
)


@pytest.fixture
def anyio_backend() -> str:
    """The async SDK tests run on asyncio; Trio is not a test dependency."""
    return "asyncio"


def _require_binary(binary: str, *, explicit: bool = False) -> None:
    if binary_available(binary):
        return
    message = f"Grafeno engine executable not found: {binary!r}"
    if explicit:
        pytest.fail(message)
    pytest.skip(message + "; set GRAFENO_BIN to run real-engine tests")


@pytest.fixture
def engine_binary() -> str:
    binary = discover_engine_binary()
    _require_binary(binary, explicit="GRAFENO_BIN" in os.environ)
    return binary


@pytest.fixture
def engine_factory() -> Iterator[Callable[..., EngineServer]]:
    """Create one or more servers and reap them even when a test raises."""
    servers: list[EngineServer] = []

    def start(binary: str | None = None, **kwargs: Any) -> EngineServer:
        selected = discover_engine_binary() if binary is None else binary
        _require_binary(
            selected, explicit=binary is not None or "GRAFENO_BIN" in os.environ,
        )
        server = EngineServer(selected, **kwargs)
        servers.append(server)
        return server.start()

    try:
        yield start
    finally:
        for server in reversed(servers):
            server.stop()


@pytest.fixture
def engine_server(engine_factory: Callable[..., EngineServer]) -> EngineServer:
    return engine_factory()


@pytest.fixture
def accounts_server(engine_factory: Callable[..., EngineServer]) -> EngineServer:
    return engine_factory(token="accounts-test-token", config="")


@pytest.fixture
def open_server(engine_factory: Callable[..., EngineServer]) -> EngineServer:
    return engine_factory(token=None, config="")


@pytest.fixture
def engine_url(engine_server: EngineServer) -> str:
    return engine_server.url


@pytest.fixture
def engine_token(engine_server: EngineServer) -> str | None:
    return engine_server.token


@pytest.fixture(params=contract_binaries())
def contract_binary(request: pytest.FixtureRequest) -> str:
    binary = str(request.param)
    _require_binary(
        binary,
        explicit="GRAFENO_CONTRACT_BINS" in os.environ or "GRAFENO_BIN" in os.environ,
    )
    return binary


@pytest.fixture
def contract_server(
    contract_binary: str, engine_factory: Callable[..., EngineServer],
) -> EngineServer:
    return engine_factory(contract_binary, token="contract-token", config="")


@pytest.fixture
def engine_cluster(engine_binary: str) -> Iterator[EngineCluster]:
    with EngineCluster(engine_binary) as cluster:
        yield cluster


@pytest.fixture
def mock_engine() -> MockEngine:
    """Populate .routes, inspect .requests, and inject .transport into httpx."""
    return MockEngine()
