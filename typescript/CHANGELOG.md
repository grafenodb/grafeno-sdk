# Changes to @grafenodb/client

The TypeScript SDK has its own versions, tagged `typescript-v<version>` in
this repository; a version's section here is its release's notes, and the
publish workflow refuses a tag whose version has no section. It speaks the
engine's HTTP API version 1 and works with every engine release from 0.1.0
(`connect()` and `supports()` tell what each one can do).

## 0.7.0 (2026-12-09)

Engrams and the collaboration additions of engine 0.10.0 from the
client. Nothing changes for code written for 0.6.0; the new calls need
an engine with `engrams`.

- **Added**: `engrams(node)`, `createEngram(members, {reason,
  strength})`, `completeEngrams(nodes)`, `weakEngrams()`,
  `reconsolidateEngrams()`, `createExperience(task, {members,
  checkpoint})` and `dissolveEngram(id)` on a namespace, with the types
  `Engram`, `EngramWritten`, `EngramCompletion`, `WeakEngrams`,
  `EngramReconsolidated` and `EngramChange`.
- **Added**: `engrams` on `RecallInput` (and so on `context`): `true` or
  `{seeds, min_strength, max_members}`; the members brought carry an
  `engram` signal.
- **Added**: `touch(ids, {together, task})`: a use toward engrams, and
  toward a task's experience.
- **Added**: `wait_seconds` on `EventsSyncInput` (engines from 0.10.0):
  with nothing new, `eventsSync` waits up to that long for it; `ack` on
  `EventsSync`.
- **Added**: on a `Refused` with error `none` (a claim without an id),
  `waiting`, `next_expiry` and `hint`: why nothing could be claimed.

## 0.6.0 (2026-12-05)

Live traversal, collaborative memory and the vector store of engine
0.8.0 from the client. Nothing changes for code written for 0.5.1; the
new calls need an engine with their capability.

- **Added**: `VectorFilter.where` (`ValueCondition`: `gt`, `gte`, `lt`,
  `lte`, `ne`, `in`): vector and full-text searches keep nodes by ranges
  and sets of property values (`{ page: { gte: 10, lte: 20 } }`), on
  engines from 0.8.0.
- **Added**: `packEmbedding(vector)`: an embedding as base64 of its
  little-endian 32-bit floats, which engines with `vectors.base64` (from
  0.8.0) take in a node's `embedding`, `searchVector` and `recall`; much
  faster to send than numbers in JSON when loading many.
- **Added**: `Namespace.live({ capacity, signal })` (engines with
  `live.traversal`): the nodes and edges reads walk in the namespace, as
  they walk them, as an async generator of `{type: "batch", batch}` (each
  batch names its `activity`: `query`, `tool:recall`, `http:k-hop`…, and
  who asked) and `{type: "lost", count}`. The engine stores none of it.
  Needs `read` and `schema` in the namespace.
- **Added**: `quiet` on `GrafenoOptions` and `QueryOptions`, and
  `QUIET_HEADER`: requests left out of live traversal (a viewer's own
  reads).
- **Added**: `Grafeno.stream(path, { signal, headers })`, the
  server-sent events reader `live` uses.
- **Added**: `Namespace.changes({ since, limit, events })`, the change
  log, with `events` (engines with `changes.events`) to keep only changes
  carrying those domain events.
- **Added**: `tools({ profile })` (engines with `tools.profiles`): the
  tools of some profiles only (`core`, `worker`, `collaboration`…).
- **Added**: typed helpers for the collaboration tools (engines with
  `collaboration`): `agentStart`, `claimTask`, `renewTask`,
  `checkpointTask`, `resumeTask`, `endTask`, `eventsSync`,
  `knowledgeGet`, `knowledgeSupersede`. A refusal is an answer
  (`{ok: false, error}`), as the engine gives it, not an exception.

## 0.5.1

Recall and context kept to a palace or a room, from the client. Nothing
changes for code written for 0.5.0.

- **Added**: `RecallInput` (and so `ContextInput`) takes `palace`, `room`
  and `around` (engine 0.7.1): only the memories anchored in that palace
  or room, and what is that many relations from them. A room is its id,
  its name with `palace`, or `"palace/room"`.
