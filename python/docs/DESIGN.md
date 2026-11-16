# Design of the Python SDK for Grafeno

This document has two parts:

1. **The contract**, taken from the TypeScript SDK (`@grafenodb/client` 0.2.2,
   `typescript/src/index.ts`, its tests, README and CHANGELOG). This is what a
   Grafeno client must do. The Python SDK must behave the same way on the wire.
2. **The Python design**: the decisions for the `grafeno` package and the
   reasons for them.

The TypeScript source is the reference. When this document and
`typescript/src/index.ts` disagree, the TypeScript source is right and this
document should be fixed.

---

## Part 1: the contract

### 1.1 Overview

- The client speaks the engine's HTTP API (`grafeno serve`), **API version 1**.
  It works with every engine release from 0.1.0 on.
- Field names on the wire are **snake_case**, as the API sends them. The client
  never renames a wire field.
- **Times** in responses are integers: microseconds since the Unix epoch.
  Requests also accept ISO 8601 date or date-time strings (`TimeInput = number | string`).
  GQ query results carry times as ISO strings (`"2024-01-01T00:00:00Z"`).
- The TypeScript client has no dependencies. It uses `fetch` (Node 22.18 or
  later, browsers).

### 1.2 Module-level exports (constants)

| Export | Value | Meaning |
| --- | --- | --- |
| `CLIENT_VERSION` | `"0.2.2"` | The client's own version, separate from the engine's. |
| `API_VERSIONS` | `[1]` | The HTTP API versions this client speaks. |
| `LEGACY_CAPABILITIES` | list of 42 strings | What engines older than `GET /v1/about` (0.1.0) can do: everything except `settings`. |

`LEGACY_CAPABILITIES`, in order: `namespaces, nodes, edges, facts, search.text,
search.vector, recall, context, memory, query, query.explain, batches,
traversal, algorithms, resolution, match-rules, extraction, constraints,
communities, summaries, indexes, changes, changes.stream, webhooks, ingest,
export, import, import.csv, import.graphml, backup, metrics, accounts,
sessions, keys, roles, grants, policies, audit, cluster, cluster.groups,
query.split`.

Other capability names used in the source and tests: `settings`, `tools`,
`transactions`, `recall.hubs`, `search.hybrid`, `search.vector.indexes`,
`algorithms.analysis`, `events.values`, `query.trace`, `null_values`. An
engine may report capabilities the client does not know. `supports()` returns
true for them, and the client never rejects them.

### 1.3 Classes

#### `GrafenoError` (extends `Error`)

`new GrafenoError(status, code, message, details = {})`. The `name` is `"GrafenoError"`.

| Field | Type | Meaning |
| --- | --- | --- |
| `status` | number | HTTP status. **0** for errors that happen in the client (`network`, `incompatible`). |
| `code` | string | The API's error code, or a code from the client (below). |
| `message` | string | The API's message, else the response body text, else the status text. |
| `details` | object | All other fields of the error object, such as `conflicts` of a refused merge. |

Codes that appear in the contract:

| Code | Status | Source |
| --- | --- | --- |
| `network` | 0 | No member answered. The message lists `url: error` for each member, joined by `; `. |
| `incompatible` | 0 | `connect()`: the engine shares no API version with the client. `details = {engine, engineApi, clientApi}`. The message names the engine version. |
| `http` | any | The error body had no `code`. |
| `unauthorized` | 401 | No token, a bad token, or `refreshSession()` when not signed in (the client raises this one itself). |
| `session_expired` | 401 | The access token expired. The client refreshes the session once and sends the request again. |
| `forbidden`-like | 403 | Missing rights. The tests check only the status. |
| `not_found` | 404 | Missing node, route, and so on. |
| `invalid` | 400 | Bad input, for example `labels: []`. |
| `invalid_query` | 400 | GQ syntax error. |
| `conflict` | 409 | The namespace exists, or merge conflicts (`details.conflicts`). |
| `tool_error` | 400 | `Namespace.tool()`: the tool refused. The client raises it with `details = {tool}`. |

#### `Grafeno`: the client

Constructor options (`GrafenoOptions`):

| Option | Type | Default | Meaning |
| --- | --- | --- | --- |
| `url` | `string \| string[]` | required | One engine, or the members of a cluster. Trailing `/` is removed and empty strings are dropped. With no URL left, it throws `Error("Grafeno needs at least one URL")`. |
| `token` | string | none | Bearer token: the server token or an API key secret. |
| `consistency` | `"local" \| "bounded" \| "linearizable"` | none (the server uses `local`) | Sent with every request. |
| `readYourWrites` | boolean | `true` | Send the last position seen (`x-grafeno-after`). |
| `spread` | boolean | `false` | Start each request on the next member. |
| `fetch` | `typeof fetch` | global fetch | Injected transport, used for tests. |
| `session` | `{access_token, refresh_token}` | none | Tokens of an earlier session. `access_token` takes precedence over `token`. |
| `onSession` | `(tokens \| null) => void` | none | Called with the new tokens after sign-in, setup or refresh. Called with `null` when the session ends (sign-out or a failed refresh). |

Properties: `url` (the member in use now), `position` (the highest
`x-grafeno-position` seen, 0 on a single server), `engine` (the last `About`,
or undefined).

Methods on the client. Each one sends one request. Paths are relative to the
member URL. `{x}` means `encodeURIComponent(x)`.

