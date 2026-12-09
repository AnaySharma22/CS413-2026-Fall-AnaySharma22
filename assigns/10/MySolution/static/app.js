import { createAuthAdapter } from "./auth.js";
import { createStorageAdapter, runCollection } from "./storage.js";

const auth = createAuthAdapter();
const db = createStorageAdapter({ getCsrfToken: () => auth.getCsrfToken() });

const $ = (id) => document.getElementById(id);

const ui = {
  error: $("error"),
  signinPrompt: $("signin-prompt"),
  whoami: $("whoami"),
  programList: $("program-list"),
  programName: $("program-name"),
  programDescription: $("program-description"),
  programSource: $("program-source"),
  programMeta: $("program-meta"),
  programDirty: $("program-dirty"),
  programReload: $("program-reload"),
  collectionList: $("collection-list"),
  collectionName: $("collection-name"),
  collectionDescription: $("collection-description"),
  collectionMeta: $("collection-meta"),
  collectionDirty: $("collection-dirty"),
  collectionReload: $("collection-reload"),
  caseList: $("case-list"),
  caseName: $("case-name"),
  caseSource: $("case-source"),
  caseKind: $("case-expected-kind"),
  caseValue: $("case-expected-value"),
  caseDescription: $("case-description"),
  caseDirty: $("case-dirty"),
  runButton: $("collection-run"),
  runSummary: $("run-summary"),
  runResults: $("run-results"),
  lambdaUrl: $("lambda-url"),
};

const EMPTY_PROGRAM = { name: "", description: "", source: "" };
const EMPTY_COLLECTION = { name: "", description: "" };
const EMPTY_CASE = { name: "", source: "", kind: "value", value: "", description: "" };

const state = {
  program: null,
  programEtag: null,
  programBaseline: EMPTY_PROGRAM,
  collection: null,
  collectionEtag: null,
  collectionBaseline: EMPTY_COLLECTION,
  selectedCaseId: null,
  caseBaseline: EMPTY_CASE,
};

// --- feedback --------------------------------------------------------------

function showError(message) {
  ui.error.hidden = !message;
  ui.error.textContent = message || "";
}

function describe(error) {
  if (error.code === "network_error") {
    return `Cannot reach the database service (${error.message}).`;
  }
  if (error.code === "authentication_required" || error.status === 401) {
    return "Sign in required. Your unsaved edits are still in the form.";
  }
  if (error.code === "csrf_failed") {
    return "CSRF or Origin check failed. A fresh token will be used; try the action again.";
  }
  if (error.code === "rate_limited") {
    return error.retryAfter
      ? `Too many attempts. Try again in about ${error.retryAfter}s.`
      : error.message;
  }
  if (error.code === "record_not_found") {
    return `${error.message}. It may belong to another account or was deleted.`;
  }
  if (error.code === "revision_conflict") {
    return `Stale revision: the service has revision ${error.currentRevision}. Your edits are still here and were not saved. Reload the server copy to continue.`;
  }
  return error.status ? `${error.message} (${error.code}, HTTP ${error.status})` : error.message;
}

function report(error, reloadButton) {
  if (error.code === "revision_conflict" && reloadButton) reloadButton.hidden = false;
  if (error.code === "authentication_required" || error.status === 401) {
    auth.clearCsrf();
    ui.signinPrompt.hidden = false;
  }
  if (error.code === "csrf_failed") auth.clearCsrf();
  showError(describe(error));
}

function action(fn, reloadButton) {
  return async (...args) => {
    showError("");
    try {
      await fn(...args);
    } catch (error) {
      report(error, reloadButton);
    }
  };
}

// --- unsaved edits ---------------------------------------------------------

function programForm() {
  return {
    name: ui.programName.value,
    description: ui.programDescription.value,
    source: ui.programSource.value,
  };
}

function collectionForm() {
  return { name: ui.collectionName.value, description: ui.collectionDescription.value };
}

function caseForm() {
  return {
    name: ui.caseName.value,
    source: ui.caseSource.value,
    kind: ui.caseKind.value,
    value: ui.caseKind.value === "value" ? ui.caseValue.value : "",
    description: ui.caseDescription.value,
  };
}

