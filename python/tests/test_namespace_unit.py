"""Unit coverage for namespace handles and explicit transactions."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from grafeno import AsyncGrafeno, Grafeno


STATS = {
    "nodes_created": 0,
    "nodes_deleted": 0,
    "edges_created": 0,
    "edges_deleted": 0,
    "edges_retracted": 0,
    "properties_set": 0,
    "labels_added": 0,
    "labels_removed": 0,
}
NODE = {
    "id": "n1",
    "labels": ["Note"],
    "props": {"title": "hello"},
    "sources": [],
    "created_at": 1,
    "updated_at": 1,
    "memory": {"importance": 0.5, "accesses": 0, "last_access": 1},
    "text": "hello",
}
TX = {
    "id": "tx-1",
    "read_only": False,
    "started_at": 1,
    "timeout_secs": 30,
    "statements": 0,
    "failed": None,
}


def handler(seen: list[httpx.Request]):
    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        path = request.url.path
        if path == "/v1/vault/nodes" and request.method == "POST":
            return httpx.Response(200, json={"id": "n1", "created": True})
        if path == "/v1/vault/nodes/n1":
            return httpx.Response(200, json=NODE)
        if path == "/v1/vault/nodes":
            return httpx.Response(200, json={"items": [NODE], "next": None})
        if path == "/v1/vault/query":
            return httpx.Response(
                200,
                json={"columns": ["value"], "rows": [[1]], "stats": STATS},
            )
        if path == "/v1/vault/transactions":
            return httpx.Response(200, json=TX)
        if path.endswith("/query"):
            return httpx.Response(
                200,
                json={"columns": [], "rows": [], "stats": STATS},
            )
        if path.endswith("/commit") or path.endswith("/rollback"):
            return httpx.Response(204)
        return httpx.Response(
            404,
            json={"error": {"code": "not_found", "message": path}},
        )

    return respond


def test_namespace_models_headers_paging_and_transaction() -> None:
    seen: list[httpx.Request] = []
    pool = httpx.Client(transport=httpx.MockTransport(handler(seen)))
    with Grafeno("http://engine", http_client=pool) as client:
        vault = client.namespace("vault")
        created = vault.create_node(labels=["Note"], text="hello")
        assert created.id == "n1" and created.created
        assert vault.get_node(created.id).memory.importance == 0.5
        assert [node.id for node in vault.all_nodes(limit=10)] == ["n1"]

        result = vault.query(
            "RETURN 1",
            idempotency_key="once",
            consistency="linearizable",
            split="off",
            trace=True,
        )
        assert result.rows == [[1]]
        query_request = next(request for request in seen if request.url.path.endswith("/query"))
        assert query_request.headers["idempotency-key"] == "once"
        assert query_request.headers["x-grafeno-consistency"] == "linearizable"
        assert query_request.headers["x-grafeno-split"] == "off"
        assert json.loads(query_request.content)["trace"] is True

        with vault.transaction(timeout_secs=30) as transaction:
            transaction.query("RETURN 1")
        assert seen[-1].url.path.endswith("/commit")

        with pytest.raises(RuntimeError):
            with vault.transaction() as transaction:
                transaction.query("RETURN 1")
                raise RuntimeError("abort")
        assert seen[-1].url.path.endswith("/rollback")
    pool.close()


def test_async_namespace_and_transaction() -> None:
    async def run() -> None:
        seen: list[httpx.Request] = []
        pool = httpx.AsyncClient(transport=httpx.MockTransport(handler(seen)))
        async with AsyncGrafeno("http://engine", http_client=pool) as client:
            vault = client.namespace("vault")
            assert (await vault.create_node(labels=["Note"])).id == "n1"
            assert [node.id async for node in vault.all_nodes()] == ["n1"]
            async with vault.transaction() as transaction:
                await transaction.query("RETURN 1")
            assert seen[-1].url.path.endswith("/commit")
        await pool.aclose()

    asyncio.run(run())
