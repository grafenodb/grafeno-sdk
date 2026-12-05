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


def test_node_ids_are_stable_and_upserts_go_in_batches():
    from grafeno import node_id

    assert node_id("law/article-4") == node_id("law/article-4")
    assert node_id("law/article-4") != node_id("law/article-5")
    batches: list[list[dict]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/about":
            return httpx.Response(200, json=_engine(["nodes"]))
        assert request.url.path == "/v1/vault/batch"
        ops = json.loads(request.content)["ops"]
        batches.append(ops)
        return httpx.Response(200, json={"results": [{"id": op["node"]["id"]} for op in ops], "refs": {}})

    client = Grafeno(
        "http://engine", token="t", http_client=httpx.Client(transport=httpx.MockTransport(respond)),
    )
    nodes = [{"key": f"chunk-{i}", "labels": ["Chunk"], "text": f"part {i}"} for i in range(5)]
    nodes.append({"id": "0190f5c2-7a3e-7cde-8f01-00000000000a", "labels": ["Chunk"]})
    assert client.namespace("vault").upsert_nodes(nodes, batch_size=2) == 6
    assert [len(ops) for ops in batches] == [2, 2, 2]
    assert all(op["op"] == "upsert_node" for ops in batches for op in ops)
    assert batches[0][0]["node"]["id"] == node_id("chunk-0")
    assert "key" not in batches[0][0]["node"]
    assert batches[2][1]["node"]["id"] == "0190f5c2-7a3e-7cde-8f01-00000000000a"
    with pytest.raises(ValueError):
        client.namespace("vault").upsert_nodes([{"labels": ["Chunk"]}])
    with pytest.raises(ValueError):
        client.namespace("vault").upsert_nodes(nodes, batch_size=0)

    async def run_async() -> int:
        async def chunks():
            for i in range(3):
                yield {"key": f"a-{i}", "text": "x"}

        pool = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        async with AsyncGrafeno("http://engine", token="t", http_client=pool) as async_client:
            return await async_client.namespace("vault").upsert_nodes(chunks(), batch_size=2)

    batches.clear()
    assert asyncio.run(run_async()) == 3
    assert [len(ops) for ops in batches] == [2, 1]


def test_value_conditions_speak_the_wire_names():
    from grafeno import ValueCondition, VectorFilter

    wire = VectorFilter(
        labels=["Chunk"], where_={"page": ValueCondition(gte=10, lte=20), "lang": ValueCondition(in_=["es"])},
    ).to_dict()
    assert wire == {"labels": ["Chunk"], "where": {"page": {"gte": 10, "lte": 20}, "lang": {"in": ["es"]}}}
    back = VectorFilter.from_dict(wire)
    assert back.where_["lang"].in_ == ["es"]


def _engine(capabilities: list[str]) -> dict:
    return {
        "product": "grafeno", "version": "0.8.0", "api": {"version": 1, "supported": [1]},
        "layout": 22, "capabilities": capabilities,
        "auth": {"token": True, "accounts": False, "open": False, "password_sign_in": False},
        "cluster": None,
    }


def test_embeddings_go_as_base64_when_the_engine_takes_them():
    import base64
    import struct

    from grafeno import pack_embedding

    assert pack_embedding([1.0, -2.5, 0.25]) == "AACAPwAAIMAAAIA+"
    assert struct.unpack("<2f", base64.b64decode(pack_embedding([0.5, 2]))) == (0.5, 2.0)
    for capabilities, packed in ((["nodes", "vectors.base64"], True), (["nodes"], False)):
        sent: list[dict] = []

        def respond(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/v1/about":
                return httpx.Response(200, json=_engine(capabilities))
            ops = json.loads(request.content)["ops"]
            sent.extend(op["node"] for op in ops)
            return httpx.Response(200, json={"results": [{"id": op["node"]["id"]} for op in ops], "refs": {}})

        client = Grafeno(
            "http://engine", token="t", http_client=httpx.Client(transport=httpx.MockTransport(respond)),
        )
        client.namespace("vault").upsert_nodes([
            {"key": "a", "labels": ["V"], "embedding": [1.0, -2.5, 0.25]},
            {"key": "b", "labels": ["V"]},
        ])
        assert sent[0]["embedding"] == ("AACAPwAAIMAAAIA+" if packed else [1.0, -2.5, 0.25])
        assert "embedding" not in sent[1]
