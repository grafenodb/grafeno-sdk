"""Data models of the Grafeno client (stdlib dataclasses).

Conventions (see docs/DESIGN.md 2.4):

* Wire names are kept. ``from_`` is ``from`` on the wire; ``input_schema``,
  ``structured_content`` and ``is_error`` are MCP's camelCase names.
* ``UNSET`` marks an optional field that is absent. It is omitted when
  serializing; ``None`` stays JSON null.
* Unknown response keys are kept in ``extra``. Known fields win over ``extra``.
* An unrecognized tagged-union variant stays a raw mapping.
"""

from __future__ import annotations

import dataclasses
import types as _types
import typing
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cache
from typing import (
    Any,
    ClassVar,
    Generic,
    Literal,
    Self,
    TypeAlias,
    TypeVar,
    Union,
)

T = TypeVar("T")


# ---------------------------------------------------------------- UNSET


class _Unset:
    """Type of the ``UNSET`` sentinel."""

    _instance: ClassVar[_Unset | None] = None

    def __new__(cls) -> _Unset:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self) -> str:
        return "UNSET"

    def __bool__(self) -> bool:
        return False

    def __copy__(self) -> _Unset:
        return self

    def __deepcopy__(self, memo: dict[int, Any]) -> _Unset:
        return self


UNSET: Any = _Unset()
"""Sentinel for an optional field that is absent (not the same as ``None``)."""

# ---------------------------------------------------------------- scalars

Id: TypeAlias = str
TimeInput: TypeAlias = int | str
Props: TypeAlias = dict[str, Any]
Direction: TypeAlias = Literal["out", "in", "both"]
Role: TypeAlias = Literal["read", "write", "admin"]
SearchMode: TypeAlias = Literal["text", "vector", "hybrid"]
Consistency: TypeAlias = Literal["local", "bounded", "linearizable"]
InterchangeFormat: TypeAlias = Literal["graphml", "nodes.csv", "edges.csv"]

_ALIASES: dict[str, str] = {
    "from_": "from",
    "input_schema": "inputSchema",
    "structured_content": "structuredContent",
    "is_error": "isError",
    "where_": "where",
    "in_": "in",
}
_REVERSE_ALIASES = {v: k for k, v in _ALIASES.items()}


def _wire(name: str) -> str:
    return _ALIASES.get(name, name)


# ---------------------------------------------------------------- codec


@cache
def _hints(cls: type) -> dict[str, Any]:
    return typing.get_type_hints(cls, globalns=globals())


def _variant_matches(cls: type, data: Mapping[str, Any]) -> bool:
    tag = getattr(cls, "_tag", None)
    if tag is None:
        return False
    return data.get(tag, _Unset) in getattr(cls, "_tags", ())


def _decode(tp: Any, value: Any) -> Any:
    if value is None or tp is Any:
        return value
    origin = typing.get_origin(tp)
    args = typing.get_args(tp)
    if origin is Union or origin is _types.UnionType:
        models = [
            a for a in args if isinstance(a, type) and issubclass(a, Model)
        ]
        if isinstance(value, Mapping) and models:
            tagged = [m for m in models if m._tag]
            for m in tagged:
                if _variant_matches(m, value):
                    return m.from_dict(value)
            if tagged:
                return dict(value)  # unknown variant: keep raw
            return models[0].from_dict(value)
        for a in args:
            if typing.get_origin(a) in (list, dict) and isinstance(
                value, (list, dict)
            ):
                return _decode(a, value)
        return value
    if isinstance(tp, type) and issubclass(tp, Model):
        return tp.from_dict(value) if isinstance(value, Mapping) else value
    if origin is list and isinstance(value, list):
        return [_decode(args[0], v) for v in value] if args else list(value)
    if origin is dict and isinstance(value, Mapping):
        return {k: _decode(args[1], v) for k, v in value.items()} if args else dict(value)
    return value


def _encode(value: Any) -> Any:
    if isinstance(value, Model):
        return value.to_dict()
    if isinstance(value, Mapping):
        return {k: _encode(v) for k, v in value.items() if v is not UNSET}
    if isinstance(value, (list, tuple)):
        return [_encode(v) for v in value if v is not UNSET]
    return value


@dataclass(kw_only=True)
class Model:
    """Base of the records: conversion to and from wire dictionaries."""

    extra: dict[str, Any] = field(default_factory=dict, repr=False)

    _tag: ClassVar[str | None] = None
    _tags: ClassVar[tuple[str, ...]] = ()

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        hints = _hints(cls)  # type: ignore[arg-type]
        kwargs: dict[str, Any] = {}
        known: set[str] = set()
        for f in dataclasses.fields(cls):
            if f.name == "extra":
                continue
            wire = _wire(f.name)
            known.add(wire)
            if wire in data:
                kwargs[f.name] = _decode(hints[f.name], data[wire])
            else:
                kwargs[f.name] = UNSET
        kwargs["extra"] = {k: v for k, v in data.items() if k not in known}
        return cls(**kwargs)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in self.extra.items():
            if v is not UNSET:
                out[k] = _encode(v)
        for f in dataclasses.fields(self):
            if f.name == "extra":
                continue
            v = getattr(self, f.name)
            if v is UNSET:
                continue
            out[_wire(f.name)] = _encode(v)
        return out

    def to_kwargs(self) -> dict[str, Any]:
        """Python-keyed mapping of the set fields (for options records)."""
        return {
            f.name: getattr(self, f.name)
            for f in dataclasses.fields(self)
            if f.name != "extra" and getattr(self, f.name) is not UNSET
        }


