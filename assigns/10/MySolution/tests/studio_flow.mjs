// Item 11 end to end, driven through the real browser modules (static/auth.js
// and static/storage.js) against live HTTP servers.
// Usage: node studio_flow.mjs <studio-origin> <lambda-rpc-url> <unreachable-rpc-url>
// Prints one JSON object; test_integration.py checks it.
//
// Node has no browser, so this file supplies the two things a browser would:
// location.origin, and a fetch that keeps a per-"browser" cookie jar (the
// HttpOnly session cookie is never visible to the modules) and sends Origin
// on unsafe requests the way browsers do.

import { createAuthAdapter, safeNextPath } from "../static/auth.js";
import { createStorageAdapter, runCollection } from "../static/storage.js";

const [studioOrigin, rpcUrl, deadRpcUrl] = process.argv.slice(2);
globalThis.location = { origin: studioOrigin };

const nativeFetch = globalThis.fetch;
let jar = new Map();

globalThis.fetch = async (input, init = {}) => {
  const url = new URL(String(input), studioOrigin);
  const method = (init.method || "GET").toUpperCase();
  const headers = new Headers(init.headers || {});
  const sameOrigin = url.origin === studioOrigin;
  if (sameOrigin && jar.size) {
    headers.set("Cookie", [...jar].map(([k, v]) => `${k}=${v}`).join("; "));
  }
  if (!sameOrigin || !["GET", "HEAD"].includes(method)) headers.set("Origin", studioOrigin);
  headers.set("Sec-Fetch-Site", sameOrigin ? "same-origin" : "cross-site");
  const response = await nativeFetch(url, { ...init, method, headers });
  if (sameOrigin) {
    for (const line of response.headers.getSetCookie()) {
      const [pair, ...attrs] = line.split(";");
      const eq = pair.indexOf("=");
      const name = pair.slice(0, eq).trim();
      const value = pair.slice(eq + 1).trim();
      const expired = attrs.some((a) => /^\s*max-age=0\s*$/i.test(a)) || value === "";
      if (expired) jar.delete(name);
      else jar.set(name, value);
    }
  }
  return response;
};

function browser() {
  const own = new Map();
  const auth = createAuthAdapter();
  const db = createStorageAdapter({ getCsrfToken: () => auth.getCsrfToken() });
  return {
    auth,
    db,
    cookies: own,
    use() {
      jar = own;
      return this;
    },
    // A page reload: same cookies, fresh JS state (no cached CSRF token).
    reload() {
      const fresh = createAuthAdapter();
      this.auth = fresh;
      this.db = createStorageAdapter({ getCsrfToken: () => fresh.getCsrfToken() });
      return this;
    },
  };
}

async function attempt(fn) {
  try {
    const value = await fn();
    return { ok: true, value };
  } catch (error) {
    return { ok: false, code: error.code, status: error.status };
  }
}

const FACT = (n) =>
  "let fact : sint -> sint = fix fact(n: sint): sint => " +
  `if n <= 1 then 1 else n * fact(n - 1) in fact(${n}) end`;
const PASSWORD = "correct horse battery";
const NEW_PASSWORD = "a different long phrase";
const out = {};

// --- register, sign in, page reload, first save -----------------------------
const alice = browser().use();
out.register = await attempt(() => alice.auth.register("alice", PASSWORD));
out.login = await attempt(async () => (await alice.auth.login("alice", PASSWORD)).user.username);
out.cookieHiddenFromJs = !JSON.stringify(await alice.auth.me()).includes(jar.get("studio_session"));

alice.reload();
const created = await alice.db.createProgram({
  name: "factorial", source: FACT(5), description: "studio flow",
});
out.saveAfterReload = { status: created.status, revision: created.body.program.revision };
const programId = created.body.program.id;

// --- collection with value / syntax / type cases, run against LAMBDA3 --------
const collection = await alice.db.createCollection({ name: "suite", description: "" });
const collectionId = collection.body.collection.id;
let etag = collection.etag;
for (const testCase of [
  { name: "fact-5", source: FACT(5), expected: { kind: "value", value: "120" } },
  { name: "syntax", source: "if then", expected: { kind: "error", category: "syntax" } },
  { name: "type", source: "1 + true", expected: { kind: "error", category: "type" } },
  { name: "wrong-on-purpose", source: "2 + 2", expected: { kind: "value", value: "5" } },
]) {
  etag = (await alice.db.addCase(collectionId, testCase, etag)).etag;
}
const saved = (await alice.db.getCollection(collectionId)).body.collection;
const run = await runCollection(rpcUrl, saved);
out.run = {
  passed: run.passed,
  failed: run.failed,
  results: run.results.map((r) => ({ name: r.name, passed: r.passed, detail: r.detail })),
};
const dead = await runCollection(deadRpcUrl, saved);
out.unreachable = dead.results.map((r) => r.detail);

// --- another account cannot see alice's records ------------------------------
const mallory = browser().use();
await mallory.auth.register("mallory", PASSWORD);
await mallory.auth.login("mallory", PASSWORD);
out.crossAccountRead = await attempt(() => mallory.db.getProgram(programId));
out.crossAccountList = (await mallory.db.listPrograms()).body.items.length;

// --- session lost mid-edit; inline re-auth keeps the draft --------------------
// A second device changes alice's password, which revokes every other session.
const draft = { name: "factorial", source: FACT(7), description: "unsaved draft" };
const otherDevice = browser().use();
await otherDevice.auth.login("alice", PASSWORD);
await otherDevice.auth.changePassword(PASSWORD, NEW_PASSWORD);

alice.use();
out.saveWithRevokedSession = await attempt(() =>
  alice.db.updateProgram(programId, draft, created.etag)
);
out.wrongPasswordReauth = await attempt(() => alice.auth.login("alice", PASSWORD));
out.reauth = await attempt(async () => (await alice.auth.login("alice", NEW_PASSWORD)).user.username);
const resaved = await attempt(async () => {
  const result = await alice.db.updateProgram(programId, draft, created.etag);
  return { source: result.body.program.source, revision: result.body.program.revision };
});
out.saveAfterReauth = resaved;
out.draftMatches = resaved.ok && resaved.value.source === draft.source;

// --- stale save and sign-out -------------------------------------------------
out.staleSave = await attempt(() => alice.db.updateProgram(programId, draft, created.etag));
await alice.auth.logout();
out.afterLogout = await attempt(() => alice.auth.me());
out.afterLogoutCookie = jar.has("studio_session");

out.safeNext = Object.fromEntries(
  ["/studio", "/studio?x=1", "//evil.example", "https://evil.example/", "/\\evil.example", "", null]
    .map((value) => [String(value), safeNextPath(value, studioOrigin)])
);

console.log(JSON.stringify(out));
