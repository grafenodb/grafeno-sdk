/**
 * TypeScript client for the Grafeno HTTP API (`grafeno serve`).
 *
 * Field names follow the API as is (snake_case). Times are microseconds since
 * the Unix epoch in responses; requests also accept ISO 8601 strings.
 *
 * ```ts
 * const grafeno = new Grafeno({ url: "http://127.0.0.1:7810", token: process.env.GRAFENO_TOKEN });
 * const vault = grafeno.namespace("vault-123");
 * const { id } = await vault.createNode({ labels: ["Note"], props: { title: "Rust" }, text: "…" });
 * const context = await vault.context({ text: "borrow checker", budget: 800 });
 * ```
 */

/** This client's version (it has its own, apart from the engine's). */
export const CLIENT_VERSION = "0.7.0";

/** The versions of the HTTP API this client speaks. */
export const API_VERSIONS: readonly number[] = [1];

/**
 * An embedding as base64 of its little-endian 32-bit floats, which an engine
 * with the `vectors.base64` capability takes wherever it takes a list of
 * numbers (a node's `embedding`, `searchVector`, `recall`): several times
 * faster to write and to read than numbers in JSON, for large loads.
 */
export function packEmbedding(embedding: ArrayLike<number>): string {
  const bytes = new Uint8Array(embedding.length * 4);
  const view = new DataView(bytes.buffer);
  for (let at = 0; at < embedding.length; at++) {
    view.setFloat32(at * 4, embedding[at], true);
  }
  let text = "";
  for (let at = 0; at < bytes.length; at += 0x8000) {
    text += String.fromCharCode(...bytes.subarray(at, at + 0x8000));
  }
  return btoa(text);
}

/**
 * What engines from before `GET /v1/about` (0.1.0, phases 1 to 15.2) can
 * do: everything but `settings`.
 */
export const LEGACY_CAPABILITIES: readonly string[] = [
  "namespaces", "nodes", "edges", "facts", "search.text", "search.vector",
  "recall", "context", "memory", "query", "query.explain", "batches", "traversal",
  "algorithms", "resolution", "match-rules", "extraction", "constraints",
  "communities", "summaries", "indexes", "changes", "changes.stream", "webhooks",
  "ingest", "export", "import", "import.csv", "import.graphml", "backup", "metrics",
  "accounts", "sessions", "keys", "roles", "grants", "policies", "audit",
  "cluster", "cluster.groups", "query.split",
];

/** What an engine is and can do (`GET /v1/about`). */
export interface About {
  product: string;
  /** The engine's version. */
  version: string;
  /** The API version it speaks, and every one it answers to. */
  api: { version: number; supported: number[] };
  /** The layout version of its database files. */
  layout: number;
  /** What it can do, by name (`query.split`, `audit`, …). */
  capabilities: string[];
  auth: { token: boolean; accounts: boolean; open: boolean; password_sign_in: boolean };
  /** This member's id and group, on a cluster. */
  cluster: { id: number; group: number } | null;
  /** True when the engine predates `/v1/about` and this was told from `/health`. */
  legacy?: boolean;
}

export type Id = string;
/** Microseconds since the Unix epoch, or an ISO 8601 date or date-time. */
export type TimeInput = number | string;
export type Props = Record<string, unknown>;
export type Direction = "out" | "in" | "both";

export interface Node {
  id: Id;
  labels: string[];
  props: Props;
  sources: Id[];
  created_at: number;
  updated_at: number;
  /** The API key (agent) that created it, when known. */
  recorded_by?: string;
}

/** How much a node matters and how often it is used, for ranking and decay. */
export interface MemoryState {
  /** From 0 to 1; 0.5 by default. */
  importance: number;
  accesses: number;
  /** Microseconds since the epoch; the last update until the first access. */
  last_access: number;
}

export interface NodeWithText extends Node {
  /** The indexed text, when the node has one. */
  text?: string;
  memory: MemoryState;
}

/** IDs in a namespace; the server takes up to 512 positions across both lists. */
export interface ReadManyInput {
  nodes?: Id[];
  edges?: Id[];
}

/** One position per ID, in the order asked; null when it does not exist. */
export interface ReadManyResult {
  nodes: (NodeWithText | null)[];
  edges: (Edge | null)[];
}

export interface Edge {
  id: Id;
  label: string;
  from: Id;
  to: Id;
  props: Props;
  sources: Id[];
  valid_from: number | null;
  valid_to: number | null;
  recorded_at: number;
  expired_at: number | null;
  /** The API key (agent) that recorded it, when known. */
  recorded_by?: string;
}

/** A node taking part in a hyperedge, in the role it plays there. */
export interface Participant {
  node: Id;
  role?: string;
}

/**
 * A fact relating two or more nodes at once, each in a role (engines with
 * the `hyperedges` capability). Participants come sorted by node, then role.
 */
export interface HyperEdge {
  id: Id;
  label: string;
  participants: Participant[];
  props: Props;
  sources: Id[];
  valid_from: number | null;
  valid_to: number | null;
  recorded_at: number;
  expired_at: number | null;
  /** The API key (agent) that recorded it, when known. */
  recorded_by?: string;
}

/** A participant to write: a node id, or in a batch a `$name` given earlier. */
export interface ParticipantInput {
  node: string;
  role?: string;
}

/**
 * A hyperedge to create: at least two distinct nodes, each (node, role)
 * pair once, 256 participants at most by default.
 */
export interface HyperEdgeInput {
  label: string;
  participants: ParticipantInput[];
  props?: Props;
  sources?: Id[];
  valid_from?: TimeInput;
  valid_to?: TimeInput;
}

/** Properties merged, then removed, then the participants replaced when given. */
export interface HyperEdgePatch {
  props?: Props;
  remove_props?: string[];
  participants?: ParticipantInput[];
}

/** Which hyperedges a read returns: labels (any of them) and times. */
export interface HyperEdgeFilter {
  labels?: string[];
  validAt?: TimeInput;
  knownAt?: TimeInput;
}

/** What deleting a node does with the hyperedges it takes part in. */
export type OnHyperEdges = "restrict" | "cascade" | "detach";

export type Role = "read" | "write" | "admin";

/** A role on a namespace, or on every name starting with a prefix (`team-*`, `*`). */
export interface Grant {
  namespace: string;
  role: Role;
}

/** An API key, as the server shows it (never its secret). */
export interface AccessKey {
  name: string;
  grants: Grant[];
  /** Every right on every namespace, and managing keys. */
  owner: boolean;
  /** May change only nodes and facts it recorded itself. */
  own_only: boolean;
  description?: string;
  /** Microseconds since the epoch; absent for the server's own token. */
  created_at?: number;
}

/** An account (14.1): a user who signs in, or a service account with keys. */
export interface Account {
  name: string;
  kind: "user" | "service";
  has_password: boolean;
  grants: Grant[];
  /** Roles granted to it (14.2). */
  roles: string[];
  superuser: boolean;
  /** `superuser`, under its name before 14.1. */
  owner: boolean;
  own_only: boolean;
  disabled: boolean;
  /** When it stops working (14.3), microseconds since the epoch. */
  expires_at?: number;
  /** What record policies compare with (14.4): `{ team: "red" }`. */
  attributes?: Record<string, unknown>;
  description?: string;
  created_at: number;
}

/** What a privilege is on (14.2). Namespaces may be patterns: `team-*`, `*`. */
export type PrivilegeObject =
  | { on: "server" }
  | { on: "namespace"; namespace: string }
  | { on: "label"; namespace: string; label: string; edges?: boolean }
  | { on: "property"; namespace: string; label: string; property: string };

/** An action on an object, granted or denied (a denial wins). */
export interface Privilege {
  action: string;
  object: PrivilegeObject;
  deny?: boolean;
}

/**
 * A limit to the records that match a condition (14.4): who holds the role
 * sees (and changes) only those. Policies narrow, like denials.
 */
export interface Policy {
  /** A namespace pattern. */
  namespace: string;
  /** Nodes with this label only; every node and edge when absent. */
  label?: string;
  applies?: "read" | "write" | "all";
  condition:
    | { kind: "recorded_by_caller" }
    | {
        kind: "property";
        key: string;
        equals: { from: "caller" } | { from: "attribute"; name: string } | { from: "value"; value: unknown };
      };
}

/** A security event of the audit log (14.5). */
export interface AuditEvent {
  seq: number;
  /** Microseconds since the epoch. */
  at: number;
  /** `account_created`, `signin_failed`, `lockout`, `key_rotated`, `refused`, … */
  kind: string;
  account?: string;
  /** The key or session behind the request: `key:name`, `session:id`, `token`. */
  via?: string;
  address?: string;
  target?: string;
  outcome: "ok" | "refused" | "failed";
  detail?: unknown;
}

/** A page of the audit log. */
export interface AuditPage {
  events: AuditEvent[];
  last: number;
  oldest: number;
  gap: boolean;
}

/** A role an administrator defined (14.2). */
export interface RoleDefinition {
  name: string;
  privileges: Privilege[];
  /** Built-in levels on namespace patterns (`read`, `write`, `admin`). */
  grants: Grant[];
  /** Roles it has. */
  roles: string[];
  /** Record policies (14.4). */
  policies?: Policy[];
  description?: string;
  created_at: number;
}

/** Every action by what it applies to, and the built-in roles. */
export interface PrivilegeCatalog {
  server: string[];
  namespace: string[];
  label: string[];
  property: string[];
  built_in: Record<string, unknown>;
}

/** What a key is narrowed to, inside its account's rights. */
export interface KeyScope {
  /** Namespace patterns it may reach (all of the account's when empty). */
  namespaces?: string[];
  read_only?: boolean;
}

/** The tokens of a session, from signing in or refreshing. */
export interface SessionTokens {
  access_token: string;
  /** Seconds until the access token expires. */
  expires_in: number;
  refresh_token: string;
  refresh_expires_in: number;
  session: string;
  account: Account;
}

export interface SessionInfo {
  id: string;
  account: string;
  created_at: number;
  expires_at: number;
  refresh_expires_at: number;
  refreshed_at?: number;
  address?: string;
  /** The session of the request that listed it. */
  current: boolean;
}

/** Whether a server is open, and whether its first account can be made. */
export interface AuthStatus {
  open: boolean;
  setup: boolean;
  password_sign_in: boolean;
}

export interface NodeInput {
  /** Only for upserts: your own id. */
  id?: Id;
  labels: string[];
  props?: Props;
  sources?: Id[];
  /** Indexed for full-text search. */
  text?: string;
  /** Indexed for vector search; one dimension per namespace. */
  embedding?: number[] | string;
  /**
   * Indexes its properties should have, made as `CREATE INDEX` would where
   * none gives them yet: `{ title: ["exact", "fulltext"] }`. Taken by
   * `createNode` and `putNode` (engines after 0.5.3); batches ignore it.
   */
  indexes?: Record<string, IndexKind[]>;
}

/** `text` or `embedding` set to `null` removes them. */
export interface NodePatch {
  /** Merged into the current properties; a `null` is stored as a value. */
  props?: Props;
  /** Properties to remove (engines with the `null_values` capability). */
  remove_props?: string[];
  add_labels?: string[];
  remove_labels?: string[];
  text?: string | null;
  embedding?: number[] | string | null;
  /** From 0 to 1. */
  importance?: number;
}

export interface EdgeInput {
  /** A node id, or in a batch a `$name` given earlier. */
  from: string;
  label: string;
  to: string;
  props?: Props;
  sources?: Id[];
  valid_from?: TimeInput;
  valid_to?: TimeInput;
}

export interface EdgeFilter {
  labels?: string[];
  valid_at?: TimeInput;
  known_at?: TimeInput;
}

export interface Neighbor {
  node: Id;
  edge: Edge;
}

export interface Path {
  nodes: Id[];
  edges: Id[];
}

export interface Subgraph {
  nodes: Node[];
  edges: Edge[];
}

export interface Hit {
  node: Id;
  score: number;
  /** Where a full-text index matched, when asked for. */
  fragments?: Fragment[];
}

/** A piece of a property around the words a full-text search matched. */
export interface Fragment {
  field: string;
  text: string;
  /** The matched words, as `[start, end)` offsets in characters of `text`. */
  matches: [number, number][];
}

export interface TextSearchOptions {
  limit?: number;
  /** A full-text index (its query language: "a phrase", +required, -excluded, prefix*, fuzzy~1, field:word). */
  index?: string;
  /** Fragments of what matched (with `index`). */
  fragments?: boolean;
}

export type SearchMode = "text" | "vector" | "hybrid";

/**
 * Conditions on a property's value, each of those given must hold: `gt`,
 * `gte`, `lt`, `lte` compare numbers with numbers and strings with strings
 * (ISO dates compare as dates); `ne` and `in` compare values. A missing
 * value meets none; a list meets them when one of its values does.
 */
export interface ValueCondition {
  gt?: number | string | boolean;
  gte?: number | string | boolean;
  lt?: number | string | boolean;
  lte?: number | string | boolean;
  ne?: number | string | boolean;
  in?: (number | string | boolean)[];
}

/** Kept during a vector search's walk (engines with `search.vector.indexes`). */
export interface VectorFilter {
  /** Any of these labels. */
  labels?: string[];
  /** Each of these properties with this value. */
  props?: Record<string, unknown>;
  /**
   * Each of these properties with a value that meets its condition
   * (`{ page: { gte: 10, lte: 20 } }`). Engines after 0.7.1; an older one
   * refuses nothing and ignores it.
   */
  where?: Record<string, ValueCondition>;
}

export interface VectorSearchOptions {
  limit?: number;
  /** Candidates on layer 0. */
  ef?: number;
  /** A vector index; without one, the node embeddings. */
  index?: string;
  filter?: VectorFilter;
}

