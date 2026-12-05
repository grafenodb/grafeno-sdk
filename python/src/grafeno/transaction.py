"""Explicit synchronous and asynchronous Grafeno transactions."""

from __future__ import annotations

import asyncio
from types import TracebackType
from typing import TYPE_CHECKING, Any, Literal

from .types import QueryResult, TransactionInfo

if TYPE_CHECKING:
    from .client import AsyncGrafeno, Grafeno

__all__ = ["Transaction", "AsyncTransaction"]


def _segment(value: str) -> str:
    from urllib.parse import quote

    return quote(value, safe="!'()*")


class Transaction:
    """A blocking explicit transaction.

    It may be used directly after :meth:`Namespace.begin`, or as a context
    manager. Context-manager exit commits on success and attempts rollback
    while preserving the original exception on failure.
    """

    def __init__(self, client: Grafeno, base: str, info: TransactionInfo) -> None:
        self._client = client
        self._base = f"{base}/transactions/{_segment(info.id)}"
        self.info = info
        self._ended = False

    @property
    def id(self) -> str:
        return self.info.id

    def query(self, query: str, params: dict[str, Any] | None = None) -> QueryResult:
        data = self._client.request(
            "POST", f"{self._base}/query", {"query": query, "params": params or {}},
        )
        return QueryResult.from_dict(data)

    def status(self) -> TransactionInfo:
        return TransactionInfo.from_dict(self._client.request("GET", self._base))

    def commit(self) -> None:
        self._client.request("POST", f"{self._base}/commit")
        self._ended = True

    def rollback(self) -> None:
        self._client.request("POST", f"{self._base}/rollback")
        self._ended = True

    def __enter__(self) -> Transaction:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> Literal[False]:
        if self._ended:
            return False
        if exc_type is None:
            self.commit()
        else:
            try:
                self.rollback()
            except Exception:
                pass
        return False


class AsyncTransaction:
    """An awaitable explicit transaction with async context-manager cleanup."""

    def __init__(self, client: AsyncGrafeno, base: str, info: TransactionInfo) -> None:
        self._client = client
        self._base = f"{base}/transactions/{_segment(info.id)}"
        self.info = info
        self._ended = False

    @property
    def id(self) -> str:
        return self.info.id

    async def query(self, query: str, params: dict[str, Any] | None = None) -> QueryResult:
        data = await self._client.request(
            "POST", f"{self._base}/query", {"query": query, "params": params or {}},
        )
        return QueryResult.from_dict(data)

    async def status(self) -> TransactionInfo:
        return TransactionInfo.from_dict(await self._client.request("GET", self._base))

    async def commit(self) -> None:
        await self._client.request("POST", f"{self._base}/commit")
        self._ended = True

    async def rollback(self) -> None:
        await self._client.request("POST", f"{self._base}/rollback")
        self._ended = True

    async def __aenter__(self) -> AsyncTransaction:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> Literal[False]:
        if self._ended:
            return False
        if exc_type is None:
            await self.commit()
        else:
            try:
                await asyncio.wait_for(asyncio.shield(self.rollback()), timeout=5.0)
            except BaseException:
                pass
        return False
