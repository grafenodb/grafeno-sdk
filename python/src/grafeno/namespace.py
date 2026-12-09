"""Operations scoped to one Grafeno namespace."""

from __future__ import annotations

import array
import base64
import sys
import uuid
from collections.abc import AsyncIterable, AsyncIterator, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from typing import Any, TypeVar
from urllib.parse import quote, urlencode

from .errors import ToolError
from .transaction import AsyncTransaction, Transaction
from .types import (
    UNSET,
    AlgorithmOptions,
    BatchResult,
    BeginOptions,
    CheckReport,
    CompactReport,
    Conflict,
    ConsolidationGroup,
    ConstraintEvent,
    Context,
    ContextInput,
    CreatedId,
    Duplicate,
    Edge,
    EdgeFilter,
    EdgeInput,
    EventPage,
    ExtractReport,
    FuzzyHit,
    Hit,
    ListOptions,
    Match,
    MatchRule,
    MergeOptions,
    MergeRecord,
    MergeReport,
    Model,
    NamespaceStats,
    Neighbor,
    Node,
    NodeInput,
    NodePatch,
    NodeWithText,
    Page,
    Path,
    QueryOptions,
    QueryResult,
    ReadManyInput,
    ReadManyResult,
    RecallInput,
    Recalled,
    RebuildReport,
    ReviewItem,
    SearchHit,
    SearchInput,
    Subgraph,
    SummaryInput,
    ToolInfo,
    ToolResult,
    TransactionInfo,
    VectorSearchOptions,
    WeakMemory,
    Engram,
    EngramCompletion,
    EngramReconsolidated,
    EngramWritten,
    WeakEngrams,
)

__all__ = ["Namespace", "AsyncNamespace"]

T = TypeVar("T", bound=Model)


def _segment(value: str) -> str:
    return quote(value, safe="!'()*")


def _encode_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _query(values: Mapping[str, Any]) -> str:
    pairs = [
        (key, _encode_value(value))
        for key, value in values.items()
        if value is not UNSET and value is not None
    ]
    return "?" + urlencode(pairs) if pairs else ""


#: The UUID namespace of `node_id`: the same key always gives the same id.
NODE_ID_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "grafeno:node-id")


def node_id(key: str) -> str:
    """A stable node id for a key of your own (a chunk's id, a URL, a path).

    The same key always gives the same id (a UUID v5), so writing the same
    record again with `upsert_nodes` replaces it instead of adding another.
    """
    return str(uuid.uuid5(NODE_ID_NAMESPACE, key))


def pack_embedding(embedding: Any) -> str:
    """An embedding as base64 of its little-endian 32-bit floats, which an
    engine with the `vectors.base64` capability takes in place of a list
    of numbers: several times faster to write and to read than JSON numbers.
    Takes a list of numbers or a NumPy array."""
    if hasattr(embedding, "astype") and hasattr(embedding, "tobytes"):
        raw = embedding.astype("<f4").tobytes()
    else:
        floats = array.array("f", embedding)
        if sys.byteorder == "big":
            floats.byteswap()
        raw = floats.tobytes()
    return base64.b64encode(raw).decode("ascii")


def _upsert_ops(
    nodes: Iterable[Model | Mapping[str, Any]], batch_size: int, packed: bool = False,
) -> Iterator[list[dict[str, Any]]]:
    """`upsert_node` operations, `batch_size` at a time; a node given a
    `key` and no `id` gets `node_id(key)`. With `packed`, embeddings go as
    base64 (`pack_embedding`)."""
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1")
    ops: list[dict[str, Any]] = []
    for item in nodes:
        node = _payload(item, {})
        key = node.pop("key", None)
        if node.get("id") is None:
            if key is None:
                raise ValueError("every node needs an id, or a key to derive one from")
            node["id"] = node_id(str(key))
        embedding = node.get("embedding")
        if packed and embedding is not None and not isinstance(embedding, str):
            node["embedding"] = pack_embedding(embedding)
        ops.append({"op": "upsert_node", "node": node})
        if len(ops) == batch_size:
            yield ops
            ops = []
    if ops:
        yield ops


def _payload(value: Model | Mapping[str, Any] | None, kwargs: Mapping[str, Any]) -> dict[str, Any]:
    if value is not None and kwargs:
        raise TypeError("pass either an input object or keyword fields, not both")
    if value is None:
        source: Mapping[str, Any] = kwargs
    elif isinstance(value, Model):
        return value.to_dict()
    elif isinstance(value, Mapping):
        source = value
    else:
        raise TypeError("input must be a Grafeno model or a mapping")
    return {key: item for key, item in source.items() if item is not UNSET}


def _drop(values: Mapping[str, Any]) -> dict[str, Any]:
    """The values that were given."""
    return {key: value for key, value in values.items() if value is not UNSET}


def _model(cls: type[T], data: Any) -> T:
    if not isinstance(data, Mapping):
        raise TypeError(f"expected an object for {cls.__name__}")
    return cls.from_dict(data)


def _models(cls: type[T], data: Any) -> list[T]:
    if not isinstance(data, list):
        raise TypeError(f"expected a list of {cls.__name__}")
    return [_model(cls, item) for item in data]


def _page(cls: type[T], data: Any) -> Page[T]:
    if not isinstance(data, Mapping):
        raise TypeError("expected a page object")
    items = data.get("items", [])
    if not isinstance(items, list):
        raise TypeError("expected page.items to be a list")
    extra = {key: value for key, value in data.items() if key not in {"items", "next"}}
    return Page(items=[_model(cls, item) for item in items], next=data.get("next"), extra=extra)


