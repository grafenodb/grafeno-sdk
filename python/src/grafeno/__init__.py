"""Python SDK for Grafeno.

Use Grafeno for blocking calls or AsyncGrafeno for awaitable calls. Both support
context managers and accept caller-owned httpx pools through http_client.
"""

from . import errors as _errors
from . import types as _types
from .client import API_VERSIONS, CLIENT_VERSION, LEGACY_CAPABILITIES, AsyncGrafeno, Grafeno
from .config import GrafenoOptions
from .errors import *  # noqa: F403
from .namespace import AsyncNamespace, Namespace, node_id, pack_embedding
from .transaction import AsyncTransaction, Transaction
from .types import *  # noqa: F403

__version__ = CLIENT_VERSION

__all__ = [
    "Grafeno",
    "AsyncGrafeno",
    "Namespace",
    "AsyncNamespace",
    "node_id",
    "pack_embedding",
    "Transaction",
    "AsyncTransaction",
    "GrafenoOptions",
    "CLIENT_VERSION",
    "API_VERSIONS",
    "LEGACY_CAPABILITIES",
    "__version__",
    *_errors.__all__,
    *_types.__all__,
]
