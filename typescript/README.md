# @grafenodb/client

The TypeScript SDK for [Grafeno](https://github.com/grafenodb/grafeno), the
graph engine for agent memory and knowledge. It speaks the engine's HTTP API
(`grafeno serve`), has no dependencies and uses the global `fetch`; it runs
on Node.js 22.18 or later, and in browsers and other runtimes with `fetch`.

```bash
npm install @grafenodb/client
```

```ts
import { Grafeno } from "@grafenodb/client";

const grafeno = new Grafeno({ url: "http://127.0.0.1:7810", token: process.env.GRAFENO_TOKEN });
const vault = grafeno.namespace("vault-123");

await vault.batch([
  { op: "upsert_node", ref: "$note", node: { id: noteId, labels: ["Note"], props: { title }, text } },
  { op: "delete_edges_from", from: "$note", label: "links_to" },
  ...linkedIds.map((to) => ({ op: "create_edge" as const, edge: { from: "$note", label: "links_to", to } })),
]);

const context = await vault.context({ text: question, budget: 1500 });
prompt += context.rendered;

// GQ queries and graph algorithms.
const people = await vault.query("MATCH (p:Person) WHERE p.age > $age RETURN p.name", { age: 30 });
const ranked = await vault.algorithm("pageRank", { settings: { labels: "Person" } });
await vault.algorithm("louvain", { write: "community" });
const cores = await vault.algorithm("kCore", { stats: true }); // [column, count, min, max, mean, sum]
const field = await vault.algorithm("distanceField", { args: [[exitId]] }); // nearest exit per node
```

Users sign in with a password; the client renews the session by itself
and tells the application the new tokens to keep:

```ts
const client = new Grafeno({ url, onSession: (tokens) => save(tokens) });
await client.signIn("ana", password);
// Later, from kept tokens:
const again = new Grafeno({ url, session: load(), onSession: save });
await again.signOut();
```

`createKey({ name, scope: { read_only: true } })` makes a key of the
signed-in account; `accounts()`, `createAccount()`, `changeAccount()`
and `rotateKey()` manage the rest.

For a cluster, pass several members: the client uses one, moves to the
next when it does not answer, and reads its own writes on any of them (it
sends the last `position` it saw). Reads can ask for more consistency, and
a write with an idempotency key runs once however often it is retried:

```ts
const cluster = new Grafeno({ url: ["http://10.0.0.1:7810", "http://10.0.0.2:7810", "http://10.0.0.3:7810"], token });
const ns = cluster.namespace("vault-123");
await ns.query("CREATE (:Note {title: $t})", { t: "hi" }, { idempotencyKey: crypto.randomUUID() });
await ns.query("MATCH (n:Note) RETURN count(n)", {}, { consistency: "linearizable" });
// Split a costly read across the members (`split` in the result says so).
await ns.query("MATCH (p:Person) RETURN p.city, count(*)", {}, { split: "on" });
```

`spread: true` starts each request on the next member, spreading reads
over the cluster.

Field names follow the API (snake_case); see
[the server README](https://github.com/grafenodb/grafeno/blob/main/crates/grafeno-server/README.md) for every endpoint.
Errors are thrown as `GrafenoError`, with the HTTP `status` and the API's
`code` (and `retryAfter` when the server said how long to wait).

## Versions and capabilities (15.3)

The client is the published contract of the HTTP API. It has its own
version (`CLIENT_VERSION`, 0.5.0) and speaks the API versions in
`API_VERSIONS` (`[1]`). Before using an engine, check it:

```ts
const grafeno = new Grafeno({ url, token });
const about = await grafeno.connect(); // fails with `incompatible` if no API version is shared
console.log(about.version, about.api.version, about.capabilities);
if (grafeno.supports("audit")) showAuditLog();
if (grafeno.supports("cluster.groups")) showPlacement();
```

`connect()` reads `GET /v1/about`; an engine from before it (0.1.0) is told
from `/health` (`about.legacy`, with the capabilities of that time), so the
same client works with it. Offer only what `supports()` allows, rather
than failing on an older engine. `settings()` reads what a server runs with
(superusers). `test/contract.test.ts` runs the client against the real
engine binaries listed in `GRAFENO_CONTRACT_BINS` (the CI gives it every
published engine release, and the engine's own CI runs it against the
engine being built).

## Development

```bash
npm ci
npm run build
npm test
```

The tests start a real engine (`grafeno serve`, in memory or over a
temporary file): the one in `GRAFENO_BIN`, else a debug build of the
engine checked out next to this repository (`../grafeno`, built with
`cargo build -p grafeno-server`), else `grafeno` from the PATH (see
`test/engine.ts`). Tests of what an engine lacks are skipped on it
(`test/storage.test.ts` needs an engine after 0.5.3). Releases are tagged
`typescript-v<version>`, and the `publish` workflow publishes
them to npm; see the repository's README.

## Read nodes and edges together

```ts
const records = await vault.readMany({ nodes: [noteId, otherId], edges: [edgeId] });
```

One request reads one snapshot, preserving input order and duplicate IDs. Missing
records are `null`; nodes include the same text and memory fields as `getNode`.
The server accepts at most 512 IDs across both lists and requires read access to
that namespace. This is a read operation, separate from the writing `batch` API.
See the [method and measurements](https://github.com/grafenodb/grafeno/blob/main/docs/read-many.md).

## Roles and grants (14.3)

```ts
const admin = new Grafeno({ url, token });
await admin.putRole("team-reader", { description: "reads the teams" });
await admin.grant(["read", "export"], { on: "namespace", namespace: "team-*" }, ["team-reader"]);
await admin.grant(["read"], { on: "namespace", namespace: "team-secret" }, ["team-reader"], { deny: true });
await admin.grantRoles(["team-reader"], ["ana"]);
const held = await admin.privilegesOf("team-reader"); // {columns, rows}
await admin.changeAccount("ana", { expires_at: "2027-01-01" });
```

`revoke`, `revokeRoles`, `roles`, `role`, `deleteRole` and
`privilegeCatalog` complete them. Roles take record `policies` (14.4), and
`changeAccount(name, { attributes: { team: "red" } })` sets what they compare
with; GQ access statements (`GRANT …`, `SHOW
USERS`) also run through `namespace(…).query`.

## The audit log (14.5)

```ts
const page = await admin.audit({ since: 0, limit: 100 }); // {events, last, oldest, gap}
for (const event of page.events) console.log(event.seq, event.kind, event.target, event.outcome);
```

It needs the `audit` privilege.

## Expand neighborhoods together

```ts
const around = await vault.neighborhoods([noteId, otherId], {
  filter: { valid_at: "2026-06-01" },
});
```

Up to eight roots return separate depth-one subgraphs in their original order,
using one snapshot. A missing root fails the batch, matching `subgraph`.
Studio uses this operation for graph expansion. See [English](https://github.com/grafenodb/grafeno/blob/main/docs/graph-expansion.md)
or [Español](https://github.com/grafenodb/grafeno/blob/main/docs/expansion-grafo.md) for compatibility and measurements.

## Hyperedges

Facts that relate two or more nodes at once, each in a role, for engines
with the `hyperedges` capability (0.5 and later):

```ts
const { refs, hyperedge_refs } = await team.batch([
  { op: "create_node", ref: "$ana", node: { labels: ["Agent"], props: { name: "Ana" } } },
  { op: "create_node", ref: "$task", node: { labels: ["Task"], props: { name: "T-1" } } },
  { op: "create_hyperedge", ref: "$decision", hyperedge: {
      label: "decision",
      participants: [{ node: "$ana", role: "proposer" }, { node: "$task", role: "subject" }],
      props: { status: "approved" },
  } },
]);
const decision = await team.getHyperedge(hyperedge_refs!.$decision);
const shared = await team.findHyperedges([refs.$ana, refs.$task]);           // with both
const exact = await team.findHyperedges([refs.$ana, refs.$task], { exact: true }); // only them
const ofAna = await team.nodeHyperedges(refs.$ana, { labels: ["decision"] });
await team.deleteNode(refs.$task, { hyperedges: "detach" }); // or "cascade"; refused (409) by default
```

`createHyperedge`, `listHyperedges`, `patchHyperedge` (properties and
participants), `invalidateHyperedge`, `retractHyperedge` and
`deleteHyperedge` mirror the edge methods. A batch's hyperedge names come
back in `hyperedge_refs`; GQ reads and writes them with `MATCH HYPEREDGE`,
`CREATE HYPEREDGE` and `MERGE HYPEREDGE`.


## Indexing policies, lookups and aliases

For engines after 0.5.3. A namespace decides its own indexes: `automatic`
indexes each label's properties by their first value (a short string, a
number or a boolean a property index, a long string a full-text index),
`hybrid` adds rules and exclusions, `manual` indexes only what `CREATE
INDEX` makes. A write may name the indexes it wants:

```ts
await grafeno.createNamespace("catalog", {
  indexing: { mode: "hybrid", exclude: ["secret"], labels: { Book: { properties: { summary: ["fulltext"] } } } },
});
await grafeno.setIndexing("catalog", { mode: "manual" }); // or updateNamespace(name, { indexing, description, language })
await catalog.createNode({ labels: ["Film"], props: { title: "Alien" }, indexes: { title: ["exact"] } });
for (const index of await catalog.indexes()) console.log(index.name, index.origin, index.uses); // SHOW INDEXES
```

A new policy keeps the indexes already there and builds none; a storage
migration with `indexing` builds what it wants for the data already there.

`findNodes` reads nodes as rows of a table: a label, conditions, one
property to sort by and a page size, with pages that continue right after
the last node:

```ts
const page = await people.findNodes({
  label: "Person",
  where: { country: "PE", age: { gte: 18, lt: 65 }, name: { prefix: "A" } },
  order_by: "name",
  limit: 100,
});
const next = await people.findNodes({ label: "Person", where: { country: "PE" }, order_by: "name", after: page.next! });
for await (const node of people.findAllNodes({ label: "Person", where: { country: "PE" } })) use(node);
```

An alias stands for one namespace everywhere (`grafeno.namespace("people")`
too) and moves to another in one commit: build a new version, then switch.

```ts
await grafeno.setAlias("people", "people_v2"); // {name, namespace, updated_at, previous?}
await grafeno.aliases();
await grafeno.deleteAlias("people");
```

## Storage (owners)

For engines after 0.5.3: what the database takes on disk, migrations of
its storage (encodings, compression, indexes, policies) and compaction
while the server serves.

```ts
const report = await grafeno.storage({ namespaces: true });
// layout, tables (entries, stored, metadata and fragmented bytes), file_bytes, free_bytes,
// namespaces, pending work, compression, dictionaries, last_compaction
const plan = await grafeno.planStorageMigration({ encoding: "compressed", reindex: true, verify: true });
const done = await grafeno.runStorageMigration({ namespaces: ["catalog"], indexing: { mode: "automatic" } });
await grafeno.resumeStorageMigration(id);          // an interrupted one, from its checkpoint
await grafeno.storageMigrations();                 // every migration recorded, with its steps
const compaction = await grafeno.compactStorage({ maxSecs: 60 }); // {before, after, passes, finished, longest_pass_ms, millis, stopped?}
```

A migration runs to its end before it answers; a cluster member refuses it
(migrate a member's file with `grafeno storage apply`, its server stopped).

## Live traversal

On engines with `live.traversal`, `live()` streams what reads walk in a
namespace (queries, memory tools, traversals, from any client) as they
walk it; the engine keeps none of it. It needs `read` and `schema` there.

```ts
const stop = new AbortController();
for await (const message of client.namespace("team").live({ signal: stop.signal })) {
  if (message.type === "lost") console.warn(`fell behind: ${message.count} steps lost`);
  else for (const step of message.batch.events) light(step, message.batch.activity?.source);
}
```

A client created with `quiet: true` (or a query with `{ quiet: true }`)
is left out of the stream: a viewer reading the names of what it draws
does not watch itself.

## Engrams

On engines with `engrams`, groups of memories used together: stated by
an agent, learned from use (when the engine learns), or formed from a
task finished and checked. They fade without use and follow what is
known (a replaced member gives its place to the newer memory).

```ts
const memory = client.namespace("team");
await memory.createEngram([incident, runbook], { reason: "the outage fix" });
await memory.engrams(incident);                       // strongest first
await memory.completeEngrams([incident]);             // the rest of the pattern
await memory.recall({ text: "outage", engrams: true }); // members right after each match
await memory.touch([incident, dashboard], { task: "fix orion" });
await memory.createExperience("fix orion", { checkpoint });
await memory.weakEngrams();                           // {weak, overlapping, stale}
await memory.reconsolidateEngrams();
await memory.dissolveEngram(id);
```

The palace's associative tools (`palace_associate`, `palace_walk` with
`engrams`, `palace_enter` with `decisions`, `experiences` and
`associated`) go through `callTool`.

## Collaboration

On engines with `collaboration`, agents share one memory through tools;
the client types the ones an agent uses most. A refusal is an answer
with `ok: false`, not an exception.

```ts
const team = client.namespace("team");
const me = await team.agentStart({ agent_id: "backend" });
const lease = await team.claimTask({ session: me.session, id: "task-001" });
if ("lease" in lease) {
  const held = { id: lease.id, lease: lease.lease, fence: lease.fence };
  await team.checkpointTask({ ...held, summary: "Route written; tests left", next: ["tests"] });
  await team.endTask({ ...held, how: "complete" });
}
const { cursor, changes } = await team.eventsSync({ name: "backend", types: ["task"] });
```

`tools({ profile: ["worker"] })` lists only an agent's tools, and
`changes({ events: ["task.claimed"] })` only the changes carrying those
events.

## A busy server

Past what a server serves at once and its queue, it answers 503 with code
`busy` and `Retry-After`, before running the request. The error carries
`retryAfter` (seconds); with `busyRetries`, the client waits that long and
sends the request again, writes included:

```ts
const grafeno = new Grafeno({ url, token, busyRetries: 3 });
```

Filtered full-text search (`CALL db.searchIndex('notes', $q, {labels:
['Note'], where: {lang: 'en'}})`) and vector indexes on the node
embeddings (`CREATE VECTOR INDEX docs FOR (d:Doc) ON (d.@embedding)
OPTIONS {dimension: 768}`, then `searchVector(v, { index: "docs" })`) go
through `query` and the search methods, from engine 0.5.3.
