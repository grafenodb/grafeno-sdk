"""The error hierarchy of the Grafeno client."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

__all__ = [
    "GrafenoError",
    "NetworkError",
    "IncompatibleError",
    "APIError",
    "BadRequestError",
    "ToolError",
    "AuthenticationError",
    "PermissionDeniedError",
    "NotFoundError",
    "ConflictError",
    "ServerError",
    "error_for_status",
]


class GrafenoError(Exception):
    """Base error. ``status`` is 0 for errors that happen in the client."""

    status: int
    code: str
    message: str
    details: dict[str, Any]

    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = dict(details) if details else {}

    def __str__(self) -> str:
        return self.message

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(status={self.status!r}, code={self.code!r}, "
            f"message={self.message!r}, details={self.details!r})"
        )


class NetworkError(GrafenoError):
    """No member answered (status 0, code ``network``)."""

    def __init__(
        self,
        message: str,
        details: Mapping[str, Any] | None = None,
        *,
        status: int = 0,
        code: str = "network",
    ) -> None:
        super().__init__(status, code, message, details)


class IncompatibleError(GrafenoError):
    """The engine shares no API version with the client (status 0)."""

    def __init__(
        self,
        message: str,
        details: Mapping[str, Any] | None = None,
        *,
        status: int = 0,
        code: str = "incompatible",
    ) -> None:
        super().__init__(status, code, message, details)


class APIError(GrafenoError):
    """An HTTP error response, or a local refusal that matches one."""


class BadRequestError(APIError):
    """HTTP 400."""


class ToolError(BadRequestError):
    """A memory tool refused (code ``tool_error``, status 400)."""

    def __init__(
        self,
        message: str,
        details: Mapping[str, Any] | None = None,
        *,
        status: int = 400,
        code: str = "tool_error",
    ) -> None:
        super().__init__(status, code, message, details)


class AuthenticationError(APIError):
    """HTTP 401."""


class PermissionDeniedError(APIError):
    """HTTP 403."""


class NotFoundError(APIError):
    """HTTP 404."""


class ConflictError(APIError):
    """HTTP 409."""


class ServerError(APIError):
    """HTTP 5xx."""


def error_for_status(
    status: int,
    code: str,
    message: str,
    details: Mapping[str, Any] | None = None,
) -> APIError:
    """Build the :class:`APIError` subclass that fits an HTTP status."""
    cls: type[APIError]
    if status == 400:
        cls = ToolError if code == "tool_error" else BadRequestError
    elif status == 401:
        cls = AuthenticationError
    elif status == 403:
        cls = PermissionDeniedError
    elif status == 404:
        cls = NotFoundError
    elif status == 409:
        cls = ConflictError
    elif 500 <= status <= 599:
        cls = ServerError
    else:
        cls = APIError
    if cls is ToolError:
        return ToolError(message, details, status=status, code=code)
    return cls(status, code, message, details)
