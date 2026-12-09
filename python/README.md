# grafenodb

The Python SDK for [Grafeno](https://github.com/grafenodb/grafeno), the
graph engine for agent memory and knowledge. It speaks the engine's HTTP API
(`grafeno serve`) through [httpx](https://www.python-httpx.org/), and supports
Python 3.11 and later.

```bash
pip install grafenodb
```

The package installs as `grafenodb` and imports as `grafeno`:
`from grafeno import Grafeno`.

## Quick start

Use `Grafeno` for blocking code or `AsyncGrafeno` with `asyncio`. Handles
returned by `namespace()` share the parent's connection, authentication and
cluster state.

```python
from grafeno import Grafeno

with Grafeno(url="http://127.0.0.1:7810", token="your-token") as client:
    about = client.connect()
    print(about.version, about.api.version)

    vault = client.namespace("vault-123")
    node = vault.create_node(labels=["Note"], props={"title": "Hello"}, text="A note")
    result = vault.query("MATCH (n:Note) RETURN n")
    print(node.id, result.rows)
```

The async client uses the same API with awaited I/O:

```python
from grafeno import AsyncGrafeno

async def main():
    async with AsyncGrafeno(url="http://127.0.0.1:7810", token="your-token") as client:
        await client.connect()
        vault = client.namespace("vault-123")
        result = await vault.query("MATCH (n:Note) RETURN n")
        print(result.rows)
```

Convenience methods return typed dataclasses; arbitrary JSON such as query rows,
settings and cluster status stays as ordinary Python values. Field names in the
Python API use `snake_case`; JSON keys retain the engine API's wire spelling.
Call `connect()` to read engine information and check API compatibility.
`supports("audit")` checks the capabilities cached by `about()` or
`connect()` and performs no network request.

## A vector store for RAG

Chunks go in with `upsert_nodes`: each node is `{id, labels, props, text,
embedding}`, written in atomic batches. Give a chunk a `key` of your own
(its document and position, a URL) instead of an `id`: `node_id(key)`
derives a stable id from it, so loading the same chunks again replaces them
instead of adding copies.

```python
from grafeno import Grafeno, node_id

with Grafeno(url="http://127.0.0.1:7810", token="your-token") as client:
    docs = client.namespace("docs")
    docs.upsert_nodes(
        {"key": f"law/article-{n}", "labels": ["Chunk"], "props": {"article": n},
         "text": text, "embedding": vector}
        for n, text, vector in chunks
    )

    hits = docs.search_vector(question_vector, 5, filter={"props": {"article": 4}})
    texts = [node.text for node in docs.read_many(nodes=[hit.node for hit in hits]).nodes]
```

`search_vector` walks the namespace's vectors (or a vector index named by
`index`) keeping only nodes that pass `filter`: `labels`, exact `props`, and
on engines after 0.7.1 conditions on values, such as
`{"where": {"page": {"gte": 10, "lte": 20}, "lang": {"in": ["es", "en"]}}}`.
A hit is the node's id and its score, and `read_many` reads the nodes and
their texts in one request.
`search` runs text, vector or hybrid search, as its `mode` says.

## Engrams

On engines with `engrams`, groups of memories used together: stated,
learned from use, or formed from a task finished and checked.

```python
memory = client.namespace("team")
memory.create_engram([incident, runbook], reason="the outage fix")
memory.engrams(incident)                    # strongest first
memory.complete_engrams([incident])         # the rest of the pattern
memory.recall(text="outage", engrams=True)  # members right after each match
memory.touch([incident, dashboard], task="fix orion")
memory.create_experience("fix orion", checkpoint=checkpoint)
memory.weak_engrams()                       # weak, overlapping, stale
memory.reconsolidate_engrams()
```

The palace's associative tools (`palace_associate`, `palace_walk` with
`engrams`, `palace_enter` with `decisions`, `experiences`, `associated`)
go through `call_tool`.

## Client options

Pass a single URL or a sequence of cluster member URLs. Trailing slashes are
removed. The default connection timeout is 10 seconds; response reads have no
timeout, allowing long-running queries.

```python
from grafeno import Grafeno, GrafenoOptions

client = Grafeno(
    url="http://127.0.0.1:7810",
    token="your-token",
    consistency="bounded",  # "local", "bounded", or "linearizable"
    read_your_writes=True,
    spread=False,
)
options = GrafenoOptions(url="http://127.0.0.1:7810", token="your-token")
client_from_options = Grafeno(options)
```

Options also include `session` (saved session tokens), `on_session` (a
synchronous callback receiving new `SessionTokens` or `None`),
`http_client` (a caller-owned `httpx.Client` or `httpx.AsyncClient`), and
`timeout` (an httpx timeout value). The client closes a pool it creates.
Caller-supplied pools remain the caller's responsibility. Use `with` /
`close()` or `async with` / `aclose()`; an async client belongs to one event
loop.

