/** Authentication + CSRF adapter. Session cookie is HttpOnly; JS never reads it. */

const API = "/api/v1";

async function parse(response) {
  const text = await response.text();
  let body = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      const err = new Error(`non-JSON response (${response.status})`);
      err.code = "transport_error";
      err.status = response.status;
      throw err;
    }
  }
  if (!response.ok) {
    const err = new Error(body?.error?.message || `HTTP ${response.status}`);
    err.code = body?.error?.code || "http_error";
    err.status = response.status;
    err.body = body;
    err.retryAfter = body?.error?.retry_after;
    throw err;
  }
  return body;
}

/** Post-sign-in redirect target: same-origin paths only, else /studio. */
export function safeNextPath(value, origin) {
  const fallback = "/studio";
  if (!value || !value.startsWith("/") || value.startsWith("//") || value.includes("\\")) {
    return fallback;
  }
  const url = new URL(value, origin);
  return url.origin === origin ? url.pathname + url.search + url.hash : fallback;
}

export function createAuthAdapter() {
  let csrfToken = null;

  async function ensureCsrf() {
    if (csrfToken) return csrfToken;
    const response = await fetch(`${API}/auth/csrf`, {
      method: "GET",
      credentials: "same-origin",
    });
    const body = await parse(response);
    csrfToken = body.csrf_token;
    return csrfToken;
  }

  async function post(path, body) {
    const token = await ensureCsrf();
    const response = await fetch(`${API}${path}`, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": token,
      },
      body: JSON.stringify(body),
    });
    const result = await parse(response);
    if (result?.csrf_token) csrfToken = result.csrf_token;
    return result;
  }

  return {
    getCsrfToken: async () => ensureCsrf(),
    setCsrfToken: (token) => {
      csrfToken = token;
    },
    clearCsrf: () => {
      csrfToken = null;
    },
    // Register/login need an anonymous token; a cached one may be bound to an
    // expired session, so always fetch a fresh one first.
    register: (username, password) => {
      csrfToken = null;
      return post("/auth/register", { username, password });
    },
    login: (username, password) => {
      csrfToken = null;
      return post("/auth/login", { username, password });
    },
    logout: async () => {
      const token = await ensureCsrf();
      const response = await fetch(`${API}/auth/logout`, {
        method: "POST",
        credentials: "same-origin",
        headers: { "X-CSRF-Token": token },
      });
      await parse(response);
      csrfToken = null;
    },
    me: async () => {
      const response = await fetch(`${API}/auth/me`, { credentials: "same-origin" });
      return parse(response);
    },
    changePassword: async (current_password, new_password) => {
      const token = await ensureCsrf();
      const response = await fetch(`${API}/auth/password`, {
        method: "PUT",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": token,
        },
        body: JSON.stringify({ current_password, new_password }),
      });
      const result = await parse(response);
      if (result?.csrf_token) csrfToken = result.csrf_token;
      return result;
    },
  };
}