| Method | HTTP | Returns |
| --- | --- | --- |
| `cluster()` | `GET /v1/cluster` | record (role, leader, positions, voters). Owners only. |
| `namespace(name)` | none | `Namespace` |
| `health()` | `GET /health` | `{status, version, layout?}` |
| `about()` | `GET /v1/about`; on **404**, `GET /health` | `About`. The legacy form is built from health: `product "grafeno"`, `api {version 1, supported [1]}`, `layout = health.layout ?? 0`, `capabilities = LEGACY_CAPABILITIES`, `auth {token, accounts, password_sign_in: true, open: false}`, `cluster null`, `legacy true`. Stored for `engine`/`supports`. Other errors are raised again. |
| `connect()` | `about()` | `About`. Raises `incompatible` (status 0) when `about.api.supported` and `API_VERSIONS` share no version. |
| `supports(cap)` | none | `engine.capabilities` includes `cap`. **false** before `about`/`connect` has run. |
| `settings()` | `GET /v1/settings` | record. Superusers only. Contains no secrets. |
| `namespaces()` | `GET /v1/namespaces` | `NamespaceInfo[]` |
| `createNamespace(name, description?)` | `POST /v1/namespaces` `{name, description}` | `NamespaceInfo`. 409 `conflict` if it exists. |
| `getNamespace(name)` | `GET /v1/namespaces/{name}` | `NamespaceInfo`. 404 if missing. |
| `describeNamespace(name, description\|null)` | `PATCH /v1/namespaces/{name}` `{description}` | `NamespaceInfo` |
| `dropNamespace(name)` | `DELETE /v1/namespaces/{name}` | `{nodes, edges}` |
| `whoami()` | `GET /v1/whoami` | `AccessKey & Partial<Account> & {via?: {kind: "key"\|"session", name}, scope?: KeyScope}` |
| `authStatus()` | `GET /v1/auth/status` | `AuthStatus` |
| `signIn(name, password)` | `POST /v1/auth/signin` `{name, password}` | `SessionTokens`. Clears the token before sending. Adopts the new tokens. |
| `setup(name, password)` | `POST /v1/auth/setup` | `SessionTokens` (adopted). Creates the first superuser on an open server. |
| `refreshSession()` | `POST /v1/auth/refresh` `{refresh_token}` | `SessionTokens` (adopted). Without a refresh token it raises `401 unauthorized "not signed in"`. On failure it drops the refresh token, calls `onSession(null)` and raises again. |
| `signOut()` | `POST /v1/auth/signout` | void. Always (in `finally`) clears both tokens and calls `onSession(null)`. |
| `sessions(account?)` | `GET /v1/auth/sessions[?account=]` | `SessionInfo[]` |
| `endSession(id)` | `DELETE /v1/auth/sessions/{id}` | void |
| `changePassword(current, new)` | `POST /v1/auth/password` `{current_password, new_password}` | void |
| `accounts()` | `GET /v1/accounts` | `Account[]` |
| `createAccount({name, kind, password?, grants?, roles?, superuser?, own_only?, description?})` | `POST /v1/accounts` | `Account` |
| `changeAccount(name, {password?, grants?, roles?, superuser?, own_only?, disabled?, expires_at?: number\|string\|null, attributes?, description?: string\|null})` | `PATCH /v1/accounts/{name}` | `Account` |
| `deleteAccount(name)` | `DELETE /v1/accounts/{name}` | void |
| `audit({since?, limit?})` | `GET /v1/audit[?since=&limit=]` | `AuditPage` |
| `privilegeCatalog()` | `GET /v1/privileges` | `PrivilegeCatalog` |
| `roles()` | `GET /v1/admin/roles` | `RoleDefinition[]` |
| `role(name)` | `GET /v1/admin/roles/{name}` | `RoleDefinition` |
| `putRole(name, {privileges?, grants?, roles?, policies?, description?})` | `PUT /v1/admin/roles/{name}` | `RoleDefinition` |
| `deleteRole(name)` | `DELETE /v1/admin/roles/{name}` | void |
| `grant(privileges, on, to, {deny?})` | `POST /v1/admin/grants` `{privileges, on, to, deny: deny ?? false}` | `QueryResult` |
| `revoke(privileges, on, from, which = "both")` | `POST /v1/admin/grants/revoke` `{privileges, on, from, which}` | `QueryResult` |
| `grantRoles(roles, to)` | `POST /v1/admin/grants/roles` | `QueryResult` |
| `revokeRoles(roles, from)` | `POST /v1/admin/grants/roles/revoke` | `QueryResult` |
| `privilegesOf(holder)` | `GET /v1/admin/grants?holder=` | `QueryResult` |
| `rotateKey(name)` | `POST /v1/keys/{name}/rotate` | `{key: AccessKey, secret}` |
| `keys()` | `GET /v1/keys` | `AccessKey[]` |
| `createKey({name, account?, grants?, owner?, own_only?, scope?, expires_in_days?, description?})` | `POST /v1/keys` | `{key, secret}` |
| `revokeKey(name)` | `DELETE /v1/keys/{name}` | void |
| `algorithms()` | `GET /v1/algorithms` | `AlgorithmInfo[]` |
| `backup()` | `GET /v1/backup` | `ArrayBuffer` (raw bytes) |
| `export(namespaces = [])` | `GET /v1/export[?ns=a,b]` | string (JSON Lines) |
| `import(dump, {bulk?})` | `POST /v1/import[?bulk=true]`, body `application/x-ndjson` | `DumpStats` |
| `exportAs(ns, format)` | `GET /v1/{ns}/export.graphml` or `GET /v1/{ns}/export/{nodes.csv\|edges.csv}` | string |
| `importAs(ns, format, text)` | `POST /v1/{ns}/import/{format}`, body `application/xml` (graphml) or `text/csv` | `InterchangeStats` |
| `request(method, path, body?, extra headers)` | any | parsed JSON, or `undefined` for an empty body. This is the public escape hatch. |

#### `Namespace`

`grafeno.namespace(name)`. The property is `name`, and the base path is
`/v1/{name}`. All paths below are relative to the base.