/** What `search` looks for (engines with `search.hybrid`). */
export interface SearchInput {
  text?: string;
  index?: string;
  embedding?: number[];
  /** A vector index for the embedding. */
  vector_index?: string;
  /** `text` (default), `vector`, or `hybrid` (both, fused). */
  mode?: SearchMode;
  /** `rank` (default, with `k`, 60) or `weighted` (with `text_weight`, 0.5). */
  fusion?: "rank" | "weighted";
  k?: number;
  text_weight?: number;
  limit?: number;
  /** Taken from each list before fusing. */
  candidates?: number;
  fragments?: boolean;
}

export interface SearchHit {
  node: Id;
  score: number;
  text_rank?: number;
  text_score?: number;
  vector_rank?: number;
  similarity?: number;
  fragments?: Fragment[];
}

/** How recall follows facts from its best matches. */
export interface Expansion {
  /** Hops to follow from each seed (default 1). */
  depth?: number;
  direction?: Direction;
  filter?: EdgeFilter;
  /** Share of a seed's score passed on per hop, from 0 to 1 (default 0.5). */
  decay?: number;
  /** How many of the best direct matches are expanded (default 5). */
  seeds?: number;
  /**
   * How much well-connected nodes are damped (default 1, 0 for none):
   * the share along an edge is divided by
   * `sqrt((1 + hubs·ln d₁)(1 + hubs·ln d₂))`, d₁ and d₂ being the edges of
   * its ends. Engines with `recall.hubs`; older ones refuse the field.
   */
  hubs?: number;
  /**
   * Neighbors followed from each node at most (default 100, 0 for all),
   * the search's matches first. Engines with `recall.hubs`.
   */
  fanout?: number;
}

export interface RecallInput {
  text?: string;
  embedding?: number[] | string;
  limit?: number;
  labels?: string[];
  candidates?: number;
  /** `true` (default) expands with default options, `false` disables it. */
  expand?: boolean | Expansion;
  /** Also return archived memories. */
  include_archived?: boolean;
  /** `true` (default) weighs importance and recency, `false` ranks by relevance alone. */
  ranking?: boolean | Ranking;
  /** Record an access to each returned node. */
  touch?: boolean;
  /** A full-text index for `text`, with its query language. */
  index?: string;
  /** A vector index for `embedding`. */
  vector_index?: string;
  /** Use the words, the embedding, or both (default: what is given). */
  mode?: SearchMode;
  /** How text and vector results are put together. */
  fusion?: "rank" | "weighted";
  k?: number;
  text_weight?: number;
  /**
   * What a memory another one replaced (`supersedes`) has its score
   * multiplied by: 0.2 by default, 1 to rank it as any other (engine 0.4.0).
   */
  superseded_weight?: number;
  /**
   * Only the memories anchored in this palace (its name or id), and what is
   * `around` them (engine 0.7.1).
   */
  palace?: string;
  /** Only the memories anchored in this room: its id, its name with `palace`, or `"palace/room"` (engine 0.7.1). */
  room?: string;
  /** Relations from the palace's memories that still count as in it: 1 by default (engine 0.7.1). */
  around?: number;
  /**
   * Also bring the matches' engrams (memories used together) right after
   * them, each with an `engram` signal: `true`, or the options (engine 0.10.0).
   */
  engrams?: boolean | EngramRecallOptions;
}

/** How a recall follows engrams (engine 0.10.0). */
export interface EngramRecallOptions {
  /** How many of the best matches bring their engrams: 3 by default. */
  seeds?: number;
  /** Engrams weaker than this (decayed to now) are not followed: 0.3 by default. */
  min_strength?: number;
  /** Members brought per engram: 2 by default. */
  max_members?: number;
}

/** How an engram came to be. */
export type EngramOrigin = "coactivation" | "stated" | "consolidation" | "experience";

/** A group of memories used together (engine 0.10.0). */
export interface Engram {
  id: Id;
  /** Sorted, without duplicates. */
  members: Id[];
  /** The strength at `last_activation` (0 to 1). */
  strength: number;
  /** `strength` decayed until the read. */
  effective: number;
  activations: number;
  last_activation: string;
  origin: EngramOrigin;
  /** Why it was stated, or the task of an experience. */
  reason?: string;
}

/** An engram stated, or the one with the same members activated instead (`created: false`). */
export interface EngramWritten {
  engram: Engram;
  created: boolean;
}

/** A memory engrams bring back from some others. */
export interface EngramCompletion {
  node: Id;
  /** Over the engrams holding it: how many of the nodes each holds times its strength. */
  score: number;
  /** The engrams that brought it, strongest first. */
  engrams: Id[];
}

/** How a member's knowledge changed. */
export type EngramChange = { kind: "replaced"; by: Id } | { kind: "obsolete" } | { kind: "wrong" };

/** Engrams to clean up; nothing is changed by reading them. */
export interface WeakEngrams {
  /** Faded below the threshold, or with fewer than two live members. */
  weak: { engram: Engram; weakness: "faded" | "few_members" }[];
  /** Pairs sharing most of their members. */
  overlapping: { a: Engram; b: Engram; overlap: number }[];
  /** Members replaced, archived or found wrong by a change that did not reconsolidate. */
  stale: { engram: Id; node: Id; change: EngramChange }[];
}

/** One engram changed by reconsolidation. */
export interface EngramReconsolidated {
  engram: Id;
  node: Id;
  change: EngramChange;
  /** Left with fewer than two members, it was deleted. */
  dissolved: boolean;
}

export interface Ranking {
  importance_weight?: number;
  recency_weight?: number;
  half_life_days?: number;
}

export type Signal =
  | { kind: "text"; rank: number; score: number }
  | { kind: "vector"; rank: number; similarity: number }
  | { kind: "graph"; seed: Id; hops: number }
  | { kind: "memory"; importance: number; recency: number }
  /** Replaced by these memories (`supersedes`): its score was multiplied by `weight`. */
  | { kind: "superseded"; by: Id[]; weight: number }
  /** Brought back by `seed`, a fellow member of `engram` of that strength (engine 0.10.0). */
  | { kind: "engram"; engram: Id; seed: Id; strength: number };

export interface Recalled {
  node: Node;
  score: number;
  signals: Signal[];
}

export interface ContextInput extends RecallInput {
  budget?: number;
  fact_share?: number;
  max_facts?: number;
  facts?: EdgeFilter;
}

export interface ContextItem {
  node: Id;
  name: string;
  labels: string[];
  text: string;
  score: number;
  sources: Id[];
  truncated: boolean;
  /** What replaces it now (`supersedes`); its heading says so (engines from 0.5). */
  superseded_by?: Id[];
}

export interface ContextFact {
  edge: Id;
  from: Id;
  label: string;
  to: Id;
  text: string;
}

export interface Context {
  items: ContextItem[];
  facts: ContextFact[];
  tokens: number;
  /** Ready to paste into a prompt. */
  rendered: string;
}

export type BatchOp =
  | { op: "create_node"; ref?: string; node: NodeInput }
  | { op: "upsert_node"; ref?: string; node: NodeInput & { id: Id } }
  | { op: "update_node"; id: string; patch: NodePatch }
  | { op: "delete_node"; id: string; hyperedges?: OnHyperEdges }
  | { op: "create_edge"; edge: EdgeInput }
  | { op: "delete_edge"; id: Id }
  | { op: "delete_edges_from"; from: string; label?: string }
  | { op: "invalidate_edge"; id: Id; at: TimeInput }
  | { op: "retract_edge"; id: Id }
  | { op: "create_hyperedge"; ref?: string; hyperedge: HyperEdgeInput }
  | { op: "update_hyperedge"; id: string; patch: HyperEdgePatch }
  | { op: "delete_hyperedge"; id: string }
  | { op: "invalidate_hyperedge"; id: string; at: TimeInput }
  | { op: "retract_hyperedge"; id: string };

/** A page of a listing; pass `next` as `after` to get the following one. */
export interface Page<T> {
  items: T[];
  next: Id | null;
}

export interface ListOptions {
  label?: string;
  after?: Id;
  /** 1 to 1000; default 100. */
  limit?: number;
}

/** A namespace: created explicitly or by the first write, listed even when empty. */
export interface NamespaceInfo {
  name: string;
  nodes: number;
  edges: number;
  /** Microseconds since the epoch. */
  created_at: number;
  description?: string;
  /** The language its node texts are stemmed in, if any. */
  language?: string;
  /**
   * Its indexing policy (engines after 0.5.3). Absent for a namespace made
   * by an earlier release, which is manual until a storage migration gives
   * it one.
   */
  indexing?: IndexingPolicy;
}

/** What a namespace is made with (`createNamespace`). */
export interface NamespaceOptions {
  description?: string;
  /** The language of its node texts: `en` or `es`. */
  language?: string;
  /** Its indexing policy; the server's `[indexing] mode` without one. */
  indexing?: IndexingPolicy;
}

/** What `updateNamespace` changes: a field left out stays, `null` removes it. */
export interface NamespacePatch {
  description?: string | null;
  /** A new language indexes the node texts again. */
  language?: string | null;
  /**
   * A new policy: the indexes already there stay, and none is built for
   * the data already there (a storage migration with `indexing` does that).
   */
  indexing?: IndexingPolicy;
}

// Indexing policies

/**
 * How a namespace decides its indexes: `automatic` indexes each label's
 * properties by their first value, `hybrid` adds rules and exclusions,
 * `manual` indexes only what `CREATE INDEX` makes, `default` takes the
 * server's setting.
 */
export type IndexingMode = "default" | "automatic" | "manual" | "hybrid";

/**
 * What a property may be indexed for: `exact` (equality and prefixes) and
 * `range` (ranges) are a property index, `fulltext` a full-text index,
 * `none` nothing (an exclusion, as a rule; never with another kind).
 */
export type IndexKind = "exact" | "range" | "fulltext" | "none";

/** The rules of one label in a hybrid policy. */
export interface LabelRule {
  /** What each property is indexed for. */
  properties?: Record<string, IndexKind[]>;
  /** Properties of this label never indexed automatically. */
  exclude?: string[];
}

/**
 * A namespace's indexing policy. A rule for the label's property wins,
 * then an exclusion, then a rule for the property in any label, then the
 * automatic decision. A manual policy has no rules.
 */
export interface IndexingPolicy {
  mode?: IndexingMode;
  /** Properties never indexed automatically, in any label. */
  exclude?: string[];
  /** Rules per label. */
  labels?: Record<string, LabelRule>;
  /** Rules for a property in any label. */
  properties?: Record<string, IndexKind[]>;
  /** Automatic indexes a label may have at most (32 by default). */
  max_per_label?: number;
}

/** An index, as `SHOW INDEXES` lists it (`Namespace.indexes()`). */
export interface IndexInfo {
  name: string;
  /** Several labels joined by `|`. */
  label: string;
  /** Several properties joined by `, `. */
  property: string;
  unique: boolean;
  entries: number;
  fuzzy: boolean;
  /** `nodes`, `edges` or `hyperedges` (engines with `indexes.advanced`). */
  on?: string;
  /** The index of a key constraint. */
  key?: boolean;
  /** `value`, `fuzzy`, `fulltext` or `vector`. */
  kind?: string;
  /** `online`, or `building` in the background. */
  state?: string;
  /** `manual` (`CREATE INDEX` or a write's `indexes`) or `auto` (the policy); engines after 0.5.3. */
  origin?: "manual" | "auto";
  /** Reads that used it since the server started; engines after 0.5.3. */
  uses?: number;
}

// Lookups

/** Conditions on one property of `findNodes`; several in one object all hold. */
export interface FindCondition {
  eq?: unknown;
  ne?: unknown;
  lt?: unknown;
  lte?: unknown;
  gt?: unknown;
  gte?: unknown;
  in?: unknown[];
  prefix?: string;
  exists?: boolean;
}

/** What `findNodes` looks for. */
export interface FindInput {
  label?: string;
  /** Property → a value (equal to it) or conditions (`{ gte: 18, lt: 65 }`). */
  where?: Record<string, unknown>;
  /** One property to sort by; without it, node order. */
  order_by?: string;
  /** Needs `order_by`. */
  descending?: boolean;
  /** 1 to 1000; default 100. */
  limit?: number;
  /** The `next` of the previous page. */
  after?: string;
}

/** A page of `findNodes`: continue with `after: next` while it is not null. */
export interface FindPage {
  items: Node[];
  next: string | null;
  /** How the engine read it (the index it used, or a scan). */
  plan: string;
}

// Aliases

/** A name that stands for one namespace in every route, GQ and the shell. */
export interface Alias {
  name: string;
  namespace: string;
  /** When it was last pointed at its namespace, in microseconds since the epoch. */
  updated_at: number;
}

/** An alias as `setAlias` left it. */
export interface AliasChange extends Alias {
  /** The namespace it pointed at before, when it moved. */
  previous?: string;
}

// Storage

/** One table of the database file. */
export interface TableUsage {
  name: string;
  entries: number;
  /** Keys and values in the leaves. */
  stored_bytes: number;
  /** Branch pages and the leaves' own bookkeeping. */
  metadata_bytes: number;
  /** Space inside the table's pages that holds nothing. */
  fragmented_bytes: number;
  leaf_pages: number;
  branch_pages: number;
  tree_height: number;
}

/** One namespace's records (`storage({ namespaces: true })`). */
export interface NamespaceUsage {
  name: string;
  nodes: number;
  edges: number;
  hyperedges: number;
  /** Bytes of the records' values. */
  node_bytes: number;
  edge_bytes: number;
  hyperedge_bytes: number;
  texts: number;
  text_bytes: number;
  vectors: number;
  vector_bytes: number;
  /** Entries of every index of the namespace, and their keys' bytes. */
  index_entries: number;
  index_key_bytes: number;
  /** Change log entries kept, and their bytes. */
  changes: number;
  change_bytes: number;
}