# ---------------------------------------------------------------- engine


@dataclass(kw_only=True)
class ApiInfo(Model):
    version: int
    supported: list[int]


@dataclass(kw_only=True)
class AboutAuth(Model):
    token: bool
    accounts: bool
    open: bool
    password_sign_in: bool


@dataclass(kw_only=True)
class AboutCluster(Model):
    id: int
    group: int


@dataclass(kw_only=True)
class About(Model):
    product: str
    version: str
    api: ApiInfo
    layout: int
    capabilities: list[str]
    auth: AboutAuth
    cluster: AboutCluster | None
    legacy: bool = UNSET


@dataclass(kw_only=True)
class Health(Model):
    status: str
    version: str
    layout: int = UNSET


# ---------------------------------------------------------------- records


@dataclass(kw_only=True)
class Node(Model):
    id: Id
    labels: list[str]
    props: Props
    sources: list[Id]
    created_at: int
    updated_at: int
    recorded_by: str = UNSET


@dataclass(kw_only=True)
class MemoryState(Model):
    importance: float
    accesses: int
    last_access: int


@dataclass(kw_only=True)
class NodeWithText(Node):
    memory: MemoryState
    text: str = UNSET


@dataclass(kw_only=True)
class Edge(Model):
    id: Id
    label: str
    from_: Id
    to: Id
    props: Props
    sources: list[Id]
    valid_from: int | None
    valid_to: int | None
    recorded_at: int
    expired_at: int | None
    recorded_by: str = UNSET


@dataclass(kw_only=True)
class ReadManyInput(Model):
    nodes: list[Id] = UNSET
    edges: list[Id] = UNSET


@dataclass(kw_only=True)
class ReadManyResult(Model):
    nodes: list[NodeWithText | None]
    edges: list[Edge | None]


@dataclass(kw_only=True)
class Neighbor(Model):
    node: Id
    edge: Edge


@dataclass(kw_only=True)
class Path(Model):
    nodes: list[Id]
    edges: list[Id]


@dataclass(kw_only=True)
class Subgraph(Model):
    nodes: list[Node]
    edges: list[Edge]


@dataclass(kw_only=True)
class Page(Model, Generic[T]):
    items: list[T]
    next: str | None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], item_type: Any = Any) -> Self:
        page = super().from_dict(data)
        if isinstance(page.items, list):
            page.items = [_decode(item_type, i) for i in page.items]
        return page


@dataclass(kw_only=True)
class ListOptions(Model):
    label: str = UNSET
    after: str = UNSET
    limit: int = UNSET


# ---------------------------------------------------------------- inputs


@dataclass(kw_only=True)
class NodeInput(Model):
    labels: list[str]
    id: Id = UNSET
    props: Props = UNSET
    sources: list[Id] = UNSET
    text: str = UNSET
    embedding: list[float] = UNSET


@dataclass(kw_only=True)
class NodePatch(Model):
    props: Props = UNSET
    remove_props: list[str] = UNSET
    add_labels: list[str] = UNSET
    remove_labels: list[str] = UNSET
    text: str | None = UNSET
    embedding: list[float] | None = UNSET
    importance: float = UNSET


@dataclass(kw_only=True)
class EdgeInput(Model):
    from_: str
    label: str
    to: str
    props: Props = UNSET
    sources: list[Id] = UNSET
    valid_from: TimeInput = UNSET
    valid_to: TimeInput = UNSET


@dataclass(kw_only=True)
class EdgeFilter(Model):
    labels: list[str] = UNSET
    valid_at: TimeInput = UNSET
    known_at: TimeInput = UNSET


# ---------------------------------------------------------------- batch


@dataclass(kw_only=True)
class CreateNodeOp(Model):
    _tag: ClassVar[str | None] = "op"
    _tags: ClassVar[tuple[str, ...]] = ("create_node",)
    node: NodeInput
    op: Literal["create_node"] = "create_node"
    ref: str = UNSET


@dataclass(kw_only=True)
class UpsertNodeOp(Model):
    _tag: ClassVar[str | None] = "op"
    _tags: ClassVar[tuple[str, ...]] = ("upsert_node",)
    node: NodeInput
    op: Literal["upsert_node"] = "upsert_node"
    ref: str = UNSET


@dataclass(kw_only=True)
class UpdateNodeOp(Model):
    _tag: ClassVar[str | None] = "op"
    _tags: ClassVar[tuple[str, ...]] = ("update_node",)
    id: Id
    patch: NodePatch
    op: Literal["update_node"] = "update_node"