| Method | HTTP | Returns |
| --- | --- | --- |
| `createNode(NodeInput)` | `POST /nodes` | `{id, created}` (upsert when `id` is given) |
| `putNode(id, NodeInput without id)` | `PUT /nodes/{id}` | `{id, created}` |
| `getNode(id)` | `GET /nodes/{id}` | `NodeWithText` |
| `readMany({nodes?, edges?})` | `POST /read-many` | `ReadManyResult`. The order is kept, duplicates are kept, and missing records are `null`. At most 512 ids, otherwise 400. |
| `listNodes({label?, after?, limit?})` | `GET /nodes[?label&after&limit]` | `Page<Node>` |
| `listEdges(ListOptions)` | `GET /edges[...]` | `Page<Edge>` |
| `allNodes(options without after)` | repeated `listNodes`, `after = page.next` until null | `AsyncGenerator<Node>` |
| `stats()` | `GET /stats` | `NamespaceStats` |
| `contradictions({limit?})` | `GET /contradictions[?limit=]` | `ConstraintEvent[]` |
| `compact({index?})` | `POST /compact[?index=]` | `CompactReport` |
| `tools()` | `GET /tools` → `.tools` | `ToolInfo[]` |
| `callTool(name, args = {})` | `POST /tools/{name}` body = args | `ToolResult` (`isError` included, nothing raised) |
| `tool(name, args = {})` | `callTool` | `structuredContent`, or the content texts joined by `\n`. When `isError` is set it raises `GrafenoError(400, "tool_error", text, {tool})`. |
| `check()` | `GET /check` | `CheckReport` |
| `rebuild()` | `POST /rebuild` | `RebuildReport` |
| `patchNode(id, NodePatch)` | `PATCH /nodes/{id}` | `NodeWithText` |
| `deleteNode(id)` | `DELETE /nodes/{id}` | void |
| `neighbors(id, {direction?, labels?, validAt?, knownAt?})` | `GET /nodes/{id}/neighbors?direction&label=a,b&valid_at&known_at` | `Neighbor[]` |
| `createEdge(EdgeInput)` | `POST /edges` | `{id}` |
| `getEdge(id)` | `GET /edges/{id}` | `Edge` |
| `deleteEdge(id)` | `DELETE /edges/{id}` | void |
| `invalidateEdge(id, at)` | `POST /edges/{id}/invalidate` `{at}` | `Edge` |
| `retractEdge(id)` | `POST /edges/{id}/retract` | `Edge` |
| `kHop(start, {depth?, direction?, filter?})` | `POST /k-hop` `{start, ...}` | `{node, hops}[]` |
| `path(from, to, {max_depth?, direction?, filter?})` | `POST /path` → `.path` | `Path \| null` |
| `subgraph(seeds, {depth?, direction?, filter?})` | `POST /subgraph` `{seeds, ...}` | `Subgraph` |
| `neighborhoods(seeds, {direction?, filter?})` | `POST /neighborhoods` | `Subgraph[]`. At most 8 roots (otherwise 400). A missing root fails the whole call. |
| `searchText(query, limit \| {limit?, index?, fragments?} = 10)` | `POST /search/text` `{query, limit, ...}` | `Hit[]` |
| `search(SearchInput)` | `POST /search` | `SearchHit[]` |
| `searchVector(embedding, limit \| VectorSearchOptions = 10, ef?)` | `POST /search/vector` `{embedding, limit, ef \| ...opts}` | `Hit[]` |
| `searchVectors(embeddings, VectorSearchOptions)` | `POST /search/vector` `{embeddings, ...}` | `Hit[][]` |
| `similar(node, VectorSearchOptions)` | `POST /similar` `{node, ...}` | `Hit[]` (the node itself is left out) |
| `recall(RecallInput)` | `POST /recall` | `Recalled[]` |
| `context(ContextInput)` | `POST /context` | `Context` |
| `query(query, params = {}, {idempotencyKey?, consistency?, split?, trace?})` | `POST /query` `{query, params, trace?: true}`, with headers `idempotency-key`, `x-grafeno-consistency`, `x-grafeno-split` | `QueryResult` |
| `algorithm(name, {args?, settings?, write?, column?, stats?})` | `POST /algo/{name}` body = options | `QueryResult` |
| `events(name, {since?, limit?})` | `GET /events/{name}[?since&limit]` | `EventPage` |
| `batch(ops)` | `POST /batch` `{ops}` | `BatchResult`. All or nothing. |
| `begin({readOnly?, timeoutSecs?})` | `POST /transactions` `{read_only, timeout_secs?}` | `Transaction` |
| `transaction(work, BeginOptions)` | `begin`, then `work(tx)`, then commit. If `work` throws, it rolls back (rollback errors are ignored) and throws again. | the value `work` returns |
| `resolve(name, label?)` | `GET /resolve?name&label` | `Node[]` |
| `duplicates({label?, min_score?, vectors?, limit?})` | `GET /duplicates?...` | `Duplicate[]` |
| `merge(keep, merge, {force?, functional?, strong_keys?})` | `POST /merge` `{keep, merge, ...}` | `MergeReport`. 409 with `details.conflicts` when the nodes disagree. |
| `mergeConflicts(keep, merge, opts)` | `POST /merge` `{..., dry_run: true}` → `.conflicts` | `Conflict[]` |
| `merges({node?, limit?})` | `GET /merges?...` | `MergeRecord[]` |
| `undoMerge(id, force = false)` | `POST /merges/{id}/undo` `{force}` | `MergeRecord` |
| `fuzzy(label, key, text, {limit?, measure?})` | `GET /fuzzy?label&key&q=text&...` | `FuzzyHit[]` |
| `matchRules()` | `GET /match-rules` | `MatchRule[]` |
| `setMatchRule(rule)` | `PUT /match-rules/{label}` body = rule without `label` | `MatchRule` |
| `deleteMatchRule(label)` | `DELETE /match-rules/{label}` | void |
| `match(label, props, {neighbors?, limit?, rule?})` | `POST /match` | `Match[]` |
| `matchPairs(label, limit?)` | `GET /matches?label&limit` | `{a, b, match}[]` |
| `extract({force?, source_labels?, entity_labels?, min_phrase_sources?, identifiers?})` | `POST /extract` | `ExtractReport` |
| `reviewQueue(limit?)` | `GET /review[?limit]` | `ReviewItem[]` |
| `resolveReview(key, {action: "link", node} \| {action: "create", label?} \| {action: "dismiss"})` | `POST /review/{key}` | `{node \| null}` |
| `addMentions(id, mentions, defaultLabel?)` | `POST /nodes/{id}/mentions` `{mentions, default_label}` | `ExtractReport` |
| `touch(ids)` | `POST /touch` `{ids}` | void |
| `weak({half_life_days?, threshold?, label?, limit?})` | `GET /weak?...` | `WeakMemory[]` |
| `archive(ids)` | `POST /archive` `{ids}` → `.archived` | number |
| `consolidation({older_than_days?, min_size?, limit?, labels?})` | `GET /consolidation?...&labels=a,b` | `ConsolidationGroup[]` |
| `summarize(SummaryInput)` | `POST /summaries` | `{id}` |

#### `Transaction`

Built by `Namespace.begin()`. It needs the `transactions` capability. The base
path is `/v1/{ns}/transactions/{id}`. Properties: `info: TransactionInfo` and
`id`.

| Method | HTTP | Returns |
| --- | --- | --- |
| `query(query, params = {})` | `POST {base}/query` `{query, params}` | `QueryResult` |
| `status()` | `GET {base}` | `TransactionInfo` |
| `commit()` | `POST {base}/commit` | void |
| `rollback()` | `POST {base}/rollback` | void |