/** Work the storage could do, or a migration that waits. */
export interface PendingWork {
  /**
   * `migration` (paused, in progress, failed), `indexing` (namespaces of
   * an earlier release without a policy), `train` (namespaces without
   * compression dictionaries), `compact` (free pages), `pack` (space lost
   * inside pages).
   */
  kind: string;
  detail: string;
  /** Bytes it would give back at most, when it is space. */
  bytes?: number;
}

/** What a compression dictionary was trained on. */
export type StoredKind = "node" | "edge" | "hyperedge" | "text" | "change" | "audit" | "replication";

/** A compression dictionary. */
export interface DictionaryInfo {
  /** Its id, in hexadecimal. */
  id: string;
  /** The namespace (empty for the file's logs). */
  namespace: string;
  kind: StoredKind;
  bytes: number;
  /** Values it was trained on. */
  samples: number;
  /** Microseconds since the epoch. */
  created_at: number;
}

/** What an online compaction did (`compactStorage`). */
export interface Compaction {
  /** The file's length before and after (`null` in memory). */
  before: number | null;
  after: number | null;
  /** Passes that moved pages. */
  passes: number;
  /** Nothing was left to move. */
  finished: boolean;
  /** The longest a pass held the database: what a request waited at most. */
  longest_pass_ms: number;
  /** The whole run. */
  millis: number;
  /** Why it stopped before the end: the time limit, or transactions left open. */
  stopped?: string;
}

/** What the database takes on disk (`storage()`, owners). */
export interface StorageReport {
  /** The layout version of the file. */
  layout: number;
  page_size: number;
  /** Every table, largest stored first. */
  tables: TableUsage[];
  stored_bytes: number;
  metadata_bytes: number;
  fragmented_bytes: number;
  /** Pages in use, as bytes (`null` in memory). */
  allocated_bytes: number | null;
  /** The file's size (`null` in memory). */
  file_bytes: number | null;
  /** Pages in use by nothing: what a compaction can give back at most (`null` in memory). */
  free_bytes: number | null;
  /** Each namespace's records, when asked for. */
  namespaces?: NamespaceUsage[];
  pending: PendingWork[];
  /** Whether writes compress values. */
  compression: "auto" | "off";
  dictionaries: DictionaryInfo[];
  /** The server process's last online compaction: when it ended (microseconds) and what it did. */
  last_compaction?: [at: number, compaction: Compaction];
}

/** How records are stored: `json` (every release reads it), `envelope` or `compressed`. */
export type StorageEncoding = "json" | "envelope" | "compressed";

/** What a storage migration does. */
export interface MigrationOptions {
  /** Namespaces to migrate; empty or absent: every one. */
  namespaces?: string[];
  /** Rewrite records stored otherwise into this encoding. */
  encoding?: StorageEncoding;
  /** Rebuild every index. */
  reindex?: boolean;
  /** At the end, check each namespace and that every record reads as before. */
  verify?: boolean;
  /** Records per transaction (10,000 when 0 or absent). */
  batch_size?: number;
  /** With `compressed`: train new dictionaries even where there are some. */
  retrain?: boolean;
  /** Give each namespace this policy, and create the indexes it wants for the data there. */
  indexing?: IndexingPolicy;
  /** Build full-text indexes in this format from now on (`entries` is the earlier one). */
  fulltext?: "postings" | "entries";
  /** Keep vector neighbor lists in this format, compacting spaces in the other (`ids` is the earlier one). */
  vector_links?: "numbers" | "ids";
}

/** Where a migration or a step stands. */
export type MigrationState = "pending" | "in_progress" | "paused" | "completed" | "failed" | "rollback_required";

/** One step of a migration, and how far it got. */
export interface MigrationStep {
  kind: "train" | "index" | "reencode" | "reindex" | "verify";
  namespace: string;
  /** Records it is estimated to touch. */
  estimate: number;
  state: MigrationState;
  /** Records rewritten, or indexes rebuilt. */
  done: number;
  /** The last key handled (table and id), for resuming. */
  cursor?: [table: string, id: string];
  error?: string;
  /** For a verify step: what the check and the digest said. */
  result?: string;
}

/** A storage migration: its plan, its state and what it did. */
export interface Migration {
  id: string;
  options: MigrationOptions;
  /** The engine version that planned it. */
  engine: string;
  layout: number;
  /** Microseconds since the epoch. */
  created_at: number;
  updated_at: number;
  state: MigrationState;
  steps: MigrationStep[];
  /** Per namespace, what it held when the plan was made. */
  before: { namespace: string; nodes: number; edges: number; hyperedges: number; digest: string }[];
  /** The file's layout once finished. */
  layout_after?: number;
}

export interface NamespaceStats {
  name: string;
  nodes: number;
  edges: number;
  node_labels: Record<string, number>;
  edge_labels: Record<string, number>;
  texts: number;
  text_terms: number;
  vectors: number;
  vector_dimension: number | null;
}

export interface CheckReport {
  namespace: string;
  nodes: number;
  edges: number;
  texts: number;
  vectors: number;
  dangling_links: number;
  /** Absent when there are none. */
  hyperedges?: number;
  /** Empty when the namespace is consistent. */
  problems: string[];
}

export interface RebuildReport {
  namespace: string;
  nodes: number;
  edges: number;
  texts: number;
  vectors: number;
  dropped_edges: number;
  dropped_texts: number;
  dropped_vectors: number;
  /** Absent when there are none. */
  hyperedges?: number;
  dropped_hyperedges?: number;
}

export interface DumpStats {
  namespaces: number;
  nodes: number;
  edges: number;
  /** Absent when there were none. */
  hyperedges?: number;
  /**
   * An import that answered with its records in and finishes in the
   * background (its indexes built, then dictionaries, compressed values and
   * a compacted file); engines after 0.6.2.
   */
  finishing?: boolean;
}

/**
 * A namespace as another tool's file: GraphML, or CSV of nodes, of facts or
 * (engines with the `hyperedges` capability, from 0.5) of hyperedges.
 */
export type InterchangeFormat = "graphml" | "nodes.csv" | "edges.csv" | "hyperedges.csv";

/** What an import of GraphML or CSV did. */
export interface InterchangeStats {
  nodes: number;
  edges: number;
  /** Absent when none were written. */
  hyperedges?: number;
  /** Rows or elements that could not be imported. */
  failed: number;
  /** Why, for the first hundred; absent when none failed. */
  errors?: string[];
}

/** A memory tool the caller may run in a namespace (`GET /v1/{ns}/tools`). */
export interface ToolInfo {
  name: string;
  title?: string;
  description: string;
  /** The JSON Schema of its arguments. */
  inputSchema: Record<string, unknown>;
  annotations?: Record<string, unknown>;
}

/** What a memory tool answered, as MCP gives it. */
export interface ToolResult<T = unknown> {
  content: { type: string; text: string }[];
  /** The answer as data, when the tool gives one. */
  structuredContent?: T;
  /** The tool refused or failed; `content` says why. */
  isError: boolean;
}

/** A fact that contradicted another under a constraint, and what was done. */
export interface ConstraintEvent {
  constraint: string;
  /** `invalidated`, `shortened`, `replaced` or `flagged`. */
  action: string;
  new_edge: Id;
  old_edge: Id;
  /** For an invalidation: the new version of the old fact. */
  replacement?: Id | null;
  /** Where the fact that changed now ends, in microseconds since the epoch. */
  at?: number | null;
  /** When it was recorded, in microseconds since the epoch. */
  recorded_at: number;
  by?: string | null;
}

/** What compacting a vector graph did. */
export interface CompactReport {
  vectors: number;
  dangling_before: number;
  unreachable_before: number;
  unreachable_after: number;
}

/** A graph algorithm the server can run (`GET /v1/algorithms`). */
export interface AlgorithmInfo {
  name: string;
  arguments: string;
  columns: string[];
  description: string;
}

/**
 * How to run a graph algorithm over HTTP: any of `GET /v1/algorithms`, such as
 * `pageRank`, `louvain`, `kCore`, `maxFlow` (args: source and sink ids),
 * `distanceField` (args: the sources), `diffusion` or `assignment`.
 */
export interface AlgorithmOptions {
  /** Arguments before the settings: node ids (or lists of them), `k`. */
  args?: unknown[];
  /**
   * Projection and algorithm settings: `labels`, `edgeLabels`, `weight`, `direction`, …
   * Not `mode` or `write`: those are `stats` and `write` here.
   */
  settings?: Record<string, unknown>;
  /** Store the result in this node property (or `@embedding`) instead of returning rows. */
  write?: string;
  /** With `write`, the column to store (the one after `node` by default). */
  column?: string;
  /**
   * Statistics instead of the rows (engines with `algorithms.analysis`): rows
   * `[column, count, min, max, mean, sum]`, the first one `rows` with how many there were.
   */
  stats?: boolean;
}

/** What a writing query changed. */
export interface WriteStats {
  nodes_created: number;
  nodes_deleted: number;
  edges_created: number;
  edges_deleted: number;
  edges_retracted: number;
  /** Absent when 0. */
  hyperedges_created?: number;
  hyperedges_deleted?: number;
  hyperedges_retracted?: number;
  properties_set: number;
  labels_added: number;
  labels_removed: number;
}

/** The result of a GQ query. Nodes and edges come as their records, times as ISO strings. */
export interface PlanStep {
  step: number;
  operation: string;
  details: string;
  /** Rows after the step. */
  rows?: number;
  /** Records read: nodes, edges, adjacency and index entries. */
  reads?: number;
  time_ms?: number;
}

export interface QueryResult {
  columns: string[];
  rows: unknown[][];
  stats: WriteStats;
  /** What each step did, for statements that start with PROFILE. */
  profile?: PlanStep[];
  /** How the statement walked the graph, with TRACE or `trace: true`. */
  trace?: Trace;
  /**
   * On a cluster, a read split across the members: how many parts, and
   * how many ran on the member asked (its own, and those of members that
   * did not answer).
   */
  split?: { parts: number; here: number };
}

export interface BatchResult {
  results: Record<string, unknown>[];
  /** The node ids given to each `$name`. */
  refs: Record<string, Id>;
  /** The hyperedge ids given to each `$name`; absent when none was. */
  hyperedge_refs?: Record<string, Id>;
}

export interface Duplicate {
  a: Node;
  b: Node;
  /** From 0 to 1; 1 is the same normalized name or the same email. */
  score: number;
  reasons: string[];
  /** Facts the two disagree on; a merge needs `force` to override them. */
  conflicts: Conflict[];
}

/** A disagreement between two nodes. */
export interface Conflict {
  /** `strong_key` and `labels` say they are different entities. */
  kind: "strong_key" | "labels" | "property" | "edge";
  /** The property or edge label (`labels` for labels). */
  key: string;
  kept: unknown;
  merged: unknown;
}

export interface MergeOptions {
  /** Merge in spite of conflicts: the kept node's values win. */
  force?: boolean;
  /** Only list the conflicts. */
  dry_run?: boolean;
  /** Edge labels a node has one of at a time (`born_in`). */
  functional?: string[];
  /** Identifying properties (default `email` and `external_id`, plus unique constraints). */
  strong_keys?: string[];
}

export interface MergeReport {
  /** The merge's record, for `undoMerge`. */
  id: Id;
  kept: Id;
  merged: Id;
  edges_moved: number;
  edges_dropped: number;
  /** Hyperedges that now name the kept node; absent when 0. */
  hyperedges_moved?: number;
  /** Hyperedges left with one node, deleted; absent when 0. */
  hyperedges_dropped?: number;
  /** Conflicts merged over with `force`. */
  conflicts: Conflict[];
}

/** A similarity measure for a field, with its settings. */
export type Measure =
  | { measure: "exact" | "edit" | "jaro" | "jaro_winkler" | "tokens" | "lcs" | "soundex" | "phonetic_es" }
  | { measure: "dice" | "jaccard"; n?: number }
  | { measure: "date"; days?: number }
  | { measure: "number"; tolerance?: number };

/**
 * How one property compares in a match rule. A property may be compared
 * by several measures, each a field with its weight.
 */
export type FieldRule = {
  key: string;
  /** `weighted`: its share of the score. `fellegi_sunter`: what its bits are multiplied by. */
  weight?: number;
  /** `weighted`: added to its similarity. `fellegi_sunter`: bits added when it is compared. */
  bias?: number;
  /** `fellegi_sunter`: the similarity from which it agrees (0.92). */
  agree?: number;
  /** `fellegi_sunter`: the similarity from which it partly agrees (0.75). */
  partial?: number;
  /** `fellegi_sunter`: how often it agrees, partly agrees and disagrees between records of the same thing. */
  m?: [number, number, number];
  /** `fellegi_sunter`: the same between records of different things. */
  u?: [number, number, number];
  /** `fellegi_sunter`: an equal value weighs by how common it is among the label's nodes. */
  frequency?: boolean;
} & Measure;

/**
 * A blocking pass: the nodes that share every key with the record are its
 * candidates. A key is a property or functions of one, such as
 * `phonetic_es(first_word(surname))` or `year(born_on)`.
 */
export type BlockingPass = string[] | { keys: string[]; limit?: number };

/** How to tell whether two nodes of a label are the same thing. */
export interface MatchRule {
  label: string;
  /** Properties that identify: equal decides same, different decides different. */
  strong_keys?: string[];
  fields?: FieldRule[];
  /** Weight of shared neighbors, when both sides have some (0: off). */
  neighbors?: number;
  /** From this score on: the same thing (0.9 by default). */
  same?: number;
  /** From this score on: to review (0.75 by default). */
  review?: number;
  /** How the fields make the score: their similarities by weight (the default), or the probabilistic model. */
  model?: "weighted" | "fellegi_sunter";
  /** `fellegi_sunter`: the probability that two nodes taken at random are the same thing (one over the label's nodes by default). */
  prior?: number;
  /** Added to the score (`weighted`) or to the match weight in bits (`fellegi_sunter`). */
  bias?: number;
  /** Blocking passes: the candidates come from them instead of the indexes on the rule's properties. */
  blocking?: BlockingPass[];
}

