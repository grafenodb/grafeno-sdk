// Storage, indexing policies, lookups and aliases (engines after 0.5.3):
// the real `grafeno serve` binary over a database file, driven through the
// client, and a busy server faked to check what the client sends again.
// The engine is found as test/engine.ts says; on an engine without these
// routes the tests that need them are skipped.

import { type ChildProcess, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, test, type TestContext } from "node:test";
import assert from "node:assert/strict";

import { Grafeno, GrafenoError } from "../src/index.ts";
import { engineBinary } from "./engine.ts";

const token = "storage-token";
let server: ChildProcess;
let url: string;
let routes: boolean;

before(async () => {
  const db = join(mkdtempSync(join(tmpdir(), "grafeno-storage-")), "data.grafeno");
  server = spawn(engineBinary, ["serve", "--db", db, "--addr", "127.0.0.1:0", "--token", token], {
    stdio: ["ignore", "ignore", "pipe"],
  });
  url = await new Promise<string>((resolve, reject) => {
    let output = "";
    server.stderr!.on("data", (chunk: Buffer) => {
      output += chunk.toString();
      const match = output.match(/listening on (http:\/\/\S+)\r?\n/);
      if (match) resolve(match[1]);
    });
    server.once("exit", (code) => reject(new Error(`grafeno exited with ${code}: ${output}`)));
  });
  // These routes came after engine 0.5.3, with no capability of their own.
  try {
    await new Grafeno({ url, token }).storageMigrations();
    routes = true;
  } catch (error) {
    if (!(error instanceof GrafenoError) || error.status !== 404) throw error;
    routes = false;
  }
});

after(async () => {
  server.kill();
  await once(server, "exit");
});

function needsRoutes(t: TestContext): boolean {
  if (!routes) t.skip("the engine has no storage routes (0.5.3 or earlier)");
  return routes;
}

test("indexing policies: automatic, hybrid, a write's own indexes, origin and uses", async (t) => {
  if (!needsRoutes(t)) return;
  const grafeno = new Grafeno({ url, token });

  const auto = await grafeno.createNamespace("people-auto", { description: "people", indexing: { mode: "automatic" } });
  assert.equal(auto.indexing?.mode, "automatic");
  const people = grafeno.namespace("people-auto");
  await people.createNode({ labels: ["Person"], props: { name: "Ada", age: 36, tags: ["x"] } });
  await people.query("MATCH (p:Person) WHERE p.name = 'Ada' RETURN p");
  const indexes = await people.indexes();
  const name = indexes.find((index) => index.name === "auto_Person_name");
  assert.ok(name, `an automatic index on name: ${JSON.stringify(indexes)}`);
  assert.equal(name.origin, "auto");
  assert.equal(name.label, "Person");
  assert.equal(name.property, "name");
  assert.equal(typeof name.uses, "number");
  assert.ok(name.uses! >= 1, "the lookup used it");
  assert.ok(indexes.some((index) => index.name === "auto_Person_age"));
  // Lists get no index.
  assert.ok(!indexes.some((index) => index.property === "tags"));

  // Hybrid: a rule for a label's property, an exclusion everywhere.
  await grafeno.createNamespace("catalog", {
    indexing: {
      mode: "hybrid",
      exclude: ["secret"],
      labels: { Book: { properties: { summary: ["fulltext"] }, exclude: ["isbn"] } },
      max_per_label: 8,
    },
  });
  const catalog = grafeno.namespace("catalog");
  await catalog.createNode({
    labels: ["Book"],
    props: { title: "Dune", summary: "Sand", isbn: "978", secret: "s" },
  });
  const books = await catalog.indexes();
  const summary = books.find((index) => index.property === "summary");
  assert.equal(summary?.kind, "fulltext");
  assert.ok(books.some((index) => index.property === "title"));
  assert.ok(!books.some((index) => index.property === "isbn" || index.property === "secret"));
  const info = await grafeno.getNamespace("catalog");
  assert.equal(info.indexing?.mode, "hybrid");
  assert.deepEqual(info.indexing?.labels?.Book?.exclude, ["isbn"]);
  assert.equal(info.indexing?.max_per_label, 8);

  // Manual: nothing automatic, but a write may name the indexes it wants.
  const manual = await grafeno.setIndexing("catalog", { mode: "manual" });
  assert.equal(manual.indexing?.mode, "manual");
  await catalog.createNode({ labels: ["Film"], props: { title: "Alien", year: 1979 }, indexes: { title: ["exact"] } });
  const films = (await catalog.indexes()).filter((index) => index.label === "Film");
  assert.deepEqual(films.map((index) => [index.property, index.origin]), [["title", "manual"]]);

  // The description stays when only the policy changes; `null` removes it.
  const updated = await grafeno.updateNamespace("people-auto", { indexing: { mode: "manual" } });
  assert.equal(updated.description, "people");
  assert.equal(updated.indexing?.mode, "manual");
  assert.equal((await grafeno.updateNamespace("people-auto", { description: null })).description, undefined);

  // A manual policy with rules is refused.
  await assert.rejects(
    grafeno.setIndexing("catalog", { mode: "manual", exclude: ["x"] }),
    (error: unknown) => error instanceof GrafenoError && error.status === 400,
  );
});

