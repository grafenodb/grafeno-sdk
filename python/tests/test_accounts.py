"""Accounts and sessions integration tests ported from TypeScript."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from grafeno import Grafeno, GrafenoError, SessionTokens


def test_user_session_lifecycle_and_keys(accounts_server):
    admin = Grafeno(accounts_server.url, token=accounts_server.token)
    assert admin.auth_status().open is False
    account = admin.create_account(
        name="ana", kind="user", password="her long passphrase",
        grants=[{"namespace": "notes", "role": "write"}],
    )
    assert account.has_password is True

    seen = []
    client = Grafeno(accounts_server.url, on_session=seen.append)
    with pytest.raises(GrafenoError) as caught:
        client.sign_in("ana", "not her passphrase")
    assert caught.value.status == 401

    tokens = client.sign_in("ana", "her long passphrase")
    assert isinstance(tokens, SessionTokens)
    assert tokens.access_token.startswith("gfs_")
    assert len(seen) == 1
    assert client.whoami()["name"] == "ana"
    assert client.whoami()["via"]["kind"] == "session"
    client.namespace("notes").create_node({"labels": ["Note"], "props": {"title": "hello"}})
    with pytest.raises(GrafenoError) as caught:
        client.namespace("other").stats()
    assert caught.value.status == 403

    renewed = client.refresh_session()
    assert renewed.access_token != tokens.access_token
    assert len(seen) == 2
    later = Grafeno(accounts_server.url, session=renewed)
    assert later.namespace("notes").stats().nodes == 1
    assert len(later.sessions()) == 1
    assert later.sessions()[0].current

    key = later.create_key(name="ana-reader", scope={"read_only": True})
    assert key.secret
    reader = Grafeno(accounts_server.url, token=key.secret)
    assert reader.namespace("notes").stats().nodes == 1
    with pytest.raises(GrafenoError) as caught:
        reader.namespace("notes").create_node({"labels": ["Note"]})
    assert caught.value.status == 403

    later.sign_out()
    assert len(seen) == 2
    with pytest.raises(GrafenoError) as caught:
        client.namespace("notes").stats()
    assert caught.value.status == 401
    assert reader.namespace("notes").stats().nodes == 1


def test_roles_grants_accounts_keys_and_expiry(accounts_server):
    admin = Grafeno(accounts_server.url, token=accounts_server.token)
    assert "manage_roles" in admin.privilege_catalog().server
    admin.put_role("team-reader", description="reads the teams")
    granted = admin.grant(
        ["read", "export"], {"on": "namespace", "namespace": "team-*"}, ["team-reader"],
    )
    assert granted.rows[0][0] == "granted 2 privileges on namespace team-* to team-reader"
    admin.grant(
        ["read"], {"on": "namespace", "namespace": "team-secret"}, ["team-reader"],
        deny=True,
    )
    assert admin.privileges_of("team-reader").rows
    revoked = admin.revoke(
        ["export"], {"on": "namespace", "namespace": "team-*"}, ["team-reader"],
    )
    assert revoked.rows[0][0] == "revoked 1 privilege on namespace team-* from team-reader"

    admin.create_account(name="bot", kind="service")
    admin.grant_roles(["team-reader"], ["bot"])
    key = admin.create_key(name="bot-key", account="bot")
    assert key.secret
    assert any(item.name == "bot-key" for item in admin.keys())
    bot = Grafeno(accounts_server.url, token=key.secret)
    bot.namespace("team-a").stats()
    with pytest.raises(GrafenoError) as caught:
        bot.namespace("team-secret").stats()
    assert caught.value.status == 403

    shown = admin.namespace("default").query("SHOW PRIVILEGES FOR bot")
    assert len(shown.rows) == 2
    with pytest.raises(GrafenoError) as caught:
        bot.namespace("team-a").query("CREATE ROLE x")
    assert caught.value.status == 403

    changed = admin.change_account("bot", expires_at="2020-01-01")
    assert changed.expires_at is not None
    with pytest.raises(GrafenoError) as caught:
        bot.namespace("team-a").stats()
    assert caught.value.status == 401
    changed = admin.change_account("bot", expires_at=None)
    assert not changed.expires_at
    admin.revoke_roles(["team-reader"], ["bot"])
    with pytest.raises(GrafenoError) as caught:
        bot.namespace("team-a").stats()
    assert caught.value.status == 403
    assert [role.name for role in admin.roles()] == ["team-reader"]
    admin.delete_role("team-reader")


def test_record_policies_and_attributes(accounts_server):
    admin = Grafeno(accounts_server.url, token=accounts_server.token)
    crm = admin.namespace("crm14")
    crm.create_node({"labels": ["Person"], "props": {"name": "Ana", "team": "red", "email": "ana@example.com"}})
    crm.create_node({"labels": ["Person"], "props": {"name": "Bob", "team": "blue", "email": "bob@example.com"}})
    admin.put_role("team-reader", {
        "grants": [{"namespace": "crm14", "role": "read"}],
        "privileges": [{"action": "read", "object": {"on": "property", "namespace": "crm14", "label": "Person", "property": "email"}, "deny": True}],
        "policies": [{"namespace": "crm14", "label": "Person", "applies": "read", "condition": {"kind": "property", "key": "team", "equals": {"from": "attribute", "name": "team"}}}],
    })
    admin.create_account(name="red-bot", kind="service", roles=["team-reader"])
    changed = admin.change_account("red-bot", attributes={"team": "red"})
    assert changed.attributes == {"team": "red"}
    key = admin.create_key(name="red-bot-key", account="red-bot")
    bot = Grafeno(accounts_server.url, token=key.secret)
    seen = bot.namespace("crm14").query("MATCH (n:Person) RETURN n.name AS name, n.email AS email")
    assert seen.rows == [["Ana", None]]
    assert any(row[1] == "policy" for row in admin.privileges_of("team-reader").rows)


def test_audit_log(accounts_server):
    admin = Grafeno(accounts_server.url, token=accounts_server.token)
    admin.create_account(name="audited", kind="service")
    anonymous = Grafeno(accounts_server.url, token="gfk_wrong")
    with pytest.raises(GrafenoError) as caught:
        anonymous.namespaces()
    assert caught.value.status == 401
    page = admin.audit(limit=10000)
    assert any(event.kind == "account_created" and event.target == "audited" for event in page.events)
    assert any(event.kind == "refused" and event.outcome == "refused" for event in page.events)
    later = admin.audit(since=page.last - 1)
    assert len(later.events) == 1