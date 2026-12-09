// End-to-end test: starts the real `grafeno serve` binary and drives it
// through the client. The engine is found as test/engine.ts says.

import { type ChildProcess, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, test } from "node:test";
import assert from "node:assert/strict";

import { type Conflict, Grafeno, GrafenoError, type LiveBatch } from "../src/index.ts";
import { engineBinary } from "./engine.ts";

const binary = engineBinary;
const token = "test-token";
let server: ChildProcess;
let url: string;

before(async () => {
  // Event subscriptions are off unless the settings turn them on.
  const config = join(mkdtempSync(join(tmpdir(), "grafeno-client-")), "grafeno.toml");
  writeFileSync(config, ["[events]", "enabled = true", ""].join("\n"));
  server = spawn(binary, ["serve", "--config", config, "--memory", "--addr", "127.0.0.1:0", "--token", token], {
    stdio: ["ignore", "ignore", "pipe"],
  });
  url = await new Promise<string>((resolve, reject) => {
    let output = "";
    server.stderr!.on("data", (chunk: Buffer) => {
      output += chunk.toString();
      // Wait for the whole line: a chunk can end in the middle of the port.
      const match = output.match(/listening on (http:\/\/\S+)\r?\n/);
      if (match) resolve(match[1]);
    });
    server.once("exit", (code) => reject(new Error(`grafeno exited with ${code}: ${output}`)));
  });
});

after(async () => {
  server.kill();
  await once(server, "exit");
});

test("full-text indexes and hybrid search", async () => {
  const ns = new Grafeno({ url, token }).namespace("ft");
  await ns.query(
    "CREATE (:Note {title: 'Graph memory', body: 'Agents remember.'}), (:Note {title: 'Cooking', body: 'Rice.'})",
  );
  await ns.query("CREATE FULLTEXT INDEX notes FOR (n:Note) ON EACH [n.title, n.body]");
  const hits = await ns.searchText("\"graph memory\"", { index: "notes", fragments: true });
  assert.equal(hits.length, 1);
  assert.equal(hits[0].fragments?.[0].field, "title");
  const found = await ns.search({ text: "rice OR agents", index: "notes", limit: 5 });
  assert.equal(found.length, 2);
  assert.equal(found[0].text_rank, 1);
});

test("vector indexes, filters and similar nodes", async () => {
  const ns = new Grafeno({ url, token }).namespace("vec");
  await ns.query(
    "UNWIND range(0, 39) AS i CREATE (:Item {i: i, tier: i % 2, v: [cos(radians(i * 9)), sin(radians(i * 9))]})",
  );
  await ns.query("CREATE VECTOR INDEX angle FOR (n:Item) ON (n.v) OPTIONS {dimension: 2}");
  const odd = await ns.searchVector([1, 0], { index: "angle", limit: 3, filter: { props: { tier: 1 } } });
  assert.equal(odd.length, 3);
  const both = await ns.searchVectors([[1, 0], [0, 1]], { index: "angle", limit: 1 });
  assert.equal(both.length, 2);
  const near = await ns.similar(both[0][0].node, { index: "angle", limit: 2 });
  assert.equal(near.length, 2);
  assert.ok(near.every((hit) => hit.node !== both[0][0].node));
});

test("analysis and simulation algorithms, with their modes", async () => {
  const ns = new Grafeno({ url, token }).namespace("algos");
  await ns.query(
    "CREATE (a:Room {name: 'a', heat: 10.0})-[:Door]->(b:Room {name: 'b', heat: 0.0})-[:Door]->(c:Room {name: 'c', heat: 0.0})",
  );
  const points = await ns.algorithm("articulationPoints");
  assert.deepEqual(points.rows.map((row) => (row[0] as { name: string }).name), ["b"]);
  const ids = (await ns.query("MATCH (r:Room) RETURN r.@id ORDER BY r.name")).rows.map((row) => row[0]);
  const field = await ns.algorithm("distanceField", { args: [[ids[0]]] });
  assert.equal(field.rows.length, 3);
  const stats = await ns.algorithm("diffusion", {
    settings: { amount: "heat", steps: 5 },
    stats: true,
  });
  assert.deepEqual(stats.columns, ["column", "count", "min", "max", "mean", "sum"]);
  const amount = stats.rows.find((row) => row[0] === "amount")!;
  assert.ok(Math.abs((amount[5] as number) - 10) < 1e-9, "the total stays");
  const written = await ns.algorithm("kCore", { write: "core" });
  assert.equal(written.rows[0][0], 3);
  await assert.rejects(ns.algorithm("kCore", { settings: { mode: "stats" } }), /stats/);
});