A writing transaction holds the server's writer until it ends. If a statement
fails, the transaction is marked `failed`, and only `rollback` ends it.

### 1.4 Data shapes (exported types)

Every type below is exported from `index.ts`. `?` marks a field that may be
absent. The Python SDK must cover each one (see 2.6).

- **Scalars:** `Id = string`, `TimeInput = number | string`,
  `Props = Record<string, unknown>`, `Direction = "out" | "in" | "both"`,
  `Role = "read" | "write" | "admin"`, `SearchMode = "text" | "vector" | "hybrid"`,
  `Consistency = "local" | "bounded" | "linearizable"`,
  `InterchangeFormat = "graphml" | "nodes.csv" | "edges.csv"`.
- **Engine:** `About {product, version, api {version, supported[]}, layout,
  capabilities[], auth {token, accounts, open, password_sign_in},
  cluster {id, group} | null, legacy?}`.
- **Records:** `Node {id, labels, props, sources, created_at, updated_at,
  recorded_by?}`, `MemoryState {importance, accesses, last_access}`,
  `NodeWithText = Node + {text?, memory}`, `Edge {id, label, from, to, props,
  sources, valid_from|null, valid_to|null, recorded_at, expired_at|null,
  recorded_by?}`, `ReadManyInput {nodes?, edges?}`,
  `ReadManyResult {nodes: (NodeWithText|null)[], edges: (Edge|null)[]}`,
  `Neighbor {node, edge}`, `Path {nodes, edges}`, `Subgraph {nodes, edges}`,
  `Page<T> {items, next|null}`, `ListOptions {label?, after?, limit? 1..1000 default 100}`.
- **Inputs:** `NodeInput {id?, labels, props?, sources?, text?, embedding?}`,
  `NodePatch {props?, remove_props?, add_labels?, remove_labels?, text?|null,
  embedding?|null, importance?}` (`null` removes text or embedding; a `null`
  inside props is stored as a value), `EdgeInput {from, label, to, props?,
  sources?, valid_from?, valid_to?}` (`from`/`to` may be `$ref` in a batch),
  `EdgeFilter {labels?, valid_at?, known_at?}`.
- **Batch:** `BatchOp` is tagged by `op`: `create_node {ref?, node}`,
  `upsert_node {ref?, node with id}`, `update_node {id, patch}`,
  `delete_node {id}`, `create_edge {edge}`, `delete_edge {id}`,
  `delete_edges_from {from, label?}`, `invalidate_edge {id, at}`,
  `retract_edge {id}`. `BatchResult {results: record[], refs: {"$name": id}}`.
- **Search:** `Hit {node, score, fragments?}`, `Fragment {field, text,
  matches: [start,end)[]}`, `TextSearchOptions {limit?, index?, fragments?}`,
  `VectorFilter {labels?, props?}`, `VectorSearchOptions {limit?, ef?, index?,
  filter?}`, `SearchInput {text?, index?, embedding?, vector_index?, mode?,
  fusion?: "rank"|"weighted", k?, text_weight?, limit?, candidates?, fragments?}`,
  `SearchHit {node, score, text_rank?, text_score?, vector_rank?, similarity?, fragments?}`.
- **Recall and context:** `Expansion {depth? (1), direction?, filter?, decay?
  (0.5), seeds? (5), hubs? (1), fanout? (100)}`, `Ranking {importance_weight?,
  recency_weight?, half_life_days?}`, `RecallInput {text?, embedding?, limit?,
  labels?, candidates?, expand?: bool|Expansion, include_archived?, ranking?:
  bool|Ranking, touch?, index?, vector_index?, mode?, fusion?, k?, text_weight?}`,
  `Signal` tagged by `kind`: `text {rank, score}`, `vector {rank, similarity}`,
  `graph {seed, hops}`, `memory {importance, recency}`. Also
  `Recalled {node, score, signals}`, `ContextInput = RecallInput + {budget?,
  fact_share?, max_facts?, facts?: EdgeFilter}`, `ContextItem {node, name,
  labels, text, score, sources, truncated}`, `ContextFact {edge, from, label,
  to, text}`, and `Context {items, facts, tokens, rendered}`.
- **Queries:** `QueryOptions {idempotencyKey?, consistency?, split?:
  "auto"|"on"|"off", trace?}`, `QueryResult {columns, rows: unknown[][],
  stats: WriteStats, profile?: PlanStep[], trace?: Trace, split?: {parts, here}}`,
  `WriteStats {nodes_created, nodes_deleted, edges_created, edges_deleted,
  edges_retracted, properties_set, labels_added, labels_removed}`,
  `PlanStep {step, operation, details, rows?, reads?, time_ms?}`,
  `Trace {format, steps: {step, clause}[], events: TraceEvent[], cut}`.
  `TraceEvent = {seq, step} &` one of `anchor {node, via}`, `expand {from, to,
  edge?, edges?}`, `keep {node, edge?}`, `drop {node?, edge?, nodes?, reason:
  "pattern"|"edge pattern"|"edge used"|"condition", condition?}`, `row {index,
  nodes, edges}`.
- **Transactions:** `TransactionInfo {id, read_only, started_at, timeout_secs,
  statements, failed|null}`, `BeginOptions {readOnly?, timeoutSecs?}`.
- **Algorithms:** `AlgorithmInfo {name, arguments, columns, description}`,
  `AlgorithmOptions {args?, settings?, write?, column?, stats?}`. With `stats`,
  the columns are `[column, count, min, max, mean, sum]`. Passing `mode` in
  `settings` is refused by the server: use `stats`/`write` instead.
- **Events:** `EventValues {before?, after?, changed?, text?, vector?,
  vector_changed?, subscriptions}`, `ChangeEvent {seq, op:
  created|updated|deleted, node?, edge?, labels, at, by?, values?, ...extra}`,
  `EventPage {changes, last, oldest, gap, through}`. To read on, call
  `since = through`.
- **Administration:** `NamespaceInfo {name, nodes, edges, created_at,
  description?}`, `NamespaceStats {name, nodes, edges, node_labels,
  edge_labels, texts, text_terms, vectors, vector_dimension|null}`,
  `CheckReport {namespace, nodes, edges, texts, vectors, dangling_links,
  problems}`, `RebuildReport {namespace, nodes, edges, texts, vectors,
  dropped_edges, dropped_texts, dropped_vectors}`, `DumpStats {namespaces,
  nodes, edges}`, `InterchangeStats {nodes, edges, failed, errors?}`,
  `ConstraintEvent {constraint, action, new_edge, old_edge, replacement?,
  at?, recorded_at, by?}`, `CompactReport {vectors, dangling_before,
  unreachable_before, unreachable_after}`.