const differs = (a, b) => Object.keys(b).some((key) => a[key] !== b[key]);
const programDirty = () => differs(programForm(), state.programBaseline);
const collectionDirty = () => differs(collectionForm(), state.collectionBaseline);
const caseDirty = () => differs(caseForm(), state.caseBaseline);

function updateDirty() {
  ui.programDirty.hidden = !programDirty();
  ui.collectionDirty.hidden = !collectionDirty();
  ui.caseDirty.hidden = !caseDirty();
}

function confirmDiscard(isDirty, what) {
  return !isDirty() || window.confirm(`Discard unsaved ${what} edits?`);
}

window.addEventListener("beforeunload", (event) => {
  if (programDirty() || collectionDirty() || caseDirty()) {
    event.preventDefault();
    event.returnValue = "";
  }
});

// --- rendering -------------------------------------------------------------

function renderList(list, items, activeId, label, onOpen) {
  list.replaceChildren();
  for (const item of items) {
    const li = document.createElement("li");
    li.textContent = label(item);
    li.dataset.id = item.id;
    if (item.id === activeId) li.classList.add("active");
    li.addEventListener("click", () => onOpen(item));
    list.appendChild(li);
  }
}

function setProgram(program, etag) {
  state.program = program;
  state.programEtag = etag;
  state.programBaseline = {
    name: program.name,
    description: program.description,
    source: program.source,
  };
  ui.programName.value = program.name;
  ui.programDescription.value = program.description;
  ui.programSource.value = program.source;
  ui.programMeta.textContent = `Saved · revision ${program.revision} · updated ${program.updated_at}`;
  ui.programReload.hidden = true;
  updateDirty();
}

function clearProgram() {
  state.program = null;
  state.programEtag = null;
  state.programBaseline = EMPTY_PROGRAM;
  ui.programName.value = "";
  ui.programDescription.value = "";
  ui.programSource.value = "";
  ui.programMeta.textContent = "New program (not saved yet).";
  ui.programReload.hidden = true;
  updateDirty();
}

function caseToForm(testCase) {
  if (!testCase) return EMPTY_CASE;
  return {
    name: testCase.name,
    source: testCase.source,
    kind: testCase.expected.kind === "value" ? "value" : testCase.expected.category,
    value: testCase.expected.kind === "value" ? testCase.expected.value : "",
    description: testCase.description,
  };
}

function fillCaseForm(testCase) {
  state.selectedCaseId = testCase?.id || null;
  state.caseBaseline = caseToForm(testCase);
  ui.caseName.value = state.caseBaseline.name;
  ui.caseSource.value = state.caseBaseline.source;
  ui.caseKind.value = state.caseBaseline.kind;
  ui.caseValue.value = state.caseBaseline.value;
  ui.caseDescription.value = state.caseBaseline.description;
  renderCases();
  updateDirty();
}

function renderCases() {
  const cases = state.collection?.cases || [];
  renderList(ui.caseList, cases, state.selectedCaseId, (c) => c.name, (testCase) => {
    if (confirmDiscard(caseDirty, "case")) fillCaseForm(testCase);
  });
}

function setCollection(collection, etag, { keepCaseForm = false } = {}) {
  state.collection = collection;
  state.collectionEtag = etag;
  state.collectionBaseline = { name: collection.name, description: collection.description };
  ui.collectionName.value = collection.name;
  ui.collectionDescription.value = collection.description;
  ui.collectionMeta.textContent =
    `Saved · revision ${collection.revision} · ${collection.cases.length} case(s)`;
  ui.collectionReload.hidden = false;
  if (keepCaseForm) {
    renderCases();
    updateDirty();
    return;
  }
  const selected = collection.cases.find((c) => c.id === state.selectedCaseId);
  fillCaseForm(selected || null);
}

function clearCollection() {
  state.collection = null;
  state.collectionEtag = null;
  state.collectionBaseline = EMPTY_COLLECTION;
  ui.collectionName.value = "";
  ui.collectionDescription.value = "";
  ui.collectionMeta.textContent = "New collection (not saved yet).";
  ui.collectionReload.hidden = true;
  fillCaseForm(null);
}

// --- loading ---------------------------------------------------------------

async function refreshPrograms() {
  const { body } = await db.listPrograms({ limit: "100" });
  renderList(ui.programList, body.items, state.program?.id, (p) => p.name, openProgramFromList);
}

