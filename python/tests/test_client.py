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