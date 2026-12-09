# Changelog

## 0.2.0 (2026-12-09)

Engrams, on engines with `engrams`.

- Add `engrams(node)`, `create_engram(members, reason=, strength=)`,
  `complete_engrams(nodes)`, `weak_engrams()`, `reconsolidate_engrams()`,
  `create_experience(task, members=, checkpoint=)` and
  `dissolve_engram(id)` on a namespace (and their async forms), with the
  types `Engram`, `EngramWritten`, `EngramCompletion`, `WeakEngrams` and
  `EngramReconsolidated`.
- `engrams` on recall and context (`True` or `EngramRecall`); the members
  brought carry an `EngramSignal`.
- `touch(ids, together=, task=)`: a use toward engrams, and toward a
  task's experience.

## 0.1.0

Initial Python SDK release, published on PyPI as `grafenodb` (the module
is `grafeno`).

- Add `Namespace.upsert_nodes` (and its async form): many nodes in atomic
  batches, each replacing the node with its id; and `node_id(key)`, a stable
  id from a key of your own, so loading the same chunks again replaces them.
- `Hit.node` is the node's id, as the engine answers (it was typed as a node).
- `VectorFilter.where_` (`where` on the wire) with `ValueCondition` (`gt`,
  `gte`, `lt`, `lte`, `ne`, `in_`): searches keep nodes by ranges and sets of
  property values, on engines after 0.7.1. A plain dict works too:
  `filter={"where": {"page": {"gte": 10, "lte": 20}}}`.
- `upsert_nodes` sends embeddings as base64 of their 32-bit floats to
  engines with `vectors.base64` (after 0.7.1), as numbers to others:
  encoding a batch of 1 000 768-dimension vectors gets several times
  faster. `pack_embedding(vector)` gives that form for other calls.

- Add blocking `Grafeno` and asynchronous `AsyncGrafeno` clients, namespace
  handles, typed dataclass models, and capability negotiation.
- Add account, authentication, session, role, grant, access-key and audit APIs.
- Add cluster URL selection, request spreading, transport failover, consistency
  headers, and read-your-writes position tracking.
- Add context-managed HTTP client lifecycle and caller-supplied httpx pools.