@dataclass(kw_only=True)
class DeleteNodeOp(Model):
    _tag: ClassVar[str | None] = "op"
    _tags: ClassVar[tuple[str, ...]] = ("delete_node",)
    id: Id
    op: Literal["delete_node"] = "delete_node"


@dataclass(kw_only=True)
class CreateEdgeOp(Model):
    _tag: ClassVar[str | None] = "op"
    _tags: ClassVar[tuple[str, ...]] = ("create_edge",)
    edge: EdgeInput
    op: Literal["create_edge"] = "create_edge"


@dataclass(kw_only=True)
class DeleteEdgeOp(Model):
    _tag: ClassVar[str | None] = "op"
    _tags: ClassVar[tuple[str, ...]] = ("delete_edge",)
    id: Id
    op: Literal["delete_edge"] = "delete_edge"


@dataclass(kw_only=True)
class DeleteEdgesFromOp(Model):
    _tag: ClassVar[str | None] = "op"
    _tags: ClassVar[tuple[str, ...]] = ("delete_edges_from",)
    from_: Id
    op: Literal["delete_edges_from"] = "delete_edges_from"
    label: str = UNSET


@dataclass(kw_only=True)
class InvalidateEdgeOp(Model):
    _tag: ClassVar[str | None] = "op"
    _tags: ClassVar[tuple[str, ...]] = ("invalidate_edge",)
    id: Id
    at: TimeInput
    op: Literal["invalidate_edge"] = "invalidate_edge"


@dataclass(kw_only=True)
class RetractEdgeOp(Model):
    _tag: ClassVar[str | None] = "op"
    _tags: ClassVar[tuple[str, ...]] = ("retract_edge",)
    id: Id
    op: Literal["retract_edge"] = "retract_edge"


BatchOp: TypeAlias = (
    CreateNodeOp
    | UpsertNodeOp
    | UpdateNodeOp
    | DeleteNodeOp
    | CreateEdgeOp
    | DeleteEdgeOp
    | DeleteEdgesFromOp
    | InvalidateEdgeOp
    | RetractEdgeOp
)


@dataclass(kw_only=True)
class BatchResult(Model):
    results: list[dict[str, Any]]
    refs: dict[str, Id]


# ---------------------------------------------------------------- search


@dataclass(kw_only=True)
class Fragment(Model):
    field: str
    text: str
    matches: list[list[int]]


@dataclass(kw_only=True)
class Hit(Model):
    """A search result: the node's id, its score, and where a full-text
    index matched when asked for (`read_many` reads the nodes)."""

    node: Id
    score: float
    fragments: list[Fragment] = UNSET


@dataclass(kw_only=True)
class TextSearchOptions(Model):
    limit: int = UNSET
    index: str = UNSET
    fragments: bool = UNSET


@dataclass(kw_only=True)
class ValueCondition(Model):
    """Conditions on a property's value, each of those given must hold:
    `gt`, `gte`, `lt`, `lte` compare numbers with numbers and strings with
    strings (ISO dates compare as dates); `ne` and `in_` (`in` on the wire)
    compare values. A missing value meets none; a list meets them when one
    of its values does."""

    gt: Any = UNSET
    gte: Any = UNSET
    lt: Any = UNSET
    lte: Any = UNSET
    ne: Any = UNSET
    in_: list[Any] = UNSET


@dataclass(kw_only=True)
class VectorFilter(Model):
    """Kept during a vector search's walk: any of `labels`, each of `props`
    with its value, and each property of `where_` (`where` on the wire)
    meeting its condition (engines after 0.7.1)."""

    labels: list[str] = UNSET
    props: Props = UNSET
    where_: dict[str, ValueCondition] = UNSET


@dataclass(kw_only=True)
class VectorSearchOptions(Model):
    limit: int = UNSET
    ef: int = UNSET
    index: str = UNSET
    filter: VectorFilter = UNSET


@dataclass(kw_only=True)
class SearchInput(Model):
    text: str = UNSET
    index: str = UNSET
    embedding: list[float] = UNSET
    vector_index: str = UNSET
    mode: SearchMode = UNSET
    fusion: Literal["rank", "weighted"] = UNSET
    k: int = UNSET
    text_weight: float = UNSET
    limit: int = UNSET
    candidates: int = UNSET
    fragments: bool = UNSET


@dataclass(kw_only=True)
class SearchHit(Model):
    node: Node
    score: float
    text_rank: int = UNSET
    text_score: float = UNSET
    vector_rank: int = UNSET
    similarity: float = UNSET
    fragments: list[Fragment] = UNSET


# ---------------------------------------------------------------- recall


@dataclass(kw_only=True)
class Expansion(Model):
    depth: int = UNSET
    direction: Direction = UNSET
    filter: EdgeFilter = UNSET
    decay: float = UNSET
    seeds: int = UNSET
    hubs: int = UNSET
    fanout: int = UNSET


@dataclass(kw_only=True)
class Ranking(Model):
    importance_weight: float = UNSET
    recency_weight: float = UNSET
    half_life_days: float = UNSET