test("a traced query gives its walk", async () => {
  const ns = new Grafeno({ url, token }).namespace("traced");
  await ns.query("CREATE (:P {name: 'a'})-[:K]->(:P {name: 'b'}), (:P {name: 'c'})");
  const result = await ns.query("MATCH (a:P {name: 'a'})-[:K]->(b) RETURN b.name", {}, { trace: true });
  assert.deepEqual(result.rows, [["b"]]);
  const kinds = result.trace!.events.map((event) => event.kind);
  assert.deepEqual(kinds.slice(0, 1), ["anchor"]);
  assert.ok(kinds.includes("expand") && kinds.includes("row"));
  assert.equal(result.trace!.cut, false);
  assert.equal((await ns.query("RETURN 1")).trace, undefined);
});

test("event subscriptions carry values", async () => {
  const ns = new Grafeno({ url, token }).namespace("watched");
  await ns.query("CREATE EVENT SUBSCRIPTION moves ON PROPERTIES FOR :Person KEYS city");
  await ns.query("CREATE (:Person {name: 'Ana', city: 'Lima'})");
  await ns.query("MATCH (p:Person) SET p.city = 'Cusco', p.age = 40");
  const page = await ns.events("moves", { since: 0 });
  assert.equal(page.changes.length, 2);
  const moved = page.changes[1].values!;
  assert.equal(moved.before!.city, "Lima");
  assert.equal(moved.after!.city, "Cusco");
  assert.deepEqual(moved.changed, ["age", "city"]);
  const rest = await ns.events("moves", { since: page.through });
  assert.equal(rest.changes.length, 0);
});

test("explicit transactions commit together or not at all", async () => {
  const ns = new Grafeno({ url, token }).namespace("tx");
  const count = async () => (await ns.query("MATCH (n:Note) RETURN count(n)")).rows[0][0];
  await ns.transaction(async (tx) => {
    await tx.query("CREATE (:Note {n: $n})", { n: 1 });
    await tx.query("CREATE (:Note {n: 2})");
    assert.equal(await count(), 0, "not visible before the commit");
  });
  assert.equal(await count(), 2);
  await assert.rejects(
    ns.transaction(async (tx) => {
      await tx.query("CREATE (:Note {n: 3})");
      throw new Error("changed my mind");
    }),
    /changed my mind/,
  );
  assert.equal(await count(), 2, "rolled back");
  const reading = await ns.begin({ readOnly: true });
  await ns.query("CREATE (:Note {n: 4})");
  assert.equal((await reading.query("MATCH (n:Note) RETURN count(n)")).rows[0][0], 2);
  assert.equal((await reading.status()).statements, 1);
  await reading.commit();
});

test("health and auth", async () => {
  const grafeno = new Grafeno({ url, token });
  assert.equal((await grafeno.health()).status, "ok");
  const anonymous = new Grafeno({ url }).namespace("vault");
  await assert.rejects(anonymous.listNodes(), (error: unknown) => {
    assert.ok(error instanceof GrafenoError);
    assert.equal(error.status, 401);
    assert.equal(error.code, "unauthorized");
    return true;
  });
});

test("sync a note as a notes application would", async () => {
  const vault = new Grafeno({ url, token }).namespace("user-1");
  const noteId = "0190f5c2-7a3e-7cde-8f01-00000000000a";
  const otherId = "0190f5c2-7a3e-7cde-8f01-00000000000b";
  await vault.putNode(otherId, { labels: ["Note"], props: { title: "Ownership" }, text: "Each value has one owner" });

  const sync = (text: string, links: string[]) =>
    vault.batch([
      { op: "upsert_node", ref: "$note", node: { id: noteId, labels: ["Note"], props: { title: "Rust" }, text } },
      { op: "delete_edges_from", from: "$note", label: "links_to" },
      ...links.map((to) => ({ op: "create_edge" as const, edge: { from: "$note", label: "links_to", to } })),
    ]);

  const first = await sync("The borrow checker, see [[Ownership]]", [otherId]);
  assert.equal(first.refs.$note, noteId);
  assert.equal((await vault.neighbors(noteId, { direction: "out" })).length, 1);

  // Saving again with no links replaces them; the note keeps its id.
  const second = await sync("The borrow checker", []);
  assert.equal(second.results[1].deleted, 1);
  assert.equal((await vault.neighbors(noteId, { direction: "out" })).length, 0);
  assert.equal((await vault.getNode(noteId)).text, "The borrow checker");
});