test("lookups: conditions, order and pages that neither skip nor repeat", async (t) => {
  if (!needsRoutes(t)) return;
  const ns = new Grafeno({ url, token }).namespace("lookups");
  await ns.query("UNWIND range(1, 25) AS i CREATE (:Person {name: 'p' + toString(100 + i), age: i, country: CASE WHEN i % 2 = 0 THEN 'PE' ELSE 'CL' END})");
  await ns.query("CREATE (:Pet {name: 'Rex'})");

  const first = await ns.findNodes({
    label: "Person",
    where: { country: "PE", age: { gte: 4, lt: 20 } },
    order_by: "age",
    descending: true,
    limit: 3,
  });
  assert.deepEqual(first.items.map((node) => node.props.age), [18, 16, 14]);
  assert.ok(first.next);
  assert.equal(typeof first.plan, "string");
  const second = await ns.findNodes({
    label: "Person",
    where: { country: "PE", age: { gte: 4, lt: 20 } },
    order_by: "age",
    descending: true,
    limit: 3,
    after: first.next!,
  });
  assert.deepEqual(second.items.map((node) => node.props.age), [12, 10, 8]);

  const all: unknown[] = [];
  for await (const node of ns.findAllNodes({ label: "Person", where: { name: { prefix: "p11" } }, limit: 4 })) {
    all.push(node.props.name);
  }
  assert.deepEqual(all.sort(), ["p110", "p111", "p112", "p113", "p114", "p115", "p116", "p117", "p118", "p119"]);

  const some = await ns.findNodes({ where: { name: { in: ["Rex", "p101"] } } });
  assert.equal(some.items.length, 2);
  assert.equal((await ns.findNodes({ label: "Person", where: { pet: { exists: true } } })).items.length, 0);

  await assert.rejects(
    ns.findNodes({ descending: true }),
    (error: unknown) => error instanceof GrafenoError && error.status === 400,
  );
});

test("aliases: made, moved in one commit, read through, removed", async (t) => {
  if (!needsRoutes(t)) return;
  const grafeno = new Grafeno({ url, token });
  await grafeno.namespace("staff_v1").createNode({ labels: ["Person"], props: { name: "Old" } });
  await grafeno.namespace("staff_v2").createNode({ labels: ["Person"], props: { name: "New" } });

  const made = await grafeno.setAlias("staff", "staff_v1");
  assert.equal(made.namespace, "staff_v1");
  assert.equal(made.previous, undefined);
  assert.equal(typeof made.updated_at, "number");
  const staff = grafeno.namespace("staff");
  assert.equal((await staff.listNodes()).items[0].props.name, "Old");

  const moved = await grafeno.setAlias("staff", "staff_v2");
  assert.equal(moved.previous, "staff_v1");
  assert.equal((await staff.listNodes()).items[0].props.name, "New");
  assert.equal((await grafeno.getAlias("staff")).namespace, "staff_v2");
  assert.ok((await grafeno.aliases()).some((alias) => alias.name === "staff" && alias.namespace === "staff_v2"));

  // A namespace an alias points at is not dropped.
  await assert.rejects(
    grafeno.dropNamespace("staff_v2"),
    (error: unknown) => error instanceof GrafenoError && error.status === 409,
  );
  await grafeno.deleteAlias("staff");
  await assert.rejects(
    grafeno.getAlias("staff"),
    (error: unknown) => error instanceof GrafenoError && error.status === 404,
  );
  await grafeno.dropNamespace("staff_v2");
});