- **Memory tools:** `ToolInfo {name, title?, description, inputSchema,
  annotations?}`, `ToolResult<T> {content: {type, text}[], structuredContent?,
  isError}`. These keep the camelCase names from MCP, as on the wire.
- **Resolution and memory:** `Duplicate {a, b, score, reasons, conflicts}`,
  `Conflict {kind: strong_key|labels|property|edge, key, kept, merged}`,
  `MergeOptions {force?, dry_run?, functional?, strong_keys?}`,
  `MergeReport {id, kept, merged, edges_moved, edges_dropped, conflicts}`,
  `MergeRecord {id, kept, merged, at, by, forced, conflicts, kept_before,
  merged_before, moved, dropped, undone_at, undone_by}`, `Measure` (tagged by
  `measure`: `exact|edit|jaro|jaro_winkler|tokens|lcs|soundex|phonetic_es`;
  `dice|jaccard {n?}`; `date {days?}`; `number {tolerance?}`),
  `FieldRule = {key, weight?} & Measure`, `MatchRule {label, strong_keys?,
  fields?, neighbors?, same? (0.9), review? (0.75)}`, `FieldScore {key,
  measure, record, node, similarity, weight}`, `Match {node, score, decision:
  same|review|different, decided_by|null, fields, neighbors|null}`,
  `FuzzyHit {node, score}`, `ExtractReport {read, unchanged, mentions, linked,
  created, queued, found}`, `ReviewItem {key, kind: phrase|ambiguous, value,
  occurrences {source, start, end, surface}[], candidates}`,
  `WeakMemory {node, strength, memory}`, `ConsolidationGroup {entity,
  memories}`, `SummaryInput {text, sources, about?, name?, labels?
  (["Summary"]), embedding?, archive_sources? (true)}`.
- **Access:** `Grant {namespace, role}`, `AccessKey {name, grants, owner,
  own_only, description?, created_at?}`, `Account {name, kind: user|service,
  has_password, grants, roles, superuser, owner, own_only, disabled,
  expires_at?, attributes?, description?, created_at}`, `PrivilegeObject`
  (tagged by `on`: `server`, `namespace {namespace}`, `label {namespace, label,
  edges?}`, `property {namespace, label, property}`), `Privilege {action,
  object, deny?}`, `Policy {namespace, label?, applies?: read|write|all,
  condition: {kind: recorded_by_caller} | {kind: property, key, equals:
  {from: caller} | {from: attribute, name} | {from: value, value}}}`,
  `AuditEvent {seq, at, kind, account?, via?, address?, target?, outcome:
  ok|refused|failed, detail?}`, `AuditPage {events, last, oldest, gap}`,
  `RoleDefinition {name, privileges, grants, roles, policies?, description?,
  created_at}`, `PrivilegeCatalog {server, namespace, label, property,
  built_in}`, `KeyScope {namespaces?, read_only?}`, `SessionTokens
  {access_token, expires_in, refresh_token, refresh_expires_in, session,
  account}`, `SessionInfo {id, account, created_at, expires_at,
  refresh_expires_at, refreshed_at?, address?, current}`, `AuthStatus {open,
  setup, password_sign_in}`.
- **Options:** `GrafenoOptions` (see 1.3).

### 1.5 Wire protocol

**Request** (`#sendOnce`):

- URL: `member_url + path`. The path already contains the query string.
  Path segments use `encodeURIComponent`. Query strings are built like
  `URLSearchParams`: keys whose value is undefined are skipped, values become
  strings, and lists are joined with `,` (`label`, `labels`, `ns`).
- JSON body: `JSON.stringify(body)` with `content-type: application/json`.
  Keys whose value is `undefined` are dropped; `null` is sent as null. A
  request with no body sends no content-type. Raw bodies use their own type:
  `application/x-ndjson`, `application/xml`, `text/csv`.
- Headers:
  - `authorization: Bearer <token>` when there is a token (a server token, a
    key secret, or a session access token, which starts with `gfs_`; key
    secrets start with `gfk_`).
  - `x-grafeno-consistency: <c>` when the client has a consistency set.
  - `x-grafeno-after: <position>` when `readYourWrites` is on and the position
    is above 0.
  - Per-call extras, which win over the defaults: `idempotency-key`,
    `x-grafeno-consistency`, `x-grafeno-split` (from `Namespace.query`).

**Response:**

- Every response, error or not, may carry `x-grafeno-position`. If it is a
  safe integer larger than the current position, it becomes the new position.
- A 2xx status means success. `request()` parses the body as JSON, and an empty
  body gives `undefined` (Python: `None`). `backup` reads bytes, and
  `export`/`exportAs` read text.
- Any other status is an error. The body is parsed as
  `{"error": {"code", "message", ...details}}`. The client raises
  `GrafenoError(status, code ?? "http", message ?? (body text || statusText), details)`.
  If the body is not JSON, the error has the `http` code and the raw text.

**Session renewal** (`#send`): if a request fails with code
`session_expired`, the client holds a refresh token, and the path does not
start with `/v1/auth/`, the client calls `refreshSession()` once and sends the
request once more. A second failure is raised.

### 1.6 Cluster behavior

- **Member choice.** The client keeps `current`, an index into the URL list
  that starts at 0. With `spread`, `current` moves to the next member before
  each request. The request is tried on `current`, then on each following
  member in turn, wrapping around, at most once per member.
- **Failover.** Only a transport failure (fetch throws: refused, reset, DNS)
  moves the request to the next member. An HTTP error response does not move
  it: that response is final. When a member answers, `current` becomes that
  member, so later requests stay there. When every member fails, the client
  raises `GrafenoError(0, "network", "request to Grafeno failed: <url>: <err>; ...")`.
  Note that a request may be resent after the first member received it. Writes
  that must not run twice should use an idempotency key.
- **Read your own writes.** The client remembers the highest
  `x-grafeno-position` it has seen and sends it as `x-grafeno-after`. Any
  member then waits until it has applied that position, so the client's own
  writes are visible on followers. This is tested with `spread`.
