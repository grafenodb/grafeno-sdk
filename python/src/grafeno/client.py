"""Main blocking and asynchronous Grafeno clients."""
from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import quote, urlencode

from .errors import IncompatibleError, NotFoundError
from .accounts import Accounts, AsyncAccounts
from .cluster import AsyncCluster, Cluster
from .types import (
    UNSET, About, AlgorithmInfo, DropStats, DumpStats, Health,
    InterchangeFormat, InterchangeStats, NamespaceInfo,
)

if TYPE_CHECKING:
    from .namespace import AsyncNamespace, Namespace

CLIENT_VERSION = "0.1.0"
API_VERSIONS = (1,)
LEGACY_CAPABILITIES = (
    "namespaces", "nodes", "edges", "facts", "search.text", "search.vector",
    "recall", "context", "memory", "query", "query.explain", "batches",
    "traversal", "algorithms", "resolution", "match-rules", "extraction",
    "constraints", "communities", "summaries", "indexes", "changes",
    "changes.stream", "webhooks", "ingest", "export", "import", "import.csv",
    "import.graphml", "backup", "metrics", "accounts", "sessions", "keys",
    "roles", "grants", "policies", "audit", "cluster", "cluster.groups",
    "query.split",
)

__all__ = ["Grafeno", "AsyncGrafeno", "CLIENT_VERSION", "API_VERSIONS",
           "LEGACY_CAPABILITIES"]


def _segment(value: str) -> str:
    return quote(value, safe="!'()*")


def _export_path(namespaces: Sequence[str]) -> str:
    query = "?" + urlencode({"ns": ",".join(namespaces)}) if namespaces else ""
    return "/v1/export" + query


def _interchange_path(namespace: str, format: InterchangeFormat, action: str) -> str:
    base = f"/v1/{_segment(namespace)}"
    if action == "export" and format == "graphml":
        return base + "/export.graphml"
    return f"{base}/{action}/{_segment(format)}"


def _legacy_about(health: Health) -> About:
    return About.from_dict({
        "product": "grafeno",
        "version": health.version,
        "api": {"version": 1, "supported": [1]},
        "layout": 0 if health.layout is UNSET or health.layout is None else health.layout,
        "capabilities": list(LEGACY_CAPABILITIES),
        "auth": {"token": True, "accounts": True, "open": False, "password_sign_in": True},
        "cluster": None,
        "legacy": True,
    })


def _compatible(about: About) -> About:
    if not any(version in API_VERSIONS for version in about.api.supported):
        engine_api = ", ".join(map(str, about.api.supported))
        client_api = ", ".join(map(str, API_VERSIONS))
        raise IncompatibleError(
            f"the engine {about.version} speaks API {engine_api}; this client speaks {client_api}",
            {"engine": about.version, "engineApi": about.api.supported,
             "clientApi": list(API_VERSIONS)},
        )
    return about


class _ClientState:
    _about: About | None = None

    @property
    def engine(self) -> About | None:
        """The last engine description fetched by about() or connect()."""
        return self._about

    def supports(self, capability: str) -> bool:
        """Check the cached capabilities; never performs I/O."""
        return self._about is not None and capability in self._about.capabilities