@dataclass(kw_only=True)
class EngramRecall(Model):
    """How a recall follows engrams (engine 0.10.0)."""

    seeds: int = UNSET
    min_strength: float = UNSET
    max_members: int = UNSET


@dataclass(kw_only=True)
class RecallInput(Model):
    text: str = UNSET
    embedding: list[float] = UNSET
    limit: int = UNSET
    labels: list[str] = UNSET
    candidates: int = UNSET
    expand: bool | Expansion = UNSET
    include_archived: bool = UNSET
    ranking: bool | Ranking = UNSET
    touch: bool = UNSET
    engrams: bool | EngramRecall = UNSET
    index: str = UNSET
    vector_index: str = UNSET
    mode: SearchMode = UNSET
    fusion: Literal["rank", "weighted"] = UNSET
    k: int = UNSET
    text_weight: float = UNSET


@dataclass(kw_only=True)
class TextSignal(Model):
    _tag: ClassVar[str | None] = "kind"
    _tags: ClassVar[tuple[str, ...]] = ("text",)
    rank: int
    score: float
    kind: Literal["text"] = "text"


@dataclass(kw_only=True)
class VectorSignal(Model):
    _tag: ClassVar[str | None] = "kind"
    _tags: ClassVar[tuple[str, ...]] = ("vector",)
    rank: int
    similarity: float
    kind: Literal["vector"] = "vector"


@dataclass(kw_only=True)
class GraphSignal(Model):
    _tag: ClassVar[str | None] = "kind"
    _tags: ClassVar[tuple[str, ...]] = ("graph",)
    seed: Id
    hops: int
    kind: Literal["graph"] = "graph"


@dataclass(kw_only=True)
class MemorySignal(Model):
    _tag: ClassVar[str | None] = "kind"
    _tags: ClassVar[tuple[str, ...]] = ("memory",)
    importance: float
    recency: float
    kind: Literal["memory"] = "memory"


@dataclass(kw_only=True)
class EngramSignal(Model):
    """Brought back by ``seed``, a fellow member of ``engram`` (engine 0.10.0)."""

    _tag: ClassVar[str | None] = "kind"
    _tags: ClassVar[tuple[str, ...]] = ("engram",)
    engram: Id
    seed: Id
    strength: float
    kind: Literal["engram"] = "engram"


Signal: TypeAlias = TextSignal | VectorSignal | GraphSignal | MemorySignal | EngramSignal


@dataclass(kw_only=True)
class Recalled(Model):
    node: Node
    score: float
    signals: list[Signal]


@dataclass(kw_only=True)
class ContextInput(RecallInput):
    budget: int = UNSET
    fact_share: float = UNSET
    max_facts: int = UNSET
    facts: EdgeFilter = UNSET


@dataclass(kw_only=True)
class ContextItem(Model):
    node: Id
    name: str
    labels: list[str]
    text: str
    score: float
    sources: list[Id]
    truncated: bool


@dataclass(kw_only=True)
class ContextFact(Model):
    edge: Id
    from_: Id
    label: str
    to: Id
    text: str


@dataclass(kw_only=True)
class Context(Model):
    items: list[ContextItem]
    facts: list[ContextFact]
    tokens: int
    rendered: str


# ---------------------------------------------------------------- queries


@dataclass(kw_only=True)
class QueryOptions(Model):
    idempotency_key: str = UNSET
    consistency: Consistency = UNSET
    split: Literal["auto", "on", "off"] = UNSET
    trace: bool = UNSET


@dataclass(kw_only=True)
class WriteStats(Model):
    nodes_created: int
    nodes_deleted: int
    edges_created: int
    edges_deleted: int
    edges_retracted: int
    properties_set: int
    labels_added: int
    labels_removed: int


@dataclass(kw_only=True)
class PlanStep(Model):
    step: int
    operation: str
    details: Any
    rows: int = UNSET
    reads: int = UNSET
    time_ms: float = UNSET


@dataclass(kw_only=True)
class TraceStep(Model):
    step: int
    clause: str


@dataclass(kw_only=True)
class AnchorEvent(Model):
    _tag: ClassVar[str | None] = "kind"
    _tags: ClassVar[tuple[str, ...]] = ("anchor",)
    seq: int
    step: int
    node: Id
    via: str
    kind: Literal["anchor"] = "anchor"


@dataclass(kw_only=True)
class ExpandEvent(Model):
    _tag: ClassVar[str | None] = "kind"
    _tags: ClassVar[tuple[str, ...]] = ("expand",)
    seq: int
    step: int
    from_: Id
    to: Id
    kind: Literal["expand"] = "expand"
    edge: Id = UNSET
    edges: list[Id] = UNSET


@dataclass(kw_only=True)
class KeepEvent(Model):
    _tag: ClassVar[str | None] = "kind"
    _tags: ClassVar[tuple[str, ...]] = ("keep",)
    seq: int
    step: int
    node: Id
    kind: Literal["keep"] = "keep"
    edge: Id = UNSET


