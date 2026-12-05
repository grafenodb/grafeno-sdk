"""Shared HTTP policy and synchronous/asynchronous httpx transports.

Only failures while acquiring response headers trigger member failover. Bodies
are consumed outside that loop, so a failed download never replays a write.
"""
from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any, Self, cast

if TYPE_CHECKING:
    import httpx

from .config import Consistency, GrafenoOptions, default_timeout, normalize_urls
from .errors import APIError, AuthenticationError, NetworkError, error_for_status
from .types import UNSET, SessionTokens, _encode

__all__ = ["Transport", "AsyncTransport"]


def _response_value(response: httpx.Response, mode: str) -> Any:
    if mode == "bytes":
        return response.content
    if mode == "text":
        return response.text
    return json.loads(response.text) if response.content else None


def _response_error(response: httpx.Response) -> APIError:
    text = response.text
    try:
        payload = json.loads(text)
    except ValueError:
        payload = None
    error = payload.get("error") if isinstance(payload, dict) else None
    details = dict(error) if isinstance(error, dict) else {}
    code = details.pop("code", None)
    message = details.pop("message", None)
    return error_for_status(
        response.status_code,
        code if code is not None else "http",
        message if message is not None else (text or response.reason_phrase),
        details,
    )


class _TransportState:
    def __init__(
        self,
        url: str | Sequence[str] | GrafenoOptions,
        *,
        token: str | None = None,
        consistency: Consistency | None = None,
        read_your_writes: bool = True,
        spread: bool = False,
        session: SessionTokens | Mapping[str, Any] | None = None,
        on_session: Callable[[SessionTokens | None], None] | None = None,
        http_client: Any = None,
        timeout: Any = UNSET,
    ) -> None:
        if isinstance(url, GrafenoOptions):
            # Options records and keyword construction share the same defaults.
            options = url
            url = options.url
            token = options.token
            consistency = options.consistency
            read_your_writes = options.read_your_writes
            spread = options.spread
            session = options.session
            on_session = options.on_session
            http_client = options.http_client
            timeout = UNSET if options.timeout is None else options.timeout
        self._urls = normalize_urls(url)
        self._current = 0
        self._position = 0
        tokens = session.to_dict() if isinstance(session, SessionTokens) else session
        self._token = tokens.get("access_token", token) if tokens is not None else token
        self._refresh = tokens.get("refresh_token") if tokens is not None else None
        self._on_session = on_session
        self._consistency = consistency
        self._read_your_writes = read_your_writes
        self._spread = spread
        self._timeout = default_timeout() if timeout is UNSET else timeout
        self._owns_http_client = http_client is None
        self._http_client = http_client
        self._closed = False

    @property
    def url(self) -> str:
        return self._urls[self._current]

    @property
    def position(self) -> int:
        return self._position

    def _adopt(self, tokens: SessionTokens | Mapping[str, Any]) -> SessionTokens:
        if not isinstance(tokens, SessionTokens):
            tokens = SessionTokens.from_dict(tokens)
        self._token = tokens.access_token
        self._refresh = tokens.refresh_token
        if self._on_session is not None:
            self._on_session(tokens)
        return tokens

    def _clear_session(self) -> None:
        self._token = None
        self._refresh = None
        if self._on_session is not None:
            self._on_session(None)

    def _headers(
        self, content: bytes | None, content_type: str | None,
        headers: Mapping[str, str] | None,
    ) -> httpx.Headers:
        import httpx

        result = httpx.Headers()
        if content is not None and content_type:
            result["content-type"] = content_type
        if self._token:
            result["authorization"] = f"Bearer {self._token}"
        if self._consistency:
            result["x-grafeno-consistency"] = self._consistency
        if self._read_your_writes and self._position > 0:
            result["x-grafeno-after"] = str(self._position)
        if headers:
            result.update(headers)
        return result

    def _members(self) -> list[int]:
        if self._closed:
            raise RuntimeError("Grafeno client is closed")
        if self._spread:
            self._current = (self._current + 1) % len(self._urls)
        return [(self._current + step) % len(self._urls) for step in range(len(self._urls))]

    def _observe(self, response: httpx.Response) -> None:
        value = response.headers.get("x-grafeno-position")
        if value is None:
            return
        try:
            seen = float(value)
        except ValueError:
            return
        if math.isfinite(seen) and seen.is_integer() and self._position < seen <= 2**53 - 1:
            self._position = int(seen)

    def _should_refresh(self, error: APIError, path: str) -> bool:
        return bool(
            error.code == "session_expired"
            and self._refresh
            and not path.startswith("/v1/auth/")
        )

    @staticmethod
    def _json_body(body: Any) -> bytes | None:
        if body is UNSET:
            return None
        return json.dumps(_encode(body), ensure_ascii=False, allow_nan=False,
                          separators=(",", ":")).encode("utf-8")