- **Consistency** applies to the client or to one statement: `local` (the
  default; what this member has applied), `bounded` (sent to the leader when
  the member lags far behind), `linearizable` (sees every write acknowledged
  before it, through the leader). A single server ignores it.
- **Idempotency.** A `query` sent again with the same `idempotency-key` runs
  only once, and later sends return the first result. The test sends a keyed
  write three times and the count grows by one.
- **Split reads.** `x-grafeno-split: on|off|auto` (the default is auto). The
  result has `split: {parts, here}`. With 3 members and `on`,
  `parts === 3`.
- **Followers forward writes** to the leader. `cluster()` shows `role`
  (`"leader"`, ...), the leader, positions and voters.
- **What the cluster test checks:** writes made through a follower-first URL
  order are visible at once; a keyed write runs once; linearizable counts are
  right; with spread, each write is visible to the next read; a split read has
  3 parts; after the member in use is killed, a write eventually succeeds, and
  `client.url` changes to a different member.

### 1.7 The test engine and test suites

- **Finding the engine** (`test/engine.ts`): first the `GRAFENO_BIN`
  environment variable. If it is not set, a debug build checked out next to
  the repository, at `<parent of grafeno-sdk>/grafeno/target/debug/grafeno[.exe]`,
  when that file exists. Otherwise `grafeno[.exe]` from PATH.
- **Starting a single server:** `grafeno serve --memory --addr 127.0.0.1:0
  --token <token>` (plus `--config <toml>` when needed). The test reads stderr
  until the whole line `listening on (http://\S+)\r?\n` arrives (a chunk can
  end in the middle of the port), takes that URL, and fails if the process
  exits first. At the end it kills the process and waits for it to exit.
- **client.test.ts** enables events with a config file containing
  `[events]\nenabled = true`. It covers: full-text index and hybrid search
  (fragments, `text_rank`), vector indexes with filters, `searchVectors` and
  `similar`, algorithms (`articulationPoints`, `distanceField` args, diffusion
  `stats`, kCore `write` returning a count, `settings.mode` refused), traced
  queries, event subscriptions with values, explicit transactions (invisible
  before commit, rollback on error, read-only snapshot, `status().statements`),
  health and a 401 `unauthorized` error, note sync through batch with `$note`
  refs and `delete_edges_from`, recall signals and the format of
  `context.rendered`, `invalidateEdge` with ISO time to microseconds and
  `validAt` neighbors, namespace administration (pagination, `allNodes`,
  check, rebuild, export/import of 8 lines, import of garbage giving 400,
  create giving 409 `conflict`, describe null, drop, get giving 404), GQ
  queries (400 `invalid_query`), memory (resolve, duplicates, merge/undo,
  mergeConflicts, fuzzy, match rules, extract, review queue, merge 409 with
  `details.conflicts`, importance, touch, weak, consolidation, summarize,
  archived recall), recall hub damping (only with `recall.hubs`), errors
  (404 `not_found`, 400 `invalid`), readMany (513 ids give 400),
  neighborhoods equal to subgraphs (9 roots give 400), GraphML/CSV round
  trips, and memory tools (only with `tools`).
- **accounts.test.ts**: sign-in (bad password gives 401), the `onSession`
  call count, `whoami.via.kind == "session"`, 403 on other namespaces,
  refresh, a client built from kept tokens, `sessions()[0].current`, a
  read-only key, sign-out (other clients get 401, keys outlive the session),
  roles and grants (the result message strings), `SHOW PRIVILEGES` through
  `query`, `expires_at` in the past giving 401, record policies with
  attributes (denied property returned as `null`), and the audit log.
- **cluster.test.ts**: 6 free ports and 3 members, each started with
  `grafeno serve --config member-N.toml`. Each TOML has `db`, `addr`,
  `token`, `studio = false` and `[cluster] id, addr, secret, voters = [1,2,3],
  tick_ms = 20, peers = [{id, addr, api}, ...]`. The test polls up to 30 s
  (every 100 ms) for a leader, then runs the checks in 1.6.
- **contract.test.ts**: runs one test per binary in `GRAFENO_CONTRACT_BINS`
  (split on the OS path delimiter, `:` or `;`; default: the engine above).
  Each test calls `connect()` and then uses only features that `supports()`
  allows. It also has three tests without a server, which use a fake `fetch`
  that maps paths to `[status, body]` (unknown paths give 404 `not_found`):
  an engine speaking only API `[8, 9]` gives `incompatible`, status 0, and a
  message containing `9.0.0`; an engine with only `/health` 0.1.0 gives
  legacy `About`, `supports("audit")` true and `supports("settings")` false;
  unknown capabilities such as `teleport` are accepted.

---

## Part 2: the Python design

These are implementation decisions, not claims that a Python implementation or
release pipeline already exists. This task changes documentation only.

### 2.1 Package, versions and dependencies

- Import package and intended distribution name: **grafeno**, under
  `python/src/grafeno/`. Registry availability must be checked before publishing;
  it does not change the import name.
- Support **Python 3.11 and later**. Test 3.11, 3.12, 3.13, 3.14 and 3.15;
  3.11 is the minimum supported language target. Use standard-library dataclasses,
  typing and TOML support without requiring pydantic.
- HTTP library: **httpx >=0.27,<1**, the only runtime dependency. It supplies
  synchronous and asynchronous connection pools, matching request/response
  types and `MockTransport` for deterministic contract tests.
- Build with hatchling; ship `py.typed`. Keep the Python version independently
  in `_version.py`, initially `CLIENT_VERSION = "0.1.0"`.
  `API_VERSIONS = (1,)`; copy the 42 legacy capability names in source order.
- Follow the repository's separate SDK versioning and `python-v<version>`
  release-tag convention. Publishing and CI configuration are follow-up work.

### 2.2 Module layout

```text
python/
  pyproject.toml
  README.md
  CHANGELOG.md
  LICENSE-MIT
  LICENSE-APACHE
  docs/DESIGN.md
  src/grafeno/
    __init__.py       public re-exports and __all__
    _version.py       Python CLIENT_VERSION
    _constants.py     API_VERSIONS and LEGACY_CAPABILITIES
    _models.py        dataclasses, scalar aliases, enums as Literal unions
    _codec.py         model conversion, UNSET, wire aliases, unknown fields
    _errors.py        GrafenoError hierarchy and HTTP error decoding
    _core.py          URL/header construction, member order, position,
                      capability negotiation and session state
    _sync.py          Grafeno, Namespace, Transaction using httpx.Client
    _async.py         AsyncGrafeno, AsyncNamespace, AsyncTransaction
    py.typed
  tests/
    engine.py        binary discovery and process/cluster lifecycle helpers
    conftest.py      isolated temporary server fixtures
    test_unit.py    HTTP mocks, encoding, models, refresh and failover
    test_contract.py capability-gated cases for GRAFENO_CONTRACT_BINS
    test_client.py  graph/search/memory/transaction integration cases
    test_accounts.py authentication and authorization cases
    test_cluster.py three real members, consistency and failover
    test_parity.py  corresponding sync/async API and wire behavior
```

