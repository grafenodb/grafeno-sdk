"""Cluster behavior with mocked members (no engine needed)."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import httpx  # noqa: E402
import pytest  # noqa: E402

from grafeno import AsyncGrafeno, Grafeno, NetworkError  # noqa: E402
from grafeno.cluster import member_order  # noqa: E402

A, B, C = "http://a:1", "http://b:1", "http://c:1"


def _handler(down: set[str], seen: list[tuple[str, httpx.Headers]]):
    def handle(request: httpx.Request) -> httpx.Response:
        base = f"{request.url.scheme}://{request.url.host}:{request.url.port}"
        seen.append((base + request.url.path, request.headers))
        if base in down:
            raise httpx.ConnectError("refused", request=request)
        if request.url.path == "/v1/cluster":
            return httpx.Response(200, json={"role": "leader"}, headers={"x-grafeno-position": "7"})
        if request.url.path == "/missing":
            return httpx.Response(404, json={"error": {"code": "not_found", "message": "no"}})
        return httpx.Response(200, json={"ok": True}, headers={"x-grafeno-position": "3"})
    return handle


def test_member_order() -> None:
    assert member_order(0, 3) == [0, 1, 2]
    assert member_order(2, 3, spread=True) == [0, 1, 2]
    assert member_order(1, 3, spread=True) == [2, 0, 1]
    with pytest.raises(ValueError):
        member_order(0, 0)


def test_failover_cluster_and_position() -> None:
    seen: list[tuple[str, httpx.Headers]] = []
    http = httpx.Client(transport=httpx.MockTransport(_handler({A}, seen)))
    client = Grafeno([A + "/", B, C], http_client=http)
    assert client.urls == (A, B, C)
    assert client.cluster() == {"role": "leader"}
    assert client.url == B and client.current == 1 and client.position == 7
    assert [u for u, _ in seen] == [A + "/v1/cluster", B + "/v1/cluster"]
    client.request("GET", "/x")
    assert seen[-1][0] == B + "/x" and seen[-1][1]["x-grafeno-after"] == "7"
    assert client.position == 7  # lower positions are ignored


def test_http_error_does_not_fail_over() -> None:
    seen: list[tuple[str, httpx.Headers]] = []
    client = Grafeno([A, B], http_client=httpx.Client(transport=httpx.MockTransport(_handler(set(), seen))))
    with pytest.raises(Exception) as info:
        client.request("GET", "/missing")
    assert getattr(info.value, "status", None) == 404
    assert len(seen) == 1


def test_all_down_and_spread() -> None:
    seen: list[tuple[str, httpx.Headers]] = []
    http = httpx.Client(transport=httpx.MockTransport(_handler({A, B}, seen)))
    with pytest.raises(NetworkError) as info:
        Grafeno([A, B], http_client=http).request("GET", "/x")
    assert str(info.value).startswith(f"request to Grafeno failed: {A}: ")
    assert f"; {B}: " in str(info.value)
    seen.clear()
    spread = Grafeno([A, B, C], spread=True, read_your_writes=False,
                     http_client=httpx.Client(transport=httpx.MockTransport(_handler(set(), seen))))
    spread.request("GET", "/x")
    spread.request("GET", "/x")
    assert [u for u, _ in seen] == [B + "/x", C + "/x"]
    assert "x-grafeno-after" not in seen[-1][1]


def test_async_cluster() -> None:
    async def run() -> None:
        seen: list[tuple[str, httpx.Headers]] = []
        http = httpx.AsyncClient(transport=httpx.MockTransport(_handler({A}, seen)))
        async with AsyncGrafeno([A, B], http_client=http) as client:
            assert await client.cluster() == {"role": "leader"}
            assert client.url == B and client.position == 7
        await http.aclose()
    asyncio.run(run())
