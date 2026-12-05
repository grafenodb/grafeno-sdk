"""Cluster tests ported from the TypeScript cluster suite.

The mock cases verify member ordering and headers; the real-engine case verifies
that namespace writes sent through a follower are forwarded and immediately visible.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import httpx
import pytest

from grafeno import AsyncGrafeno, Grafeno, NetworkError
from grafeno.cluster import member_order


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


def test_cluster_route_failover_and_position() -> None:
    seen: list[tuple[str, httpx.Headers]] = []
    http = httpx.Client(transport=httpx.MockTransport(_handler({A}, seen)))
    with Grafeno([A + "/", B, C], token="cluster-test-token", http_client=http) as client:
        assert client.urls == (A, B, C)
        assert client.cluster() == {"role": "leader"}
        assert client.url == B and client.current == 1 and client.position == 7
        assert [url for url, _ in seen] == [A + "/v1/cluster", B + "/v1/cluster"]
        client.request("GET", "/x")
        assert seen[-1][0] == B + "/x"
        assert seen[-1][1]["x-grafeno-after"] == "7"
        assert client.position == 7


def test_http_error_does_not_fail_over() -> None:
    seen: list[tuple[str, httpx.Headers]] = []
    http = httpx.Client(transport=httpx.MockTransport(_handler(set(), seen)))
    with Grafeno([A, B], http_client=http) as client:
        with pytest.raises(Exception) as info:
            client.request("GET", "/missing")
        assert getattr(info.value, "status", None) == 404
        assert len(seen) == 1


def test_all_members_down_and_spread() -> None:
    seen: list[tuple[str, httpx.Headers]] = []
    http = httpx.Client(transport=httpx.MockTransport(_handler({A, B}, seen)))
    with Grafeno([A, B], http_client=http) as client:
        with pytest.raises(NetworkError) as info:
            client.request("GET", "/x")
        assert str(info.value).startswith(f"request to Grafeno failed: {A}: ")
        assert f"; {B}: " in str(info.value)

    seen.clear()
    http = httpx.Client(transport=httpx.MockTransport(_handler(set(), seen)))
    with Grafeno([A, B, C], spread=True, read_your_writes=False, http_client=http) as spread:
        spread.request("GET", "/x")
        spread.request("GET", "/x")
        assert [url for url, _ in seen] == [B + "/x", C + "/x"]
        assert "x-grafeno-after" not in seen[-1][1]


def test_async_cluster_route() -> None:
    async def run() -> None:
        seen: list[tuple[str, httpx.Headers]] = []
        http = httpx.AsyncClient(transport=httpx.MockTransport(_handler({A}, seen)))
        async with AsyncGrafeno([A, B], token="cluster-test-token", http_client=http) as client:
            assert await client.cluster() == {"role": "leader"}
            assert client.url == B and client.position == 7
            assert [url for url, _ in seen] == [A + "/v1/cluster", B + "/v1/cluster"]
        await http.aclose()

    asyncio.run(run())


def test_real_cluster_namespace_scenario(engine_cluster) -> None:
    urls = engine_cluster.follower_first_urls()
    with Grafeno(
        urls,
        token=engine_cluster.token,
        consistency="linearizable",
        read_your_writes=True,
    ) as client:
        client.create_namespace("python-cluster")
        vault = client.namespace("python-cluster")
        created = vault.create_node(labels=["Note"], text="cluster write")
        assert vault.get_node(created.id).text == "cluster write"
        assert client.position > 0
        assert client.cluster()["role"] in {"leader", "follower"}