export interface FieldScore {
  key: string;
  measure: string;
  record: unknown;
  node: unknown;
  similarity: number;
  weight: number;
  /** `fellegi_sunter`: how far it agreed. */
  level?: "agree" | "partial" | "disagree";
  /** `fellegi_sunter`: the bits it added (negative against a match). */
  bits?: number;
}

/** A node compared with a record, and why it scored what it did. */
export interface Match {
  node: Id;
  score: number;
  decision: "same" | "review" | "different";
  /** The strong key that decided, if one did. */
  decided_by: string | null;
  fields: FieldScore[];
  neighbors: number | null;
  /** `fellegi_sunter`: the match weight in bits; the score is `1 / (1 + 2^-bits)`. */
  bits?: number;
  /** The blocking passes that found it (their places in the rule). */
  passes?: number[];
}

/** How a match rule is trained (`trainMatchRule`). */
export interface MatchTraining {
  /** Nodes matched against their candidates, for `m` (200). */
  sample?: number;
  /** Pairs of nodes taken at random, for `u` (20 000). */
  random_pairs?: number;
  /** Candidates kept for each node of the sample (10). */
  candidates?: number;
  /** Nodes read to draw the samples from (200 000; 0 reads all). */
  scan?: number;
  /** Rounds of expectation maximization at most (100). */
  iterations?: number;
  /** The same seed trains the same rule on the same data (1). */
  seed?: number;
  /** Store the trained rule (true). */
  save?: boolean;
}

/** A trained rule and what it was trained on. */
export interface MatchTrainingReport {
  rule: MatchRule;
  scanned: number;
  random_pairs: number;
  candidate_pairs: number;
  /** Candidate pairs a strong key said were the same or not. */
  labelled_pairs: number;
  /** The share of candidate pairs estimated to be the same thing. */
  matches: number;
  iterations: number;
}

export interface FuzzyHit {
  node: Id;
  score: number;
}

/** What an extraction run (or an agent's mentions) did. */
export interface ExtractReport {
  read: number;
  unchanged: number;
  mentions: number;
  linked: number;
  created: number;
  queued: number;
  found: Record<string, number>;
}

/** Something extraction could not decide on its own. */
export interface ReviewItem {
  key: string;
  kind: "phrase" | "ambiguous";
  value: string;
  occurrences: { source: Id; start: number; end: number; surface: string }[];
  candidates: Id[];
}

/** A recorded merge (the snapshots it keeps for undo are left loosely typed). */
export interface MergeRecord {
  id: Id;
  kept: Id;
  merged: Id;
  /** Microseconds since the epoch. */
  at: number;
  by: string | null;
  forced: boolean;
  conflicts: Conflict[];
  kept_before: { node: Node; text: string | null };
  merged_before: { node: Node; text: string | null };
  moved: Edge[];
  dropped: Edge[];
  undone_at: number | null;
  undone_by: string | null;
}

export interface WeakMemory {
  node: Node;
  /** importance × recency × use, from 0 to 1. */
  strength: number;
  memory: MemoryState;
}

export interface ConsolidationGroup {
  /** The entity the memories are about. */
  entity: Node;
  memories: Node[];
}

export interface SummaryInput {
  text: string;
  /** The memories summarized. */
  sources: Id[];
  /** The entity they are about. */
  about?: Id;
  name?: string;
  /** Default: `["Summary"]`. */
  labels?: string[];
  embedding?: number[];
  /** Archive the sources (default true). */
  archive_sources?: boolean;
}

/**
 * How fresh a read must be on a cluster: `local` (default) reads what the
 * member has applied, `bounded` sends it to the leader when the member
 * lags far behind, `linearizable` sees every write acknowledged before it
 * (through the leader). A single server ignores it.
 */
export type Consistency = "local" | "bounded" | "linearizable";

export interface GrafenoOptions {
  /**
   * Base URL, such as `http://127.0.0.1:7810`. For a cluster, several
   * members' URLs: the client uses one and moves to the next when it does
   * not answer.
   */
  url: string | string[];
  /** Bearer token, if the server was started with one. */
  token?: string;
  /** The consistency of every request (default `local`). */
  consistency?: Consistency;
  /**
   * Read your own writes on any member (default true): each request asks
   * the member to have applied the last position this client saw.
   */
  readYourWrites?: boolean;
  /**
   * Spread requests over the members (default false): each request starts
   * on the next one. Followers forward writes to the leader, and with
   * `readYourWrites` reads still see this client's writes.
   */
  spread?: boolean;
  /** A custom `fetch`, for tests or other runtimes. */
  fetch?: typeof fetch;
  /**
   * Keep this client's requests out of live traversal (`X-Grafeno-Quiet`):
   * for a viewer whose own reads would hide the walks it came to watch.
   */
  quiet?: boolean;
  /**
   * The tokens of a session signed in before (kept by the application):
   * the client uses its access token and renews it when it expires.
   */
  session?: Pick<SessionTokens, "access_token" | "refresh_token">;
  /** Called with new tokens after signing in or renewing, and `null` when the session ends. */
  onSession?: (tokens: SessionTokens | null) => void;
  /**
   * How many times a request refused as busy (503 with code `busy`, past
   * the server's queue) is sent again, after the `Retry-After` it gave
   * (default 0: the error is thrown at once, with `retryAfter`). The server
   * refuses such a request before running it, so writes are sent again
   * safely too.
   */
  busyRetries?: number;
}

/** Options of one GQ statement. */
/**
 * One event of a trace (format 1), in the order the walk did it. Ids are
 * node or edge ids.
 */
export type TraceEvent = { seq: number; step: number } & (
  | { kind: "anchor"; node: Id; via: string }
  | { kind: "expand"; from: Id; to: Id; edge?: Id; edges?: Id[] }
  | { kind: "keep"; node: Id; edge?: Id }
  | {
      kind: "drop";
      node?: Id;
      edge?: Id;
      nodes?: Id[];
      reason: "pattern" | "edge pattern" | "edge used" | "condition";
      condition?: string;
    }
  | { kind: "row"; index: number; nodes: Id[]; edges: Id[] }
);

/** The values a subscription's event carries (engines with `events.values`). */
export interface EventValues {
  /** The record's properties before the transaction (absent: it was created). */
  before?: Record<string, unknown>;
  /** Its properties after (absent: it was deleted). */
  after?: Record<string, unknown>;
  /** The property keys whose values differ. */
  changed?: string[];
  /** The node's text, when a subscription follows texts. */
  text?: string;
  /** The node's vector, when a subscription asked `WITH VECTORS`. */
  vector?: number[];
  vector_changed?: boolean;
  /** The subscriptions that asked for this entry. */
  subscriptions: string[];
}

/** One event: a change log entry with its values. */
export interface ChangeEvent {
  seq: number;
  op: "created" | "updated" | "deleted";
  node?: Id;
  edge?: Id;
  labels: string[];
  at: string;
  by?: string;
  values?: EventValues;
  [key: string]: unknown;
}

/** A page of a subscription's events; continue after `through`. */
export interface EventPage {
  changes: ChangeEvent[];
  last: number;
  oldest: number;
  /** Entries were pruned before they were read. */
  gap: boolean;
  through: number;
}

/** How a statement walked the graph (engines with `query.trace`). */
export interface Trace {
  format: number;
  /** The clause each step is. */
  steps: { step: number; clause: string }[];
  events: TraceEvent[];
  /** The trace reached its limit and stopped recording (the statement did not). */
  cut: boolean;
}

/** A refusal of a collaboration tool: an answer, not an error. */
export interface Refused {
  ok: false;
  error: string;
  /**
   * With error `none` (a claim without an id, engines from 0.10.0): the
   * open tasks, who holds each until when, or what it waits on.
   */
  waiting?: { id: string; status: string; owner?: string; expires_at?: string; blocked_by?: string[] }[];
  /** With error `none`: when the first lease held runs out. */
  next_expiry?: string;
  hint?: string;
  [key: string]: unknown;
}

export interface AgentStartInput {
  agent_id: string;
  provider?: string;
  model?: string;
  runtime?: string;
  capabilities?: string[];
  /** A session to take up again. */
  session?: string;
  /** Ready tasks to list (0–50, default 5). */
  ready?: number;
  cursor_name?: string;
}

export interface AgentStart {
  session: string;
  held: Record<string, unknown>[];
  ready: Record<string, unknown>[];
  events: { waiting: number; [key: string]: unknown };
  [key: string]: unknown;
}

export interface ClaimInput {
  session: string;
  /** Without it: the best ready task this agent can take. */
  id?: string;
  lease_seconds?: number;
  expected_version?: number;
  scan?: number;
}

export interface Claimed {
  id: string;
  lease: string;
  fence: number;
  expires_at: string | number;
  [key: string]: unknown;
}

/** The lease a task call proves it holds. */
export interface LeaseRef {
  id: string;
  lease: string;
  fence: number;
}

export interface CheckpointInput extends LeaseRef {
  summary: string;
  done?: string[];
  next?: string[];
  decisions?: string[];
  files?: string[];
  commit?: string;
  tests?: string[];
  blockers?: string[];
}

export interface EndTaskInput extends LeaseRef {
  how?: "release" | "complete" | "fail" | "block" | "handoff";
  /** With `handoff`: the agent id. */
  to?: string;
  reason?: string;
  /** The checkpoint to resume from. */
  checkpoint?: string;
}

export interface EventsSyncInput {
  /** Handled up to here; default: the cursor kept under `name`. */
  cursor?: number;
  name?: string;
  /** Types or families: `task`, `task.claimed`, `knowledge`, `agent`. */
  types?: string[];
  task?: string;
  entity?: string;
  room?: string;
  changes?: boolean;
  limit?: number;
  /** With nothing new, wait up to this long (0–60 s) for it; engines from 0.10.0. */
  wait_seconds?: number;
}

export interface EventsSync {
  cursor: number;
  changes: { seq: number; type: string; id?: string; v?: number; key?: string; agent?: string; other?: string }[];
  more?: boolean;
  gap?: boolean;
  /** Without a cursor: which one to hand back once handled. */
  ack?: string;
  [key: string]: unknown;
}

export interface SupersedeInput {
  id: string;
  text: string;
  expected_version?: number;
  change?: "supersession" | "correction";
  reason?: string;
  evidence?: string[];
  name?: string;
  label?: string;
  props?: Props;
  embedding?: number[];
}

/** The header that keeps a request out of live traversal. */
export const QUIET_HEADER = "x-grafeno-quiet";

/** A server-sent event as `Grafeno.stream` yields it. */
export interface ServerEvent {
  event: string;
  id?: string;
  data: string;
}

/** The work a batch of walked nodes and edges came from. */
export interface LiveActivity {
  /** Unique in the engine's process. */
  id: number;
  /** `query`, `tool:recall`, `http:k-hop`… */
  source: string;
  /** Who asked, when known. */
  by?: string;
}

/**
 * One step of a walk: a node read or expanded, or an edge followed `from`
 * the node expanded `to` its other end (the way it was walked, not the
 * edge's direction).
 */
export type LiveEvent = { kind: "node"; id: Id } | { kind: "edge"; id: Id; from: Id; to: Id };

/** Steps of one namespace, in the order they happened. */
export interface LiveBatch {
  activity?: LiveActivity;
  ns: string;
  events: LiveEvent[];
}

/** What `Namespace.live` yields: a batch of steps, or how many were lost because the client fell behind. */
export type LiveMessage = { type: "batch"; batch: LiveBatch } | { type: "lost"; count: number };

export interface LiveOptions {
  /** Batches the server keeps waiting for a slow client before it drops (and counts) the rest: 1–4096, default 256. */
  capacity?: number;
  /** Ends the stream. */
  signal?: AbortSignal;
}

/** One entry of the change log. */
export interface Change {
  seq: number;
  op: string;
  [key: string]: unknown;
}

/** A page of the change log; continue after `through` (or the last `seq`). */
export interface ChangePage {
  changes: Change[];
  last: number;
  oldest: number;
  gap?: boolean;
  through?: number;
}

export interface ChangesOptions {
  since?: number;
  limit?: number;
  /**
   * Only changes carrying these domain events: types or families
   * (`task`, `knowledge.superseded`); engines with `changes.events`.
   */
  events?: string[];
}

export interface QueryOptions {
  /**
   * A write sent again with the same key (a retry after a lost answer)
   * runs once: later sends return the first result.
   */
  idempotencyKey?: string;
  /** The consistency of this statement, over the client's. */
  consistency?: Consistency;
  /**
   * On a cluster, `on` splits a read across the members whenever its shape
   * allows, `off` never; `auto` (default) when it is costly enough.
   */
  split?: "auto" | "on" | "off";
  /** Record how the statement walks the graph: `trace` in the result. */
  trace?: boolean;
  /** Keep this statement out of live traversal (engines with `live.traversal`). */
  quiet?: boolean;
}

/** An error returned by the server (or a network failure, with status 0). */
export class GrafenoError extends Error {
  readonly status: number;
  readonly code: string;
  /** Other fields of the error (`conflicts` of a refused merge). */
  readonly details: Record<string, unknown>;
  /** Seconds to wait before sending it again, when the server said (`Retry-After`, as on a 503). */
  readonly retryAfter: number | undefined;

  constructor(
    status: number,
    code: string,
    message: string,
    details: Record<string, unknown> = {},
    retryAfter?: number,
  ) {
    super(message);
    this.name = "GrafenoError";
    this.status = status;
    this.code = code;
    this.details = details;
    this.retryAfter = retryAfter;
  }
}