@dataclass(kw_only=True)
class DropEvent(Model):
    _tag: ClassVar[str | None] = "kind"
    _tags: ClassVar[tuple[str, ...]] = ("drop",)
    seq: int
    step: int
    reason: Literal["pattern", "edge pattern", "edge used", "condition"]
    kind: Literal["drop"] = "drop"
    node: Id = UNSET
    edge: Id = UNSET
    nodes: list[Id] = UNSET
    condition: str = UNSET


@dataclass(kw_only=True)
class RowEvent(Model):
    _tag: ClassVar[str | None] = "kind"
    _tags: ClassVar[tuple[str, ...]] = ("row",)
    seq: int
    step: int
    index: int
    nodes: list[Id]
    edges: list[Id]
    kind: Literal["row"] = "row"


TraceEvent: TypeAlias = AnchorEvent | ExpandEvent | KeepEvent | DropEvent | RowEvent


@dataclass(kw_only=True)
class Trace(Model):
    format: int
    steps: list[TraceStep]
    events: list[TraceEvent]
    cut: bool


@dataclass(kw_only=True)
class SplitInfo(Model):
    parts: int
    here: int


@dataclass(kw_only=True)
class QueryResult(Model):
    columns: list[str]
    rows: list[list[Any]]
    stats: WriteStats
    profile: list[PlanStep] = UNSET
    trace: Trace = UNSET
    split: SplitInfo = UNSET


# ---------------------------------------------------------------- transactions


@dataclass(kw_only=True)
class TransactionInfo(Model):
    id: str
    read_only: bool
    started_at: int
    timeout_secs: int
    statements: int
    failed: str | None


@dataclass(kw_only=True)
class BeginOptions(Model):
    read_only: bool = UNSET
    timeout_secs: int = UNSET


# ---------------------------------------------------------------- algorithms


@dataclass(kw_only=True)
class AlgorithmInfo(Model):
    name: str
    arguments: Any
    columns: list[str]
    description: str


@dataclass(kw_only=True)
class AlgorithmOptions(Model):
    args: dict[str, Any] = UNSET
    settings: dict[str, Any] = UNSET
    write: bool = UNSET
    column: str = UNSET
    stats: bool = UNSET


# ---------------------------------------------------------------- events


@dataclass(kw_only=True)
class EventValues(Model):
    subscriptions: list[Any]
    before: Props = UNSET
    after: Props = UNSET
    changed: list[str] = UNSET
    text: Any = UNSET
    vector: Any = UNSET
    vector_changed: bool = UNSET


@dataclass(kw_only=True)
class ChangeEvent(Model):
    seq: int
    op: Literal["created", "updated", "deleted"]
    labels: list[str]
    at: int
    node: Any = UNSET
    edge: Any = UNSET
    by: str = UNSET
    values: EventValues = UNSET


@dataclass(kw_only=True)
class EventPage(Model):
    changes: list[ChangeEvent]
    last: int
    oldest: int
    gap: bool
    through: int


# ---------------------------------------------------------------- administration


@dataclass(kw_only=True)
class NamespaceInfo(Model):
    name: str
    nodes: int
    edges: int
    created_at: int
    description: str = UNSET


@dataclass(kw_only=True)
class NamespaceStats(Model):
    name: str
    nodes: int
    edges: int
    node_labels: dict[str, int]
    edge_labels: dict[str, int]
    texts: int
    text_terms: int
    vectors: int
    vector_dimension: int | None


@dataclass(kw_only=True)
class CheckReport(Model):
    namespace: str
    nodes: int
    edges: int
    texts: int
    vectors: int
    dangling_links: int
    problems: list[str]


@dataclass(kw_only=True)
class RebuildReport(Model):
    namespace: str
    nodes: int
    edges: int
    texts: int
    vectors: int
    dropped_edges: int
    dropped_texts: int
    dropped_vectors: int


@dataclass(kw_only=True)
class DumpStats(Model):
    namespaces: int
    nodes: int
    edges: int


@dataclass(kw_only=True)
class InterchangeStats(Model):
    nodes: int
    edges: int
    failed: int
    errors: list[str] = UNSET


@dataclass(kw_only=True)
class ConstraintEvent(Model):
    constraint: str
    action: str
    new_edge: Any
    old_edge: Any
    recorded_at: int
    replacement: Any = UNSET
    at: int = UNSET
    by: str = UNSET


@dataclass(kw_only=True)
class CompactReport(Model):
    vectors: int
    dangling_before: int
    unreachable_before: int
    unreachable_after: int


# ---------------------------------------------------------------- memory tools


@dataclass(kw_only=True)
class ToolInfo(Model):
    name: str
    description: str
    input_schema: dict[str, Any]
    title: str = UNSET
    annotations: dict[str, Any] = UNSET


@dataclass(kw_only=True)
class ToolContent(Model):
    type: str
    text: str


@dataclass(kw_only=True)
class ToolResult(Model, Generic[T]):
    content: list[ToolContent]
    is_error: bool
    structured_content: Any = UNSET


# ---------------------------------------------------------------- resolution


@dataclass(kw_only=True)
class Duplicate(Model):
    a: Id
    b: Id
    score: float
    reasons: list[str]
    conflicts: list[Any]