For password sessions, sign in and persist refreshed tokens through the callback:

```python
from grafeno import Grafeno

saved = {}

def keep_session(tokens):
    saved["tokens"] = None if tokens is None else tokens.to_dict()

with Grafeno(url="http://127.0.0.1:7810", on_session=keep_session) as client:
    tokens = client.sign_in("ana", "password")
    # The callback receives the same current tokens and subsequent refreshes.
    restored = Grafeno(
        url="http://127.0.0.1:7810",
        session=saved.get("tokens"),
        on_session=keep_session,
    )
```

Session refresh occurs automatically after an expired-session response when a
refresh token is available. Remember to close any separately created client.

## Accounts, roles and keys

The client exposes authentication and administration methods in Python spelling.
For example:

```python
with Grafeno(url="http://127.0.0.1:7810") as admin:
    admin.setup("owner", "choose-a-password")  # initial owner, when setup is available
    admin.create_account(name="ana", kind="user", password="secret")
    admin.put_role("team-reader", description="reads team data")
    admin.grant(
        ["read", "export"],
        {"on": "namespace", "namespace": "team-*"},
        ["team-reader"],
    )
    admin.grant_roles(["team-reader"], ["ana"])
    key = admin.create_key(name="automation", scope={"read_only": True})
    print(key.secret)  # save it now; the secret is returned at creation
```

Other methods include `auth_status()`, `whoami()`, `sign_in()`,
`sign_out()`, `sessions()`, `end_session()`, `change_password()`,
`accounts()`, `change_account()`, `delete_account()`, `roles()`,
`role()`, `delete_role()`, `revoke()`, `revoke_roles()`,
`privileges_of()`, `privilege_catalog()`, `keys()`, `rotate_key()`,
`revoke_key()` and `audit()`. The same methods are available on
`AsyncGrafeno` as awaitables. Account and authorization calls require the
appropriate engine privileges.

## Clusters

Provide member URLs in the desired starting order. The client starts with the
first URL; `current` is the index of the active member, and `url` gives its
URL. `urls` returns all configured normalized URLs. The client fails over to
the next member when a transport error occurs before response headers arrive.
HTTP error responses are returned as errors without failover. There is no
background member discovery.

```python
from grafeno import Grafeno

with Grafeno(
    url=["http://10.0.0.1:7810", "http://10.0.0.2:7810"],
    token="your-token",
    consistency="linearizable",
    spread=True,
) as client:
    print(client.urls, client.current, client.url)
    status = client.cluster()  # raw cluster JSON from the responding member
    namespace = client.namespace("vault-123")
    namespace.query(
        "CREATE (:Note {title: $title})",
        {"title": "hello"},
        idempotency_key="request-123",
    )
```

With `spread=True`, each request begins on the next configured member. The
client tracks the highest `x-grafeno-position` it sees and sends it as
`x-grafeno-after` on later requests when `read_your_writes=True`. The selected
consistency is sent with requests as `x-grafeno-consistency`. A write can
reach a member before a connection failure triggers failover; use an
`idempotency_key` on writes that must not run twice.

## Error handling

Errors from the engine are subclasses of `GrafenoError`, with `status`,
`code`, `message` and `details` attributes. Common subclasses include
`AuthenticationError` (401), `PermissionDeniedError` (403),
`NotFoundError` (404), `ConflictError` (409), and `ServerError` (5xx).
`NetworkError` represents failure to reach every configured member.
`IncompatibleError` means `connect()` found no shared API version.

```python
from grafeno import GrafenoError, NotFoundError

try:
    with Grafeno(url="http://127.0.0.1:7810", token="your-token") as client:
        client.namespace("missing").get_node("unknown")
except NotFoundError as error:
    print(error.code, error.message, error.details)
except GrafenoError as error:
    print(error.status, error.code, str(error))
```

Unknown HTTP statuses use `APIError`, and unknown engine error codes are
preserved. Transport body-read failures, JSON decoding failures, and local
serialization errors retain their native Python exception types.

## Versions and capabilities

The Python package version is `CLIENT_VERSION` (currently 0.1.0), independent
of engine releases. It supports API version `API_VERSIONS == (1,)`.
`connect()` reads `GET /v1/about`, falling back to `/health` for older
engines that do not implement that endpoint. It raises `IncompatibleError`
when the engine advertises no API version supported by this client. Check
`supports(capability)` before offering optional features such as audit to
users of older engines.

## Development

From the repository root:

```bash
python -m pip install -e "python[dev]"
python -m pytest python/tests
python -m ruff check python
python -m mypy python/src/grafeno
```

The integration tests can use a local `grafeno` engine binary. Set
`GRAFENO_BIN` to its path when it is not available on `PATH`. The Python
package is built with hatchling; its runtime dependency is `httpx>=0.27,<1`.