test("recall and context", async () => {
  const memory = new Grafeno({ url, token }).namespace("agent");
  const { refs } = await memory.batch([
    { op: "create_node", ref: "$ana", node: { labels: ["Person"], props: { name: "Ana" } } },
    {
      op: "create_node",
      ref: "$pref",
      node: { labels: ["Preference"], text: "Prefers answers in Spanish", embedding: [1, 0, 0] },
    },
    { op: "create_edge", edge: { from: "$pref", label: "about", to: "$ana", valid_from: "2026-01-01" } },
  ]);

  const recalled = await memory.recall({ text: "answers in Spanish", embedding: [0.9, 0.1, 0] });
  assert.equal(recalled[0].node.id, refs.$pref);
  assert.deepEqual(
    recalled[0].signals.map((signal) => signal.kind),
    ["text", "vector", "memory"],
  );
  assert.equal(recalled[1].node.id, refs.$ana);

  const context = await memory.context({ text: "Spanish", budget: 300 });
  assert.match(context.rendered, /^## Memory\n\[1\] \(Preference\)\nPrefers answers in Spanish\n/);
  assert.match(context.rendered, /- “Prefers answers in Spanish” about Ana \(from 2026-01-01\)/);
  assert.ok(context.tokens <= 300);

  const edge = (await memory.neighbors(refs.$ana, { direction: "in" }))[0].edge;
  const invalidated = await memory.invalidateEdge(edge.id, "2026-06-01T00:00:00Z");
  assert.equal(invalidated.valid_to, Date.UTC(2026, 5, 1) * 1000);
  assert.equal((await memory.neighbors(refs.$ana, { validAt: "2026-07-01" })).length, 0);
  assert.equal((await memory.neighbors(refs.$ana, { validAt: "2026-03-01" })).length, 1);
});

test("administration: namespaces, stats, pages, check, export and import", async () => {
  const grafeno = new Grafeno({ url, token });
  const admin = grafeno.namespace("admin-test");
  await admin.batch([
    ...[0, 1, 2, 3, 4].map((i) => ({
      op: "create_node" as const,
      ref: `$n${i}`,
      node: { labels: ["N"], text: `item number ${i}` },
    })),
    { op: "create_edge", edge: { from: "$n0", label: "next", to: "$n1" } },
  ]);

  const names = (await grafeno.namespaces()).map((info) => info.name);
  assert.ok(names.includes("admin-test"));
  const stats = await admin.stats();
  assert.equal(stats.nodes, 5);
  assert.equal(stats.node_labels.N, 5);
  assert.equal(stats.texts, 5);

  const page = await admin.listNodes({ limit: 2 });
  assert.equal(page.items.length, 2);
  assert.ok(page.next);
  const all = [];
  for await (const node of admin.allNodes({ limit: 2 })) all.push(node.id);
  assert.equal(new Set(all).size, 5);
  assert.equal((await admin.listEdges({ label: "next" })).items.length, 1);

  assert.deepEqual((await admin.check()).problems, []);
  assert.equal((await admin.rebuild()).nodes, 5);

  const dump = await grafeno.export(["admin-test"]);
  // The header, the namespace, five nodes and an edge.
  assert.equal(dump.trim().split("\n").length, 8);
  await admin.batch([{ op: "delete_node", id: all[0] }]);
  assert.equal((await admin.stats()).nodes, 4);
  const imported = await grafeno.import(dump);
  // What it moved (newer engines also say it finishes in the background).
  assert.deepEqual(
    { namespaces: imported.namespaces, nodes: imported.nodes, edges: imported.edges },
    { namespaces: 1, nodes: 5, edges: 1 },
  );
  assert.equal((await admin.stats()).nodes, 5);
  await assert.rejects(grafeno.import("garbage"), { status: 400 });

  // Namespaces are created explicitly, stay while empty and are dropped whole.
  const created = await grafeno.createNamespace("empty-test", "Nothing yet");
  assert.equal(created.nodes, 0);
  assert.ok((await grafeno.namespaces()).some((info) => info.name === "empty-test"));
  await assert.rejects(grafeno.createNamespace("empty-test"), { status: 409, code: "conflict" });
  assert.equal((await grafeno.describeNamespace("empty-test", null)).description, undefined);
  assert.deepEqual(await grafeno.dropNamespace("admin-test"), { nodes: 5, edges: 1 });
  await assert.rejects(grafeno.getNamespace("admin-test"), { status: 404 });
});

test("GQ queries", async () => {
  const graph = new Grafeno({ url, token }).namespace("query-test");
  const created = await graph.query(
    "CREATE (a:Person {name: $name})-[:works_at {@valid_from: '2024-01-01'}]->(c:Company {name: 'Acme'}) RETURN a.name",
    { name: "Ana" },
  );
  assert.deepEqual(created.rows, [["Ana"]]);
  assert.equal(created.stats.nodes_created, 2);

  const result = await graph.query(
    "MATCH (p:Person)-[w:works_at]->(c) VALID AT '2024-06-01' RETURN p.name AS person, c.name AS company, w.@valid_from",
  );
  assert.deepEqual(result.columns, ["person", "company", "w.@valid_from"]);
  assert.deepEqual(result.rows, [["Ana", "Acme", "2024-01-01T00:00:00Z"]]);
  await assert.rejects(graph.query("MATCH (n RETURN n"), { status: 400, code: "invalid_query" });
});

test("memory: names, importance, duplicates, merge and summaries", async () => {
  const memory = new Grafeno({ url, token }).namespace("memory-test");
  const { refs } = await memory.batch([
    { op: "create_node", ref: "$ana", node: { labels: ["Person"], props: { name: "Ana García" } } },
    { op: "create_node", ref: "$dup", node: { labels: ["Person"], props: { name: "ANA GARCIA" } } },
    ...["likes tea", "moved to Lima", "works at Acme"].map((text, i) => ({
      op: "create_node" as const,
      ref: `$m${i}`,
      node: { labels: ["Memory"], text: `Ana ${text}` },
    })),
    ...[0, 1, 2].map((i) => ({ op: "create_edge" as const, edge: { from: `$m${i}`, label: "about", to: "$ana" } })),
  ]);

  assert.equal((await memory.resolve("ana garcia", "Person")).length, 2);
  const [pair] = await memory.duplicates();
  assert.equal(pair.score, 1);
  const report = await memory.merge(refs.$ana, refs.$dup);
  assert.equal(report.merged, refs.$dup);
  assert.deepEqual(await memory.duplicates(), []);
  const [record] = await memory.merges({ node: refs.$dup });
  assert.equal(record.id, report.id);
  await memory.undoMerge(report.id);
  await memory.merge(refs.$ana, refs.$dup);

  const two = await memory.batch([
    { op: "create_node", ref: "$x", node: { labels: ["Person"], props: { name: "Eva", email: "eva@a.com" } } },
    { op: "create_node", ref: "$y", node: { labels: ["Person"], props: { name: "Eva", email: "eva@b.com" } } },
  ]);
  assert.equal((await memory.mergeConflicts(two.refs.$x, two.refs.$y))[0].key, "email");
  await memory.query("CREATE FUZZY INDEX FOR (p:Person) ON (p.name)");
  assert.equal((await memory.fuzzy("Person", "name", "ana garsia"))[0].node, refs.$ana);
  await memory.setMatchRule({ label: "Person", strong_keys: ["email"], fields: [{ key: "name", measure: "jaro_winkler" }] });
  assert.equal((await memory.matchRules()).length, 1);
  const [best] = await memory.match("Person", { name: "Ana Garsia" });
  assert.equal(best.node, refs.$ana);
  assert.notEqual(best.decision, "different");
  // The probabilistic model, blocking and training: engines after 0.6.2
  // (an older one answers the training with 404 and keeps the rule as
  // weighted).
  await memory.setMatchRule({
    label: "Person",
    model: "fellegi_sunter",
    blocking: [["prefix(name, 3)"], { keys: ["name"], limit: 50 }],
    fields: [{ key: "name", measure: "jaro_winkler", frequency: true }, { key: "name", measure: "phonetic_es", weight: 0.5, bias: -0.5 }],
  });
  const trained = await memory.trainMatchRule("Person", { sample: 10, random_pairs: 200 }).catch((error: GrafenoError) => {
    if (error.status === 404) return null;
    throw error;
  });
  if (trained) {
    assert.equal(trained.rule.model, "fellegi_sunter");
    assert.equal(trained.random_pairs, 200);
    assert.equal(trained.rule.fields?.[0].m?.length, 3);
    const [scored] = await memory.match("Person", { name: "Ana Garsia" });
    assert.equal(scored.node, refs.$ana);
    assert.equal(typeof scored.bits, "number");
    assert.deepEqual(scored.passes, [0]);
    assert.ok(scored.fields.every((field) => field.level !== undefined));
  }
  await memory.deleteMatchRule("Person");
  const extracted = await memory.extract();
  assert.ok(extracted.read >= 3, JSON.stringify(extracted));
  // "Acme" and "Lima", seen once each: new phrases wait for a second text.
  const waiting = await memory.reviewQueue();
  assert.deepEqual(waiting.map((item) => item.value).sort(), ["acme", "lima"]);
  await memory.resolveReview(waiting[0].key, { action: "dismiss" });
  assert.equal((await memory.reviewQueue()).length, 1);
  await assert.rejects(memory.merge(two.refs.$x, two.refs.$y), (error: GrafenoError) => {
    assert.equal(error.status, 409);
    assert.equal((error.details.conflicts as Conflict[])[0].kind, "strong_key");
    return true;
  });

  const node = await memory.patchNode(refs.$m0, { importance: 0.9 });
  assert.ok(Math.abs(node.memory.importance - 0.9) < 1e-6);
  await memory.touch([refs.$m0]);
  assert.equal((await memory.getNode(refs.$m0)).memory.accesses, 1);
  assert.deepEqual(await memory.weak(), []);

  const groups = await memory.consolidation({ older_than_days: 0 });
  assert.equal(groups.length, 1);
  assert.equal(groups[0].entity.id, refs.$ana);
  const { id } = await memory.summarize({
    text: "Ana likes tea, lives in Lima and works at Acme.",
    sources: groups[0].memories.map((m) => m.id),
    about: refs.$ana,
  });
  const recalled = await memory.recall({ text: "Lima", expand: false });
  assert.deepEqual(recalled.map((r) => r.node.id), [id]);
  assert.equal((await memory.recall({ text: "Lima", expand: false, include_archived: true })).length, 2);
  assert.equal(await memory.archive([id]), 1);
});

test("recall damps a node linked to everything", async (t) => {
  const grafeno = new Grafeno({ url, token });
  await grafeno.connect();
  if (!grafeno.supports("recall.hubs")) {
    t.skip("the engine has no recall.hubs");
    return;
  }
  const hubs = grafeno.namespace("hubs");
  const { id: user } = await hubs.createNode({ labels: ["Person"], props: { name: "user" } });
  const { id: note } = await hubs.createNode({ labels: ["Note"], text: "the telescope arrived" });
  await hubs.createEdge({ from: user, to: note, label: "wrote" });
  for (let i = 0; i < 40; i++) {
    const { id } = await hubs.createNode({ labels: ["Note"], text: `note ${i}` });
    await hubs.createEdge({ from: user, to: id, label: "wrote" });
  }
  const share = async (expand: { hubs: number; fanout?: number }) => {
    const found = await hubs.recall({ text: "telescope", ranking: false, expand });
    assert.equal(found[0].node.id, note);
    const hub = found.find((r) => r.node.id === user)!;
    assert.ok(hub.signals.some((signal) => signal.kind === "graph"));
    return hub.score / found[0].score;
  };
  const undamped = await share({ hubs: 0, fanout: 0 });
  const damped = await share({ hubs: 1 });
  assert.ok(Math.abs(undamped - 0.5) < 1e-6, `undamped ${undamped}`);
  // 41 edges: 0.5 / sqrt(1 + ln 41), about 0.23.
  assert.ok(Math.abs(damped - 0.5 / Math.sqrt(1 + Math.log(41))) < 1e-4, `damped ${damped}`);
});

test("errors carry status and code", async () => {
  const vault = new Grafeno({ url, token }).namespace("user-1");
  await assert.rejects(vault.getNode("0190f5c2-7a3e-7cde-8f01-0000000000ff"), { status: 404, code: "not_found" });
  await assert.rejects(vault.createNode({ labels: [] }), { status: 400, code: "invalid" });
});


test("lectura por lotes conserva orden, texto, aristas y ausentes", async () => {
  const lab = new Grafeno({ url, token }).namespace("lecturas-lotes");
  const a = await lab.createNode({ labels: ["Person"], text: "Memoria de Ana" });
  const b = await lab.createNode({ labels: ["Person"] });
  const edge = await lab.createEdge({ from: a.id, to: b.id, label: "knows" });
  const full = await lab.getNode(a.id);
  const result = await lab.readMany({ nodes: [b.id, a.id, a.id], edges: [edge.id] });
  assert.equal(result.nodes[0]?.id, b.id);
  assert.deepEqual(result.nodes.slice(1), [full, full]);
  assert.equal(result.edges[0]?.id, edge.id);
  const foreign = await new Grafeno({ url, token }).namespace("otro-lote").readMany({ nodes: [a.id], edges: [edge.id] });
  assert.deepEqual(foreign, { nodes: [null], edges: [null] });
  await assert.rejects(lab.readMany({ nodes: Array(513).fill(a.id) }), (error: unknown) => error instanceof GrafenoError && error.status === 400);
});

test("vecindarios por lotes equivalen a las expansiones individuales", async () => {
  const lab = new Grafeno({ url, token }).namespace("vecindarios");
  const a = await lab.createNode({ labels: ["Person"] });
  const b = await lab.createNode({ labels: ["Person"] });
  await lab.createEdge({ from: a.id, to: b.id, label: "knows", valid_from: "2020-01-01", valid_to: "2027-01-01" });
  const seeds = [a.id, b.id, a.id];
  for (const valid_at of ["2026-06-01", "2030-01-01"]) {
    const filter = { valid_at };
    const expected = await Promise.all(seeds.map(id => lab.subgraph([id], { depth: 1, filter })));
    assert.deepEqual(await lab.neighborhoods(seeds, { filter }), expected);
  }
  await assert.rejects(lab.neighborhoods(Array(9).fill(a.id)), (error: unknown) => error instanceof GrafenoError && error.status === 400);
});

test("a namespace out and back in as GraphML and as CSV", async () => {
  const client = new Grafeno({ url, token });
  await client.namespace("swap-from").query("CREATE (:City {name: 'Lima', size: 10})-[:Road {km: 5}]->(:City {name: 'Cusco', size: 4})");
  const graphml = await client.exportAs("swap-from", "graphml");
  assert.match(graphml, /<graphml/);
  const fromGraphml = await client.importAs("swap-graphml", "graphml", graphml);
  assert.deepEqual([fromGraphml.nodes, fromGraphml.edges, fromGraphml.failed], [2, 1, 0]);

  const nodes = await client.exportAs("swap-from", "nodes.csv");
  const edges = await client.exportAs("swap-from", "edges.csv");
  assert.match(nodes, /:LABEL/);
  const inNodes = await client.importAs("swap-csv", "nodes.csv", nodes);
  const inEdges = await client.importAs("swap-csv", "edges.csv", edges);
  assert.deepEqual([inNodes.nodes, inEdges.edges, inEdges.failed], [2, 1, 0]);
  const road = await client.namespace("swap-csv").query("MATCH (a:City)-[r:Road]->(b:City) RETURN a.name, r.km, b.name");
  assert.deepEqual(road.rows, [["Lima", 5, "Cusco"]]);

  const broken = await client.importAs("swap-bad", "edges.csv", ":START_ID,:END_ID,:TYPE\nnowhere,nobody,Road\n");
  assert.equal(broken.failed, 1);
  assert.ok((broken.errors ?? []).length === 1);
});

test("memory tools over HTTP: a palace mapped, walked and reflected on", async () => {
  const client = new Grafeno({ url, token });
  if (!(await client.connect()).capabilities.includes("tools")) return;
  const ns = client.namespace("palace-tools");
  const names = (await ns.tools()).map((tool) => tool.name);
  for (const name of ["palace_map", "palace_walk", "palace_reflect", "palace_route", "timeline"]) {
    assert.ok(names.includes(name), name);
  }
  await ns.tool("palace_create", { name: "Work" });
  const room = await ns.tool<{ id: string }>("palace_create_room", { palace: "Work", name: "Billing", topic: "invoices" });
  const memory = await ns.tool<{ id: string }>("remember", { text: "Invoices go out on the first day" });
  await ns.tool("palace_anchor", { memory: memory.id, room: room.id });
  const map = await ns.tool<{ palaces: { name: string; rooms: { name: string; memories: number }[] }[] }>("palace_map");
  assert.equal(map.palaces[0].rooms[0].memories, 1);
  const walk = await ns.tool<{ memories: { id: string; found_by: string }[] }>("palace_walk", { topic: "invoices" });
  assert.equal(walk.memories[0].id, memory.id);
  assert.ok(walk.memories[0].found_by);
  const reflection = await ns.tool<{ nothing: boolean }>("palace_reflect", { room: room.id });
  assert.equal(reflection.nothing, false);
  // A refusal comes back as the tool's own words.
  const refused = await ns.callTool("palace_walk", {});
  assert.equal(refused.isError, true);
  await assert.rejects(ns.tool("palace_walk", {}), (error: GrafenoError) => error.code === "tool_error");
  // Contradictions are read, and none were recorded here.
  assert.deepEqual(await ns.contradictions({ limit: 5 }), []);
});

test("hyperedges: routes, batches and deleting a participant", async (t) => {
  const grafeno = new Grafeno({ url, token });
  await grafeno.connect();
  if (!grafeno.supports("hyperedges")) {
    t.skip("the engine has no hyperedges");
    return;
  }
  const team = grafeno.namespace("hyper");
  // Nodes and a hyperedge among them in one batch, by their names.
  const made = await team.batch([
    { op: "create_node", ref: "$ana", node: { labels: ["Agent"], props: { name: "Ana" } } },
    { op: "create_node", ref: "$bo", node: { labels: ["Agent"], props: { name: "Bo" } } },
    { op: "create_node", ref: "$task", node: { labels: ["Task"], props: { name: "T-1" } } },
    {
      op: "create_hyperedge",
      ref: "$decision",
      hyperedge: {
        label: "decision",
        participants: [
          { node: "$ana", role: "proposer" },
          { node: "$bo", role: "implementer" },
          { node: "$task", role: "subject" },
        ],
        props: { status: "proposed" },
      },
    },
    { op: "update_hyperedge", id: "$decision", patch: { props: { status: "approved" } } },
  ]);
  const id = made.hyperedge_refs!.$decision;
  const { $ana: ana, $bo: bo, $task: task } = made.refs;

  const decision = await team.getHyperedge(id);
  assert.equal(decision.label, "decision");
  assert.equal(decision.props.status, "approved");
  assert.deepEqual(
    decision.participants.map((p) => p.role).sort(),
    ["implementer", "proposer", "subject"],
  );
  // A batch without hyperedges has no hyperedge_refs.
  const plain = await team.batch([{ op: "create_node", node: { labels: ["Note"] } }]);
  assert.equal(plain.hyperedge_refs, undefined);

  // Reads: by node, by participants (all of them, or exactly them), pages.
  assert.deepEqual((await team.nodeHyperedges(ana)).map((h) => h.id), [id]);
  assert.deepEqual((await team.nodeHyperedges(ana, { labels: ["other"] })).length, 0);
  assert.deepEqual((await team.findHyperedges([ana, bo])).map((h) => h.id), [id]);
  assert.equal((await team.findHyperedges([ana, bo], { exact: true })).length, 0);
  assert.equal((await team.findHyperedges([ana, bo, task], { exact: true })).length, 1);
  const page = await team.listHyperedges({ label: "decision" });
  assert.deepEqual(page.items.map((h) => h.id), [id]);

  // A route of its own creates one; patching replaces its participants.
  const { id: pair } = await team.createHyperedge({
    label: "pair",
    participants: [{ node: ana }, { node: bo }],
    valid_from: "2026-01-01",
  });
  const patched = await team.patchHyperedge(pair, {
    participants: [{ node: ana }, { node: task, role: "subject" }],
    props: { note: "moved" },
  });
  assert.ok(patched.participants.some((p) => p.node === task && p.role === "subject"));

  // Invalidated, it no longer holds then; retracted, it is gone from reads.
  const invalidated = await team.invalidateHyperedge(pair, "2026-06-01T00:00:00Z");
  assert.equal(invalidated.valid_to, Date.UTC(2026, 5, 1) * 1000);
  assert.equal((await team.nodeHyperedges(task, { validAt: "2026-07-01", labels: ["pair"] })).length, 0);
  assert.equal((await team.nodeHyperedges(task, { validAt: "2026-03-01", labels: ["pair"] })).length, 1);
  const retracted = await team.retractHyperedge(pair);
  assert.ok(retracted.expired_at !== null);
  await team.deleteHyperedge(pair);
  await assert.rejects(team.getHyperedge(pair), (error: unknown) => {
    assert.ok(error instanceof GrafenoError);
    assert.equal(error.status, 404);
    return true;
  });

  // A node in a hyperedge is not deleted unless the call says how.
  await assert.rejects(team.deleteNode(task), (error: unknown) => {
    assert.ok(error instanceof GrafenoError);
    assert.equal(error.status, 409);
    return true;
  });
  await team.deleteNode(task, { hyperedges: "detach" });
  assert.equal((await team.getHyperedge(id)).participants.length, 2);

  // Out and back in as CSV, with their participants.
  const csv = await grafeno.exportAs("hyper", "hyperedges.csv");
  assert.match(csv, /^id:ID,:TYPE,:PARTICIPANTS,/);
  await team.deleteHyperedge(id);
  const imported = await grafeno.importAs("hyper", "hyperedges.csv", csv);
  assert.equal(imported.hyperedges, 1);
  assert.equal((await team.getHyperedge(id)).props.status, "approved");

  // GQ sees them, and counts what it writes.
  const result = await team.query(
    "MATCH HYPEREDGE h:decision [(a) AS proposer] RETURN a.name",
  );
  assert.deepEqual(result.rows, [["Ana"]]);
  const write = await team.query(
    "MATCH (a {name: 'Ana'}), (b {name: 'Bo'}) MERGE HYPEREDGE h:meeting {key: 'M-1'} [(a), (b)] RETURN h.key",
  );
  assert.equal(write.stats.hyperedges_created, 1);
});

test("a superseded memory says so in a context", async (t) => {
  const grafeno = new Grafeno({ url, token });
  await grafeno.connect();
  if (!grafeno.supports("hyperedges")) {
    // Engines that mark superseded memories are those that have hyperedges (0.5).
    t.skip("the engine does not mark superseded memories");
    return;
  }
  const memory = grafeno.namespace("superseded");
  const { refs } = await memory.batch([
    { op: "create_node", ref: "$old", node: { labels: ["Decision"], props: { name: "Monthly invoices" }, text: "Invoices go out monthly" } },
    { op: "create_node", ref: "$new", node: { labels: ["Decision"], props: { name: "Weekly invoices" }, text: "Invoices go out weekly" } },
    { op: "create_edge", edge: { from: "$new", label: "supersedes", to: "$old" } },
  ]);
  const context = await memory.context({ text: "invoices", budget: 400 });
  const old = context.items.find((item) => item.node === refs.$old)!;
  assert.deepEqual(old.superseded_by, [refs.$new]);
  assert.match(context.rendered, /superseded by Weekly invoices/);
  const current = context.items.find((item) => item.node === refs.$new)!;
  assert.equal(current.superseded_by, undefined);
});

test("live traversal: a query's walk streams to a watcher, a quiet one does not", async (t) => {
  const grafeno = new Grafeno({ url, token });
  await grafeno.connect();
  if (!grafeno.supports("live.traversal")) {
    t.skip("the engine has no live traversal");
    return;
  }
  const ns = grafeno.namespace("walked");
  const quiet = new Grafeno({ url, token, quiet: true }).namespace("walked");
  await ns.query("CREATE (:P {name: 'a'})-[:K]->(:P {name: 'b'})-[:K]->(:P {name: 'c'})");
  const stop = new AbortController();
  const seen: LiveBatch[] = [];
  let ended = false;
  const watching = (async () => {
    for await (const message of ns.live({ signal: stop.signal })) {
      if (message.type === "batch") seen.push(message.batch);
    }
    ended = true;
  })();
  // The stream is open once the server counts it: wait for a first walk.
  const walk = "MATCH (:P {name: 'a'})-[:K]->(b)-[:K]->(c) RETURN c.name";
  for (let i = 0; i < 50 && !seen.some((b) => b.activity?.source === "query"); i++) {
    await quiet.query(walk);
    await quiet.query(walk, {}, { quiet: true });
    await ns.query(walk);
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  const query = seen.filter((b) => b.activity?.source === "query");
  assert.ok(query.length > 0, "the query's walk arrived");
  assert.equal(query[0].ns, "walked");
  assert.ok(query.flatMap((b) => b.events).some((e) => e.kind === "edge"));
  // Every walk that arrived came from the client that is not quiet.
  assert.ok(seen.every((b) => b.activity?.source === "query"), JSON.stringify(seen.map((b) => b.activity)));
  stop.abort();
  await watching;
  assert.ok(ended, "aborting ends the stream");
});

test("engrams: stated, completed, followed by recall, an experience, dissolved", async (t) => {
  const grafeno = new Grafeno({ url, token });
  await grafeno.connect();
  if (!grafeno.supports("engrams")) {
    t.skip("the engine has no engrams");
    return;
  }
  const memory = grafeno.namespace("engrams");
  const { refs } = await memory.batch([
    { op: "create_node", ref: "$a", node: { labels: ["Memory"], text: "Orion outage postmortem" } },
    { op: "create_node", ref: "$b", node: { labels: ["Memory"], text: "Heron runbook" } },
    { op: "create_node", ref: "$c", node: { labels: ["Memory"], text: "Basalt dashboard" } },
  ]);
  const stated = await memory.createEngram([refs.$a, refs.$b], { reason: "the outage fix" });
  assert.equal(stated.created, true);
  assert.equal(stated.engram.origin, "stated");
  const again = await memory.createEngram([refs.$b, refs.$a]);
  assert.equal(again.created, false);
  assert.deepEqual((await memory.engrams(refs.$a)).map((e) => e.id), [stated.engram.id]);
  const completed = await memory.completeEngrams([refs.$a]);
  assert.equal(completed[0].node, refs.$b);
  const recalled = await memory.recall({ text: "Orion", expand: false, engrams: { min_strength: 0.1 } });
  const brought = recalled.find((r) => r.node.id === refs.$b);
  assert.ok(brought?.signals.some((s) => s.kind === "engram"), JSON.stringify(recalled));
  await memory.touch([refs.$a, refs.$c], { task: "fix orion" });
  const experience = await memory.createExperience("fix orion");
  assert.equal(experience.engram.origin, "experience");
  assert.deepEqual([...experience.engram.members].sort(), [refs.$a, refs.$c].sort());
  const weak = await memory.weakEngrams();
  assert.ok(Array.isArray(weak.weak) && Array.isArray(weak.stale));
  assert.deepEqual(await memory.reconsolidateEngrams(), []);
  await memory.dissolveEngram(stated.engram.id);
  assert.deepEqual((await memory.engrams(refs.$b)).length, 0);
});

test("collaboration: profiles, typed task helpers and the events feed", async (t) => {
  const grafeno = new Grafeno({ url, token });
  await grafeno.connect();
  if (!grafeno.supports("collaboration")) {
    t.skip("the engine has no collaboration tools");
    return;
  }
  const team = grafeno.namespace("team");
  const worker = (await team.tools({ profile: ["worker"] })).map((tool) => tool.name);
  assert.ok(worker.includes("task_claim"));
  assert.ok(!worker.includes("query"));
  await team.tool("task_create", { id: "task-001", title: "Add the orders endpoint" });
  const backend = await team.agentStart({ agent_id: "backend" });
  const frontend = await team.agentStart({ agent_id: "frontend" });
  const lease = await team.claimTask({ id: "task-001", session: backend.session });
  assert.ok("lease" in lease, JSON.stringify(lease));
  const refused = await team.claimTask({ id: "task-001", session: frontend.session });
  assert.equal(refused.ok, false);
  const held = { id: "task-001", lease: lease.lease, fence: lease.fence };
  const checkpoint = await team.checkpointTask({ ...held, summary: "Route written; tests left", next: ["tests"] });
  assert.ok(!("ok" in checkpoint && checkpoint.ok === false), JSON.stringify(checkpoint));
  await team.endTask({ ...held, how: "complete" });
  const late = await team.renewTask(held);
  assert.equal((late as { ok?: boolean }).ok, false);
  const events = await team.eventsSync({ name: "reader", task: "task-001" });
  assert.deepEqual(
    events.changes.map((change) => change.type),
    ["task.created", "task.claimed", "task.checkpointed", "task.completed"],
  );
  if (grafeno.supports("changes.events")) {
    const claimed = await team.changes({ events: ["task.claimed"] });
    assert.equal(claimed.changes.length, 1);
  }
});