export class Grafeno {
  readonly #urls: string[];
  #current = 0;
  #position = 0;
  #token: string | undefined;
  #refresh: string | undefined;
  readonly #onSession: ((tokens: SessionTokens | null) => void) | undefined;
  readonly #consistency: Consistency | undefined;
  readonly #readYourWrites: boolean;
  readonly #spread: boolean;
  readonly #fetch: typeof fetch;
  readonly #quiet: boolean;
  readonly #busyRetries: number;
  #about: About | undefined;

  constructor(options: GrafenoOptions) {
    const urls = Array.isArray(options.url) ? options.url : [options.url];
    this.#urls = urls.map((url) => url.replace(/\/+$/, "")).filter((url) => url !== "");
    if (this.#urls.length === 0) throw new Error("Grafeno needs at least one URL");
    this.#token = options.session?.access_token ?? options.token;
    this.#refresh = options.session?.refresh_token;
    this.#onSession = options.onSession;
    this.#consistency = options.consistency;
    this.#readYourWrites = options.readYourWrites ?? true;
    this.#spread = options.spread ?? false;
    this.#busyRetries = Math.max(0, Math.floor(options.busyRetries ?? 0));
    // Browsers refuse `fetch` called as a method of another object
    // ("Illegal invocation"), so the global one is bound to `globalThis`.
    this.#fetch = options.fetch ?? fetch.bind(globalThis);
    this.#quiet = options.quiet ?? false;
  }

  /** The member this client talks to now. */
  get url(): string {
    return this.#urls[this.#current];
  }

  /** The latest cluster position this client saw (0 on a single server). */
  get position(): number {
    return this.#position;
  }

  /** The cluster as the current member sees it: role, leader, positions, voters (owners only). */
  cluster(): Promise<Record<string, unknown>> {
    return this.request("GET", "/v1/cluster");
  }

  /** Operations on one namespace (a user, organization or agent). */
  namespace(name: string): Namespace {
    return new Namespace(this, name);
  }

  health(): Promise<{ status: string; version: string; layout?: number }> {
    return this.request("GET", "/health");
  }

  /**
   * What the engine is and can do (`GET /v1/about`, public). An engine from
   * before it answers 404: the client then tells what it can from `/health`
   * (`legacy: true`, the capabilities of that time).
   */
  async about(): Promise<About> {
    try {
      this.#about = await this.request<About>("GET", "/v1/about");
    } catch (error) {
      if (!(error instanceof GrafenoError) || error.status !== 404) throw error;
      const health = await this.health();
      this.#about = {
        product: "grafeno",
        version: health.version,
        api: { version: 1, supported: [1] },
        layout: health.layout ?? 0,
        capabilities: [...LEGACY_CAPABILITIES],
        auth: { token: true, accounts: true, open: false, password_sign_in: true },
        cluster: null,
        legacy: true,
      };
    }
    return this.#about;
  }

  /**
   * Checks the engine before using it: reads `about()` and fails with
   * `incompatible` (status 0) if it speaks no API version this client
   * does. Afterwards `supports()` answers from what it said.
   */
  async connect(): Promise<About> {
    const about = await this.about();
    const shared = about.api.supported.filter((version) => API_VERSIONS.includes(version));
    if (shared.length === 0) {
      throw new GrafenoError(
        0,
        "incompatible",
        `the engine ${about.version} speaks API ${about.api.supported.join(", ")}; this client speaks ${API_VERSIONS.join(", ")}`,
        { engine: about.version, engineApi: about.api.supported, clientApi: [...API_VERSIONS] },
      );
    }
    return about;
  }

  /** What the engine said about itself, once `about()` or `connect()` ran. */
  get engine(): About | undefined {
    return this.#about;
  }

  /**
   * Whether the engine can do `capability` (`"audit"`, `"query.split"`, …),
   * from `about()` or `connect()`; false before either ran.
   */
  supports(capability: string): boolean {
    return this.#about?.capabilities.includes(capability) ?? false;
  }

  /** The settings the server runs with, without secrets (superusers; capability `settings`). */
  settings(): Promise<Record<string, unknown>> {
    return this.request("GET", "/v1/settings");
  }

  /** Every namespace that has nodes, in name order. */
  namespaces(): Promise<NamespaceInfo[]> {
    return this.request("GET", "/v1/namespaces");
  }

  /**
   * Creates an empty namespace, with a description or with options
   * (`language`; `indexing` on engines after 0.5.3); fails with status 409
   * (`conflict`) if it exists.
   */
  createNamespace(name: string, options?: string | NamespaceOptions): Promise<NamespaceInfo> {
    const rest = typeof options === "string" ? { description: options } : (options ?? {});
    return this.request("POST", "/v1/namespaces", { name, ...rest });
  }

  /** One namespace; fails with status 404 if it does not exist. */
  getNamespace(name: string): Promise<NamespaceInfo> {
    return this.request("GET", `/v1/namespaces/${encodeURIComponent(name)}`);
  }

  /** Sets the description of a namespace (`null` removes it). */
  describeNamespace(name: string, description: string | null): Promise<NamespaceInfo> {
    return this.request("PATCH", `/v1/namespaces/${encodeURIComponent(name)}`, { description });
  }

  /**
   * Changes a namespace's description, language or indexing policy: a
   * field left out stays, `null` removes the description or the language.
   * A new policy keeps the indexes there and builds none; only properties
   * it has not seen get indexes.
   */
  updateNamespace(name: string, patch: NamespacePatch): Promise<NamespaceInfo> {
    return this.request("PATCH", `/v1/namespaces/${encodeURIComponent(name)}`, patch);
  }

  /** Gives a namespace an indexing policy (engines after 0.5.3). */
  setIndexing(name: string, indexing: IndexingPolicy): Promise<NamespaceInfo> {
    return this.updateNamespace(name, { indexing });
  }

  /**
   * Deletes a namespace and everything in it; refused (409) while aliases
   * point at it. It cannot be undone.
   */
  dropNamespace(name: string): Promise<{ nodes: number; edges: number }> {
    return this.request("DELETE", `/v1/namespaces/${encodeURIComponent(name)}`);
  }

  // Aliases (engines after 0.5.3)

  /** The aliases whose namespace the caller may read. */
  aliases(): Promise<Alias[]> {
    return this.request("GET", "/v1/aliases");
  }

  /** One alias; fails with status 404 if there is none of that name. */
  getAlias(name: string): Promise<Alias> {
    return this.request("GET", `/v1/aliases/${encodeURIComponent(name)}`);
  }

  /**
   * Points an alias at a namespace, making it or moving it in one commit
   * (`schema` on the namespace and on the one it leaves). Requests through
   * the alias see the new namespace from then on.
   */
  setAlias(name: string, namespace: string): Promise<AliasChange> {
    return this.request("PUT", `/v1/aliases/${encodeURIComponent(name)}`, { namespace });
  }

  /** Removes an alias; its namespace stays. */
  async deleteAlias(name: string): Promise<void> {
    await this.request("DELETE", `/v1/aliases/${encodeURIComponent(name)}`);
  }

  // Storage (owners; engines after 0.5.3)

  /**
   * What the database takes on disk: tables, the file, free and
   * fragmented bytes, work pending, compression and its dictionaries, the
   * last online compaction. With `namespaces`, each namespace's records
   * (it reads them all).
   */
  storage(options: { namespaces?: boolean } = {}): Promise<StorageReport> {
    return this.request("GET", `/v1/storage${options.namespaces ? "?namespaces=true" : ""}`);
  }

  /** Every storage migration recorded in the file, with its steps. */
  storageMigrations(): Promise<Migration[]> {
    return this.request("GET", "/v1/storage/migrations");
  }

  /** The plan of a storage migration, without running it. */
  planStorageMigration(options: MigrationOptions = {}): Promise<Migration> {
    return this.request("POST", "/v1/storage/migrations", { options, dry_run: true });
  }

  /**
   * Plans a storage migration and runs it to its end through the server's
   * writer, batch by batch, while the server keeps serving; answers when it
   * ends. Refused on a cluster member.
   */
  runStorageMigration(options: MigrationOptions = {}): Promise<Migration> {
    return this.request("POST", "/v1/storage/migrations", { options });
  }

  /** Runs an interrupted storage migration to its end, from its checkpoint. */
  resumeStorageMigration(id: string): Promise<Migration> {
    return this.request("POST", "/v1/storage/migrations", { resume: id });
  }

  /**
   * Compacts the open database file now, pass by pass, giving back the
   * space deletes freed; requests that come during a pass wait for it.
   * `maximum` also packs partly filled pages; no pass starts after
   * `maxSecs` (600 by default).
   */
  compactStorage(options: { maximum?: boolean; maxSecs?: number } = {}): Promise<Compaction> {
    return this.request("POST", "/v1/storage/compact", { maximum: options.maximum, max_secs: options.maxSecs });
  }

  /** Who this client is: the server's token, or an account (by key or session) with its grants. */
  whoami(): Promise<AccessKey & Partial<Account> & { via?: { kind: "key" | "session"; name: string }; scope?: KeyScope }> {
    return this.request("GET", "/v1/whoami");
  }

  /** Whether the server is open, and whether its first account can be made. */
  authStatus(): Promise<AuthStatus> {
    return this.request("GET", "/v1/auth/status");
  }

