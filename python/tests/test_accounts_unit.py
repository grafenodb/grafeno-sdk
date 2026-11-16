"""Accounts wire contracts without a running engine.

Run with: python python/tests/test_accounts_unit.py
"""
from __future__ import annotations

import inspect
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import httpx
from grafeno import AsyncGrafeno, Grafeno, Grant, PermissionDeniedError, SessionTokens
from grafeno.types import Model

TOKENS = dict(access_token="access", refresh_token="refresh", expires_in=60,
              refresh_expires_in=600, session="session", account="ana")
ACCOUNT = dict(name="ana", kind="user", has_password=True, grants=[], roles=[],
               superuser=False, owner="ana", own_only=False, disabled=False,
               created_at=1)
KEY = dict(name="key", grants=[], owner="ana", own_only=False)
ROLE = dict(name="role", privileges=[], grants=[], roles=[], created_at=1)
QUERY = dict(columns=[], rows=[])


async def resolve(value):
    return await value if inspect.isawaitable(value) else value


def wire(value):
    if isinstance(value, Model):
        return value.to_dict()
    if isinstance(value, list):
        return [wire(item) for item in value]
    return value


class AccountsTests(unittest.IsolatedAsyncioTestCase):
    async def test_wire_and_models(self):
        # Each case runs through the actual sync and async HTTP transports.
        cases = [
            ("whoami", (), {}, "GET", "/v1/whoami", None, {"name": "ana", "via": {"kind": "session", "name": "s"}}),
            ("auth_status", (), {}, "GET", "/v1/auth/status", None, dict(open=False, setup=False, password_sign_in=True)),
            ("accounts", (), {}, "GET", "/v1/accounts", None, [ACCOUNT]),
            ("create_account", (), dict(name="ana", kind="user", grants=[Grant(namespace="n", role="read")]), "POST", "/v1/accounts", dict(name="ana", kind="user", grants=[dict(namespace="n", role="read")]), ACCOUNT),
            ("change_account", ("a/b ?",), dict(expires_at=None, description=None, disabled=False), "PATCH", "/v1/accounts/a%2Fb%20%3F", dict(expires_at=None, description=None, disabled=False), ACCOUNT),
            ("delete_account", ("a/b ?",), {}, "DELETE", "/v1/accounts/a%2Fb%20%3F", None, None),
            ("audit", (), dict(since=0, limit=0), "GET", "/v1/audit?since=0&limit=0", None, dict(events=[], last=0, oldest=0, gap=False)),
            ("privilege_catalog", (), {}, "GET", "/v1/privileges", None, dict(server=[], namespace=[], label=[], property=[], built_in={})),
            ("roles", (), {}, "GET", "/v1/admin/roles", None, [ROLE]),
            ("role", ("a/b ?",), {}, "GET", "/v1/admin/roles/a%2Fb%20%3F", None, ROLE),
            ("put_role", ("a/b ?", {"description": "test"}), {}, "PUT", "/v1/admin/roles/a%2Fb%20%3F", {"description": "test"}, ROLE),
            ("delete_role", ("a/b ?",), {}, "DELETE", "/v1/admin/roles/a%2Fb%20%3F", None, None),
            ("grant", (["read"], {"on": "server"}, ["r"]), {}, "POST", "/v1/admin/grants", dict(privileges=["read"], on={"on": "server"}, to=["r"], deny=False), QUERY),
            ("revoke", (["read"], {"on": "server"}, ["r"]), {}, "POST", "/v1/admin/grants/revoke", {"privileges": ["read"], "on": {"on": "server"}, "from": ["r"], "which": "both"}, QUERY),
            ("grant_roles", (["r"], ["a"]), {}, "POST", "/v1/admin/grants/roles", dict(roles=["r"], to=["a"]), QUERY),
            ("revoke_roles", (["r"], ["a"]), {}, "POST", "/v1/admin/grants/roles/revoke", {"roles": ["r"], "from": ["a"]}, QUERY),
            ("privileges_of", ("a/b ?",), {}, "GET", "/v1/admin/grants?holder=a%2Fb+%3F", None, QUERY),
            ("keys", (), {}, "GET", "/v1/keys", None, [KEY]),
            ("create_key", ({"name": "k"},), {}, "POST", "/v1/keys", {"name": "k"}, dict(key=KEY, secret="secret")),
            ("rotate_key", ("a/b ?",), {}, "POST", "/v1/keys/a%2Fb%20%3F/rotate", None, dict(key=KEY, secret="secret")),
            ("revoke_key", ("a/b ?",), {}, "DELETE", "/v1/keys/a%2Fb%20%3F", None, None),
            ("sessions", ("",), {}, "GET", "/v1/auth/sessions", None, []),
            ("sessions", ("a/b ?",), {}, "GET", "/v1/auth/sessions?account=a%2Fb+%3F", None, []),
            ("end_session", ("a/b ?",), {}, "DELETE", "/v1/auth/sessions/a%2Fb%20%3F", None, None),
            ("change_password", ("old", "new"), {}, "POST", "/v1/auth/password", dict(current_password="old", new_password="new"), None),
        ]
        for async_ in (False, True):
            for name, args, kwargs, method, path, body, response in cases:
                with self.subTest(async_=async_, method=name):
                    seen = []
                    def handler(request):
                        seen.append(request)
                        return httpx.Response(204) if response is None else httpx.Response(200, json=response)
                    pool = (httpx.AsyncClient if async_ else httpx.Client)(transport=httpx.MockTransport(handler))
                    client = (AsyncGrafeno if async_ else Grafeno)("http://engine", http_client=pool)
                    try:
                        result = await resolve(getattr(client, name)(*args, **kwargs))
                        self.assertEqual(wire(result), response)
                        request, = seen
                        self.assertEqual(request.method, method)
                        self.assertEqual(request.url.raw_path.decode(), path)
                        self.assertEqual(json.loads(request.content) if request.content else None, body)
                    finally:
                        await resolve(pool.aclose() if async_ else pool.close())

    async def test_session_state_and_ambiguous_inputs(self):
        for async_ in (False, True):
            seen = []
            requests = []
            fail_signout = False
            def handler(request):
                requests.append(request)
                if request.url.path.endswith("signout"):
                    return httpx.Response(403 if fail_signout else 204, json={"error": {"code": "forbidden", "message": "no"}} if fail_signout else None)
                return httpx.Response(200, json=TOKENS)
            pool = (httpx.AsyncClient if async_ else httpx.Client)(transport=httpx.MockTransport(handler))
            client = (AsyncGrafeno if async_ else Grafeno)("http://engine", token="original", on_session=seen.append, http_client=pool)
            try:
                tokens = await resolve(client.sign_in("ana", "password"))
                self.assertIsInstance(tokens, SessionTokens)
                self.assertNotIn("authorization", requests[-1].headers)
                self.assertEqual(client._token, "access")
                await resolve(client.setup("ana", "password"))
                self.assertEqual(requests[-1].headers["authorization"], "Bearer access")
                self.assertEqual(len(seen), 2)
                fail_signout = True
                with self.assertRaises(PermissionDeniedError):
                    await resolve(client.sign_out())
                self.assertIsNone(client._token)
                self.assertIsNone(client._refresh)
                self.assertIsNone(seen[-1])
                for method, args, kwargs in [
                    ("create_account", ({"name": "a"},), {"kind": "user"}),
                    ("change_account", ("a", {}), {"disabled": False}),
                    ("put_role", ("r", {}), {"description": "x"}),
                    ("create_key", ({},), {"name": "k"}),
                ]:
                    with self.assertRaises(TypeError):
                        await resolve(getattr(client, method)(*args, **kwargs))
            finally:
                await resolve(pool.aclose() if async_ else pool.close())


if __name__ == "__main__":
    unittest.main()