The shared core decides paths, bodies, headers, error classes and state changes.
It performs no network I/O. Sync and async layers perform their own small I/O
loops, delegating these decisions to the core. Response-model conversion belongs
in the codec, not in the HTTP transport. Namespace and transaction handles share
their parent client's transport and state.

### 2.3 Sync and async API

Provide both `Grafeno`, `Namespace`, `Transaction` (blocking) and
`AsyncGrafeno`, `AsyncNamespace`, `AsyncTransaction` (awaitable I/O).
Async clients do not run blocking calls in an executor or invoke `asyncio.run`.
Local operations such as `namespace()`, `supports()` and property access stay
synchronous on both clients. `all_nodes()` returns an iterator or async iterator.

Clients implement `with` / `async with` and `close()` / `aclose()`.
A client owns its HTTP pool unless a caller supplies `http_client=`; a supplied
pool remains the caller's responsibility. Handles never close the parent pool.

`begin(read_only=False, timeout_secs=...)` returns a transaction handle.
`transaction(...)` is a Python context manager instead of the TypeScript
callback: commit on normal exit; on an exception, attempt rollback and preserve
the original exception if rollback also fails. Async cancellation must also
attempt cleanup with a bounded, shielded rollback. Do not silently replay an
entire transaction or report a failed commit as success. As in TypeScript, a
commit failure propagates; automatic rollback after that failure is not promised.
`info` is the initial snapshot; `status()` fetches a new model.

A client is intended for one sequential workflow; do not promise thread safety or
concurrent mutation of authentication state. An async client belongs to one event
loop. Applications that overlap requests must serialize sign-in, refresh and
sign-out; no automatic refresh coalescing is promised in the first version.
This avoids claiming stronger concurrency guarantees than TypeScript provides.

### 2.4 Typing decision: dataclasses

Choose **standard-library dataclasses**, rather than pydantic, for named request
and response records. They provide attribute access and type annotations without
an additional runtime dependency or coercing JSON values. Scalar aliases and
tagged unions use `TypeAlias`, `Literal` and ordinary unions; generic records
`Page[T]` and `ToolResult[T]` use the Python 3.11 `Generic[T]` syntax.

Every named interface in section 1.4 becomes a corresponding dataclass unless it
is an options record replaced by keyword arguments (see 2.6). Tagged variants of
`BatchOp`, `Signal`, `TraceEvent`, `PrivilegeObject`, `Measure` and policy
conditions become dataclasses combined under the original exported union name.
`FieldRule` combines a field key/weight with each measure variant.
Request methods also accept mappings for direct JSON interoperability.

Conversion rules are part of the contract:

- Preserve wire names. Use Python `from_` for a field named `from`, with an
  explicit codec alias. Likewise map `input_schema`, `structured_content` and
  `is_error` to MCP's `inputSchema`, `structuredContent` and `isError`.
  Never rename keys inside arbitrary `props`, query rows, tool data or settings.
- Use an exported `UNSET` sentinel for optional-but-absent fields. Omit it during
  serialization; preserve `None` as JSON null. A nullable required field such
  as `Edge.valid_to` is always present, even when null. This distinction is
  essential for patches, account expiration and namespace descriptions.
- Keep unknown response keys in an `extra` mapping on each record. Provide
  `from_dict()` / `to_dict()` conversion with recursive round trips, including
  nested records. Known fields take precedence over colliding `extra` keys.
  An unrecognized tagged-union variant remains a raw mapping, rather than
  breaking forward compatibility.
- Preserve integer microseconds as Python `int`; retain ISO strings where the
  API sends them. Do not implicitly construct datetime or UUID objects.
  `Id = str`, `TimeInput = int | str`, `Props = dict[str, Any]`.
- Decode only declared record fields into models. Heterogeneous `QueryResult.rows`,
  arbitrary properties, error details, `settings()`, `cluster()`, and generic
  tool structured content remain ordinary JSON values.
- `request()` is the raw JSON escape hatch and does not construct models.
  Convenience methods decode their declared results. Anonymous result objects
  such as `{id, created}` get small documented response dataclasses.
- Dataclasses are not a new server-validation layer: leave semantic checks such
  as label validity, vector dimensions, privileges and server capability support
  to the engine. Conversion failures are local exceptions, not HTTP errors.

Pydantic could preserve extra fields when configured, but its validation and
coercion machinery is unnecessary here. Dataclasses require explicit conversion;
the shared codec and focused round-trip tests make that cost visible and keep it
in one module.

### 2.5 HTTP and error behavior

Constructor options mirror `GrafenoOptions` in Python spelling:
`url: str | Sequence[str]`, `token=None`, `consistency=None`,
`read_your_writes=True`, `spread=False`, `session=None`, `on_session=None`.
Add `http_client=None` (an httpx Client/AsyncClient) and configurable `timeout`.
The default is `httpx.Timeout(connect=10.0, read=None, write=None, pool=None)`;
this bounds connection failover without cutting off long queries. Injecting an
HTTP client supplies its transport; the SDK applies the selected request timeout.
Callbacks are synchronous on both clients and receive `SessionTokens | None`.

Use UTF-8 JSON and the request/response rules in 1.5. Explicit `body=None` sends
JSON null; omitted body (`UNSET`) sends no body or content-type. Binary backup
returns `bytes`; exports return `str`. Preserve raw import bodies and content
types. Follow redirects to match default fetch behavior; test redirect handling
separately from cluster failover.

Path segments use percent encoding equivalent to `encodeURIComponent`
(`urllib.parse.quote(value, safe="!'()*")`). Query values encode booleans as
lowercase `true`/`false`, retain zero and empty strings when the TypeScript
method does, and omit absent optional arguments. Preserve the method-specific
comma joining and the `sessions("")` omission. Exact query-string byte spelling
need not match JavaScript when decoding gives the same values.