def _options(value: Model | Mapping[str, Any] | None, kwargs: Mapping[str, Any]) -> dict[str, Any]:
    return _payload(value, kwargs)


def _list_query(options: Mapping[str, Any]) -> str:
    return _query({
        "label": options.get("label", UNSET),
        "after": options.get("after", UNSET),
        "limit": options.get("limit", UNSET),
    })


def _query_parts(options: QueryOptions | Mapping[str, Any] | None) -> tuple[dict[str, str], bool]:
    values = _options(options, {})
    headers: dict[str, str] = {}
    for key, header in (
        ("idempotency_key", "idempotency-key"),
        ("consistency", "x-grafeno-consistency"),
        ("split", "x-grafeno-split"),
    ):
        value = values.get(key, UNSET)
        if value is not UNSET:
            headers[header] = str(value)
    return headers, bool(values.get("trace", False))


class Namespace:
    """Blocking operations on one namespace."""

    def __init__(self, client: Any, name: str) -> None:
        self._client = client
        self.name = name
        self._base = f"/v1/{_segment(name)}"

    def _call(
        self, method: str, path: str, body: Any = UNSET,
        headers: Mapping[str, str] | None = None,
    ) -> Any:
        return self._client.request(method, self._base + path, body, headers)

    def create_node(
        self, input: NodeInput | Mapping[str, Any] | None = None, **fields: Any,
    ) -> CreatedId:
        return _model(CreatedId, self._call("POST", "/nodes", _payload(input, fields)))

    def put_node(
        self, id: str, input: NodeInput | Mapping[str, Any] | None = None, **fields: Any,
    ) -> CreatedId:
        body = _payload(input, fields)
        body.pop("id", None)
        return _model(CreatedId, self._call("PUT", f"/nodes/{_segment(id)}", body))

    def get_node(self, id: str) -> NodeWithText:
        return _model(NodeWithText, self._call("GET", f"/nodes/{_segment(id)}"))

    def read_many(
        self, input: ReadManyInput | Mapping[str, Any] | None = None, **fields: Any,
    ) -> ReadManyResult:
        return _model(ReadManyResult, self._call("POST", "/read-many", _payload(input, fields)))

    def list_nodes(
        self, options: ListOptions | Mapping[str, Any] | None = None, **fields: Any,
    ) -> Page[Node]:
        values = _options(options, fields)
        return _page(Node, self._call("GET", "/nodes" + _list_query(values)))

    def list_edges(
        self, options: ListOptions | Mapping[str, Any] | None = None, **fields: Any,
    ) -> Page[Edge]:
        values = _options(options, fields)
        return _page(Edge, self._call("GET", "/edges" + _list_query(values)))

    def all_nodes(
        self, options: ListOptions | Mapping[str, Any] | None = None, **fields: Any,
    ) -> Iterator[Node]:
        values = _options(options, fields)
        values.pop("after", None)
        after: str | None = None
        while True:
            page = self.list_nodes({**values, "after": after} if after else values)
            yield from page.items
            if not page.next:
                return
            after = page.next

    def stats(self) -> NamespaceStats:
        return _model(NamespaceStats, self._call("GET", "/stats"))

    def contradictions(self, *, limit: int | Any = UNSET) -> list[ConstraintEvent]:
        return _models(
            ConstraintEvent,
            self._call("GET", "/contradictions" + _query({"limit": limit})),
        )

    def compact(self, *, index: str | Any = UNSET) -> CompactReport:
        return _model(
            CompactReport, self._call("POST", "/compact" + _query({"index": index})),
        )

    def tools(self) -> list[ToolInfo]:
        data = self._call("GET", "/tools")
        return _models(ToolInfo, data.get("tools", []) if isinstance(data, Mapping) else data)

    def call_tool(self, name: str, args: Mapping[str, Any] | None = None) -> ToolResult[Any]:
        return _model(ToolResult, self._call("POST", f"/tools/{_segment(name)}", dict(args or {})))

    def tool(self, name: str, args: Mapping[str, Any] | None = None) -> Any:
        result = self.call_tool(name, args)
        text = "\n".join(part.text for part in result.content)
        if result.is_error:
            raise ToolError(text, {"tool": name})
        return text if result.structured_content is UNSET else result.structured_content

    def check(self) -> CheckReport:
        return _model(CheckReport, self._call("GET", "/check"))

    def rebuild(self) -> RebuildReport:
        return _model(RebuildReport, self._call("POST", "/rebuild"))

    def patch_node(
        self, id: str, patch: NodePatch | Mapping[str, Any] | None = None, **fields: Any,
    ) -> NodeWithText:
        return _model(
            NodeWithText,
            self._call("PATCH", f"/nodes/{_segment(id)}", _payload(patch, fields)),
        )

    def delete_node(self, id: str) -> None:
        self._call("DELETE", f"/nodes/{_segment(id)}")

    def neighbors(
        self, id: str, *, direction: Any = UNSET, labels: Sequence[str] | Any = UNSET,
        valid_at: Any = UNSET, known_at: Any = UNSET,
    ) -> list[Neighbor]:
        label = ",".join(labels) if labels is not UNSET and labels else UNSET
        suffix = _query({
            "direction": direction, "label": label, "valid_at": valid_at, "known_at": known_at,
        })
        return _models(Neighbor, self._call("GET", f"/nodes/{_segment(id)}/neighbors{suffix}"))

    def create_edge(
        self, input: EdgeInput | Mapping[str, Any] | None = None, **fields: Any,
    ) -> dict[str, Any]:
        data = self._call("POST", "/edges", _payload(input, fields))
        return dict(data)

    def get_edge(self, id: str) -> Edge:
        return _model(Edge, self._call("GET", f"/edges/{_segment(id)}"))

    def delete_edge(self, id: str) -> None:
        self._call("DELETE", f"/edges/{_segment(id)}")

    def invalidate_edge(self, id: str, at: int | str) -> Edge:
        return _model(
            Edge, self._call("POST", f"/edges/{_segment(id)}/invalidate", {"at": at}),
        )

    def retract_edge(self, id: str) -> Edge:
        return _model(Edge, self._call("POST", f"/edges/{_segment(id)}/retract"))

    def k_hop(
        self, start: str, *, depth: Any = UNSET, direction: Any = UNSET,
        filter: EdgeFilter | Mapping[str, Any] | Any = UNSET,
    ) -> list[dict[str, Any]]:
        body = {"start": start, "depth": depth, "direction": direction, "filter": filter}
        data = self._call("POST", "/k-hop", body)
        return [dict(item) for item in data]

    def path(
        self, from_: str, to: str, *, max_depth: Any = UNSET, direction: Any = UNSET,
        filter: EdgeFilter | Mapping[str, Any] | Any = UNSET,
    ) -> Path | None:
        data = self._call("POST", "/path", {
            "from": from_, "to": to, "max_depth": max_depth,
            "direction": direction, "filter": filter,
        })
        value = data.get("path")
        return None if value is None else _model(Path, value)

    def subgraph(
        self, seeds: Sequence[str], *, depth: Any = UNSET, direction: Any = UNSET,
        filter: EdgeFilter | Mapping[str, Any] | Any = UNSET,
    ) -> Subgraph:
        return _model(Subgraph, self._call("POST", "/subgraph", {
            "seeds": list(seeds), "depth": depth, "direction": direction, "filter": filter,
        }))

    def neighborhoods(
        self, seeds: Sequence[str], *, direction: Any = UNSET,
        filter: EdgeFilter | Mapping[str, Any] | Any = UNSET,
    ) -> list[Subgraph]:
        return _models(Subgraph, self._call("POST", "/neighborhoods", {
            "seeds": list(seeds), "direction": direction, "filter": filter,
        }))

    def search_text(
        self, query: str, limit: int = 10, *, index: Any = UNSET, fragments: Any = UNSET,
    ) -> list[Hit]:
        return _models(Hit, self._call("POST", "/search/text", {
            "query": query, "limit": limit, "index": index, "fragments": fragments,
        }))

    def search(
        self, input: SearchInput | Mapping[str, Any] | None = None, **fields: Any,
    ) -> list[SearchHit]:
        return _models(SearchHit, self._call("POST", "/search", _payload(input, fields)))

    def search_vector(
        self, embedding: Sequence[float], limit: int = 10, *, ef: Any = UNSET,
        index: Any = UNSET, filter: Any = UNSET,
    ) -> list[Hit]:
        return _models(Hit, self._call("POST", "/search/vector", {
            "embedding": list(embedding), "limit": limit, "ef": ef,
            "index": index, "filter": filter,
        }))

    def search_vectors(
        self, embeddings: Sequence[Sequence[float]],
        options: VectorSearchOptions | Mapping[str, Any] | None = None, **fields: Any,
    ) -> list[list[Hit]]:
        body = {"embeddings": [list(item) for item in embeddings], **_options(options, fields)}
        data = self._call("POST", "/search/vector", body)
        return [[_model(Hit, hit) for hit in group] for group in data]

    def similar(
        self, node: str, options: VectorSearchOptions | Mapping[str, Any] | None = None,
        **fields: Any,
    ) -> list[Hit]:
        return _models(
            Hit, self._call("POST", "/similar", {"node": node, **_options(options, fields)}),
        )

    def recall(
        self, input: RecallInput | Mapping[str, Any] | None = None, **fields: Any,
    ) -> list[Recalled]:
        return _models(Recalled, self._call("POST", "/recall", _payload(input, fields)))

    def context(
        self, input: ContextInput | Mapping[str, Any] | None = None, **fields: Any,
    ) -> Context:
        return _model(Context, self._call("POST", "/context", _payload(input, fields)))

    def query(
        self, query: str, params: Mapping[str, Any] | None = None,
        options: QueryOptions | Mapping[str, Any] | None = None, *,
        idempotency_key: Any = UNSET, consistency: Any = UNSET,
        split: Any = UNSET, trace: Any = UNSET,
    ) -> QueryResult:
        direct = {
            "idempotency_key": idempotency_key, "consistency": consistency,
            "split": split, "trace": trace,
        }
        if options is not None and any(value is not UNSET for value in direct.values()):
            raise TypeError("pass either options or query option keywords, not both")
        selected: QueryOptions | Mapping[str, Any] | None = (
            {key: value for key, value in direct.items() if value is not UNSET}
            if options is None else options
        )
        headers, traced = _query_parts(selected)
        body: dict[str, Any] = {"query": query, "params": dict(params or {})}
        if traced:
            body["trace"] = True
        return _model(QueryResult, self._call("POST", "/query", body, headers))

    def algorithm(
        self, name: str, options: AlgorithmOptions | Mapping[str, Any] | None = None,
        **fields: Any,
    ) -> QueryResult:
        return _model(
            QueryResult,
            self._call("POST", f"/algo/{_segment(name)}", _options(options, fields)),
        )

    def events(self, name: str, *, since: Any = UNSET, limit: Any = UNSET) -> EventPage:
        return _model(
            EventPage,
            self._call("GET", f"/events/{_segment(name)}" + _query({"since": since, "limit": limit})),
        )

    def batch(self, ops: Sequence[Model | Mapping[str, Any]]) -> BatchResult:
        return _model(BatchResult, self._call("POST", "/batch", {"ops": list(ops)}))

    def upsert_nodes(
        self, nodes: Iterable[Model | Mapping[str, Any]], *, batch_size: int = 1000,
    ) -> int:
        """Writes many nodes, each replacing the node with its id, in atomic
        batches of `batch_size`; returns how many were written.

        Each node is `{id, labels, props, text, embedding}`; one with a `key`
        and no `id` gets `node_id(key)`, so loading the same chunks again
        replaces them. A batch that fails writes none of its nodes, and the
        batches before it stay written. Embeddings go as base64 when the
        engine takes them (`vectors.base64`), as numbers otherwise.
        """
        if self._client.engine is None:
            self._client.about()
        packed = self._client.supports("vectors.base64")
        written = 0
        for ops in _upsert_ops(nodes, batch_size, packed):
            self.batch(ops)
            written += len(ops)
        return written

    def begin(
        self, options: BeginOptions | Mapping[str, Any] | None = None, *,
        read_only: Any = UNSET, timeout_secs: Any = UNSET,
    ) -> Transaction:
        if options is not None and (read_only is not UNSET or timeout_secs is not UNSET):
            raise TypeError("pass either options or transaction option keywords, not both")
        values = _options(options, {}) if options is not None else {
            "read_only": False if read_only is UNSET else read_only,
            "timeout_secs": timeout_secs,
        }
        values.setdefault("read_only", False)
        info = _model(TransactionInfo, self._call("POST", "/transactions", values))
        return Transaction(self._client, self._base, info)

    def transaction(
        self, options: BeginOptions | Mapping[str, Any] | None = None, *,
        read_only: Any = UNSET, timeout_secs: Any = UNSET,
    ) -> Transaction:
        return self.begin(
            options, read_only=read_only, timeout_secs=timeout_secs,
        )

    def resolve(self, name: str, label: Any = UNSET) -> list[Node]:
        return _models(Node, self._call("GET", "/resolve" + _query({"name": name, "label": label})))

    def duplicates(self, **options: Any) -> list[Duplicate]:
        return _models(Duplicate, self._call("GET", "/duplicates" + _query(options)))

    def merge(
        self, keep: str, merge: str,
        options: MergeOptions | Mapping[str, Any] | None = None, **fields: Any,
    ) -> MergeReport:
        return _model(MergeReport, self._call(
            "POST", "/merge", {"keep": keep, "merge": merge, **_options(options, fields)},
        ))

    def merge_conflicts(
        self, keep: str, merge: str,
        options: MergeOptions | Mapping[str, Any] | None = None, **fields: Any,
    ) -> list[Conflict]:
        data = self._call("POST", "/merge", {
            "keep": keep, "merge": merge, **_options(options, fields), "dry_run": True,
        })
        return _models(Conflict, data.get("conflicts", []))

    def merges(self, *, node: Any = UNSET, limit: Any = UNSET) -> list[MergeRecord]:
        return _models(MergeRecord, self._call(
            "GET", "/merges" + _query({"node": node, "limit": limit}),
        ))

    def undo_merge(self, id: str, force: bool = False) -> MergeRecord:
        return _model(MergeRecord, self._call(
            "POST", f"/merges/{_segment(id)}/undo", {"force": force},
        ))

    def fuzzy(
        self, label: str, key: str, text: str, *, limit: Any = UNSET, measure: Any = UNSET,
    ) -> list[FuzzyHit]:
        return _models(FuzzyHit, self._call("GET", "/fuzzy" + _query({
            "label": label, "key": key, "q": text, "limit": limit, "measure": measure,
        })))

    def match_rules(self) -> list[MatchRule]:
        return _models(MatchRule, self._call("GET", "/match-rules"))

    def set_match_rule(self, rule: MatchRule | Mapping[str, Any]) -> MatchRule:
        body = rule.to_dict() if isinstance(rule, Model) else dict(rule)
        label = str(body.pop("label"))
        return _model(
            MatchRule, self._call("PUT", f"/match-rules/{_segment(label)}", body),
        )

    def delete_match_rule(self, label: str) -> None:
        self._call("DELETE", f"/match-rules/{_segment(label)}")

    def match(
        self, label: str, props: Mapping[str, Any], **options: Any,
    ) -> list[Match]:
        return _models(Match, self._call(
            "POST", "/match", {"label": label, "props": dict(props), **options},
        ))

    def match_pairs(self, label: str, limit: Any = UNSET) -> list[dict[str, Any]]:
        data = self._call("GET", "/matches" + _query({"label": label, "limit": limit}))
        return [dict(item) for item in data]

    def extract(self, **options: Any) -> ExtractReport:
        return _model(ExtractReport, self._call("POST", "/extract", options))

    def review_queue(self, limit: Any = UNSET) -> list[ReviewItem]:
        return _models(
            ReviewItem, self._call("GET", "/review" + _query({"limit": limit})),
        )

    def resolve_review(self, key: str, resolution: Mapping[str, Any]) -> dict[str, Any]:
        return dict(self._call("POST", f"/review/{_segment(key)}", dict(resolution)))

    def add_mentions(
        self, id: str, mentions: Sequence[Mapping[str, Any]], default_label: Any = UNSET,
    ) -> ExtractReport:
        return _model(ExtractReport, self._call(
            "POST", f"/nodes/{_segment(id)}/mentions",
            {"mentions": list(mentions), "default_label": default_label},
        ))

    def touch(
        self, ids: Sequence[str], *, together: Any = UNSET, task: Any = UNSET,
    ) -> None:
        """An access to each node; with ``together`` a use toward engrams, with
        ``task`` toward that task's experience (engine 0.10.0)."""
        self._call("POST", "/touch", _drop({"ids": list(ids), "together": together, "task": task}))

    def engrams(self, node: str) -> list[Engram]:
        """A node's engrams, strongest first."""
        return _models(Engram, self._call("GET", "/engrams" + _query({"node": node})))

    def create_engram(
        self, members: Sequence[str], *, reason: Any = UNSET, strength: Any = UNSET,
    ) -> EngramWritten:
        return _model(EngramWritten, self._call("POST", "/engrams", _drop(
            {"members": list(members), "reason": reason, "strength": strength},
        )))

    def complete_engrams(
        self, nodes: Sequence[str], *, min_strength: Any = UNSET, limit: Any = UNSET,
    ) -> list[EngramCompletion]:
        return _models(EngramCompletion, self._call("POST", "/engrams/complete", _drop(
            {"nodes": list(nodes), "min_strength": min_strength, "limit": limit},
        )))

    def weak_engrams(self, *, threshold: Any = UNSET, limit: Any = UNSET) -> WeakEngrams:
        return _model(WeakEngrams, self._call(
            "GET", "/engrams/weak" + _query({"threshold": threshold, "limit": limit}),
        ))

    def reconsolidate_engrams(self, *, limit: Any = UNSET) -> list[EngramReconsolidated]:
        data = self._call("POST", "/engrams/reconsolidate" + _query({"limit": limit}))
        return _models(EngramReconsolidated, data["reconsolidated"])

    def create_experience(
        self, task: str, *, members: Sequence[str] | Any = UNSET, checkpoint: Any = UNSET,
    ) -> EngramWritten:
        """A task finished and checked: what was touched with its ``task`` and
        ``members`` become an experience engram."""
        listed = list(members) if members is not UNSET else UNSET
        return _model(EngramWritten, self._call("POST", "/experiences", _drop(
            {"task": task, "members": listed, "checkpoint": checkpoint},
        )))

    def dissolve_engram(self, id: str) -> None:
        self._call("DELETE", f"/engrams/{_segment(id)}")

    def weak(self, **options: Any) -> list[WeakMemory]:
        return _models(WeakMemory, self._call("GET", "/weak" + _query(options)))

    def archive(self, ids: Sequence[str]) -> int:
        data = self._call("POST", "/archive", {"ids": list(ids)})
        return int(data["archived"])

    def consolidation(
        self, *, older_than_days: Any = UNSET, min_size: Any = UNSET,
        limit: Any = UNSET, labels: Sequence[str] | Any = UNSET,
    ) -> list[ConsolidationGroup]:
        joined = ",".join(labels) if labels is not UNSET else UNSET
        return _models(ConsolidationGroup, self._call(
            "GET", "/consolidation" + _query({
                "older_than_days": older_than_days, "min_size": min_size,
                "limit": limit, "labels": joined,
            }),
        ))

    def summarize(
        self, input: SummaryInput | Mapping[str, Any] | None = None, **fields: Any,
    ) -> dict[str, Any]:
        return dict(self._call("POST", "/summaries", _payload(input, fields)))