  #adopt(tokens: SessionTokens): SessionTokens {
    this.#token = tokens.access_token;
    this.#refresh = tokens.refresh_token;
    this.#onSession?.(tokens);
    return tokens;
  }

  /** Signs in with a user's name and password; the client then uses the session. */
  async signIn(name: string, password: string): Promise<SessionTokens> {
    this.#token = undefined;
    return this.#adopt(await this.request<SessionTokens>("POST", "/v1/auth/signin", { name, password }));
  }

  /** On an open server with no accounts, makes the first one (a superuser) and signs it in. */
  async setup(name: string, password: string): Promise<SessionTokens> {
    return this.#adopt(await this.request<SessionTokens>("POST", "/v1/auth/setup", { name, password }));
  }

  /** New tokens for the session (both replaced); done by itself when the access token expires. */
  async refreshSession(): Promise<SessionTokens> {
    if (!this.#refresh) throw new GrafenoError(401, "unauthorized", "not signed in");
    const refresh_token = this.#refresh;
    this.#token = undefined;
    try {
      return this.#adopt(await this.request<SessionTokens>("POST", "/v1/auth/refresh", { refresh_token }));
    } catch (error) {
      this.#refresh = undefined;
      this.#onSession?.(null);
      throw error;
    }
  }

  /** Ends this client's session. */
  async signOut(): Promise<void> {
    try {
      await this.request("POST", "/v1/auth/signout");
    } finally {
      this.#token = undefined;
      this.#refresh = undefined;
      this.#onSession?.(null);
    }
  }

  /** The signed-in account's sessions (a superuser's: `account`'s, or `*` for all). */
  sessions(account?: string): Promise<SessionInfo[]> {
    return this.request("GET", `/v1/auth/sessions${account ? `?account=${encodeURIComponent(account)}` : ""}`);
  }

  /** Ends one of the account's sessions (a superuser: anyone's). */
  async endSession(id: string): Promise<void> {
    await this.request("DELETE", `/v1/auth/sessions/${encodeURIComponent(id)}`);
  }

  /** Changes the signed-in user's password; its other sessions end. */
  async changePassword(currentPassword: string, newPassword: string): Promise<void> {
    await this.request("POST", "/v1/auth/password", { current_password: currentPassword, new_password: newPassword });
  }

  /** Every account (superusers). */
  accounts(): Promise<Account[]> {
    return this.request("GET", "/v1/accounts");
  }

  /** Makes a user (with a password) or a service account (superusers). */
  createAccount(account: {
    name: string;
    kind: "user" | "service";
    password?: string;
    grants?: Grant[];
    roles?: string[];
    superuser?: boolean;
    own_only?: boolean;
    description?: string;
  }): Promise<Account> {
    return this.request("POST", "/v1/accounts", account);
  }

  /** Changes an account: password, grants, status (superusers). */
  changeAccount(
    name: string,
    change: {
      password?: string;
      grants?: Grant[];
      roles?: string[];
      superuser?: boolean;
      own_only?: boolean;
      disabled?: boolean;
      /** Microseconds or an ISO 8601 date; `null` for never. */
      expires_at?: number | string | null;
      /** Replaces the attributes record policies compare with. */
      attributes?: Record<string, unknown>;
      description?: string | null;
    },
  ): Promise<Account> {
    return this.request("PATCH", `/v1/accounts/${encodeURIComponent(name)}`, change);
  }

  /** Deletes an account with its keys and sessions (superusers). */
  async deleteAccount(name: string): Promise<void> {
    await this.request("DELETE", `/v1/accounts/${encodeURIComponent(name)}`);
  }

  /** Audit events after `since` (the `audit` privilege), 14.5. */
  audit(options: { since?: number; limit?: number } = {}): Promise<AuditPage> {
    const query = new URLSearchParams();
    if (options.since !== undefined) query.set("since", String(options.since));
    if (options.limit !== undefined) query.set("limit", String(options.limit));
    const suffix = query.size > 0 ? `?${query}` : "";
    return this.request("GET", `/v1/audit${suffix}`);
  }

  /** Every privilege by what it applies to (14.2). */
  privilegeCatalog(): Promise<PrivilegeCatalog> {
    return this.request("GET", "/v1/privileges");
  }

  /** The roles (`manage_roles`). */
  roles(): Promise<RoleDefinition[]> {
    return this.request("GET", "/v1/admin/roles");
  }

  /** One role (`manage_roles`). */
  role(name: string): Promise<RoleDefinition> {
    return this.request("GET", `/v1/admin/roles/${encodeURIComponent(name)}`);
  }

  /** Defines or replaces a role; cycles are refused (`manage_roles`). */
  putRole(
    name: string,
    role: { privileges?: Privilege[]; grants?: Grant[]; roles?: string[]; policies?: Policy[]; description?: string },
  ): Promise<RoleDefinition> {
    return this.request("PUT", `/v1/admin/roles/${encodeURIComponent(name)}`, role);
  }

  /** Removes a role; every account and role that had it loses it. */
  async deleteRole(name: string): Promise<void> {
    await this.request("DELETE", `/v1/admin/roles/${encodeURIComponent(name)}`);
  }

  /**
   * Grants privileges (actions such as `read`, or the levels `reader`,
   * `editor`, `admin`) on an object to roles; `deny` denies them instead.
   */
  grant(privileges: string[], on: PrivilegeObject, to: string[], options: { deny?: boolean } = {}): Promise<QueryResult> {
    return this.request("POST", "/v1/admin/grants", { privileges, on, to, deny: options.deny ?? false });
  }

  /** Revokes privileges on an object from roles: grants, denials or both. */
  revoke(
    privileges: string[],
    on: PrivilegeObject,
    from: string[],
    which: "grants" | "denials" | "both" = "both",
  ): Promise<QueryResult> {
    return this.request("POST", "/v1/admin/grants/revoke", { privileges, on, from, which });
  }

  /** Gives roles to accounts (`manage_accounts`) or roles (`manage_roles`). */
  grantRoles(roles: string[], to: string[]): Promise<QueryResult> {
    return this.request("POST", "/v1/admin/grants/roles", { roles, to });
  }

  /** Takes roles from accounts or roles. */
  revokeRoles(roles: string[], from: string[]): Promise<QueryResult> {
    return this.request("POST", "/v1/admin/grants/roles/revoke", { roles, from });
  }

  /** An account's or a role's privileges, each with the role it comes from. */
  privilegesOf(holder: string): Promise<QueryResult> {
    return this.request("GET", `/v1/admin/grants?holder=${encodeURIComponent(holder)}`);
  }

  /** Replaces a key's secret; the new one is returned only here, the old one stops working. */
  rotateKey(name: string): Promise<{ key: AccessKey; secret: string }> {
    return this.request("POST", `/v1/keys/${encodeURIComponent(name)}/rotate`);
  }

  /** The API keys: every one for superusers, the account's own for others. */
  keys(): Promise<AccessKey[]> {
    return this.request("GET", "/v1/keys");
  }

  /** Creates an API key; its secret is returned only here. */
  createKey(key: {
    name: string;
    /** The account it belongs to (the caller's when absent). */
    account?: string;
    grants?: Grant[];
    owner?: boolean;
    own_only?: boolean;
    scope?: KeyScope;
    expires_in_days?: number;
    description?: string;
  }): Promise<{
    key: AccessKey;
    secret: string;
  }> {
    return this.request("POST", "/v1/keys", key);
  }

  /** Revokes an API key: its secret stops working at once. */
  async revokeKey(name: string): Promise<void> {
    await this.request("DELETE", `/v1/keys/${encodeURIComponent(name)}`);
  }

  /** The graph algorithms `CALL algo.*` and `algorithm()` can run. */
  algorithms(): Promise<AlgorithmInfo[]> {
    return this.request("GET", "/v1/algorithms");
  }

  /** A JSON Lines export of `namespaces` (all of them by default). */
  /** A consistent copy of the whole database file, taken while the server keeps serving (owners only). */
  async backup(): Promise<ArrayBuffer> {
    return this.#send("GET", "/v1/backup").then((response) => response.arrayBuffer());
  }

  async export(namespaces: string[] = []): Promise<string> {
    const query = namespaces.length ? `?ns=${encodeURIComponent(namespaces.join(","))}` : "";
    return this.#send("GET", `/v1/export${query}`).then((response) => response.text());
  }

  /** Imports a JSON Lines export in one transaction: all of it or nothing. */
  /**
   * Imports an export. `bulk` loads it in chunks: faster for large exports,
   * but an error keeps the chunks before it.
   */
  async import(dump: string, options: { bulk?: boolean } = {}): Promise<DumpStats> {
    const path = options.bulk ? "/v1/import?bulk=true" : "/v1/import";
    const response = await this.#send("POST", path, dump, "application/x-ndjson");
    return (await response.json()) as DumpStats;
  }

  /**
   * A namespace as GraphML, or as CSV of its nodes or its facts, with typed
   * headers (`name:int`, `:LABEL`). Retracted facts are left out.
   */
  async exportAs(namespace: string, format: InterchangeFormat): Promise<string> {
    const ns = encodeURIComponent(namespace);
    const path = format === "graphml" ? `/v1/${ns}/export.graphml` : `/v1/${ns}/export/${format}`;
    return this.#send("GET", path).then((response) => response.text());
  }

  /**
   * Imports GraphML, or CSV of nodes or facts, into a namespace (admin).
   * Grafeno ids update their records; other ids map to new nodes. Import
   * nodes before the facts between them.
   */
  async importAs(namespace: string, format: InterchangeFormat, text: string): Promise<InterchangeStats> {
    const ns = encodeURIComponent(namespace);
    const type = format === "graphml" ? "application/xml" : "text/csv";
    const response = await this.#send("POST", `/v1/${ns}/import/${format}`, text, type);
    return (await response.json()) as InterchangeStats;
  }

  /**
   * Opens a stream of server-sent events at `path` and yields them as they
   * come, until the server ends it or `signal` aborts (the generator then
   * returns). Used by `Namespace.live`.
   */
  async *stream(
    path: string,
    options: { signal?: AbortSignal; headers?: Record<string, string> } = {},
  ): AsyncGenerator<ServerEvent> {
    const { signal } = options;
    let response: Response;
    try {
      response = await this.#send("GET", path, undefined, undefined, { accept: "text/event-stream", ...options.headers }, signal);
    } catch (error) {
      if (signal?.aborted) return;
      throw error;
    }
    if (!response.body) return;
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    const stop = () => void reader.cancel().catch(() => undefined);
    signal?.addEventListener("abort", stop, { once: true });
    let buffer = "";
    try {
      for (;;) {
        let chunk: ReadableStreamReadResult<string>;
        try {
          chunk = await reader.read();
        } catch (error) {
          if (signal?.aborted) return;
          throw error;
        }
        if (chunk.done) return;
        buffer += chunk.value.replace(/\r\n?/g, "\n");
        let end: number;
        while ((end = buffer.indexOf("\n\n")) >= 0) {
          const block = buffer.slice(0, end);
          buffer = buffer.slice(end + 2);
          const event = parseEvent(block);
          if (event) yield event;
        }
      }
    } finally {
      signal?.removeEventListener("abort", stop);
      stop();
    }
  }

  /** Sends a request and parses the JSON response. */
  async request<T>(method: string, path: string, body?: unknown, extra: Record<string, string> = {}): Promise<T> {
    const response = await this.#send(
      method,
      path,
      body === undefined ? undefined : JSON.stringify(body),
      "application/json",
      extra,
    );
    const text = await response.text();
    return (text ? JSON.parse(text) : undefined) as T;
  }

  /**
   * Sends a request; throws `GrafenoError` unless the response is a
   * success. A request refused as busy is sent again up to `busyRetries`
   * times, after the `Retry-After` the server gave (1 to 30 seconds).
   */
  async #send(
    method: string,
    path: string,
    body?: string,
    contentType?: string,
    extra: Record<string, string> = {},
    signal?: AbortSignal,
  ): Promise<Response> {
    for (let attempt = 0; ; attempt++) {
      try {
        return await this.#sendRenewing(method, path, body, contentType, extra, signal);
      } catch (error) {
        if (!(error instanceof GrafenoError) || error.code !== "busy" || attempt >= this.#busyRetries) throw error;
        const seconds = Math.min(Math.max(error.retryAfter ?? 1, 1), 30);
        await new Promise((resolve) => setTimeout(resolve, seconds * 1000));
      }
    }
  }

  /** Sends a request; an expired session is renewed once, and the request sent again. */
  async #sendRenewing(
    method: string,
    path: string,
    body?: string,
    contentType?: string,
    extra: Record<string, string> = {},
    signal?: AbortSignal,
  ): Promise<Response> {
    try {
      return await this.#sendOnce(method, path, body, contentType, extra, signal);
    } catch (error) {
      if (error instanceof GrafenoError && error.code === "session_expired" && this.#refresh && !path.startsWith("/v1/auth/")) {
        await this.refreshSession();
        return this.#sendOnce(method, path, body, contentType, extra, signal);
      }
      throw error;
    }
  }

  async #sendOnce(
    method: string,
    path: string,
    body?: string,
    contentType?: string,
    extra: Record<string, string> = {},
    signal?: AbortSignal,
  ): Promise<Response> {
    const headers: Record<string, string> = {};
    if (body !== undefined && contentType) headers["content-type"] = contentType;
    if (this.#token) headers.authorization = `Bearer ${this.#token}`;
    if (this.#consistency) headers["x-grafeno-consistency"] = this.#consistency;
    if (this.#readYourWrites && this.#position > 0) headers["x-grafeno-after"] = String(this.#position);
    if (this.#quiet) headers[QUIET_HEADER] = "1";
    Object.assign(headers, extra);
    // The member in use first (the next one when spreading), then the
    // others in turn.
    if (this.#spread) this.#current = (this.#current + 1) % this.#urls.length;
    let response: Response | undefined;
    const failures: string[] = [];
    for (let step = 0; step < this.#urls.length && response === undefined; step++) {
      const at = (this.#current + step) % this.#urls.length;
      try {
        response = await this.#fetch(this.#urls[at] + path, { method, headers, body, signal });
        this.#current = at;
      } catch (error) {
        if (signal?.aborted) throw signal.reason;
        failures.push(`${this.#urls[at]}: ${String(error)}`);
      }
    }
    if (response === undefined) {
      throw new GrafenoError(0, "network", `request to Grafeno failed: ${failures.join("; ")}`);
    }
    const seen = Number(response.headers.get("x-grafeno-position"));
    if (Number.isSafeInteger(seen) && seen > this.#position) this.#position = seen;
    if (!response.ok) {
      const text = await response.text();
      let error: ({ code?: string; message?: string } & Record<string, unknown>) | undefined;
      try {
        error = (JSON.parse(text) as { error?: { code?: string; message?: string } & Record<string, unknown> }).error;
      } catch {
        error = undefined;
      }
      const { code, message, ...details } = error ?? {};
      throw new GrafenoError(
        response.status,
        code ?? "http",
        message ?? (text || response.statusText),
        details,
        retryAfter(response.headers.get("retry-after")),
      );
    }
    return response;
  }
}

/** The seconds of a `Retry-After` header: a number of them, or an HTTP date. */
function retryAfter(header: string | null): number | undefined {
  if (header === null || header.trim() === "") return undefined;
  const seconds = Number(header);
  if (Number.isFinite(seconds)) return Math.max(0, seconds);
  const at = Date.parse(header);
  return Number.isNaN(at) ? undefined : Math.max(0, Math.ceil((at - Date.now()) / 1000));
}

function listQuery(options: ListOptions): string {
  const params = new URLSearchParams();
  if (options.label !== undefined) params.set("label", options.label);
  if (options.after !== undefined) params.set("after", options.after);
  if (options.limit !== undefined) params.set("limit", String(options.limit));
  return params.size ? `?${params}` : "";
}

/** An explicit transaction, as `begin` reports it. */
export interface TransactionInfo {
  id: string;
  read_only: boolean;
  started_at: string;
  timeout_secs: number;
  statements: number;
  /** Why it failed, when a statement in it did: only `rollback` ends it. */
  failed: string | null;
}

export interface BeginOptions {
  /** One snapshot, no writes. */
  readOnly?: boolean;
  /** Seconds without a request before the server rolls it back (at most its own). */
  timeoutSecs?: number;
}

/**
 * An explicit transaction (engines with the `transactions` capability):
 * statements across calls, then `commit` or `rollback`. A writing one holds
 * the server's writer while it is open, so end it promptly.
 */
export class Transaction {
  readonly #client: Grafeno;
  readonly #base: string;
  readonly info: TransactionInfo;

  constructor(client: Grafeno, base: string, info: TransactionInfo) {
    this.#client = client;
    this.#base = `${base}/transactions/${encodeURIComponent(info.id)}`;
    this.info = info;
  }

  get id(): string {
    return this.info.id;
  }

  /** Runs one GQ statement in the transaction. */
  query(query: string, params: Record<string, unknown> = {}): Promise<QueryResult> {
    return this.#client.request("POST", `${this.#base}/query`, { query, params });
  }

  /** Its current state on the server. */
  status(): Promise<TransactionInfo> {
    return this.#client.request("GET", this.#base);
  }

  /** Makes everything it did durable and visible, at once. */
  async commit(): Promise<void> {
    await this.#client.request("POST", `${this.#base}/commit`);
  }

  /** Discards everything it did. */
  async rollback(): Promise<void> {
    await this.#client.request("POST", `${this.#base}/rollback`);
  }
}

export class Namespace {
  readonly #client: Grafeno;
  readonly #base: string;
  readonly name: string;

  constructor(client: Grafeno, name: string) {
    this.#client = client;
    this.name = name;
    this.#base = `/v1/${encodeURIComponent(name)}`;
  }

  #call<T>(method: string, path: string, body?: unknown): Promise<T> {
    return this.#client.request<T>(method, this.#base + path, body);
  }

  // Nodes

  /** Creates a node, or upserts it when `input.id` is set. */
  createNode(input: NodeInput): Promise<{ id: Id; created: boolean }> {
    return this.#call("POST", "/nodes", input);
  }

  /** Creates the node with this id or replaces it entirely (edges are kept). */
  putNode(id: Id, input: Omit<NodeInput, "id">): Promise<{ id: Id; created: boolean }> {
    return this.#call("PUT", `/nodes/${encodeURIComponent(id)}`, input);
  }

  getNode(id: Id): Promise<NodeWithText> {
    return this.#call("GET", `/nodes/${encodeURIComponent(id)}`);
  }

  /** Reads nodes and edges in one snapshot and one request. */
  readMany(input: ReadManyInput): Promise<ReadManyResult> {
    return this.#call("POST", "/read-many", input);
  }

  /** A page of nodes in creation order, only those with `label` if given. */
  listNodes(options: ListOptions = {}): Promise<Page<Node>> {
    return this.#call("GET", `/nodes${listQuery(options)}`);
  }

  /** A page of edges (retracted ones included), only those with `label` if given. */
  listEdges(options: ListOptions = {}): Promise<Page<Edge>> {
    return this.#call("GET", `/edges${listQuery(options)}`);
  }

  /** Every node, following the pages. */
  async *allNodes(options: Omit<ListOptions, "after"> = {}): AsyncGenerator<Node> {
    let after: Id | undefined;
    do {
      const page = await this.listNodes({ ...options, after });
      yield* page.items;
      after = page.next ?? undefined;
    } while (after);
  }

  /**
   * Nodes by their properties, as rows of a table (engines after 0.5.3):
   * a label, conditions (`where: { country: "PE", age: { gte: 18 } }`),
   * one property to sort by and a page size. Pages continue right after
   * the last node (`after: page.next`), so they neither skip nor repeat
   * nodes while others write.
   */
  findNodes(input: FindInput = {}): Promise<FindPage> {
    return this.#call("POST", "/nodes/find", input);
  }

  /** Every node `findNodes` finds, following the pages. */
  async *findAllNodes(input: Omit<FindInput, "after"> = {}): AsyncGenerator<Node> {
    let after: string | undefined;
    do {
      const page = await this.findNodes({ ...input, after });
      yield* page.items;
      after = page.next ?? undefined;
    } while (after);
  }

  /**
   * The namespace's indexes, as `SHOW INDEXES` lists them: on engines
   * after 0.5.3 with their `origin` (`manual` or `auto`) and `uses`.
   */
  async indexes(): Promise<IndexInfo[]> {
    const result = await this.query("SHOW INDEXES");
    return result.rows.map(
      (row) => Object.fromEntries(result.columns.map((column, at) => [column, row[at]])) as unknown as IndexInfo,
    );
  }

  stats(): Promise<NamespaceStats> {
    return this.#call("GET", "/stats");
  }

  /** Facts that contradicted earlier ones under a constraint, newest first. */
  contradictions(options: { limit?: number } = {}): Promise<ConstraintEvent[]> {
    const query = options.limit === undefined ? "" : `?limit=${options.limit}`;
    return this.#call("GET", `/contradictions${query}`);
  }

  /**
   * Rebuilds a vector graph worn by removals (admin): a vector index, or the
   * namespace's own vectors without one.
   */
  compact(options: { index?: string } = {}): Promise<CompactReport> {
    const query = options.index === undefined ? "" : `?index=${encodeURIComponent(options.index)}`;
    return this.#call("POST", `/compact${query}`);
  }

  // Memory tools (the `tools` capability)

  /** The memory tools the caller may run here: those that write only with a right to write. */
  async tools(options: { profile?: string[] } = {}): Promise<ToolInfo[]> {
    const profile = options.profile?.length ? `?${new URLSearchParams({ profile: options.profile.join(",") })}` : "";
    return (await this.#call<{ tools: ToolInfo[] }>("GET", `/tools${profile}`)).tools;
  }

  /**
   * Runs a memory tool (`palace_map`, `palace_walk`, `palace_reflect`,
   * `timeline`, `recall`…) with its arguments, as the caller, and returns
   * what it answered, a refusal included (`isError`).
   */
  callTool<T = unknown>(name: string, args: Record<string, unknown> = {}): Promise<ToolResult<T>> {
    return this.#call("POST", `/tools/${encodeURIComponent(name)}`, args);
  }

  /**
   * Runs a memory tool and returns its answer as data; a refusal throws a
   * `GrafenoError` with code `tool_error` and the tool's own words.
   */
  async tool<T = unknown>(name: string, args: Record<string, unknown> = {}): Promise<T> {
    const result = await this.callTool<T>(name, args);
    const text = result.content.map((part) => part.text).join("\n");
    if (result.isError) throw new GrafenoError(400, "tool_error", text, { tool: name });
    return (result.structuredContent ?? (text as unknown)) as T;
  }

  /** Checks that indexes and counters agree with the records. */
  check(): Promise<CheckReport> {
    return this.#call("GET", "/check");
  }

  /** Rebuilds the namespace's indexes and counters from its records. */
  rebuild(): Promise<RebuildReport> {
    return this.#call("POST", "/rebuild");
  }

  patchNode(id: Id, patch: NodePatch): Promise<NodeWithText> {
    return this.#call("PATCH", `/nodes/${encodeURIComponent(id)}`, patch);
  }

  /**
   * Deletes the node, its edges, text and embedding. A node in a hyperedge
   * is refused (409) unless `hyperedges` says `cascade` (delete them) or
   * `detach` (take the node out).
   */
  async deleteNode(id: Id, options: { hyperedges?: OnHyperEdges } = {}): Promise<void> {
    const query = options.hyperedges ? `?hyperedges=${options.hyperedges}` : "";
    await this.#call("DELETE", `/nodes/${encodeURIComponent(id)}${query}`);
  }

  neighbors(
    id: Id,
    options: { direction?: Direction; labels?: string[]; validAt?: TimeInput; knownAt?: TimeInput } = {},
  ): Promise<Neighbor[]> {
    const params = new URLSearchParams();
    if (options.direction) params.set("direction", options.direction);
    if (options.labels?.length) params.set("label", options.labels.join(","));
    if (options.validAt !== undefined) params.set("valid_at", String(options.validAt));
    if (options.knownAt !== undefined) params.set("known_at", String(options.knownAt));
    const query = params.size ? `?${params}` : "";
    return this.#call("GET", `/nodes/${encodeURIComponent(id)}/neighbors${query}`);
  }

  // Edges

  createEdge(input: EdgeInput): Promise<{ id: Id }> {
    return this.#call("POST", "/edges", input);
  }

  getEdge(id: Id): Promise<Edge> {
    return this.#call("GET", `/edges/${encodeURIComponent(id)}`);
  }

  async deleteEdge(id: Id): Promise<void> {
    await this.#call("DELETE", `/edges/${encodeURIComponent(id)}`);
  }

  /** The fact stopped being true at `at`; its history is kept. */
  invalidateEdge(id: Id, at: TimeInput): Promise<Edge> {
    return this.#call("POST", `/edges/${encodeURIComponent(id)}/invalidate`, { at });
  }

  /** The fact was a mistake; it stays visible to `known_at` queries. */
  retractEdge(id: Id): Promise<Edge> {
    return this.#call("POST", `/edges/${encodeURIComponent(id)}/retract`);
  }

  // Hyperedges (engines with the `hyperedges` capability)

  createHyperedge(input: HyperEdgeInput): Promise<{ id: Id }> {
    return this.#call("POST", "/hyperedges", input);
  }

  /** A page of hyperedges (retracted ones included), only those with `label` if given. */
  listHyperedges(options: ListOptions = {}): Promise<Page<HyperEdge>> {
    return this.#call("GET", `/hyperedges${listQuery(options)}`);
  }

  getHyperedge(id: Id): Promise<HyperEdge> {
    return this.#call("GET", `/hyperedges/${encodeURIComponent(id)}`);
  }

  patchHyperedge(id: Id, patch: HyperEdgePatch): Promise<HyperEdge> {
    return this.#call("PATCH", `/hyperedges/${encodeURIComponent(id)}`, patch);
  }

  async deleteHyperedge(id: Id): Promise<void> {
    await this.#call("DELETE", `/hyperedges/${encodeURIComponent(id)}`);
  }

  /** The fact stopped being true at `at`; its history is kept. */
  invalidateHyperedge(id: Id, at: TimeInput): Promise<HyperEdge> {
    return this.#call("POST", `/hyperedges/${encodeURIComponent(id)}/invalidate`, { at });
  }

  /** The fact was a mistake; it stays visible to `known_at` reads. */
  retractHyperedge(id: Id): Promise<HyperEdge> {
    return this.#call("POST", `/hyperedges/${encodeURIComponent(id)}/retract`);
  }

  /**
   * The hyperedges every one of `nodes` takes part in (256 at most); with
   * `exact`, those whose nodes are exactly these. Retracted ones are left
   * out unless `knownAt` reaches back before the retraction.
   */
  findHyperedges(nodes: Id[], options: HyperEdgeFilter & { exact?: boolean } = {}): Promise<HyperEdge[]> {
    return this.#call("POST", "/hyperedges/find", {
      nodes,
      exact: options.exact ?? false,
      label: options.labels?.length ? options.labels.join(",") : undefined,
      valid_at: options.validAt === undefined ? undefined : String(options.validAt),
      known_at: options.knownAt === undefined ? undefined : String(options.knownAt),
    });
  }

  /** The hyperedges a node takes part in. */
  nodeHyperedges(id: Id, options: HyperEdgeFilter = {}): Promise<HyperEdge[]> {
    const params = new URLSearchParams();
    if (options.labels?.length) params.set("label", options.labels.join(","));
    if (options.validAt !== undefined) params.set("valid_at", String(options.validAt));
    if (options.knownAt !== undefined) params.set("known_at", String(options.knownAt));
    const query = params.size ? `?${params}` : "";
    return this.#call("GET", `/nodes/${encodeURIComponent(id)}/hyperedges${query}`);
  }

  // Traversals

  async kHop(
    start: Id,
    options: { depth?: number; direction?: Direction; filter?: EdgeFilter } = {},
  ): Promise<{ node: Id; hops: number }[]> {
    return this.#call("POST", "/k-hop", { start, ...options });
  }

  async path(
    from: Id,
    to: Id,
    options: { max_depth?: number; direction?: Direction; filter?: EdgeFilter } = {},
  ): Promise<Path | null> {
    const result = await this.#call<{ path: Path | null }>("POST", "/path", { from, to, ...options });
    return result.path;
  }

  subgraph(
    seeds: Id[],
    options: { depth?: number; direction?: Direction; filter?: EdgeFilter } = {},
  ): Promise<Subgraph> {
    return this.#call("POST", "/subgraph", { seeds, ...options });
  }

  /** Depth-one neighborhoods of up to eight roots, in one snapshot. */
  neighborhoods(
    seeds: Id[],
    options: { direction?: Direction; filter?: EdgeFilter } = {},
  ): Promise<Subgraph[]> {
    return this.#call("POST", "/neighborhoods", { seeds, ...options });
  }

  // Retrieval

  /** Text search: the node text, or a full-text index with `index`. */
  searchText(query: string, options: number | TextSearchOptions = 10): Promise<Hit[]> {
    const { limit = 10, ...rest } = typeof options === "number" ? { limit: options } : options;
    return this.#call("POST", "/search/text", { query, limit, ...rest });
  }

  /** Text, vector or hybrid search, as `input.mode` says. */
  search(input: SearchInput): Promise<SearchHit[]> {
    return this.#call("POST", "/search", input);
  }

  searchVector(
    embedding: number[] | string,
    options: number | VectorSearchOptions = 10,
    ef?: number,
  ): Promise<Hit[]> {
    const rest = typeof options === "number" ? { limit: options, ef } : options;
    return this.#call("POST", "/search/vector", { embedding, ...rest });
  }

  /** Several vector searches at once: a list of hits per embedding. */
  searchVectors(embeddings: number[][], options: VectorSearchOptions = {}): Promise<Hit[][]> {
    return this.#call("POST", "/search/vector", { embeddings, ...options });
  }

  /** The nodes nearest to a node's own vector, itself left out. */
  similar(node: Id, options: VectorSearchOptions = {}): Promise<Hit[]> {
    return this.#call("POST", "/similar", { node, ...options });
  }

  /** Hybrid recall: full text and vectors fused, then graph expansion. */
  recall(input: RecallInput): Promise<Recalled[]> {
    return this.#call("POST", "/recall", input);
  }

  /** Recalled nodes and facts packed into a token budget. */
  context(input: ContextInput): Promise<Context> {
    return this.#call("POST", "/context", input);
  }

  /**
   * Runs one GQ statement, such as
   * `MATCH (p:Person)-[:works_at]->(c) RETURN p.name, c.name`. Statements
   * with writes run in one transaction.
   */
  query(query: string, params: Record<string, unknown> = {}, options: QueryOptions = {}): Promise<QueryResult> {
    const extra: Record<string, string> = {};
    if (options.idempotencyKey !== undefined) extra["idempotency-key"] = options.idempotencyKey;
    if (options.consistency !== undefined) extra["x-grafeno-consistency"] = options.consistency;
    if (options.split !== undefined) extra["x-grafeno-split"] = options.split;
    if (options.quiet) extra[QUIET_HEADER] = "1";
    const body: Record<string, unknown> = { query, params };
    if (options.trace) body.trace = true;
    return this.#client.request("POST", this.#base + "/query", body, extra);
  }

  /**
   * Runs a graph algorithm (`pageRank`, `louvain`, `shortestPath`, `kCore`,
   * `maxFlow`, `distanceField`, `diffusion`, …). Rows hold nodes as
   * `{id, labels, name}` and edges as ids; with `write`, one row with the nodes
   * written; with `stats`, one row per numeric column.
   */
  algorithm(name: string, options: AlgorithmOptions = {}): Promise<QueryResult> {
    return this.#call("POST", `/algo/${encodeURIComponent(name)}`, options);
  }

  /**
   * The events of subscription `name` after `since`, with their values
   * (engines with `events.values`; created with `CREATE EVENT SUBSCRIPTION`).
   * Continue with `since: page.through`.
   */
  events(name: string, options: { since?: number; limit?: number } = {}): Promise<EventPage> {
    return this.#call("GET", `/events/${encodeURIComponent(name)}${queryString(options)}`);
  }

  /**
   * The change log after `since`: writes in order, with the domain events
   * they carry. With `events`, only changes carrying those (engines with
   * `changes.events`).
   */
  changes(options: ChangesOptions = {}): Promise<ChangePage> {
    return this.#call(
      "GET",
      `/changes${queryString({ since: options.since, limit: options.limit, events: options.events?.join(",") })}`,
    );
  }

  /**
   * The nodes and edges reads walk in this namespace (queries, tools,
   * traversals), as they walk them (engines with `live.traversal`; needs
   * `read` and `schema` here). Nothing is stored: a walk nobody watches is
   * gone. Ends when `signal` aborts.
   *
   * ```ts
   * for await (const message of ns.live({ signal })) {
   *   if (message.type === "batch") draw(message.batch.events);
   * }
   * ```
   */
  async *live(options: LiveOptions = {}): AsyncGenerator<LiveMessage> {
    const path = `${this.#base}/live${queryString({ capacity: options.capacity })}`;
    for await (const event of this.#client.stream(path, { signal: options.signal })) {
      if (event.event === "batch") yield { type: "batch", batch: JSON.parse(event.data) as LiveBatch };
      else if (event.event === "lost") yield { type: "lost", count: (JSON.parse(event.data) as { count: number }).count };
    }
  }

  // Collaboration (the `collaboration` capability). Refusals are answers
  // (`{ok: false, error}`), not errors: check `ok` where the guide says so.

  /** Registers (or resumes) an agent: the tasks it holds, the ready ones, the events waiting. */
  agentStart(input: AgentStartInput): Promise<AgentStart> {
    return this.tool("agent_start", { ...input });
  }

  /** Reserves a task (without `id`: the best ready one); one holder at a time. */
  claimTask(input: ClaimInput): Promise<Claimed | Refused> {
    return this.tool("task_claim", { ...input });
  }

  /** Extends a lease before it expires; `start` marks the task in progress. */
  renewTask(input: LeaseRef & { lease_seconds?: number; start?: boolean }): Promise<Claimed | Refused> {
    return this.tool("task_renew", { ...input });
  }

  /** Saves where a held task stands: enough for another agent to go on from it alone. */
  checkpointTask(input: CheckpointInput): Promise<{ checkpoint: string; [key: string]: unknown } | Refused> {
    return this.tool("task_checkpoint", { ...input });
  }

  /** A task to take up: the task, its latest checkpoint and its last events. */
  resumeTask(input: { id: string; known_checkpoint?: string; history?: number }): Promise<Record<string, unknown>> {
    return this.tool("task_resume", { ...input });
  }

  /** Ends a lease: release, complete, fail, block or hand off. */
  endTask(input: EndTaskInput): Promise<Record<string, unknown> | Refused> {
    return this.tool("task_end", { ...input });
  }

  /** What happened since a cursor, oldest first; pass the cursor back once handled. */
  eventsSync(input: EventsSyncInput = {}): Promise<EventsSync> {
    return this.tool("events_sync", { ...input });
  }

  /** A memory with its version, history and open contradictions. */
  knowledgeGet(input: { id: string; line?: boolean }): Promise<Record<string, unknown>> {
    return this.tool("knowledge_get", { ...input });
  }

  /** Replaces a memory with a new version (refused if it changed since `expected_version`). */
  knowledgeSupersede(input: SupersedeInput): Promise<Record<string, unknown> | Refused> {
    return this.tool("knowledge_supersede", { ...input });
  }

  /** Applies every operation in one transaction: all of them or none. */
  batch(ops: BatchOp[]): Promise<BatchResult> {
    return this.#call("POST", "/batch", { ops });
  }

  /** Begins an explicit transaction (16.4). */
  async begin(options: BeginOptions = {}): Promise<Transaction> {
    const info = await this.#call<TransactionInfo>("POST", "/transactions", {
      read_only: options.readOnly ?? false,
      ...(options.timeoutSecs === undefined ? {} : { timeout_secs: options.timeoutSecs }),
    });
    return new Transaction(this.#client, this.#base, info);
  }

  /**
   * Runs `work` in an explicit transaction: committed when it resolves,
   * rolled back when it throws (the error is thrown again).
   */
  async transaction<T>(work: (tx: Transaction) => Promise<T>, options: BeginOptions = {}): Promise<T> {
    const tx = await this.begin(options);
    let value: T;
    try {
      value = await work(tx);
    } catch (error) {
      await tx.rollback().catch(() => undefined);
      throw error;
    }
    await tx.commit();
    return value;
  }

  // Memory

  /** Nodes with this name or alias, ignoring case, accents and punctuation. */
  resolve(name: string, label?: string): Promise<Node[]> {
    return this.#call("GET", `/resolve${queryString({ name, label })}`);
  }

  /** Likely duplicates, best first: by name, and by meaning when `vectors` is not false. */
  duplicates(options: { label?: string; min_score?: number; vectors?: boolean; limit?: number } = {}): Promise<Duplicate[]> {
    return this.#call("GET", `/duplicates${queryString(options)}`);
  }

  /**
   * Folds `merge` into `keep`: edges move, labels and missing properties join, `merge` is deleted.
   * Fails with status 409 (`conflict`, the list in `error.details.conflicts`) when they disagree,
   * unless `force`.
   */
  merge(keep: Id, merge: Id, options: Omit<MergeOptions, "dry_run"> = {}): Promise<MergeReport> {
    return this.#call("POST", "/merge", { keep, merge, ...options });
  }

  /** What two nodes disagree on, without merging. */
  async mergeConflicts(keep: Id, merge: Id, options: Omit<MergeOptions, "dry_run" | "force"> = {}): Promise<Conflict[]> {
    const result: { conflicts: Conflict[] } = await this.#call("POST", "/merge", { keep, merge, ...options, dry_run: true });
    return result.conflicts;
  }

  /** Recorded merges, newest first; with `node`, those that kept or merged it. */
  merges(options: { node?: Id; limit?: number } = {}): Promise<MergeRecord[]> {
    return this.#call("GET", `/merges${queryString(options)}`);
  }

  /** Undoes a merge: the merged node and its facts come back. `force` if the kept node changed since. */
  undoMerge(id: Id, force = false): Promise<MergeRecord> {
    return this.#call("POST", `/merges/${encodeURIComponent(id)}/undo`, { force });
  }

  /** Nodes whose property looks like `text`, through the fuzzy index on it (`CREATE FUZZY INDEX`). */
  fuzzy(label: string, key: string, text: string, options: { limit?: number; measure?: string } = {}): Promise<FuzzyHit[]> {
    return this.#call("GET", `/fuzzy${queryString({ label, key, q: text, ...options })}`);
  }

  /** The match rules of the namespace. */
  matchRules(): Promise<MatchRule[]> {
    return this.#call("GET", "/match-rules");
  }

  /** Declares (or replaces) the match rule of a label. */
  setMatchRule(rule: MatchRule): Promise<MatchRule> {
    const { label, ...rest } = rule;
    return this.#call("PUT", `/match-rules/${encodeURIComponent(label)}`, rest);
  }

  async deleteMatchRule(label: string): Promise<void> {
    await this.#call("DELETE", `/match-rules/${encodeURIComponent(label)}`);
  }

  /**
   * Trains the match rule of a label for the `fellegi_sunter` model (`u`
   * from random pairs, `m` by expectation maximization) and stores it
   * unless `save` is false. Engines from the release after 0.6.2.
   */
  trainMatchRule(label: string, options: MatchTraining = {}): Promise<MatchTrainingReport> {
    return this.#call("POST", `/match-rules/${encodeURIComponent(label)}/train`, options);
  }

  /** Nodes that may be this record, by the label's match rule (or `rule`), with reasons. */
  match(label: string, props: Record<string, unknown>, options: { neighbors?: Id[]; limit?: number; rule?: MatchRule } = {}): Promise<Match[]> {
    return this.#call("POST", "/match", { label, props, ...options });
  }

  /** Pairs of nodes of a label that its rule calls the same or to review. */
  matchPairs(label: string, limit?: number): Promise<{ a: Id; b: Id; match: Match }[]> {
    return this.#call("GET", `/matches${queryString({ label, limit })}`);
  }

  /** Reads new and changed texts and links what they mention; what it cannot decide goes to the review queue. */
  extract(options: { force?: boolean; source_labels?: string[]; entity_labels?: string[]; min_phrase_sources?: number; identifiers?: { label: string; pattern: string }[] } = {}): Promise<ExtractReport> {
    return this.#call("POST", "/extract", options);
  }

  /** What extraction could not decide: ambiguous names and new phrases. */
  reviewQueue(limit?: number): Promise<ReviewItem[]> {
    return this.#call("GET", `/review${queryString({ limit })}`);
  }

  /** Settles a review item; the decision is remembered for later runs. */
  resolveReview(key: string, resolution: { action: "link"; node: Id } | { action: "create"; label?: string } | { action: "dismiss" }): Promise<{ node: Id | null }> {
    return this.#call("POST", `/review/${encodeURIComponent(key)}`, resolution);
  }

  /** An agent's own mentions of a node's text, reconciled like extraction's. */
  addMentions(id: Id, mentions: { surface: string; label?: string; props?: Record<string, unknown>; start?: number; end?: number }[], defaultLabel?: string): Promise<ExtractReport> {
    return this.#call("POST", `/nodes/${encodeURIComponent(id)}/mentions`, { mentions, default_label: defaultLabel });
  }

  /**
   * Records an access to each node now. With `together`, and engram
   * learning on in the engine, the nodes count as used together; with
   * `task`, the use counts toward that task's experience (engine 0.10.0).
   */
  async touch(ids: Id[], options: { together?: boolean; task?: string } = {}): Promise<void> {
    await this.#call("POST", "/touch", { ids, ...options });
  }

  /** A node's engrams, strongest first (engine 0.10.0). */
  engrams(node: Id): Promise<Engram[]> {
    return this.#call("GET", `/engrams${queryString({ node })}`);
  }

  /** States that some memories belong together; the same members again activate their engram. */
  createEngram(members: Id[], options: { reason?: string; strength?: number } = {}): Promise<EngramWritten> {
    return this.#call("POST", "/engrams", { members, ...options });
  }

  /** The rest of the engrams some nodes share, best first. */
  completeEngrams(nodes: Id[], options: { min_strength?: number; limit?: number } = {}): Promise<EngramCompletion[]> {
    return this.#call("POST", "/engrams/complete", { nodes, ...options });
  }

  /** Engrams that faded, overlap, or hold members whose knowledge changed. */
  weakEngrams(options: { threshold?: number; limit?: number } = {}): Promise<WeakEngrams> {
    return this.#call("GET", `/engrams/weak${queryString(options)}`);
  }

  /** Updates the engrams whose members were replaced, archived or found wrong. */
  async reconsolidateEngrams(options: { limit?: number } = {}): Promise<EngramReconsolidated[]> {
    const result = await this.#call<{ reconsolidated: EngramReconsolidated[] }>(
      "POST",
      `/engrams/reconsolidate${queryString(options)}`,
    );
    return result.reconsolidated;
  }

  /**
   * A task finished and was checked: the memories touched with its `task`
   * (most used first, up to 12) and `members` become an experience engram,
   * with `checkpoint` beside it.
   */
  createExperience(task: string, options: { members?: Id[]; checkpoint?: Id } = {}): Promise<EngramWritten> {
    return this.#call("POST", "/experiences", { task, ...options });
  }

  /** Deletes an engram; its memories stay. */
  async dissolveEngram(id: Id): Promise<void> {
    await this.#call("DELETE", `/engrams/${encodeURIComponent(id)}`);
  }

  /** Memories whose strength fell below the threshold, weakest first. */
  weak(options: { half_life_days?: number; threshold?: number; label?: string; limit?: number } = {}): Promise<WeakMemory[]> {
    return this.#call("GET", `/weak${queryString(options)}`);
  }

  /** Adds the `Archived` label, which recall skips. Returns how many were archived. */
  async archive(ids: Id[]): Promise<number> {
    const result = await this.#call<{ archived: number }>("POST", "/archive", { ids });
    return result.archived;
  }

  /** Groups of older memories about one entity, ready to be summarized. */
  consolidation(
    options: { older_than_days?: number; min_size?: number; limit?: number; labels?: string[] } = {},
  ): Promise<ConsolidationGroup[]> {
    const { labels, ...rest } = options;
    return this.#call("GET", `/consolidation${queryString({ ...rest, labels: labels?.join(",") })}`);
  }

  /** Stores a summary of several memories and (by default) archives them. */
  summarize(input: SummaryInput): Promise<{ id: Id }> {
    return this.#call("POST", "/summaries", input);
  }
}

/** One server-sent event block (`event:`, `id:`, `data:` lines), or null for a comment. */
function parseEvent(block: string): ServerEvent | null {
  let event = "message";
  let id: string | undefined;
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (line === "" || line.startsWith(":")) continue;
    const colon = line.indexOf(":");
    const field = colon < 0 ? line : line.slice(0, colon);
    let value = colon < 0 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") event = value;
    else if (field === "id") id = value;
    else if (field === "data") data.push(value);
  }
  if (data.length === 0) return null;
  return { event, id, data: data.join("\n") };
}

function queryString(values: Record<string, string | number | boolean | undefined>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value !== undefined) params.set(key, String(value));
  }
  return params.size ? `?${params}` : "";
}
