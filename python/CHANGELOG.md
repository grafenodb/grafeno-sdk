# Changelog

## 0.1.0

Initial Python SDK release.

- Add `Namespace.upsert_nodes` (and its async form): many nodes in atomic
  batches, each replacing the node with its id; and `node_id(key)`, a stable
  id from a key of your own, so loading the same chunks again replaces them.
- `Hit.node` is the node's id, as the engine answers (it was typed as a node).
- `VectorFilter.where_` (`where` on the wire) with `ValueCondition` (`gt`,
  `gte`, `lt`, `lte`, `ne`, `in_`): searches keep nodes by ranges and sets of
  property values, on engines after 0.7.1. A plain dict works too:
  `filter={"where": {"page": {"gte": 10, "lte": 20}}}`.

- Add blocking `Grafeno` and asynchronous `AsyncGrafeno` clients, namespace
  handles, typed dataclass models, and capability negotiation.
- Add account, authentication, session, role, grant, access-key and audit APIs.
- Add cluster URL selection, request spreading, transport failover, consistency
  headers, and read-your-writes position tracking.
- Add context-managed HTTP client lifecycle and caller-supplied httpx pools.