async function refreshCollections() {
  const { body } = await db.listCollections({ limit: "100" });
  renderList(
    ui.collectionList,
    body.items,
    state.collection?.id,
    (c) => `${c.name} (${c.cases.length})`,
    openCollectionFromList
  );
}

async function loadProgram(id) {
  const { body, etag } = await db.getProgram(id);
  setProgram(body.program, etag);
  await refreshPrograms();
}

async function loadCollection(id) {
  const { body, etag } = await db.getCollection(id);
  setCollection(body.collection, etag);
  await refreshCollections();
}

const openProgramFromList = action(async (program) => {
  if (confirmDiscard(programDirty, "program")) await loadProgram(program.id);
});

const openCollectionFromList = action(async (collection) => {
  if (confirmDiscard(collectionDirty, "collection") && confirmDiscard(caseDirty, "case")) {
    state.selectedCaseId = null;
    await loadCollection(collection.id);
  }
});

// --- programs --------------------------------------------------------------

$("program-new").addEventListener("click", () => {
  if (!confirmDiscard(programDirty, "program")) return;
  showError("");
  clearProgram();
  ui.programName.focus();
});

$("program-save").addEventListener("click", action(async () => {
  const body = programForm();
  const saved = state.program
    ? await db.updateProgram(state.program.id, body, state.programEtag)
    : await db.createProgram(body);
  setProgram(saved.body.program, saved.etag);
  await refreshPrograms();
}, ui.programReload));

ui.programReload.addEventListener("click", action(async () => {
  if (!state.program) return;
  if (programDirty() && !window.confirm("Replace your local edits with the server copy?")) return;
  await loadProgram(state.program.id);
}));

$("program-delete").addEventListener("click", action(async () => {
  if (!state.program || !window.confirm(`Delete program "${state.program.name}"?`)) return;
  await db.deleteProgram(state.program.id, state.programEtag);
  clearProgram();
  await refreshPrograms();
}, ui.programReload));

$("program-reload-list").addEventListener("click", action(refreshPrograms));

for (const el of [ui.programName, ui.programDescription, ui.programSource]) {
  el.addEventListener("input", updateDirty);
}

// --- collections and cases -------------------------------------------------

$("collection-new").addEventListener("click", () => {
  if (!confirmDiscard(collectionDirty, "collection") || !confirmDiscard(caseDirty, "case")) return;
  showError("");
  clearCollection();
  ui.collectionName.focus();
});

$("collection-save").addEventListener("click", action(async () => {
  const body = collectionForm();
  const saved = state.collection
    ? await db.updateCollection(state.collection.id, body, state.collectionEtag)
    : await db.createCollection(body);
  setCollection(saved.body.collection, saved.etag, { keepCaseForm: true });
  await refreshCollections();
}, ui.collectionReload));

ui.collectionReload.addEventListener("click", action(async () => {
  if (!state.collection) return;
  if ((collectionDirty() || caseDirty()) &&
      !window.confirm("Replace your local collection and case edits with the server copy?")) return;
  await loadCollection(state.collection.id);
}));

$("collection-delete").addEventListener("click", action(async () => {
  if (!state.collection) return;
  if (!window.confirm(`Delete collection "${state.collection.name}" and all its cases?`)) return;
  await db.deleteCollection(state.collection.id, state.collectionEtag);
  clearCollection();
  await refreshCollections();
}, ui.collectionReload));

$("collection-reload-list").addEventListener("click", action(refreshCollections));

function caseBody() {
  const form = caseForm();
  return {
    name: form.name,
    source: form.source,
    expected: form.kind === "value"
      ? { kind: "value", value: form.value }
      : { kind: "error", category: form.kind },
    description: form.description,
  };
}

function requireCollection() {
  if (!state.collection) throw new Error("Save or open a collection first.");
}

$("case-add").addEventListener("click", action(async () => {
  requireCollection();
  const saved = await db.addCase(state.collection.id, caseBody(), state.collectionEtag);
  const added = saved.body.collection.cases.at(-1);
  state.selectedCaseId = added?.id || null;
  setCollection(saved.body.collection, saved.etag);
  await refreshCollections();
}, ui.collectionReload));

