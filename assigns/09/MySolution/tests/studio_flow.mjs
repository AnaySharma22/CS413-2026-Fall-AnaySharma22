// Studio-level flow driven through the real browser adapter (static/storage.js).
// Usage: node studio_flow.mjs <db-api-base> <lambda-rpc-url> <unreachable-rpc-url>
// Prints one JSON object describing what happened; test_integration.py checks it.

import { createStorageAdapter, runCollection } from "../static/storage.js";

const [dbBase, rpcUrl, deadRpcUrl] = process.argv.slice(2);
const db = createStorageAdapter({ baseUrl: dbBase });

const FACT = (n) =>
  "let fact : sint -> sint = fix fact(n: sint): sint => " +
  `if n <= 1 then 1 else n * fact(n - 1) in fact(${n}) end`;

async function attempt(fn) {
  try {
    await fn();
    return { code: null };
  } catch (error) {
    return { code: error.code, status: error.status, currentRevision: error.currentRevision };
  }
}

const out = {};

const created = await db.createProgram({ name: "factorial", source: FACT(5), description: "studio flow" });
const programId = created.body.program.id;
const reloaded = await db.getProgram(programId);
out.programReload = {
  sameSource: reloaded.body.program.source === FACT(5),
  sameEtag: reloaded.etag === created.etag,
  listed: (await db.listPrograms()).body.items.some((p) => p.id === programId),
};

const edited = await db.updateProgram(
  programId, { name: "factorial", source: FACT(6), description: "edited" }, created.etag
);
out.programEdit = { etag: edited.etag, revision: edited.body.program.revision };
out.staleSave = await attempt(() =>
  db.updateProgram(programId, { name: "factorial", source: FACT(7), description: "" }, created.etag)
);
out.afterStale = (await db.getProgram(programId)).body.program.source === FACT(6);

const collection = await db.createCollection({ name: "studio-suite", description: "" });
const collectionId = collection.body.collection.id;
let etag = collection.etag;
const cases = [
  { name: "fact-5", source: FACT(5), expected: { kind: "value", value: "120" } },
  { name: "syntax", source: "if then", expected: { kind: "error", category: "syntax" } },
  { name: "type", source: "1 + true", expected: { kind: "error", category: "type" } },
  { name: "wrong-on-purpose", source: "2 + 2", expected: { kind: "value", value: "5" } },
  { name: "after-failure", source: "3 * 4", expected: { kind: "value", value: "12" } },
  { name: "to-delete", source: "0", expected: { kind: "value", value: "0" } },
];
for (const testCase of cases) {
  const saved = await db.addCase(collectionId, testCase, etag);
  etag = saved.etag;
}
let current = (await db.getCollection(collectionId)).body.collection;
const byName = Object.fromEntries(current.cases.map((c) => [c.name, c]));
etag = (await db.updateCase(
  collectionId, byName["after-failure"].id,
  { name: "after-failure", source: "3 * 4", expected: { kind: "value", value: "12" }, description: "edited" },
  etag
)).etag;
etag = (await db.deleteCase(collectionId, byName["to-delete"].id, etag)).etag;

const reloadedCollection = await db.getCollection(collectionId);
current = reloadedCollection.body.collection;
out.collection = {
  revision: current.revision,
  etag: reloadedCollection.etag,
  caseNames: current.cases.map((c) => c.name),
};

const run = await runCollection(rpcUrl, current);
out.run = {
  passed: run.passed,
  failed: run.failed,
  results: run.results.map((r) => ({
    name: r.name,
    caseId: r.caseId,
    passed: r.passed,
    detail: r.detail,
    source: r.snapshot.source,
  })),
};

const dead = await runCollection(deadRpcUrl, current);
out.unreachable = {
  passed: dead.passed,
  failed: dead.failed,
  details: dead.results.map((r) => r.detail),
};

console.log(JSON.stringify(out));
