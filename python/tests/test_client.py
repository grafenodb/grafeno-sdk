"""Client integration tests ported from the TypeScript client suite."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from grafeno import Grafeno, GrafenoError


def test_health_and_auth(engine_server):
    client = Grafeno(engine_server.url, token=engine_server.token)
    assert client.health().status == "ok"

    anonymous = Grafeno(engine_server.url)
    with pytest.raises(GrafenoError) as caught:
        anonymous.namespaces()
    assert caught.value.status == 401
    assert caught.value.code == "unauthorized"


def test_namespace_errors_and_lifecycle(engine_server):
    client = Grafeno(engine_server.url, token=engine_server.token)
    with pytest.raises(GrafenoError) as caught:
        client.get_namespace("missing-namespace")
    assert caught.value.status == 404

    created = client.create_namespace("empty-test", "Nothing yet")
    assert created.nodes == 0
    assert any(item.name == "empty-test" for item in client.namespaces())

    with pytest.raises(GrafenoError) as caught:
        client.create_namespace("empty-test")
    assert caught.value.status == 409
    assert caught.value.code == "conflict"

    updated = client.describe_namespace("empty-test", None)
    assert not updated.description
    assert client.drop_namespace("empty-test").nodes == 0
    with pytest.raises(GrafenoError) as caught:
        client.get_namespace("empty-test")
    assert caught.value.status == 404

def test_a_rag_store_in_a_few_calls(engine_server):
    """Chunks with embeddings loaded by key, loaded again without copies,
    found by vector and read back with their texts."""
    from grafeno import node_id

    client = Grafeno(engine_server.url, token=engine_server.token)
    client.create_namespace("rag-test")
    docs = client.namespace("rag-test")
    chunks = [
        {"key": f"law/article-{i}", "labels": ["Chunk"], "props": {"article": i},
         "text": f"Article {i} of the law.", "embedding": [1.0, float(i), 0.0]}
        for i in range(1, 8)
    ]
    assert docs.upsert_nodes(chunks, batch_size=3) == 7
    assert docs.upsert_nodes(chunks, batch_size=3) == 7
    assert docs.stats().nodes == 7

    hits = docs.search_vector([1.0, 4.0, 0.0], 3)
    assert hits[0].node == node_id("law/article-4")
    filtered = docs.search_vector([1.0, 4.0, 0.0], 3, filter={"props": {"article": 6}})
    assert [hit.node for hit in filtered] == [node_id("law/article-6")]

    found = docs.read_many(nodes=[hit.node for hit in hits])
    assert found.nodes[0].text == "Article 4 of the law."
    client.drop_namespace("rag-test")