$("case-update").addEventListener("click", action(async () => {
  requireCollection();
  if (!state.selectedCaseId) throw new Error("Select a case to update.");
  const saved = await db.updateCase(
    state.collection.id, state.selectedCaseId, caseBody(), state.collectionEtag
  );
  setCollection(saved.body.collection, saved.etag);
  await refreshCollections();
}, ui.collectionReload));

$("case-delete").addEventListener("click", action(async () => {
  requireCollection();
  if (!state.selectedCaseId) throw new Error("Select a case to delete.");
  const saved = await db.deleteCase(
    state.collection.id, state.selectedCaseId, state.collectionEtag
  );
  state.selectedCaseId = null;
  setCollection(saved.body.collection, saved.etag);
  await refreshCollections();
}, ui.collectionReload));

$("case-clear").addEventListener("click", () => {
  if (confirmDiscard(caseDirty, "case")) fillCaseForm(null);
});

for (const el of [
  ui.collectionName, ui.collectionDescription,
  ui.caseName, ui.caseSource, ui.caseKind, ui.caseValue, ui.caseDescription,
]) {
  el.addEventListener("input", updateDirty);
}

// --- running against LAMBDA3 -----------------------------------------------

ui.runButton.addEventListener("click", action(async () => {
  requireCollection();
  const collection = state.collection;
  ui.runButton.disabled = true;
  ui.runResults.replaceChildren();
  const unsaved = collectionDirty() || caseDirty() ? " Unsaved form edits are not included." : "";
  ui.runSummary.hidden = false;
  ui.runSummary.className = "summary";
  ui.runSummary.textContent =
    `Running ${collection.cases.length} saved case(s) from revision ${collection.revision}…${unsaved}`;
  try {
    const run = await runCollection(ui.lambdaUrl.value.trim(), collection, (result) => {
      const li = document.createElement("li");
      li.className = result.passed ? "pass" : "fail";
      li.dataset.caseId = result.caseId;
      li.title = `case ${result.caseId}\n${result.snapshot.source}`;
      li.textContent = `${result.passed ? "PASS" : "FAIL"} ${result.name}: ${result.detail}`;
      ui.runResults.appendChild(li);
    });
    const total = run.results.length;
    ui.runSummary.className = `summary ${run.failed === 0 ? "pass" : "fail"}`;
    ui.runSummary.textContent =
      `${run.passed} of ${total} passed, ${run.failed} failed (collection "${collection.name}", revision ${run.revision}).${unsaved}`;
  } finally {
    ui.runButton.disabled = false;
  }
}));

// --- start -----------------------------------------------------------------

clearProgram();
clearCollection();

$("sign-out").addEventListener("click", action(async () => {
  await auth.logout();
  location.href = "/signin";
}));

// Inline re-authentication: the form fields and in-memory state are untouched,
// so unsaved program, collection, and case edits survive the sign-in.
const reauthError = $("reauth-error");
ui.signinPrompt.addEventListener("submit", async (event) => {
  event.preventDefault();
  reauthError.hidden = true;
  const password = $("reauth-password");
  try {
    const result = await auth.login($("reauth-username").value, password.value);
    password.value = "";
    ui.signinPrompt.hidden = true;
    ui.whoami.textContent = `Signed in as ${result.user.username}`;
    showError("");
    await Promise.all([refreshPrograms(), refreshCollections()]);
    updateDirty();
  } catch (error) {
    reauthError.hidden = false;
    reauthError.textContent = describe(error);
  }
});

(async () => {
  try {
    const response = await fetch("/api/v1/client-config", { credentials: "same-origin" });
    if (response.ok) {
      const config = await response.json();
      if (config.lambda_rpc_url) ui.lambdaUrl.value = config.lambda_rpc_url;
    }
  } catch {
    // Keep the HTML default when the hint endpoint is unavailable.
  }
  try {
    const me = await auth.me();
    ui.whoami.textContent = `Signed in as ${me.user.username}`;
    await auth.getCsrfToken();
    await Promise.all([refreshPrograms(), refreshCollections()]);
  } catch (error) {
    ui.whoami.textContent = "Not signed in";
    ui.signinPrompt.hidden = false;
    report(error);
  }
})();