class Transport(_TransportState):
    """Blocking HTTP transport. Caller-supplied pools are never closed."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        import httpx

        super().__init__(*args, **kwargs)
        if self._http_client is None:
            self._http_client = httpx.Client()

    def _send_once(
        self, method: str, path: str, content: bytes | None,
        content_type: str | None, headers: Mapping[str, str] | None,
    ) -> httpx.Response:
        import httpx

        snapshot = self._headers(content, content_type, headers)
        failures: list[str] = []
        last_error: httpx.TransportError | None = None
        for at in self._members():
            request = self._http_client.build_request(
                method, self._urls[at] + path, content=content,
                headers=snapshot, timeout=self._timeout,
            )
            try:
                response = self._http_client.send(request, stream=True, follow_redirects=True)
            except httpx.TransportError as error:
                failures.append(f"{self._urls[at]}: {error}")
                last_error = error
                continue
            self._current = at
            self._observe(response)
            # Keep all response body I/O outside the retry catch.
            try:
                response.read()
            finally:
                response.close()
            if not response.is_success:
                raise _response_error(response)
            return cast("httpx.Response", response)
        raise NetworkError("request to Grafeno failed: " + "; ".join(failures)) from last_error

    def _send(
        self, method: str, path: str, content: bytes | None = None,
        content_type: str | None = None, headers: Mapping[str, str] | None = None,
    ) -> httpx.Response:
        try:
            return self._send_once(method, path, content, content_type, headers)
        except APIError as error:
            if not self._should_refresh(error, path):
                raise
        self.refresh_session()
        return self._send_once(method, path, content, content_type, headers)

    def request(
        self, method: str, path: str, body: Any = UNSET,
        headers: Mapping[str, str] | None = None,
    ) -> Any:
        """Send JSON; omitted body differs from explicit JSON null."""
        response = self._send(method, path, self._json_body(body), "application/json", headers)
        return _response_value(response, "json")

    def request_raw(
        self, method: str, path: str, content: str | bytes | None = None,
        *, content_type: str | None = None, response_type: str = "json",
        headers: Mapping[str, str] | None = None,
    ) -> Any:
        """Send UTF-8 text/bytes and receive JSON, text, or bytes."""
        if isinstance(content, str):
            content = content.encode("utf-8")
        return _response_value(self._send(method, path, content, content_type, headers), response_type)

    def refresh_session(self) -> SessionTokens:
        if not self._refresh:
            raise AuthenticationError(401, "unauthorized", "not signed in")
        refresh_token = self._refresh
        self._token = None
        try:
            return self._adopt(self.request(
                "POST", "/v1/auth/refresh", {"refresh_token": refresh_token},
            ))
        except Exception:
            self._refresh = None
            if self._on_session is not None:
                self._on_session(None)
            raise

    def close(self) -> None:
        if not self._closed:
            if self._owns_http_client:
                self._http_client.close()
            self._closed = True

    def __enter__(self) -> Self:
        if self._closed:
            raise RuntimeError("Grafeno client is closed")
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


class AsyncTransport(_TransportState):
    """Async HTTP transport, with the same retry and session policy."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        import httpx

        super().__init__(*args, **kwargs)
        if self._http_client is None:
            self._http_client = httpx.AsyncClient()

    async def _send_once(
        self, method: str, path: str, content: bytes | None,
        content_type: str | None, headers: Mapping[str, str] | None,
    ) -> httpx.Response:
        import httpx

        snapshot = self._headers(content, content_type, headers)
        failures: list[str] = []
        last_error: httpx.TransportError | None = None
        for at in self._members():
            request = self._http_client.build_request(
                method, self._urls[at] + path, content=content,
                headers=snapshot, timeout=self._timeout,
            )
            try:
                response = await self._http_client.send(
                    request, stream=True, follow_redirects=True,
                )
            except httpx.TransportError as error:
                failures.append(f"{self._urls[at]}: {error}")
                last_error = error
                continue
            self._current = at
            self._observe(response)
            try:
                await response.aread()
            finally:
                await response.aclose()
            if not response.is_success:
                raise _response_error(response)
            return cast("httpx.Response", response)
        raise NetworkError("request to Grafeno failed: " + "; ".join(failures)) from last_error

    async def _send(
        self, method: str, path: str, content: bytes | None = None,
        content_type: str | None = None, headers: Mapping[str, str] | None = None,
    ) -> httpx.Response:
        try:
            return await self._send_once(method, path, content, content_type, headers)
        except APIError as error:
            if not self._should_refresh(error, path):
                raise
        await self.refresh_session()
        return await self._send_once(method, path, content, content_type, headers)

    async def request(
        self, method: str, path: str, body: Any = UNSET,
        headers: Mapping[str, str] | None = None,
    ) -> Any:
        response = await self._send(
            method, path, self._json_body(body), "application/json", headers,
        )
        return _response_value(response, "json")

    async def request_raw(
        self, method: str, path: str, content: str | bytes | None = None,
        *, content_type: str | None = None, response_type: str = "json",
        headers: Mapping[str, str] | None = None,
    ) -> Any:
        if isinstance(content, str):
            content = content.encode("utf-8")
        response = await self._send(method, path, content, content_type, headers)
        return _response_value(response, response_type)

    async def refresh_session(self) -> SessionTokens:
        if not self._refresh:
            raise AuthenticationError(401, "unauthorized", "not signed in")
        refresh_token = self._refresh
        self._token = None
        try:
            return self._adopt(await self.request(
                "POST", "/v1/auth/refresh", {"refresh_token": refresh_token},
            ))
        except BaseException:
            self._refresh = None
            if self._on_session is not None:
                self._on_session(None)
            raise

    async def aclose(self) -> None:
        if not self._closed:
            if self._owns_http_client:
                await self._http_client.aclose()
            self._closed = True

    async def __aenter__(self) -> Self:
        if self._closed:
            raise RuntimeError("Grafeno client is closed")
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.aclose()