@dataclass(kw_only=True)
class Conflict(Model):
    kind: Literal["strong_key", "labels", "property", "edge"]
    key: str
    kept: Any
    merged: Any


@dataclass(kw_only=True)
class MergeOptions(Model):
    force: bool = UNSET
    dry_run: bool = UNSET
    functional: list[str] = UNSET
    strong_keys: list[str] = UNSET


@dataclass(kw_only=True)
class MergeReport(Model):
    id: str
    kept: Id
    merged: Id
    edges_moved: int
    edges_dropped: int
    conflicts: list[Conflict]


@dataclass(kw_only=True)
class MergeRecord(Model):
    id: str
    kept: Id
    merged: Id
    at: int
    by: Any
    forced: bool
    conflicts: list[Conflict]
    kept_before: Any
    merged_before: Any
    moved: Any
    dropped: Any
    undone_at: int | None
    undone_by: Any


@dataclass(kw_only=True)
class SimpleMeasure(Model):
    _tag: ClassVar[str | None] = "measure"
    _tags: ClassVar[tuple[str, ...]] = (
        "exact",
        "edit",
        "jaro",
        "jaro_winkler",
        "tokens",
        "lcs",
        "soundex",
        "phonetic_es",
    )
    measure: Literal[
        "exact", "edit", "jaro", "jaro_winkler", "tokens", "lcs", "soundex", "phonetic_es"
    ]


@dataclass(kw_only=True)
class NgramMeasure(Model):
    _tag: ClassVar[str | None] = "measure"
    _tags: ClassVar[tuple[str, ...]] = ("dice", "jaccard")
    measure: Literal["dice", "jaccard"]
    n: int = UNSET


@dataclass(kw_only=True)
class DateMeasure(Model):
    _tag: ClassVar[str | None] = "measure"
    _tags: ClassVar[tuple[str, ...]] = ("date",)
    measure: Literal["date"] = "date"
    days: float = UNSET


@dataclass(kw_only=True)
class NumberMeasure(Model):
    _tag: ClassVar[str | None] = "measure"
    _tags: ClassVar[tuple[str, ...]] = ("number",)
    measure: Literal["number"] = "number"
    tolerance: float = UNSET


Measure: TypeAlias = SimpleMeasure | NgramMeasure | DateMeasure | NumberMeasure


@dataclass(kw_only=True)
class FieldRule(Model):
    """A field key and weight combined with one measure variant (flattened)."""

    key: str
    measure: str
    weight: float = UNSET
    n: int = UNSET
    days: float = UNSET
    tolerance: float = UNSET


@dataclass(kw_only=True)
class MatchRule(Model):
    label: str
    strong_keys: list[str] = UNSET
    fields: list[FieldRule] = UNSET
    neighbors: Any = UNSET
    same: float = UNSET
    review: float = UNSET


@dataclass(kw_only=True)
class FieldScore(Model):
    key: str
    measure: str
    record: Any
    node: Any
    similarity: float
    weight: float


@dataclass(kw_only=True)
class Match(Model):
    node: Node
    score: float
    decision: Literal["same", "review", "different"]
    decided_by: str | None
    fields: list[FieldScore]
    neighbors: Any | None


@dataclass(kw_only=True)
class FuzzyHit(Model):
    node: Node
    score: float


@dataclass(kw_only=True)
class ExtractReport(Model):
    read: int
    unchanged: int
    mentions: int
    linked: int
    created: int
    queued: int
    found: int


@dataclass(kw_only=True)
class Occurrence(Model):
    source: Id
    start: int
    end: int
    surface: str


@dataclass(kw_only=True)
class ReviewItem(Model):
    key: str
    kind: Literal["phrase", "ambiguous"]
    value: str
    occurrences: list[Occurrence]
    candidates: Any


@dataclass(kw_only=True)
class WeakMemory(Model):
    node: Node
    strength: float
    memory: MemoryState


@dataclass(kw_only=True)
class Engram(Model):
    """A group of memories used together (engine 0.10.0)."""

    id: Id
    members: list[Id]
    strength: float
    effective: float
    activations: int
    last_activation: str
    origin: Literal["coactivation", "stated", "consolidation", "experience"]
    reason: str = UNSET


@dataclass(kw_only=True)
class EngramWritten(Model):
    """An engram stated, or the one with the same members activated (``created`` false)."""

    engram: Engram
    created: bool


@dataclass(kw_only=True)
class EngramCompletion(Model):
    node: Id
    score: float
    engrams: list[Id]


@dataclass(kw_only=True)
class WeakEngram(Model):
    engram: Engram
    weakness: Literal["faded", "few_members"]


@dataclass(kw_only=True)
class EngramOverlap(Model):
    a: Engram
    b: Engram
    overlap: float


@dataclass(kw_only=True)
class StaleEngram(Model):
    engram: Id
    node: Id
    change: dict[str, Any]
    """``{"kind": "replaced", "by": id}``, ``{"kind": "obsolete"}`` or ``{"kind": "wrong"}``."""


