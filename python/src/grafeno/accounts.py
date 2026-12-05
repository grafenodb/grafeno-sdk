"""Account, session and authorization APIs over the client transport."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal, cast
from urllib.parse import quote, urlencode

from .transport import AsyncTransport, Transport
from .types import (
    UNSET, AccessKey, Account, AuditPage, AuthStatus, Grant, KeyScope,
    KeyWithSecret, Model, Policy, Privilege, PrivilegeCatalog, PrivilegeObject,
    QueryResult, RoleDefinition, SessionInfo, SessionTokens, TimeInput,
)

__all__ = ["Accounts", "AsyncAccounts"]


def _segment(value: str) -> str:
    return quote(value, safe="!'()*")


def _input(value: Model | Mapping[str, Any], fields: dict[str, Any]) -> Any:
    fields = {key: item for key, item in fields.items() if item is not UNSET}
    if value is not UNSET:
        if fields:
            raise TypeError("use a positional input or field keywords, not both")
        if not isinstance(value, (Model, Mapping)):
            raise TypeError("input must be a model or mapping")
        return value
    return fields


class Accounts(Transport):
    """Blocking account and authorization methods for Grafeno."""

    def whoami(self) -> dict[str, Any]:
        return cast(dict[str, Any], self.request("GET", "/v1/whoami"))

    def auth_status(self) -> AuthStatus:
        return AuthStatus.from_dict(self.request("GET", "/v1/auth/status"))

    def sign_in(self, name: str, password: str) -> SessionTokens:
        self._token = None
        return self._adopt(self.request("POST", "/v1/auth/signin", {"name": name, "password": password}))

    def setup(self, name: str, password: str) -> SessionTokens:
        return self._adopt(self.request("POST", "/v1/auth/setup", {"name": name, "password": password}))

    def sign_out(self) -> None:
        try:
            self.request("POST", "/v1/auth/signout")
        finally:
            self._clear_session()

    def sessions(self, account: str = UNSET) -> list[SessionInfo]:
        suffix = "?" + urlencode({"account": account}) if account else ""
        return [SessionInfo.from_dict(item) for item in self.request("GET", "/v1/auth/sessions" + suffix)]

    def end_session(self, id: str) -> None:
        self.request("DELETE", f"/v1/auth/sessions/{_segment(id)}")

    def change_password(self, current_password: str, new_password: str) -> None:
        self.request("POST", "/v1/auth/password", {"current_password": current_password, "new_password": new_password})

    def accounts(self) -> list[Account]:
        return [Account.from_dict(item) for item in self.request("GET", "/v1/accounts")]

    def create_account(self, account: Model | Mapping[str, Any] = UNSET, *,
        name: str = UNSET,
        kind: Literal["user", "service"] = UNSET,
        password: str = UNSET,
        grants: Sequence[Grant | Mapping[str, Any]] = UNSET,
        roles: Sequence[str] = UNSET,
        superuser: bool = UNSET,
        own_only: bool = UNSET,
        description: str = UNSET,
    ) -> Account:
        body = _input(account, {"name": name, "kind": kind, "password": password, "grants": grants, "roles": roles, "superuser": superuser, "own_only": own_only, "description": description})
        return Account.from_dict(self.request("POST", "/v1/accounts", body))

    def change_account(self, name: str, change: Model | Mapping[str, Any] = UNSET, *,
        password: str = UNSET,
        grants: Sequence[Grant | Mapping[str, Any]] = UNSET,
        roles: Sequence[str] = UNSET,
        superuser: bool = UNSET,
        own_only: bool = UNSET,
        disabled: bool = UNSET,
        expires_at: TimeInput | None = UNSET,
        attributes: Mapping[str, Any] = UNSET,
        description: str | None = UNSET,
    ) -> Account:
        body = _input(change, {"password": password, "grants": grants, "roles": roles, "superuser": superuser, "own_only": own_only, "disabled": disabled, "expires_at": expires_at, "attributes": attributes, "description": description})
        return Account.from_dict(self.request("PATCH", f"/v1/accounts/{_segment(name)}", body))

    def delete_account(self, name: str) -> None:
        self.request("DELETE", f"/v1/accounts/{_segment(name)}")

    def audit(self, *, since: int = UNSET, limit: int = UNSET) -> AuditPage:
        query = {key: value for key, value in {"since": since, "limit": limit}.items() if value is not UNSET}
        suffix = "?" + urlencode(query) if query else ""
        return AuditPage.from_dict(self.request("GET", "/v1/audit" + suffix))

    def privilege_catalog(self) -> PrivilegeCatalog:
        return PrivilegeCatalog.from_dict(self.request("GET", "/v1/privileges"))

    def roles(self) -> list[RoleDefinition]:
        return [RoleDefinition.from_dict(item) for item in self.request("GET", "/v1/admin/roles")]

    def role(self, name: str) -> RoleDefinition:
        return RoleDefinition.from_dict(self.request("GET", f"/v1/admin/roles/{_segment(name)}"))

    def put_role(self, name: str, role: Model | Mapping[str, Any] = UNSET, *,
        privileges: Sequence[Privilege | Mapping[str, Any]] = UNSET,
        grants: Sequence[Grant | Mapping[str, Any]] = UNSET,
        roles: Sequence[str] = UNSET,
        policies: Sequence[Policy | Mapping[str, Any]] = UNSET,
        description: str = UNSET,
    ) -> RoleDefinition:
        body = _input(role, {"privileges": privileges, "grants": grants, "roles": roles, "policies": policies, "description": description})
        return RoleDefinition.from_dict(self.request("PUT", f"/v1/admin/roles/{_segment(name)}", body))

    def delete_role(self, name: str) -> None:
        self.request("DELETE", f"/v1/admin/roles/{_segment(name)}")

    def grant(self, privileges: Sequence[str], on: PrivilegeObject | Mapping[str, Any], to: Sequence[str], *, deny: bool = False) -> QueryResult:
        return QueryResult.from_dict(self.request("POST", "/v1/admin/grants", {"privileges": privileges, "on": on, "to": to, "deny": False if deny is None else deny}))

    def revoke(self, privileges: Sequence[str], on: PrivilegeObject | Mapping[str, Any], from_: Sequence[str], which: Literal["grants", "denials", "both"] = "both") -> QueryResult:
        return QueryResult.from_dict(self.request("POST", "/v1/admin/grants/revoke", {"privileges": privileges, "on": on, "from": from_, "which": which}))

    def grant_roles(self, roles: Sequence[str], to: Sequence[str]) -> QueryResult:
        return QueryResult.from_dict(self.request("POST", "/v1/admin/grants/roles", {"roles": roles, "to": to}))

    def revoke_roles(self, roles: Sequence[str], from_: Sequence[str]) -> QueryResult:
        return QueryResult.from_dict(self.request("POST", "/v1/admin/grants/roles/revoke", {"roles": roles, "from": from_}))

    def privileges_of(self, holder: str) -> QueryResult:
        return QueryResult.from_dict(self.request("GET", "/v1/admin/grants?" + urlencode({"holder": holder})))

    def rotate_key(self, name: str) -> KeyWithSecret:
        return KeyWithSecret.from_dict(self.request("POST", f"/v1/keys/{_segment(name)}/rotate"))

    def keys(self) -> list[AccessKey]:
        return [AccessKey.from_dict(item) for item in self.request("GET", "/v1/keys")]

    def create_key(self, key: Model | Mapping[str, Any] = UNSET, *,
        name: str = UNSET,
        account: str = UNSET,
        grants: Sequence[Grant | Mapping[str, Any]] = UNSET,
        owner: bool = UNSET,
        own_only: bool = UNSET,
        scope: KeyScope | Mapping[str, Any] = UNSET,
        expires_in_days: float = UNSET,
        description: str = UNSET,
    ) -> KeyWithSecret:
        body = _input(key, {"name": name, "account": account, "grants": grants, "owner": owner, "own_only": own_only, "scope": scope, "expires_in_days": expires_in_days, "description": description})
        return KeyWithSecret.from_dict(self.request("POST", "/v1/keys", body))

    def revoke_key(self, name: str) -> None:
        self.request("DELETE", f"/v1/keys/{_segment(name)}")


class AsyncAccounts(AsyncTransport):
    """Asynchronous account and authorization methods for Grafeno."""

    async def whoami(self) -> dict[str, Any]:
        return cast(dict[str, Any], await self.request("GET", "/v1/whoami"))

    async def auth_status(self) -> AuthStatus:
        return AuthStatus.from_dict(await self.request("GET", "/v1/auth/status"))

    async def sign_in(self, name: str, password: str) -> SessionTokens:
        self._token = None
        return self._adopt(await self.request("POST", "/v1/auth/signin", {"name": name, "password": password}))

    async def setup(self, name: str, password: str) -> SessionTokens:
        return self._adopt(await self.request("POST", "/v1/auth/setup", {"name": name, "password": password}))

    async def sign_out(self) -> None:
        try:
            await self.request("POST", "/v1/auth/signout")
        finally:
            self._clear_session()

    async def sessions(self, account: str = UNSET) -> list[SessionInfo]:
        suffix = "?" + urlencode({"account": account}) if account else ""
        return [SessionInfo.from_dict(item) for item in await self.request("GET", "/v1/auth/sessions" + suffix)]

    async def end_session(self, id: str) -> None:
        await self.request("DELETE", f"/v1/auth/sessions/{_segment(id)}")

    async def change_password(self, current_password: str, new_password: str) -> None:
        await self.request("POST", "/v1/auth/password", {"current_password": current_password, "new_password": new_password})

    async def accounts(self) -> list[Account]:
        return [Account.from_dict(item) for item in await self.request("GET", "/v1/accounts")]

    async def create_account(self, account: Model | Mapping[str, Any] = UNSET, *,
        name: str = UNSET,
        kind: Literal["user", "service"] = UNSET,
        password: str = UNSET,
        grants: Sequence[Grant | Mapping[str, Any]] = UNSET,
        roles: Sequence[str] = UNSET,
        superuser: bool = UNSET,
        own_only: bool = UNSET,
        description: str = UNSET,
    ) -> Account:
        body = _input(account, {"name": name, "kind": kind, "password": password, "grants": grants, "roles": roles, "superuser": superuser, "own_only": own_only, "description": description})
        return Account.from_dict(await self.request("POST", "/v1/accounts", body))

    async def change_account(self, name: str, change: Model | Mapping[str, Any] = UNSET, *,
        password: str = UNSET,
        grants: Sequence[Grant | Mapping[str, Any]] = UNSET,
        roles: Sequence[str] = UNSET,
        superuser: bool = UNSET,
        own_only: bool = UNSET,
        disabled: bool = UNSET,
        expires_at: TimeInput | None = UNSET,
        attributes: Mapping[str, Any] = UNSET,
        description: str | None = UNSET,
    ) -> Account:
        body = _input(change, {"password": password, "grants": grants, "roles": roles, "superuser": superuser, "own_only": own_only, "disabled": disabled, "expires_at": expires_at, "attributes": attributes, "description": description})
        return Account.from_dict(await self.request("PATCH", f"/v1/accounts/{_segment(name)}", body))

    async def delete_account(self, name: str) -> None:
        await self.request("DELETE", f"/v1/accounts/{_segment(name)}")

    async def audit(self, *, since: int = UNSET, limit: int = UNSET) -> AuditPage:
        query = {key: value for key, value in {"since": since, "limit": limit}.items() if value is not UNSET}
        suffix = "?" + urlencode(query) if query else ""
        return AuditPage.from_dict(await self.request("GET", "/v1/audit" + suffix))

    async def privilege_catalog(self) -> PrivilegeCatalog:
        return PrivilegeCatalog.from_dict(await self.request("GET", "/v1/privileges"))

    async def roles(self) -> list[RoleDefinition]:
        return [RoleDefinition.from_dict(item) for item in await self.request("GET", "/v1/admin/roles")]

    async def role(self, name: str) -> RoleDefinition:
        return RoleDefinition.from_dict(await self.request("GET", f"/v1/admin/roles/{_segment(name)}"))

    async def put_role(self, name: str, role: Model | Mapping[str, Any] = UNSET, *,
        privileges: Sequence[Privilege | Mapping[str, Any]] = UNSET,
        grants: Sequence[Grant | Mapping[str, Any]] = UNSET,
        roles: Sequence[str] = UNSET,
        policies: Sequence[Policy | Mapping[str, Any]] = UNSET,
        description: str = UNSET,
    ) -> RoleDefinition:
        body = _input(role, {"privileges": privileges, "grants": grants, "roles": roles, "policies": policies, "description": description})
        return RoleDefinition.from_dict(await self.request("PUT", f"/v1/admin/roles/{_segment(name)}", body))

    async def delete_role(self, name: str) -> None:
        await self.request("DELETE", f"/v1/admin/roles/{_segment(name)}")

    async def grant(self, privileges: Sequence[str], on: PrivilegeObject | Mapping[str, Any], to: Sequence[str], *, deny: bool = False) -> QueryResult:
        return QueryResult.from_dict(await self.request("POST", "/v1/admin/grants", {"privileges": privileges, "on": on, "to": to, "deny": False if deny is None else deny}))

    async def revoke(self, privileges: Sequence[str], on: PrivilegeObject | Mapping[str, Any], from_: Sequence[str], which: Literal["grants", "denials", "both"] = "both") -> QueryResult:
        return QueryResult.from_dict(await self.request("POST", "/v1/admin/grants/revoke", {"privileges": privileges, "on": on, "from": from_, "which": which}))

    async def grant_roles(self, roles: Sequence[str], to: Sequence[str]) -> QueryResult:
        return QueryResult.from_dict(await self.request("POST", "/v1/admin/grants/roles", {"roles": roles, "to": to}))

    async def revoke_roles(self, roles: Sequence[str], from_: Sequence[str]) -> QueryResult:
        return QueryResult.from_dict(await self.request("POST", "/v1/admin/grants/roles/revoke", {"roles": roles, "from": from_}))

    async def privileges_of(self, holder: str) -> QueryResult:
        return QueryResult.from_dict(await self.request("GET", "/v1/admin/grants?" + urlencode({"holder": holder})))

    async def rotate_key(self, name: str) -> KeyWithSecret:
        return KeyWithSecret.from_dict(await self.request("POST", f"/v1/keys/{_segment(name)}/rotate"))

    async def keys(self) -> list[AccessKey]:
        return [AccessKey.from_dict(item) for item in await self.request("GET", "/v1/keys")]

    async def create_key(self, key: Model | Mapping[str, Any] = UNSET, *,
        name: str = UNSET,
        account: str = UNSET,
        grants: Sequence[Grant | Mapping[str, Any]] = UNSET,
        owner: bool = UNSET,
        own_only: bool = UNSET,
        scope: KeyScope | Mapping[str, Any] = UNSET,
        expires_in_days: float = UNSET,
        description: str = UNSET,
    ) -> KeyWithSecret:
        body = _input(key, {"name": name, "account": account, "grants": grants, "owner": owner, "own_only": own_only, "scope": scope, "expires_in_days": expires_in_days, "description": description})
        return KeyWithSecret.from_dict(await self.request("POST", "/v1/keys", body))

    async def revoke_key(self, name: str) -> None:
        await self.request("DELETE", f"/v1/keys/{_segment(name)}")


