"""Cluster support for the blocking and asynchronous clients (DESIGN.md 1.6).

The member policy lives in the shared transport state, so namespace and
transaction handles see the same member and position as their client:

- **Member choice.** ``current`` is an index into the configured URLs and
  starts at 0. With ``spread``, it moves to the next member before each
  request. A request is tried on ``current``, then on each following member,
  wrapping around, at most once per member.
- **Failover.** Only an httpx transport failure before response headers
  arrive moves a request to the next member; an HTTP error response is final.
  The member that answers becomes ``current``. When every member fails, a
  ``NetworkError`` lists ``url: error`` for each one, joined by ``; ``.
  A request may reach a member before it fails over: writes that must not run
  twice should carry an idempotency key.
- **Read your own writes.** The highest safe-integer ``x-grafeno-position``
  seen is sent back as ``x-grafeno-after`` (unless ``read_your_writes=False``).
- **Consistency** is sent as ``x-grafeno-consistency`` with every request.

There is no background discovery and no status-based retry: the members are
the URLs the client was given. This module adds the public cluster surface:
``cluster()`` (``GET /v1/cluster``, a raw JSON record) and read-only views of
the member list.
"""
from __future__ import annotations

from typing import Any, cast

from .transport import AsyncTransport, Transport

__all__ = ["Cluster", "AsyncCluster", "member_order"]


def member_order(current: int, count: int, *, spread: bool = False) -> list[int]:
    """The member indexes one request tries, in order (pure; no state change).

    With ``spread`` the request starts on the member after ``current``.
    """
    if count <= 0:
        raise ValueError("Grafeno needs at least one URL")
    start = (current + 1) % count if spread else current % count
    return [(start + step) % count for step in range(count)]


class _ClusterView:
    """Read-only, I/O-free views of the member state kept by the transport."""

    _urls: list[str]
    _current: int
    _consistency: Any
    _spread: bool

    @property
    def urls(self) -> tuple[str, ...]:
        """Every configured member URL, normalized, in configured order."""
        return tuple(self._urls)

    @property
    def current(self) -> int:
        """The index of the member in use now (``url`` is its URL)."""
        return self._current


class Cluster(_ClusterView, Transport):
    """Cluster operations of the blocking client."""

    def cluster(self) -> dict[str, Any]:
        """The cluster as the current member sees it: role, leader, positions
        and voters (owners only). Returned as raw JSON."""
        return cast(dict[str, Any], self.request("GET", "/v1/cluster"))


class AsyncCluster(_ClusterView, AsyncTransport):
    """Cluster operations of the asynchronous client."""

    async def cluster(self) -> dict[str, Any]:
        """The cluster as the current member sees it: role, leader, positions
        and voters (owners only). Returned as raw JSON."""
        return cast(dict[str, Any], await self.request("GET", "/v1/cluster"))