@dataclass(kw_only=True)
class WeakEngrams(Model):
    weak: list[WeakEngram]
    overlapping: list[EngramOverlap]
    stale: list[StaleEngram]


@dataclass(kw_only=True)
class EngramReconsolidated(Model):
    engram: Id
    node: Id
    change: dict[str, Any]
    dissolved: bool


@dataclass(kw_only=True)
class ConsolidationGroup(Model):
    entity: Any
    memories: list[Any]


@dataclass(kw_only=True)
class SummaryInput(Model):
    text: str
    sources: list[Id]
    about: Id = UNSET
    name: str = UNSET
    labels: list[str] = UNSET
    embedding: list[float] = UNSET
    archive_sources: bool = UNSET


# ---------------------------------------------------------------- access


@dataclass(kw_only=True)
class Grant(Model):
    namespace: str
    role: Role


@dataclass(kw_only=True)
class KeyScope(Model):
    namespaces: list[str] = UNSET
    read_only: bool = UNSET


@dataclass(kw_only=True)
class AccessKey(Model):
    name: str
    grants: list[Grant]
    owner: str
    own_only: bool
    description: str = UNSET
    created_at: int = UNSET


@dataclass(kw_only=True)
class Account(Model):
    name: str
    kind: Literal["user", "service"]
    has_password: bool
    grants: list[Grant]
    roles: list[str]
    superuser: bool
    owner: str
    own_only: bool
    disabled: bool
    created_at: int
    expires_at: int | None = UNSET
    attributes: dict[str, Any] = UNSET
    description: str | None = UNSET


@dataclass(kw_only=True)
class ServerObject(Model):
    _tag: ClassVar[str | None] = "on"
    _tags: ClassVar[tuple[str, ...]] = ("server",)
    on: Literal["server"] = "server"


@dataclass(kw_only=True)
class NamespaceObject(Model):
    _tag: ClassVar[str | None] = "on"
    _tags: ClassVar[tuple[str, ...]] = ("namespace",)
    namespace: str
    on: Literal["namespace"] = "namespace"


@dataclass(kw_only=True)
class LabelObject(Model):
    _tag: ClassVar[str | None] = "on"
    _tags: ClassVar[tuple[str, ...]] = ("label",)
    namespace: str
    label: str
    on: Literal["label"] = "label"
    edges: bool = UNSET


@dataclass(kw_only=True)
class PropertyObject(Model):
    _tag: ClassVar[str | None] = "on"
    _tags: ClassVar[tuple[str, ...]] = ("property",)
    namespace: str
    label: str
    property: str
    on: Literal["property"] = "property"


PrivilegeObject: TypeAlias = (
    ServerObject | NamespaceObject | LabelObject | PropertyObject
)


@dataclass(kw_only=True)
class Privilege(Model):
    action: str
    object: PrivilegeObject
    deny: bool = UNSET


@dataclass(kw_only=True)
class RecordedByCallerCondition(Model):
    _tag: ClassVar[str | None] = "kind"
    _tags: ClassVar[tuple[str, ...]] = ("recorded_by_caller",)
    kind: Literal["recorded_by_caller"] = "recorded_by_caller"


@dataclass(kw_only=True)
class CallerValue(Model):
    _tag: ClassVar[str | None] = "from"
    _tags: ClassVar[tuple[str, ...]] = ("caller",)
    from_: Literal["caller"] = "caller"


@dataclass(kw_only=True)
class AttributeValue(Model):
    _tag: ClassVar[str | None] = "from"
    _tags: ClassVar[tuple[str, ...]] = ("attribute",)
    name: str
    from_: Literal["attribute"] = "attribute"


@dataclass(kw_only=True)
class LiteralValue(Model):
    _tag: ClassVar[str | None] = "from"
    _tags: ClassVar[tuple[str, ...]] = ("value",)
    value: Any
    from_: Literal["value"] = "value"


PolicyValue: TypeAlias = CallerValue | AttributeValue | LiteralValue


@dataclass(kw_only=True)
class PropertyCondition(Model):
    _tag: ClassVar[str | None] = "kind"
    _tags: ClassVar[tuple[str, ...]] = ("property",)
    key: str
    equals: PolicyValue
    kind: Literal["property"] = "property"


PolicyCondition: TypeAlias = RecordedByCallerCondition | PropertyCondition


@dataclass(kw_only=True)
class Policy(Model):
    namespace: str
    condition: PolicyCondition
    label: str = UNSET
    applies: Literal["read", "write", "all"] = UNSET


@dataclass(kw_only=True)
class AuditEvent(Model):
    seq: int
    at: int
    kind: str
    outcome: Literal["ok", "refused", "failed"]
    account: str = UNSET
    via: Any = UNSET
    address: str = UNSET
    target: Any = UNSET
    detail: Any = UNSET


@dataclass(kw_only=True)
class AuditPage(Model):
    events: list[AuditEvent]
    last: int
    oldest: int
    gap: bool


@dataclass(kw_only=True)
class RoleDefinition(Model):
    name: str
    privileges: list[Privilege]
    grants: list[Grant]
    roles: list[str]
    created_at: int
    policies: list[Policy] = UNSET
    description: str = UNSET