test("storage: the report, migrations planned, run and listed, and an online compaction", async (t) => {
  if (!needsRoutes(t)) return;
  const grafeno = new Grafeno({ url, token });
  const ns = grafeno.namespace("bulk");
  await ns.query("UNWIND range(1, 3000) AS i CREATE (:Row {i: i, body: 'row number ' + toString(i) + ' of a table that will be mostly deleted'})");

  const report = await grafeno.storage({ namespaces: true });
  assert.ok(report.layout >= 18);
  assert.ok(report.page_size > 0);
  assert.ok(report.tables.length > 0);
  assert.equal(typeof report.tables[0].fragmented_bytes, "number");
  assert.ok(report.file_bytes! > 0);
  assert.equal(typeof report.free_bytes, "number");
  assert.ok(["auto", "off"].includes(report.compression));
  assert.ok(Array.isArray(report.pending));
  assert.ok(Array.isArray(report.dictionaries));
  const bulk = report.namespaces?.find((usage) => usage.name === "bulk");
  assert.equal(bulk?.nodes, 3000);
  assert.ok(bulk!.node_bytes > 0);
  assert.equal((await grafeno.storage()).namespaces, undefined);

  // A plan only: nothing is recorded.
  const plan = await grafeno.planStorageMigration({ namespaces: ["bulk"], reindex: true, verify: true });
  assert.equal(plan.state, "pending");
  assert.deepEqual(plan.options.namespaces, ["bulk"]);
  assert.ok(plan.steps.some((step) => step.kind === "reindex" && step.namespace === "bulk"));
  assert.ok(!(await grafeno.storageMigrations()).some((migration) => migration.id === plan.id));

  // Run: every step done, the namespace checked, the migration recorded.
  const run = await grafeno.runStorageMigration({ namespaces: ["bulk"], reindex: true, verify: true, batch_size: 500 });
  assert.equal(run.state, "completed", JSON.stringify(run.steps));
  assert.ok(run.steps.every((step) => step.state === "completed"));
  assert.equal(run.before.find((digest) => digest.namespace === "bulk")?.nodes, 3000);
  const listed = await grafeno.storageMigrations();
  assert.equal(listed.find((migration) => migration.id === run.id)?.state, "completed");

  // Free pages, then compacted while the server serves.
  await ns.query("MATCH (r:Row) WHERE r.i > 300 DELETE r");
  const compaction = await grafeno.compactStorage({ maxSecs: 60 });
  assert.equal(typeof compaction.passes, "number");
  assert.equal(typeof compaction.finished, "boolean");
  assert.ok(compaction.before! >= compaction.after!);
  assert.equal(typeof compaction.longest_pass_ms, "number");
  const last = (await grafeno.storage()).last_compaction;
  assert.ok(last);
  assert.equal(typeof last[0], "number");
  assert.equal(last[1].after, compaction.after);
  assert.equal((await ns.findNodes({ label: "Row", limit: 1000 })).items.length, 300);
});

test("0.5.3 through what the client had: filtered full-text search, a vector index on @embedding", async (t) => {
  const grafeno = new Grafeno({ url, token });
  const [major, minor, patch] = (await grafeno.connect()).version.split(/[.-]/).map(Number);
  if (major * 1e6 + minor * 1e3 + patch < 5003) {
    t.skip("the engine is older than 0.5.3");
    return;
  }
  const ns = grafeno.namespace("filtered");
  await ns.query(
    "CREATE (:Note {title: 'graph memory', lang: 'en'}), (:Note {title: 'graph theory', lang: 'es'}), (:Page {title: 'graph pages', lang: 'en'})",
  );
  await ns.query("CREATE FULLTEXT INDEX titles FOR (n:Note|Page) ON EACH [n.title]");
  const kept = await ns.query(
    "CALL db.searchIndex('titles', 'graph', {labels: ['Note'], where: {lang: 'en'}, limit: 1}) YIELD node RETURN node.title",
  );
  assert.deepEqual(kept.rows, [["graph memory"]]);

  await ns.createNode({ labels: ["Doc"], props: { name: "east" }, embedding: [1, 0] });
  await ns.createNode({ labels: ["Doc"], props: { name: "north" }, embedding: [0, 1] });
  await ns.createNode({ labels: ["Other"], props: { name: "also east" }, embedding: [1, 0.01] });
  await ns.query("CREATE VECTOR INDEX docs FOR (d:Doc) ON (d.@embedding) OPTIONS {dimension: 2}");
  const hits = await ns.searchVector([1, 0], { index: "docs", limit: 5 });
  assert.equal(hits.length, 2);
  const first = await ns.getNode(hits[0].node);
  assert.equal(first.props.name, "east");
});

