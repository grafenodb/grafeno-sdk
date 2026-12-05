"""Python equivalents of the TypeScript client/engine contract tests."""
from __future__ import annotations

import asyncio

import httpx
import pytest

from grafeno import LEGACY_CAPABILITIES, AsyncGrafeno, Grafeno, IncompatibleError


def _about(*, version="1.4.0", supported=None, capabilities=None, cluster=None):
    return {
        "product": "grafeno",
        "version": version,
        "api": {"version": 1, "supported": [1] if supported is None else supported},
        "layout": 20,
        "capabilities": ["nodes"] if capabilities is None else capabilities,
        "auth": {
            "token": False, "accounts": False, "open": True,
            "password_sign_in": True,
        },
        "cluster": cluster,
    }


def _client(async_, url, transport):
    pool = httpx.AsyncClient(transport=transport) if async_ else httpx.Client(transport=transport)
    return (AsyncGrafeno if async_ else Grafeno)(url, http_client=pool), pool


@pytest.mark.parametrize("async_", [False, True])
def test_incompatible_engine_is_refused(async_, mock_engine):
    mock_engine.routes["/v1/about"] = (200, _about(version="9.0.0", supported=[8, 9]))
    client, pool = _client(async_, mock_engine.url, mock_engine.transport)

    async def run():
        try:
            with pytest.raises(IncompatibleError) as caught:
                await client.connect() if async_ else _connect_sync(client)
            assert caught.value.code == "incompatible"
            assert caught.value.status == 0
            assert "9.0.0" in caught.value.message
            assert caught.value.details["engineApi"] == [8, 9]
        finally:
            await pool.aclose() if async_ else pool.close()

    if async_:
        asyncio.run(run())
    else:
        _connect_sync_contract(client, pool)


def _connect_sync(client):
    return client.connect()


def _connect_sync_contract(client, pool):
    try:
        with pytest.raises(IncompatibleError) as caught:
            client.connect()
        assert caught.value.code == "incompatible"
        assert caught.value.status == 0
        assert "9.0.0" in caught.value.message
        assert caught.value.details["engineApi"] == [8, 9]
    finally:
        pool.close()


def _assert_legacy_contract(client, about, mock_engine):
    assert about.legacy is True
    assert about.version == "0.1.0"
    assert about.capabilities == list(LEGACY_CAPABILITIES)
    assert client.supports("audit")
    assert not client.supports("settings")
    assert client.engine.version == "0.1.0"
    assert [request.url.path for request in mock_engine.requests] == ["/v1/about", "/health"]


@pytest.mark.parametrize("async_", [False, True])
def test_legacy_engine_falls_back_to_health(async_, mock_engine):
    mock_engine.routes["/health"] = (200, {"status": "ok", "version": "0.1.0"})
    client, pool = _client(async_, mock_engine.url, mock_engine.transport)

    async def run_async():
        try:
            assert not client.supports("nodes")
            about = await client.connect()
            _assert_legacy_contract(client, about, mock_engine)
        finally:
            await pool.aclose()

    if async_:
        asyncio.run(run_async())
    else:
        try:
            assert not client.supports("nodes")
            about = client.connect()
            _assert_legacy_contract(client, about, mock_engine)
        finally:
            pool.close()


@pytest.mark.parametrize("async_", [False, True])
def test_new_capabilities_and_cluster_info_are_preserved(async_, mock_engine):
    mock_engine.routes["/v1/about"] = (
        200,
        _about(
            capabilities=["nodes", "teleport"],
            cluster={"id": 2, "group": 0},
        ),
    )
    client, pool = _client(async_, mock_engine.url, mock_engine.transport)

    async def run():
        try:
            about = await client.connect() if async_ else client.connect()
            assert about.cluster.id == 2
            assert client.supports("teleport")
            assert not client.supports("audit")
        finally:
            await pool.aclose() if async_ else pool.close()

    if async_:
        asyncio.run(run())
    else:
        try:
            client.connect()
            assert client.supports("teleport")
            assert not client.supports("audit")
        finally:
            pool.close()


@pytest.mark.parametrize("async_", [False, True])
def test_real_engine_namespace_contract(async_, contract_server):
    namespace = "python-contract"
    client = (AsyncGrafeno if async_ else Grafeno)(
        contract_server.url, token=contract_server.token,
    )

    async def run_async():
        async with client:
            await client.connect()
            try:
                await client.drop_namespace(namespace)
            except Exception:
                pass
            await client.create_namespace(namespace)
            vault = client.namespace(namespace)
            created = await vault.create_node(labels=["Note"], text="contract")
            assert (await vault.get_node(created.id)).text == "contract"
            assert [node.id async for node in vault.all_nodes()] == [created.id]
            await client.drop_namespace(namespace)

    if async_:
        asyncio.run(run_async())
    else:
        with client:
            client.connect()
            try:
                client.drop_namespace(namespace)
            except Exception:
                pass
            client.create_namespace(namespace)
            vault = client.namespace(namespace)
            created = vault.create_node(labels=["Note"], text="contract")
            assert vault.get_node(created.id).text == "contract"
            assert [node.id for node in vault.all_nodes()] == [created.id]
            client.drop_namespace(namespace)