@dataclass(kw_only=True)
class PrivilegeCatalog(Model):
    server: Any
    namespace: Any
    label: Any
    property: Any
    built_in: Any


@dataclass(kw_only=True)
class SessionTokens(Model):
    access_token: str
    expires_in: int
    refresh_token: str
    refresh_expires_in: int
    session: str
    account: str


@dataclass(kw_only=True)
class SessionInfo(Model):
    id: str
    account: str
    created_at: int
    expires_at: int
    refresh_expires_at: int
    current: bool
    refreshed_at: int = UNSET
    address: str = UNSET


@dataclass(kw_only=True)
class AuthStatus(Model):
    open: bool
    setup: bool
    password_sign_in: bool


# ---------------------------------------------------------------- anonymous results


@dataclass(kw_only=True)
class CreatedId(Model):
    """Response of calls that answer ``{id, created}``."""

    id: Id
    created: bool


@dataclass(kw_only=True)
class DropStats(Model):
    """Response of ``drop_namespace``: ``{nodes, edges}``."""

    nodes: int
    edges: int


@dataclass(kw_only=True)
class KeyWithSecret(Model):
    """Response of ``create_key`` and ``rotate_key``."""

    key: AccessKey
    secret: str


__all__ = [
    "UNSET",
    "Model",
    "Id",
    "TimeInput",
    "Props",
    "Direction",
    "Role",
    "SearchMode",
    "Consistency",
    "InterchangeFormat",
    "About",
    "ApiInfo",
    "AboutAuth",
    "AboutCluster",
    "Health",
    "Node",
    "MemoryState",
    "NodeWithText",
    "Edge",
    "ReadManyInput",
    "ReadManyResult",
    "Neighbor",
    "Path",
    "Subgraph",
    "Page",
    "ListOptions",
    "NodeInput",
    "NodePatch",
    "EdgeInput",
    "EdgeFilter",
    "CreateNodeOp",
    "UpsertNodeOp",
    "UpdateNodeOp",
    "DeleteNodeOp",
    "CreateEdgeOp",
    "DeleteEdgeOp",
    "DeleteEdgesFromOp",
    "InvalidateEdgeOp",
    "RetractEdgeOp",
    "BatchOp",
    "BatchResult",
    "Hit",
    "Fragment",
    "TextSearchOptions",
    "ValueCondition",
    "VectorFilter",
    "VectorSearchOptions",
    "SearchInput",
    "SearchHit",
    "Expansion",
    "Ranking",
    "RecallInput",
    "TextSignal",
    "VectorSignal",
    "GraphSignal",
    "MemorySignal",
    "Signal",
    "Recalled",
    "ContextInput",
    "ContextItem",
    "ContextFact",
    "Context",
    "QueryOptions",
    "QueryResult",
    "WriteStats",
    "PlanStep",
    "Trace",
    "TraceStep",
    "AnchorEvent",
    "ExpandEvent",
    "KeepEvent",
    "DropEvent",
    "RowEvent",
    "TraceEvent",
    "SplitInfo",
    "TransactionInfo",
    "BeginOptions",
    "AlgorithmInfo",
    "AlgorithmOptions",
    "EventValues",
    "ChangeEvent",
    "EventPage",
    "NamespaceInfo",
    "NamespaceStats",
    "CheckReport",
    "RebuildReport",
    "DumpStats",
    "InterchangeStats",
    "ConstraintEvent",
    "CompactReport",
    "ToolInfo",
    "ToolContent",
    "ToolResult",
    "Duplicate",
    "Conflict",
    "MergeOptions",
    "MergeReport",
    "MergeRecord",
    "SimpleMeasure",
    "NgramMeasure",
    "DateMeasure",
    "NumberMeasure",
    "Measure",
    "FieldRule",
    "MatchRule",
    "FieldScore",
    "Match",
    "FuzzyHit",
    "ExtractReport",
    "Occurrence",
    "ReviewItem",
    "WeakMemory",
    "Engram",
    "EngramCompletion",
    "EngramOverlap",
    "EngramReconsolidated",
    "EngramRecall",
    "EngramSignal",
    "EngramWritten",
    "StaleEngram",
    "WeakEngram",
    "WeakEngrams",
    "ConsolidationGroup",
    "SummaryInput",
    "Grant",
    "AccessKey",
    "Account",
    "ServerObject",
    "NamespaceObject",
    "LabelObject",
    "PropertyObject",
    "PrivilegeObject",
    "Privilege",
    "RecordedByCallerCondition",
    "PropertyCondition",
    "PolicyCondition",
    "CallerValue",
    "AttributeValue",
    "LiteralValue",
    "PolicyValue",
    "Policy",
    "AuditEvent",
    "AuditPage",
    "RoleDefinition",
    "PrivilegeCatalog",
    "KeyScope",
    "SessionTokens",
    "SessionInfo",
    "AuthStatus",
    "CreatedId",
    "DropStats",
    "KeyWithSecret",
]