Fail over on an httpx transport failure before response headers arrive, once per
configured member, without status-based retries or background discovery.
Use streamed response acquisition internally, then read and close the body:
this keeps body-read failures outside the failover loop, matching fetch.
A later body-read failure propagates as the original httpx exception, and malformed
successful JSON raises a decoding error. Do not treat either as permission to
replay a write. Preserve the header snapshot across members within one attempt.
A session refresh begins a new attempt with the new token and current position.
Do not invent idempotency keys, retry delays or automatic HTTP 5xx retries.

Error hierarchy:

```text
GrafenoError(Exception)          status, code, message, details
  NetworkError                  status 0, code network
  IncompatibleError             status 0, code incompatible
  APIError                      HTTP response errors, and matching local refusals
    BadRequestError             HTTP 400
      ToolError                 code tool_error, status 400
    AuthenticationError         HTTP 401
    PermissionDeniedError       HTTP 403
    NotFoundError               HTTP 404
    ConflictError               HTTP 409
    ServerError                 HTTP 5xx
```

Unknown HTTP statuses use `APIError`; unknown error codes are retained unchanged.
`str(error)` returns its message. Preserve every extra server error field in
`details`; chain the last transport exception on `NetworkError`.
Local `refresh_session()` without tokens raises `AuthenticationError(401,
"unauthorized", "not signed in")`. `tool()` raises `ToolError` for a tool-level
refusal, while `call_tool()` returns its envelope. Empty URL lists raise
`ValueError`. Transport body-read, JSON decoding, serialization and application
callback exceptions remain their native errors; `GrafenoError` does not cover
every possible Python failure.

### 2.6 Naming and export mapping

Re-export the three constants, six client/handle classes, error hierarchy,
`UNSET`, and every data-record or union name listed in 1.4 from `grafeno`.
Python additions are explicitly separate from the TypeScript export inventory.

Methods map one-to-one to snake_case: `readMany → read_many`,
`kHop → k_hop`, `privilegesOf → privileges_of`, and so forth.
`import` becomes `import_`; `export` stays `export`.
Client-side camelCase options become keyword-only snake_case arguments:
`idempotency_key`, `read_only`, `timeout_secs`, `valid_at`, `known_at`,
`default_label`, `read_your_writes`, `on_session`.
Use `from_` in Python parameters and serialize as `from`.

Input methods accept their model or a mapping as the positional input, or explicit
typed keyword arguments, e.g. `create_node(labels=["Note"], text="...")`.
Do not combine a positional input with field kwargs: raise `TypeError` for that
ambiguous call. Keyword arguments use `UNSET` where omission differs from null.
Keep positional identifiers and query text positional. `search_text(query,
limit=10, *, index=UNSET, fragments=UNSET)` and the analogous
`search_vector(embedding, limit=10, *, ef=UNSET, index=UNSET, filter=UNSET)`
replace the TypeScript numeric-or-options overloads.

`GrafenoOptions`, `QueryOptions`, `BeginOptions`, `ListOptions`,
`TextSearchOptions`, `VectorSearchOptions` and `AlgorithmOptions` remain
exported dataclasses for configuration/type reuse. Public calls expose equivalent
keyword arguments; an options model can be expanded through its Python-keyed
mapping helper (separate from wire-keyed `to_dict()`). `GrafenoOptions.fetch`
is replaced by `http_client`; no fetch emulation is provided.

`transaction(work)` maps to the context manager described above.
`Namespace(client, name)` and `Transaction(client, base, info)` remain constructible,
although `namespace()` and `begin()` are the normal factories.
There are no missing TypeScript export families or deferred method families.

### 2.7 Verification plan for implementers

Use pytest and the anyio pytest plugin (pin the asyncio backend unless Trio is
added explicitly); use mypy and ruff as development tools. No engine is needed
for transport/model unit tests.

- Port the three fake-engine contract cases and the capability-gated real-engine
  matrix. Split `GRAFENO_CONTRACT_BINS` on `os.pathsep`, discarding empty entries.
  Preserve the TypeScript distinction between a missing variable and a set empty
  one. Report each engine version and enabled/skipped capability.
- Port the client, accounts and three-member cluster scenarios in 1.7. Keep the
  broad client suite against a current engine; it contains newer features without
  capability guards and is not itself the legacy compatibility matrix.
- Discover the binary from `GRAFENO_BIN`, then
  `Path(__file__).resolve().parents[3] / "grafeno/target/debug/grafeno[.exe]"`
  for `python/tests/engine.py`, then PATH. Make this independent of working
  directory. A supplied executable path need not be a repository sibling.
- Start real processes with temporary config/data paths and ephemeral loopback
  ports. Collect stderr through a complete listening line; handle spawn failures,
  early exits and a 30-second startup deadline. Always terminate/wait, escalate
  only for a stuck test child, and remove owned temporary files.
- Test request headers, encoding, empty bodies, explicit null, malformed JSON,
  unknown fields and union tags, header-time versus body-time transport failures,
  one session renewal, HTTP errors without failover, and safe-integer positions.
  Verify model `to_dict()` results against TypeScript-shaped fixtures.
- Verify sync/async public parity with documented exceptions for lifecycle methods,
  iterators and transaction context managers. Verify identical wire requests and
  results after model serialization for representative calls from every family.
- Cluster tests should deliberately identify a follower from status before
  ordering URLs, unlike the current TypeScript test's reverse-order assumption.
  Test `read_your_writes=False` header omission and the first spread request
  starting on the second member with mocks.

### 2.8 Source traceability and handoff

The contract was checked against `typescript/src/index.ts` (CLIENT_VERSION
0.2.2), `typescript/test/{accounts,client,cluster,contract}.test.ts`,
`typescript/test/engine.ts`, `typescript/README.md`,
`typescript/CHANGELOG.md` and the root `README.md`.
Sections 1.2–1.4 cover every exported constant, class, interface and type;
section 1.3 covers every public method and property, including `request()`.

The CHANGELOG identifies 0.2.2's tools, contradictions, compaction, interchange
and recall hub controls; it does not imply that older engines support those
features. Capability checks remain caller-controlled. Methods do not perform
implicit `connect()` or reject calls based on an unpopulated capability cache.

Implementation tasks should follow the dataclass choice above, preserve raw JSON
through `request()` and model conversion, and keep the cluster/session state
machine shared. No implementation files or TypeScript changes belong to this task.
