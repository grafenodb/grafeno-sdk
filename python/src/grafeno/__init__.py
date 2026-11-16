"""Python SDK for Grafeno.

Use Grafeno for blocking calls or AsyncGrafeno for awaitable calls. Both support
context managers and accept caller-owned httpx pools through http_client.
"""
from . import errors as _errors
from . import types as _types
from .client import API_VERSIONS, CLIENT_VERSION, LEGACY_CAPABILITIES, AsyncGrafeno, Grafeno
from .config import GrafenoOptions
from .errors import *  # noqa: F403
from .types import *  # noqa: F403

__version__ = CLIENT_VERSION

__all__ = [
    "Grafeno", "AsyncGrafeno", "GrafenoOptions", "CLIENT_VERSION",
    "API_VERSIONS", "LEGACY_CAPABILITIES", "__version__",
    *_errors.__all__, *_types.__all__,
]


def __getattr__(name: str):
    # Handle modules are implemented separately and loaded only when requested.
    if name in {"Namespace", "AsyncNamespace"}:
        from importlib import import_module

        return getattr(import_module(".namespace", __name__), name)
    if name in {"Transaction", "AsyncTransaction"}:
        from importlib import import_module

        return getattr(import_module(".transaction", __name__), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
