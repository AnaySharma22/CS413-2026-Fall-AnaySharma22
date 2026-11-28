/** REST adapter for the studio database. UI code talks only to this module. */

export function createStorageAdapter({ baseUrl = "/api/v1" } = {}) {
  async function request(method, path, { body, etag, query } = {}) {
    const url = new URL(baseUrl + path, globalThis.location?.origin);
    if (query) {
      for (const [key, value] of Object.entries(query)) {
        if (value != null && value !== "") url.searchParams.set(key, value);
      }
    }
    const headers = {};
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (etag != null) headers["If-Match"] = etag;
    let response;
    try {
      response = await fetch(url, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch (error) {
      const err = new Error(error.message || "network error");
      err.code = "network_error";
      throw err;
    }
    if (response.status === 204) return { status: 204, etag: null, body: null };
    const text = await response.text();
    let payload = null;
    if (text) {
      try {
        payload = JSON.parse(text);
      } catch {
        const err = new Error(`non-JSON response (${response.status})`);
        err.code = "transport_error";
        err.status = response.status;
        throw err;
      }
    }
    if (!response.ok) {
      const err = new Error(payload?.error?.message || `HTTP ${response.status}`);
      err.code = payload?.error?.code || "http_error";
      err.status = response.status;
      err.currentRevision = payload?.error?.current_revision;
      err.body = payload;
      throw err;
    }
    return {
      status: response.status,
      etag: response.headers.get("ETag"),
      body: payload,
    };
  }

  return {
    health: () => request("GET", "/health"),
    listPrograms: (query) => request("GET", "/programs", { query }),
    getProgram: (id) => request("GET", `/programs/${id}`),
    createProgram: (body) => request("POST", "/programs", { body }),
    updateProgram: (id, body, etag) => request("PUT", `/programs/${id}`, { body, etag }),
    deleteProgram: (id, etag) => request("DELETE", `/programs/${id}`, { etag }),
    listCollections: (query) => request("GET", "/collections", { query }),
    getCollection: (id) => request("GET", `/collections/${id}`),
    createCollection: (body) => request("POST", "/collections", { body }),
    updateCollection: (id, body, etag) =>
      request("PUT", `/collections/${id}`, { body, etag }),
    deleteCollection: (id, etag) => request("DELETE", `/collections/${id}`, { etag }),
    addCase: (id, body, etag) =>
      request("POST", `/collections/${id}/cases`, { body, etag }),
    updateCase: (id, caseId, body, etag) =>
      request("PUT", `/collections/${id}/cases/${caseId}`, { body, etag }),
    deleteCase: (id, caseId, etag) =>
      request("DELETE", `/collections/${id}/cases/${caseId}`, { etag }),
  };
}

/** Call Assign07 LAMBDA3 JSON-RPC and compare with a stored expectation. */
export async function runCaseAgainstLambda(rpcUrl, testCase) {
  const snapshot = {
    id: testCase.id,
    name: testCase.name,
    source: testCase.source,
    expected: testCase.expected,
  };
  const method =
    snapshot.expected.kind === "error" ? "lambda.typecheck" : "lambda.interpret";
  let response;
  try {
    response = await fetch(rpcUrl, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        jsonrpc: "2.0",
        method,
        params: { source: snapshot.source },
        id: snapshot.id,
      }),
    });
  } catch (error) {
    return {
      caseId: snapshot.id,
      name: snapshot.name,
      passed: false,
      detail: `transport: ${error.message || error}`,
      snapshot,
    };
  }
  let body;
  try {
    body = await response.json();
  } catch {
    return {
      caseId: snapshot.id,
      name: snapshot.name,
      passed: false,
      detail: `transport: HTTP ${response.status}`,
      snapshot,
    };
  }
  if (body.error) {
    const code = body.error.code;
    const category =
      code === -32010 ? "syntax" : code === -32011 ? "type" : null;
    const expectedError =
      snapshot.expected.kind === "error" &&
      category &&
      category === snapshot.expected.category;
    return {
      caseId: snapshot.id,
      name: snapshot.name,
      passed: Boolean(expectedError),
      detail: expectedError
        ? `error:${category}`
        : `rpc error ${code}: ${body.error.message}`,
      snapshot,
    };
  }
  if (snapshot.expected.kind === "value") {
    const value = body.result?.value;
    const passed = value === snapshot.expected.value;
    return {
      caseId: snapshot.id,
      name: snapshot.name,
      passed,
      detail: passed
        ? `value:${value}`
        : `got ${JSON.stringify(value)} expected ${JSON.stringify(snapshot.expected.value)}`,
      snapshot,
    };
  }
  return {
    caseId: snapshot.id,
    name: snapshot.name,
    passed: false,
    detail: `expected error but got value ${body.result?.value}`,
    snapshot,
  };
}

/**
 * Run every case of a collection snapshot in order. Cases are deep-copied first,
 * so edits made while the run is in progress cannot change what a result reports.
 */
export async function runCollection(rpcUrl, collection, onResult = () => {}) {
  const cases = structuredClone(collection.cases);
  const results = [];
  for (const testCase of cases) {
    const result = await runCaseAgainstLambda(rpcUrl, testCase);
    results.push(result);
    onResult(result);
  }
  const passed = results.filter((result) => result.passed).length;
  return {
    collectionId: collection.id,
    revision: collection.revision,
    results,
    passed,
    failed: results.length - passed,
  };
}
