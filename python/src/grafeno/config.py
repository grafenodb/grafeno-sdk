"""Client options."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, TypeAlias

if TYPE_CHECKING:
    from .types import SessionTokens
    import httpx

__all__ = ["Consistency", "GrafenoOptions", "default_timeout", "normalize_urls"]

Consistency: TypeAlias = Literal["local", "bounded", "linearizable"]


def default_timeout() -> "httpx.Timeout":
    """Bound connection failover without cutting off long queries."""
    import httpx

    return httpx.Timeout(connect=10.0, read=None, write=None, pool=None)


def normalize_urls(url: str | Sequence[str]) -> list[str]:
    """Strip trailing ``/``, drop empty strings; ``ValueError`` if none is left."""
    items = [url] if isinstance(url, str) else list(url)
    urls = [u.rstrip("/") for u in items if u]
    urls = [u for u in urls if u]
    if not urls:
        raise ValueError("Grafeno needs at least one URL")
    return urls


@dataclass(kw_only=True)
class GrafenoOptions:
    """Constructor options of the client, in Python spelling."""

    url: str | Sequence[str]
    token: str | None = None
    consistency: Consistency | None = None
    read_your_writes: bool = True
    spread: bool = False
    session: dict[str, str] | None = None
    on_session: Callable[[SessionTokens | None], None] | None = None
    http_client: Any | None = None
    timeout: Any | None = None

    def urls(self) -> list[str]:
        return normalize_urls(self.url)

    def to_kwargs(self) -> dict[str, Any]:
        """The options as keyword arguments of the client constructor."""
        return {
            "url": self.url,
            "token": self.token,
            "consistency": self.consistency,
            "read_your_writes": self.read_your_writes,
            "spread": self.spread,
            "session": self.session,
            "on_session": self.on_session,
            "http_client": self.http_client,
            "timeout": self.timeout,
        }