- **Added**: `RecallInput.superseded_weight` and the `superseded` signal
  (engine 0.4.0): a memory another one replaced ranks lower, and says by
  what.
- Memory tools run through `callTool(…)` take the engine's new
  arguments as they are: `remember` with `on_existing` (`"update"`,
  `"reuse"` or `"fail"`), and the palace tools with a room as
  `"palace/room"`.

## 0.5.0

The engine's probabilistic record linkage and its import finish, from the
client. Nothing changes for code written for 0.4.0: new fields are
optional, and engines without them leave them out; `trainMatchRule` needs
an engine after 0.6.2 (an older one answers it with 404).

- `CLIENT_VERSION` is 0.5.0.
- `DumpStats.finishing`: an import through an engine that answers with its
  records in and finishes the load in the background says so.
- Match rules take the engine's probabilistic model and blocking:
  `MatchRule.model` (`"weighted"` or `"fellegi_sunter"`), `prior`, `bias`
  and `blocking` (`BlockingPass`: keys such as
  `phonetic_es(first_word(surname))` or `year(born_on)`, with a `limit`);
  `FieldRule.bias`, `agree`, `partial`, `m`, `u` and `frequency`. A
  `Match` gives `bits` and `passes`, a `FieldScore` its `level` and
  `bits`. Engines that lack them leave them out.
- `trainMatchRule(label, options)` (`MatchTraining`,
  `MatchTrainingReport`): trains a rule for the probabilistic model and
  stores it unless `save` is false.

## 0.4.0

What the engine added after 0.5.3 (storage, indexing policies, lookups,
aliases) and the queue of 0.5.3, from the client. Nothing changes for code
written for 0.3.0: new fields are optional, and engines without them leave
them out. The new routes have no capability of their own: an engine of
0.5.3 or earlier answers them with 404.