class _AsyncTransactionContext(AbstractAsyncContextManager[AsyncTransaction]):
    def __init__(
        self, namespace: AsyncNamespace,
        options: BeginOptions | Mapping[str, Any] | None,
        read_only: Any, timeout_secs: Any,
    ) -> None:
        self._namespace = namespace
        self._options = options
        self._read_only = read_only
        self._timeout_secs = timeout_secs
        self._transaction: AsyncTransaction | None = None

    async def __aenter__(self) -> AsyncTransaction:
        self._transaction = await self._namespace.begin(
            self._options, read_only=self._read_only, timeout_secs=self._timeout_secs,
        )
        return self._transaction

    async def __aexit__(self, exc_type: Any, exc: Any, traceback: Any) -> bool:
        if self._transaction is None:
            return False
        return await self._transaction.__aexit__(exc_type, exc, traceback)


class AsyncNamespace:
    """Awaitable operations on one namespace."""

    def __init__(self, client: Any, name: str) -> None:
        self._client = client
        self.name = name
        self._base = f"/v1/{_segment(name)}"

    async def _call(
        self, method: str, path: str, body: Any = UNSET,
        headers: Mapping[str, str] | None = None,
    ) -> Any:
        return await self._client.request(method, self._base + path, body, headers)

    async def create_node(self, input: Any = None, **fields: Any) -> CreatedId:
        return _model(CreatedId, await self._call("POST", "/nodes", _payload(input, fields)))

    async def put_node(self, id: str, input: Any = None, **fields: Any) -> CreatedId:
        body = _payload(input, fields)
        body.pop("id", None)
        return _model(CreatedId, await self._call("PUT", f"/nodes/{_segment(id)}", body))

    async def get_node(self, id: str) -> NodeWithText:
        return _model(NodeWithText, await self._call("GET", f"/nodes/{_segment(id)}"))

    async def read_many(self, input: Any = None, **fields: Any) -> ReadManyResult:
        return _model(ReadManyResult, await self._call("POST", "/read-many", _payload(input, fields)))

    async def list_nodes(self, options: Any = None, **fields: Any) -> Page[Node]:
        values = _options(options, fields)
        return _page(Node, await self._call("GET", "/nodes" + _list_query(values)))

    async def list_edges(self, options: Any = None, **fields: Any) -> Page[Edge]:
        values = _options(options, fields)
        return _page(Edge, await self._call("GET", "/edges" + _list_query(values)))

    async def all_nodes(self, options: Any = None, **fields: Any) -> AsyncIterator[Node]:
        values = _options(options, fields)
        values.pop("after", None)
        after: str | None = None
        while True:
            page = await self.list_nodes({**values, "after": after} if after else values)
            for item in page.items:
                yield item
            if not page.next:
                return
            after = page.next

    async def stats(self) -> NamespaceStats:
        return _model(NamespaceStats, await self._call("GET", "/stats"))

    async def contradictions(self, *, limit: Any = UNSET) -> list[ConstraintEvent]:
        return _models(ConstraintEvent, await self._call(
            "GET", "/contradictions" + _query({"limit": limit}),
        ))

    async def compact(self, *, index: Any = UNSET) -> CompactReport:
        return _model(CompactReport, await self._call(
            "POST", "/compact" + _query({"index": index}),
        ))

    async def tools(self) -> list[ToolInfo]:
        data = await self._call("GET", "/tools")
        return _models(ToolInfo, data.get("tools", []) if isinstance(data, Mapping) else data)

    async def call_tool(self, name: str, args: Mapping[str, Any] | None = None) -> ToolResult[Any]:
        return _model(ToolResult, await self._call(
            "POST", f"/tools/{_segment(name)}", dict(args or {}),
        ))

    async def tool(self, name: str, args: Mapping[str, Any] | None = None) -> Any:
        result = await self.call_tool(name, args)
        text = "\n".join(part.text for part in result.content)
        if result.is_error:
            raise ToolError(text, {"tool": name})
        return text if result.structured_content is UNSET else result.structured_content

    async def check(self) -> CheckReport:
        return _model(CheckReport, await self._call("GET", "/check"))

    async def rebuild(self) -> RebuildReport:
        return _model(RebuildReport, await self._call("POST", "/rebuild"))

    async def patch_node(self, id: str, patch: Any = None, **fields: Any) -> NodeWithText:
        return _model(NodeWithText, await self._call(
            "PATCH", f"/nodes/{_segment(id)}", _payload(patch, fields),
        ))

    async def delete_node(self, id: str) -> None:
        await self._call("DELETE", f"/nodes/{_segment(id)}")

    async def neighbors(
        self, id: str, *, direction: Any = UNSET, labels: Any = UNSET,
        valid_at: Any = UNSET, known_at: Any = UNSET,
    ) -> list[Neighbor]:
        label = ",".join(labels) if labels is not UNSET and labels else UNSET
        suffix = _query({
            "direction": direction, "label": label, "valid_at": valid_at, "known_at": known_at,
        })
        return _models(Neighbor, await self._call(
            "GET", f"/nodes/{_segment(id)}/neighbors{suffix}",
        ))

    async def create_edge(self, input: Any = None, **fields: Any) -> dict[str, Any]:
        return dict(await self._call("POST", "/edges", _payload(input, fields)))

    async def get_edge(self, id: str) -> Edge:
        return _model(Edge, await self._call("GET", f"/edges/{_segment(id)}"))

    async def delete_edge(self, id: str) -> None:
        await self._call("DELETE", f"/edges/{_segment(id)}")

    async def invalidate_edge(self, id: str, at: int | str) -> Edge:
        return _model(Edge, await self._call(
            "POST", f"/edges/{_segment(id)}/invalidate", {"at": at},
        ))

    async def retract_edge(self, id: str) -> Edge:
        return _model(Edge, await self._call("POST", f"/edges/{_segment(id)}/retract"))

    async def k_hop(self, start: str, **options: Any) -> list[dict[str, Any]]:
        data = await self._call("POST", "/k-hop", {"start": start, **options})
        return [dict(item) for item in data]

    async def path(self, from_: str, to: str, **options: Any) -> Path | None:
        data = await self._call("POST", "/path", {"from": from_, "to": to, **options})
        value = data.get("path")
        return None if value is None else _model(Path, value)

    async def subgraph(self, seeds: Sequence[str], **options: Any) -> Subgraph:
        return _model(Subgraph, await self._call(
            "POST", "/subgraph", {"seeds": list(seeds), **options},
        ))

    async def neighborhoods(self, seeds: Sequence[str], **options: Any) -> list[Subgraph]:
        return _models(Subgraph, await self._call(
            "POST", "/neighborhoods", {"seeds": list(seeds), **options},
        ))

    async def search_text(
        self, query: str, limit: int = 10, *, index: Any = UNSET, fragments: Any = UNSET,
    ) -> list[Hit]:
        return _models(Hit, await self._call("POST", "/search/text", {
            "query": query, "limit": limit, "index": index, "fragments": fragments,
        }))

    async def search(self, input: Any = None, **fields: Any) -> list[SearchHit]:
        return _models(SearchHit, await self._call(
            "POST", "/search", _payload(input, fields),
        ))

    async def search_vector(
        self, embedding: Sequence[float], limit: int = 10, **options: Any,
    ) -> list[Hit]:
        return _models(Hit, await self._call(
            "POST", "/search/vector",
            {"embedding": list(embedding), "limit": limit, **options},
        ))

    async def search_vectors(
        self, embeddings: Sequence[Sequence[float]], options: Any = None, **fields: Any,
    ) -> list[list[Hit]]:
        data = await self._call("POST", "/search/vector", {
            "embeddings": [list(item) for item in embeddings], **_options(options, fields),
        })
        return [[_model(Hit, hit) for hit in group] for group in data]

    async def similar(self, node: str, options: Any = None, **fields: Any) -> list[Hit]:
        return _models(Hit, await self._call(
            "POST", "/similar", {"node": node, **_options(options, fields)},
        ))

    async def recall(self, input: Any = None, **fields: Any) -> list[Recalled]:
        return _models(Recalled, await self._call(
            "POST", "/recall", _payload(input, fields),
        ))

    async def context(self, input: Any = None, **fields: Any) -> Context:
        return _model(Context, await self._call(
            "POST", "/context", _payload(input, fields),
        ))

    async def query(
        self, query: str, params: Mapping[str, Any] | None = None,
        options: QueryOptions | Mapping[str, Any] | None = None, **direct: Any,
    ) -> QueryResult:
        if options is not None and direct:
            raise TypeError("pass either options or query option keywords, not both")
        selected = direct if options is None else options
        headers, traced = _query_parts(selected)
        body: dict[str, Any] = {"query": query, "params": dict(params or {})}
        if traced:
            body["trace"] = True
        return _model(QueryResult, await self._call("POST", "/query", body, headers))

    async def algorithm(self, name: str, options: Any = None, **fields: Any) -> QueryResult:
        return _model(QueryResult, await self._call(
            "POST", f"/algo/{_segment(name)}", _options(options, fields),
        ))

    async def events(self, name: str, **options: Any) -> EventPage:
        return _model(EventPage, await self._call(
            "GET", f"/events/{_segment(name)}" + _query(options),
        ))

    async def batch(self, ops: Sequence[Model | Mapping[str, Any]]) -> BatchResult:
        return _model(BatchResult, await self._call("POST", "/batch", {"ops": list(ops)}))

    async def upsert_nodes(
        self,
        nodes: Iterable[Model | Mapping[str, Any]] | AsyncIterable[Model | Mapping[str, Any]],
        *,
        batch_size: int = 1000,
    ) -> int:
        """`Namespace.upsert_nodes`, awaited; `nodes` may be an async iterable."""
        if isinstance(nodes, AsyncIterable):
            gathered = [item async for item in nodes]
        else:
            gathered = list(nodes)
        if self._client.engine is None:
            await self._client.about()
        packed = self._client.supports("vectors.base64")
        written = 0
        for ops in _upsert_ops(gathered, batch_size, packed):
            await self.batch(ops)
            written += len(ops)
        return written

    async def begin(
        self, options: BeginOptions | Mapping[str, Any] | None = None, *,
        read_only: Any = UNSET, timeout_secs: Any = UNSET,
    ) -> AsyncTransaction:
        if options is not None and (read_only is not UNSET or timeout_secs is not UNSET):
            raise TypeError("pass either options or transaction option keywords, not both")
        values = _options(options, {}) if options is not None else {
            "read_only": False if read_only is UNSET else read_only,
            "timeout_secs": timeout_secs,
        }
        values.setdefault("read_only", False)
        info = _model(TransactionInfo, await self._call("POST", "/transactions", values))
        return AsyncTransaction(self._client, self._base, info)

    def transaction(
        self, options: BeginOptions | Mapping[str, Any] | None = None, *,
        read_only: Any = UNSET, timeout_secs: Any = UNSET,
    ) -> AbstractAsyncContextManager[AsyncTransaction]:
        return _AsyncTransactionContext(self, options, read_only, timeout_secs)

    async def resolve(self, name: str, label: Any = UNSET) -> list[Node]:
        return _models(Node, await self._call(
            "GET", "/resolve" + _query({"name": name, "label": label}),
        ))

    async def duplicates(self, **options: Any) -> list[Duplicate]:
        return _models(Duplicate, await self._call(
            "GET", "/duplicates" + _query(options),
        ))

    async def merge(
        self, keep: str, merge: str, options: Any = None, **fields: Any,
    ) -> MergeReport:
        return _model(MergeReport, await self._call(
            "POST", "/merge", {"keep": keep, "merge": merge, **_options(options, fields)},
        ))

    async def merge_conflicts(
        self, keep: str, merge: str, options: Any = None, **fields: Any,
    ) -> list[Conflict]:
        data = await self._call("POST", "/merge", {
            "keep": keep, "merge": merge, **_options(options, fields), "dry_run": True,
        })
        return _models(Conflict, data.get("conflicts", []))

    async def merges(self, **options: Any) -> list[MergeRecord]:
        return _models(MergeRecord, await self._call(
            "GET", "/merges" + _query(options),
        ))

    async def undo_merge(self, id: str, force: bool = False) -> MergeRecord:
        return _model(MergeRecord, await self._call(
            "POST", f"/merges/{_segment(id)}/undo", {"force": force},
        ))

    async def fuzzy(
        self, label: str, key: str, text: str, **options: Any,
    ) -> list[FuzzyHit]:
        return _models(FuzzyHit, await self._call(
            "GET", "/fuzzy" + _query({"label": label, "key": key, "q": text, **options}),
        ))

    async def match_rules(self) -> list[MatchRule]:
        return _models(MatchRule, await self._call("GET", "/match-rules"))

    async def set_match_rule(self, rule: MatchRule | Mapping[str, Any]) -> MatchRule:
        body = rule.to_dict() if isinstance(rule, Model) else dict(rule)
        label = str(body.pop("label"))
        return _model(MatchRule, await self._call(
            "PUT", f"/match-rules/{_segment(label)}", body,
        ))

    async def delete_match_rule(self, label: str) -> None:
        await self._call("DELETE", f"/match-rules/{_segment(label)}")

    async def match(self, label: str, props: Mapping[str, Any], **options: Any) -> list[Match]:
        return _models(Match, await self._call(
            "POST", "/match", {"label": label, "props": dict(props), **options},
        ))

    async def match_pairs(self, label: str, limit: Any = UNSET) -> list[dict[str, Any]]:
        data = await self._call("GET", "/matches" + _query({"label": label, "limit": limit}))
        return [dict(item) for item in data]

    async def extract(self, **options: Any) -> ExtractReport:
        return _model(ExtractReport, await self._call("POST", "/extract", options))

    async def review_queue(self, limit: Any = UNSET) -> list[ReviewItem]:
        return _models(ReviewItem, await self._call(
            "GET", "/review" + _query({"limit": limit}),
        ))

    async def resolve_review(
        self, key: str, resolution: Mapping[str, Any],
    ) -> dict[str, Any]:
        return dict(await self._call("POST", f"/review/{_segment(key)}", dict(resolution)))

    async def add_mentions(
        self, id: str, mentions: Sequence[Mapping[str, Any]], default_label: Any = UNSET,
    ) -> ExtractReport:
        return _model(ExtractReport, await self._call(
            "POST", f"/nodes/{_segment(id)}/mentions",
            {"mentions": list(mentions), "default_label": default_label},
        ))

    async def touch(
        self, ids: Sequence[str], *, together: Any = UNSET, task: Any = UNSET,
    ) -> None:
        """An access to each node; with ``together`` a use toward engrams, with
        ``task`` toward that task's experience (engine 0.10.0)."""
        await self._call("POST", "/touch", _drop({"ids": list(ids), "together": together, "task": task}))

    async def engrams(self, node: str) -> list[Engram]:
        """A node's engrams, strongest first."""
        return _models(Engram, await self._call("GET", "/engrams" + _query({"node": node})))

    async def create_engram(
        self, members: Sequence[str], *, reason: Any = UNSET, strength: Any = UNSET,
    ) -> EngramWritten:
        return _model(EngramWritten, await self._call("POST", "/engrams", _drop(
            {"members": list(members), "reason": reason, "strength": strength},
        )))

    async def complete_engrams(
        self, nodes: Sequence[str], *, min_strength: Any = UNSET, limit: Any = UNSET,
    ) -> list[EngramCompletion]:
        return _models(EngramCompletion, await self._call("POST", "/engrams/complete", _drop(
            {"nodes": list(nodes), "min_strength": min_strength, "limit": limit},
        )))

    async def weak_engrams(self, *, threshold: Any = UNSET, limit: Any = UNSET) -> WeakEngrams:
        return _model(WeakEngrams, await self._call(
            "GET", "/engrams/weak" + _query({"threshold": threshold, "limit": limit}),
        ))

    async def reconsolidate_engrams(self, *, limit: Any = UNSET) -> list[EngramReconsolidated]:
        data = await self._call("POST", "/engrams/reconsolidate" + _query({"limit": limit}))
        return _models(EngramReconsolidated, data["reconsolidated"])

    async def create_experience(
        self, task: str, *, members: Sequence[str] | Any = UNSET, checkpoint: Any = UNSET,
    ) -> EngramWritten:
        """A task finished and checked: what was touched with its ``task`` and
        ``members`` become an experience engram."""
        listed = list(members) if members is not UNSET else UNSET
        return _model(EngramWritten, await self._call("POST", "/experiences", _drop(
            {"task": task, "members": listed, "checkpoint": checkpoint},
        )))

    async def dissolve_engram(self, id: str) -> None:
        await self._call("DELETE", f"/engrams/{_segment(id)}")

    async def weak(self, **options: Any) -> list[WeakMemory]:
        return _models(WeakMemory, await self._call("GET", "/weak" + _query(options)))

    async def archive(self, ids: Sequence[str]) -> int:
        data = await self._call("POST", "/archive", {"ids": list(ids)})
        return int(data["archived"])

    async def consolidation(
        self, *, older_than_days: Any = UNSET, min_size: Any = UNSET,
        limit: Any = UNSET, labels: Any = UNSET,
    ) -> list[ConsolidationGroup]:
        joined = ",".join(labels) if labels is not UNSET else UNSET
        return _models(ConsolidationGroup, await self._call(
            "GET", "/consolidation" + _query({
                "older_than_days": older_than_days, "min_size": min_size,
                "limit": limit, "labels": joined,
            }),
        ))

    async def summarize(self, input: Any = None, **fields: Any) -> dict[str, Any]:
        return dict(await self._call("POST", "/summaries", _payload(input, fields)))