test("a busy server's 503: retryAfter, and sent again with busyRetries", async () => {
  let calls = 0;
  const busyThenFine = (busy: number): typeof fetch =>
    async () => {
      calls++;
      if (calls <= busy) {
        return new Response(JSON.stringify({ error: { code: "busy", message: "the server is busy: retry in a moment" } }), {
          status: 503,
          headers: { "content-type": "application/json", "retry-after": "1" },
        });
      }
      return new Response(JSON.stringify({ id: "n1", created: true }), { status: 201 });
    };

  // Without retries the error says how long to wait.
  const once = new Grafeno({ url: "http://engine.test", fetch: busyThenFine(1) });
  await assert.rejects(once.namespace("a").createNode({ labels: ["X"] }), (error: unknown) => {
    assert.ok(error instanceof GrafenoError);
    assert.equal(error.status, 503);
    assert.equal(error.code, "busy");
    assert.equal(error.retryAfter, 1);
    return true;
  });

  // With retries the request goes again after the wait and succeeds.
  calls = 0;
  const patient = new Grafeno({ url: "http://engine.test", fetch: busyThenFine(1), busyRetries: 2 });
  const started = Date.now();
  assert.deepEqual(await patient.namespace("a").createNode({ labels: ["X"] }), { id: "n1", created: true });
  assert.equal(calls, 2);
  assert.ok(Date.now() - started >= 900);

  // Past its retries the last refusal is thrown.
  calls = 0;
  const short = new Grafeno({ url: "http://engine.test", fetch: busyThenFine(5), busyRetries: 1 });
  await assert.rejects(short.namespace("a").createNode({ labels: ["X"] }), (error: unknown) =>
    error instanceof GrafenoError && error.code === "busy");
  assert.equal(calls, 2);
});

test("storage requests carry the engine's field names", async () => {
  const sent: { method: string; path: string; body: unknown }[] = [];
  const grafeno = new Grafeno({
    url: "http://engine.test",
    fetch: async (input, init) => {
      const target = new URL(String(input));
      sent.push({ method: init?.method ?? "GET", path: target.pathname + target.search, body: init?.body ? JSON.parse(String(init.body)) : undefined });
      return new Response("{}", { status: 200 });
    },
  });
  await grafeno.storage({ namespaces: true });
  await grafeno.compactStorage({ maximum: true, maxSecs: 30 });
  await grafeno.compactStorage();
  await grafeno.planStorageMigration({ encoding: "compressed", retrain: true });
  await grafeno.runStorageMigration({ indexing: { mode: "automatic" }, fulltext: "postings", vector_links: "numbers" });
  await grafeno.resumeStorageMigration("m-1");
  await grafeno.createNamespace("x", "described");
  await grafeno.createNamespace("y", { language: "es", indexing: { mode: "hybrid", properties: { title: ["exact", "range"] } } });
  await grafeno.setAlias("a b", "x");
  assert.deepEqual(sent, [
    { method: "GET", path: "/v1/storage?namespaces=true", body: undefined },
    { method: "POST", path: "/v1/storage/compact", body: { maximum: true, max_secs: 30 } },
    { method: "POST", path: "/v1/storage/compact", body: {} },
    { method: "POST", path: "/v1/storage/migrations", body: { options: { encoding: "compressed", retrain: true }, dry_run: true } },
    {
      method: "POST",
      path: "/v1/storage/migrations",
      body: { options: { indexing: { mode: "automatic" }, fulltext: "postings", vector_links: "numbers" } },
    },
    { method: "POST", path: "/v1/storage/migrations", body: { resume: "m-1" } },
    { method: "POST", path: "/v1/namespaces", body: { name: "x", description: "described" } },
    {
      method: "POST",
      path: "/v1/namespaces",
      body: { name: "y", language: "es", indexing: { mode: "hybrid", properties: { title: ["exact", "range"] } } },
    },
    { method: "PUT", path: "/v1/aliases/a%20b", body: { namespace: "x" } },
  ]);
});
