"""Deterministic sync/async transport contracts; no engine required.

Run directly with: python python/tests/test_transport_client.py
"""
from __future__ import annotations

import inspect
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import httpx

from grafeno import (
    API_VERSIONS, UNSET, AsyncGrafeno, AuthenticationError, ConflictError,
    Grafeno, GrafenoOptions, IncompatibleError, NetworkError, SessionTokens,
)


async def call(result):
    return await result if inspect.isawaitable(result) else result


class BrokenBody(httpx.SyncByteStream, httpx.AsyncByteStream):
    def __iter__(self):
        raise httpx.ReadError("body failed")
        yield b""

    async def __aiter__(self):
        raise httpx.ReadError("body failed")
        yield b""


class TransportClientTests(unittest.IsolatedAsyncioTestCase):
    def client(self, async_, handler, **options):
        transport = httpx.MockTransport(handler)
        if async_:
            pool = httpx.AsyncClient(transport=transport)
            self.addAsyncCleanup(pool.aclose)
            client = AsyncGrafeno(options.pop("url", "http://one"), http_client=pool, **options)
            self.addAsyncCleanup(client.aclose)
        else:
            pool = httpx.Client(transport=transport)
            self.addCleanup(pool.close)
            client = Grafeno(options.pop("url", "http://one"), http_client=pool, **options)
            self.addCleanup(client.close)
        return client, pool

    async def test_headers_body_position_and_timeout(self):
        for async_ in (False, True):
            requests = []

            def handler(request):
                requests.append(request)
                return httpx.Response(200, json={}, headers={"x-grafeno-position": "12"})

            client, _ = self.client(async_, handler, token="secret", consistency="bounded")
            await call(client.request("POST", "/null", None, {"X-Grafeno-Consistency": "local"}))
            await call(client.request("POST", "/absent"))
            await call(client.request("POST", "/object", {"missing": UNSET, "nil": None, "text": "é"}))
            self.assertEqual(requests[0].content, b"null")
            self.assertEqual(requests[0].headers["authorization"], "Bearer secret")
            self.assertEqual(requests[0].headers["x-grafeno-consistency"], "local")
            self.assertNotIn("x-grafeno-after", requests[0].headers)
            self.assertNotIn("content-type", requests[1].headers)
            self.assertEqual(requests[1].content, b"")
            self.assertEqual(requests[1].headers["x-grafeno-after"], "12")
            self.assertEqual(json.loads(requests[2].content), {"nil": None, "text": "é"})
            self.assertEqual(requests[0].extensions["timeout"],
                             {"connect": 10.0, "read": None, "write": None, "pool": None})
            self.assertEqual(client.position, 12)

    async def test_failover_and_stickiness(self):
        for async_ in (False, True):
            hosts = []

            def handler(request):
                hosts.append(request.url.host)
                if request.url.host == "one":
                    raise httpx.ConnectError("offline", request=request)
                return httpx.Response(200, json={"ok": True})

            client, _ = self.client(async_, handler, url=["http://one/", "http://two/"])
            self.assertEqual(await call(client.request("GET", "/")), {"ok": True})
            await call(client.request("GET", "/"))
            self.assertEqual(hosts, ["one", "two", "two"])
            self.assertEqual(client.url, "http://two")

    async def test_spread_and_read_your_writes_disabled(self):
        for async_ in (False, True):
            requests = []

            def handler(request):
                requests.append(request)
                return httpx.Response(200, json={}, headers={"x-grafeno-position": "9"})

            client, _ = self.client(async_, handler, url=["http://one", "http://two"],
                                    spread=True, read_your_writes=False)
            await call(client.request("GET", "/"))
            await call(client.request("GET", "/"))
            self.assertEqual([r.url.host for r in requests], ["two", "one"])
            self.assertTrue(all("x-grafeno-after" not in r.headers for r in requests))
            self.assertEqual(client.position, 9)

    async def test_network_error_preserves_last_cause(self):
        for async_ in (False, True):
            def handler(request):
                raise httpx.ConnectTimeout("offline", request=request)

            client, _ = self.client(async_, handler, url=["http://one", "http://two"])
            with self.assertRaises(NetworkError) as caught:
                await call(client.request("POST", "/", {}))
            self.assertEqual(caught.exception.status, 0)
            self.assertIn("http://one: offline; http://two: offline", str(caught.exception))
            self.assertIsInstance(caught.exception.__cause__, httpx.ConnectTimeout)

    async def test_http_error_is_final_and_preserves_details(self):
        for async_ in (False, True):
            requests = []

            def handler(request):
                requests.append(request)
                return httpx.Response(409, json={"error": {
                    "code": "conflict", "message": "cannot merge", "conflicts": [{"key": "x"}],
                }}, headers={"x-grafeno-position": "7"})

            client, _ = self.client(async_, handler, url=["http://one", "http://two"])
            with self.assertRaises(ConflictError) as caught:
                await call(client.request("POST", "/", {}))
            self.assertEqual(caught.exception.details, {"conflicts": [{"key": "x"}]})
            self.assertEqual(client.position, 7)
            self.assertEqual(len(requests), 1)

    async def test_body_failure_and_invalid_json_do_not_retry(self):
        for async_ in (False, True):
            for broken in (True, False):
                requests = []

                def handler(request):
                    requests.append(request)
                    if broken:
                        return httpx.Response(200, stream=BrokenBody())
                    return httpx.Response(200, text="invalid json")

                client, _ = self.client(async_, handler, url=["http://one", "http://two"])
                with self.assertRaises(httpx.ReadError if broken else ValueError):
                    await call(client.request("POST", "/", {}))
                self.assertEqual(len(requests), 1)

    async def test_session_refresh_once_and_fresh_headers(self):
        for async_ in (False, True):
            requests = []
            events = []

            def handler(request):
                requests.append(request)
                if request.url.path == "/v1/auth/refresh":
                    self.assertNotIn("authorization", request.headers)
                    self.assertEqual(json.loads(request.content), {"refresh_token": "renew"})
                    return httpx.Response(200, json={"access_token": "fresh", "refresh_token": "next"})
                if len(requests) == 1:
                    return httpx.Response(401, json={"error": {"code": "session_expired"}},
                                          headers={"x-grafeno-position": "20"})
                return httpx.Response(200, json={"ok": True})

            client, _ = self.client(async_, handler, token="ignored",
                                    session={"access_token": "old", "refresh_token": "renew"},
                                    on_session=events.append)
            self.assertEqual(await call(client.request("GET", "/v1/nodes")), {"ok": True})
            self.assertEqual(requests[0].headers["authorization"], "Bearer old")
            self.assertEqual(requests[2].headers["authorization"], "Bearer fresh")
            self.assertEqual(requests[2].headers["x-grafeno-after"], "20")
            self.assertIsInstance(events[0], SessionTokens)
            self.assertEqual(events[0].refresh_token, "next")

    async def test_refresh_not_recursive_or_repeated(self):
        for async_ in (False, True):
            requests = []

            def handler(request):
                requests.append(request)
                if request.url.path == "/v1/auth/refresh":
                    return httpx.Response(200, json={"access_token": "fresh", "refresh_token": "next"})
                return httpx.Response(401, json={"error": {"code": "session_expired"}})

            client, _ = self.client(async_, handler,
                                    session={"access_token": "old", "refresh_token": "renew"})
            with self.assertRaises(AuthenticationError):
                await call(client.request("GET", "/v1/nodes"))
            self.assertEqual(len(requests), 3)
            with self.assertRaises(AuthenticationError):
                await call(client.request("POST", "/v1/auth/signin", {}))
            self.assertEqual(len(requests), 4)

    async def test_failed_refresh_clears_session(self):
        for async_ in (False, True):
            events = []
            client, _ = self.client(
                async_, lambda r: httpx.Response(401, text="expired"),
                session={"access_token": "old", "refresh_token": "renew"}, on_session=events.append,
            )
            with self.assertRaises(AuthenticationError):
                await call(client.refresh_session())
            self.assertEqual(events, [None])
            self.assertIsNone(client._token)
            self.assertIsNone(client._refresh)
            with self.assertRaisesRegex(AuthenticationError, "not signed in"):
                await call(client.refresh_session())

    async def test_legacy_negotiation_and_incompatible_engine(self):
        for async_ in (False, True):
            def legacy(request):
                if request.url.path == "/v1/about":
                    return httpx.Response(404)
                return httpx.Response(200, json={"status": "ok", "version": "0.1.0"})

            client, _ = self.client(async_, legacy)
            self.assertFalse(client.supports("audit"))
            about = await call(client.connect())
            self.assertTrue(about.legacy)
            self.assertEqual(about.api.supported, list(API_VERSIONS))
            self.assertEqual(about.layout, 0)
            self.assertTrue(client.supports("audit"))
            self.assertFalse(client.supports("settings"))
            self.assertIs(client.engine, about)

            client, _ = self.client(async_, lambda r: httpx.Response(200, json={
                "version": "9.0.0", "api": {"version": 9, "supported": [8, 9]},
                "capabilities": ["teleport"],
            }))
            with self.assertRaisesRegex(IncompatibleError, "9.0.0") as caught:
                await call(client.connect())
            self.assertEqual(caught.exception.details["engineApi"], [8, 9])
            self.assertTrue(client.supports("teleport"))

    async def test_raw_transfers_and_encoded_paths(self):
        for async_ in (False, True):
            requests = []

            def handler(request):
                requests.append(request)
                if request.url.path == "/v1/backup":
                    return httpx.Response(200, content=b"\x00\xff")
                if request.method == "POST":
                    return httpx.Response(200, json={"nodes": 2, "edges": 1})
                return httpx.Response(200, text="é\n")

            client, _ = self.client(async_, handler)
            self.assertEqual(await call(client.backup()), b"\x00\xff")
            self.assertEqual(await call(client.export(["a/b", "c d"])), "é\n")
            self.assertEqual(requests[-1].url.params["ns"], "a/b,c d")
            stats = await call(client.import_("é\n", bulk=True))
            self.assertEqual(stats.nodes, 2)
            self.assertEqual(requests[-1].headers["content-type"], "application/x-ndjson")
            self.assertEqual(requests[-1].content, "é\n".encode())
            self.assertEqual(requests[-1].url.query, b"bulk=true")
            await call(client.export_as("a/b ?#", "graphml"))
            self.assertEqual(requests[-1].url.raw_path, b"/v1/a%2Fb%20%3F%23/export.graphml")
            await call(client.import_as("a/b", "nodes.csv", "id\nx"))
            self.assertEqual(requests[-1].headers["content-type"], "text/csv")

    async def test_models_null_omission_and_empty_response(self):
        for async_ in (False, True):
            requests = []

            def handler(request):
                requests.append(request)
                if request.url.path == "/empty":
                    return httpx.Response(204)
                return httpx.Response(200, json={"name": "test", "new_field": 42})

            client, _ = self.client(async_, handler)
            model = await call(client.create_namespace("test"))
            self.assertEqual(model.name, "test")
            self.assertEqual(model.extra["new_field"], 42)
            self.assertEqual(json.loads(requests[-1].content), {"name": "test"})
            await call(client.describe_namespace("test", None))
            self.assertEqual(json.loads(requests[-1].content), {"description": None})
            self.assertIsNone(await call(client.request("DELETE", "/empty")))

    async def test_redirects_and_pool_ownership(self):
        for async_ in (False, True):
            def handler(request):
                if request.url.path == "/redirect":
                    return httpx.Response(307, headers={"location": "/final"})
                return httpx.Response(200, json={})

            client, pool = self.client(async_, handler)
            self.assertEqual(await call(client.request("GET", "/redirect")), {})
            await call(client.aclose() if async_ else client.close())
            self.assertFalse(pool.is_closed)
            with self.assertRaises(RuntimeError):
                await call(client.request("GET", "/final"))
            owned = AsyncGrafeno("http://one") if async_ else Grafeno("http://one")
            await call(owned.aclose() if async_ else owned.close())
            self.assertTrue(owned._http_client.is_closed)

    async def test_safe_integer_positions(self):
        for async_ in (False, True):
            positions = iter(["4", "3", "NaN", "4.5", "9007199254740992", "5e0"])
            client, _ = self.client(async_, lambda r: httpx.Response(
                200, json={}, headers={"x-grafeno-position": next(positions)},
            ))
            for expected in [4, 4, 4, 4, 4, 5]:
                await call(client.request("GET", "/"))
                self.assertEqual(client.position, expected)

    async def test_options_and_invalid_urls(self):
        for cls in (Grafeno, AsyncGrafeno):
            with self.assertRaises(ValueError):
                cls(["", "/"])
        client = Grafeno(GrafenoOptions(url="http://one///", token="key"))
        self.addCleanup(client.close)
        self.assertEqual(client.url, "http://one")
        self.assertEqual(client._token, "key")


if __name__ == "__main__":
    unittest.main()