class Grafeno(_ClientState, Accounts, Cluster):
    """Blocking client for a sequential workflow; supports the with statement."""

    def namespace(self, name: str) -> Namespace:
        from .namespace import Namespace

        return Namespace(self, name)

    def health(self) -> Health:
        return Health.from_dict(self.request("GET", "/health"))

    def about(self) -> About:
        """Describe the engine, falling back to health only on HTTP 404."""
        try:
            about = About.from_dict(self.request("GET", "/v1/about"))
        except NotFoundError:
            about = _legacy_about(self.health())
        self._about = about
        return about

    def connect(self) -> About:
        return _compatible(self.about())

    def settings(self) -> dict[str, Any]:
        return cast(dict[str, Any], self.request("GET", "/v1/settings"))

    def namespaces(self) -> list[NamespaceInfo]:
        return [NamespaceInfo.from_dict(item) for item in self.request("GET", "/v1/namespaces")]

    def create_namespace(self, name: str, description: Any = UNSET) -> NamespaceInfo:
        return NamespaceInfo.from_dict(self.request(
            "POST", "/v1/namespaces", {"name": name, "description": description},
        ))

    def get_namespace(self, name: str) -> NamespaceInfo:
        return NamespaceInfo.from_dict(self.request("GET", f"/v1/namespaces/{_segment(name)}"))

    def describe_namespace(self, name: str, description: str | None) -> NamespaceInfo:
        return NamespaceInfo.from_dict(self.request(
            "PATCH", f"/v1/namespaces/{_segment(name)}", {"description": description},
        ))

    def drop_namespace(self, name: str) -> DropStats:
        return DropStats.from_dict(self.request("DELETE", f"/v1/namespaces/{_segment(name)}"))

    def algorithms(self) -> list[AlgorithmInfo]:
        return [AlgorithmInfo.from_dict(item) for item in self.request("GET", "/v1/algorithms")]

    def backup(self) -> bytes:
        return cast(bytes, self.request_raw("GET", "/v1/backup", response_type="bytes"))

    def export(self, namespaces: Sequence[str] = ()) -> str:
        return cast(str, self.request_raw("GET", _export_path(namespaces), response_type="text"))

    def import_(self, dump: str | bytes, *, bulk: bool = False) -> DumpStats:
        path = "/v1/import?bulk=true" if bulk else "/v1/import"
        return DumpStats.from_dict(self.request_raw(
            "POST", path, dump, content_type="application/x-ndjson",
        ))

    def export_as(self, namespace: str, format: InterchangeFormat) -> str:
        return cast(str, self.request_raw(
            "GET", _interchange_path(namespace, format, "export"), response_type="text",
        ))

    def import_as(
        self, namespace: str, format: InterchangeFormat, text: str | bytes,
    ) -> InterchangeStats:
        content_type = "application/xml" if format == "graphml" else "text/csv"
        return InterchangeStats.from_dict(self.request_raw(
            "POST", _interchange_path(namespace, format, "import"), text,
            content_type=content_type,
        ))


class AsyncGrafeno(_ClientState, AsyncAccounts, AsyncCluster):
    """Awaitable client for one event loop; supports async with."""

    def namespace(self, name: str) -> AsyncNamespace:
        from .namespace import AsyncNamespace

        return AsyncNamespace(self, name)

    async def health(self) -> Health:
        return Health.from_dict(await self.request("GET", "/health"))

    async def about(self) -> About:
        """Describe the engine, falling back to health only on HTTP 404."""
        try:
            about = About.from_dict(await self.request("GET", "/v1/about"))
        except NotFoundError:
            about = _legacy_about(await self.health())
        self._about = about
        return about

    async def connect(self) -> About:
        return _compatible(await self.about())

    async def settings(self) -> dict[str, Any]:
        return cast(dict[str, Any], await self.request("GET", "/v1/settings"))

    async def namespaces(self) -> list[NamespaceInfo]:
        return [NamespaceInfo.from_dict(item) for item in await self.request("GET", "/v1/namespaces")]

    async def create_namespace(self, name: str, description: Any = UNSET) -> NamespaceInfo:
        return NamespaceInfo.from_dict(await self.request(
            "POST", "/v1/namespaces", {"name": name, "description": description},
        ))

    async def get_namespace(self, name: str) -> NamespaceInfo:
        return NamespaceInfo.from_dict(await self.request("GET", f"/v1/namespaces/{_segment(name)}"))

    async def describe_namespace(self, name: str, description: str | None) -> NamespaceInfo:
        return NamespaceInfo.from_dict(await self.request(
            "PATCH", f"/v1/namespaces/{_segment(name)}", {"description": description},
        ))

    async def drop_namespace(self, name: str) -> DropStats:
        return DropStats.from_dict(await self.request("DELETE", f"/v1/namespaces/{_segment(name)}"))

    async def algorithms(self) -> list[AlgorithmInfo]:
        return [AlgorithmInfo.from_dict(item) for item in await self.request("GET", "/v1/algorithms")]

    async def backup(self) -> bytes:
        return cast(bytes, await self.request_raw("GET", "/v1/backup", response_type="bytes"))

    async def export(self, namespaces: Sequence[str] = ()) -> str:
        return cast(str, await self.request_raw("GET", _export_path(namespaces), response_type="text"))

    async def import_(self, dump: str | bytes, *, bulk: bool = False) -> DumpStats:
        path = "/v1/import?bulk=true" if bulk else "/v1/import"
        return DumpStats.from_dict(await self.request_raw(
            "POST", path, dump, content_type="application/x-ndjson",
        ))

    async def export_as(self, namespace: str, format: InterchangeFormat) -> str:
        return cast(str, await self.request_raw(
            "GET", _interchange_path(namespace, format, "export"), response_type="text",
        ))

    async def import_as(
        self, namespace: str, format: InterchangeFormat, text: str | bytes,
    ) -> InterchangeStats:
        content_type = "application/xml" if format == "graphml" else "text/csv"
        return InterchangeStats.from_dict(await self.request_raw(
            "POST", _interchange_path(namespace, format, "import"), text,
            content_type=content_type,
        ))