- `CLIENT_VERSION` is 0.4.0.
- Storage, for owners: `storage({ namespaces })` (`StorageReport`: tables
  with their stored, metadata and fragmented bytes, the file, free bytes,
  `pending` work, `compression`, `dictionaries`, `last_compaction`, and
  each namespace's records with `namespaces`); `storageMigrations()`,
  `planStorageMigration(options)`, `runStorageMigration(options)` and
  `resumeStorageMigration(id)` (`Migration`, `MigrationOptions` with
  `namespaces`, `encoding`, `reindex`, `verify`, `batch_size`, `retrain`,
  `indexing`, `fulltext` and `vector_links`); `compactStorage({ maximum,
  maxSecs })` (`Compaction`).
- Indexing policies per namespace: `createNamespace(name, { description,
  language, indexing })` (a description alone, as before, still works),
  `updateNamespace(name, { description, language, indexing })` and
  `setIndexing(name, policy)` (`IndexingPolicy`, `IndexingMode`,
  `IndexKind`, `LabelRule`); `NamespaceInfo.indexing` and `language`;
  `NodeInput.indexes`, the indexes a node written by `createNode` or
  `putNode` asks for.
- `Namespace.indexes()`: `SHOW INDEXES` as objects (`IndexInfo`), with
  `origin` (`manual`, `auto`) and `uses` on engines that give them.
- `Namespace.findNodes(input)` and `findAllNodes(input)`: nodes by their
  properties, sorted and paged with a cursor (`FindInput`,
  `FindCondition`, `FindPage`).
- Aliases: `aliases()`, `getAlias(name)`, `setAlias(name, namespace)`
  (`AliasChange.previous`) and `deleteAlias(name)`.
- A busy server: `GrafenoError.retryAfter` gives the seconds of a
  response's `Retry-After`, and the option `busyRetries` sends a request
  refused as `busy` (503 past the server's queue, from engine 0.5.3) again
  after that wait, up to that many times (0 by default).
- The README shows filtered full-text search (`db.searchIndex` with
  `labels` and `where`) and vector indexes on `@embedding`, which go
  through `query` and the search methods already there.

## 0.3.0

Hyperedges, and what engine 0.5 adds to existing answers. Nothing changes
for code written for 0.2.2: new fields are optional, and engines without
them leave them out.

- `CLIENT_VERSION` is 0.3.0.
- Hyperedges, for engines with the `hyperedges` capability:
  `createHyperedge`, `listHyperedges`, `getHyperedge`, `patchHyperedge`,
  `deleteHyperedge`, `invalidateHyperedge`, `retractHyperedge`,
  `findHyperedges` (all of some nodes, or `exact`ly them) and
  `nodeHyperedges`, with the types `HyperEdge`, `Participant`,
  `HyperEdgeInput`, `ParticipantInput`, `HyperEdgePatch` and
  `HyperEdgeFilter`.
- `deleteNode(id, { hyperedges })`: `restrict` (the default, refused for a
  node in a hyperedge), `cascade` or `detach` (`OnHyperEdges`).
- `BatchOp` takes `create_hyperedge`, `update_hyperedge`,
  `delete_hyperedge`, `invalidate_hyperedge` and `retract_hyperedge`, and
  `delete_node` takes `hyperedges`; `BatchResult.hyperedge_refs` gives the
  names given to hyperedges.
- Optional counters: `WriteStats.hyperedges_created`, `_deleted` and
  `_retracted`; `MergeReport.hyperedges_moved` and `hyperedges_dropped`;
  `DumpStats.hyperedges`; `CheckReport.hyperedges`;
  `RebuildReport.hyperedges` and `dropped_hyperedges`.
- `ContextItem.superseded_by`: what replaces a memory now, on engines that
  mark superseded memories in contexts.
- `exportAs` and `importAs` take `hyperedges.csv`, and
  `InterchangeStats.hyperedges` counts what an import wrote.

## 0.2.2

What the engine's memory and interchange routes offer, from the client.
Nothing changes for code written for 0.2.1.

- `CLIENT_VERSION` is 0.2.2.
- `tools()`, `tool()` and `callTool()`: the memory tools over HTTP
  (palaces, reflection, timelines, routes…), for engines with the `tools`
  capability; a refused call throws a `GrafenoError` with code
  `tool_error`. `contradictions()` and `compact()` for the routes of the
  same names.
- `exportAs` and `importAs`: a namespace as GraphML, or as CSV of its nodes
  or its facts, and back (`InterchangeFormat`, `InterchangeStats`), for
  engines with the `import.graphml` and `import.csv` capabilities.
- `Expansion` (recall's `expand`) takes `hubs` and `fanout`, for engines
  with the `recall.hubs` capability: how much well-connected nodes are
  damped, and how many neighbors are followed from each node. Its other
  fields are documented with their defaults.

## 0.2.1

The first release published by the repository's `publish` workflow
(through npm's trusted publishing), with npm provenance: it says which
commit and workflow built it. The API is the same as 0.2.0's.

- `CLIENT_VERSION` is 0.2.1.
- The README names the `publish` workflow that releases the package.

## 0.2.0

The first release on npm, as `@grafenodb/client` (it lived inside the
engine's repository as `grafeno-client`, and was never published under
that name).

- **Connecting**: one engine or the members of a cluster (`url: [...]`),
  moving to the next member when one does not answer, reading its own
  writes anywhere, with `consistency`, idempotency keys, `spread` and
  `split`; `connect()` checks the API version and `supports()` the
  capabilities, also on 0.1.0 engines.
- **Access**: a token, an API key, or a password sign-in whose session
  renews itself (`onSession`); accounts, keys, roles, grants, record
  policies and the audit log.
- **The graph**: nodes, edges and facts with valid and record time,
  batches, `readMany`, neighborhoods, paths and subgraphs; GQ queries
  with parameters, `trace`, and explicit transactions (`begin()`,
  `transaction()`).
- **Search and memory**: full-text indexes and hybrid search, vector
  indexes and similar nodes, recall and context for prompts, entity
  resolution and merges.
- **Analysis and events**: every graph algorithm with its modes
  (`algorithm(name, {stats, write})`), and the values of event
  subscriptions (`events()`).
