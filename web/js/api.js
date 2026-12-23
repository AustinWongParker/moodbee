// Talk to the moodbee API. Every page uses this instead of calling fetch directly.
//
//   import { api, ApiError } from "/js/api.js";
//   const { user } = await api.get("/me");
//   await api.post("/entries", { date, slot, mood });
//
// It sends the CSRF token on every change, and throws ApiError(status, message) on failure.
// API_BASE is "" on the website; the phone app build can point it at https://www.moodbee.org.

export const API_BASE = "";

export class ApiError extends Error {
  constructor(status, message, data) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

function csrfToken() {
  const row = document.cookie.split("; ").find((c) => c.startsWith("mb_csrf="));
  return row ? decodeURIComponent(row.slice("mb_csrf=".length)) : "";
}

async function request(method, path, body) {
  const headers = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET") headers["X-CSRF-Token"] = csrfToken();

  let response;
  try {
    response = await fetch(`${API_BASE}/api${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: "same-origin",
    });
  } catch {
    throw new ApiError(0, "Can't reach moodbee. Check your connection and try again.");
  }

  let data = null;
  try {
    data = await response.json();
  } catch {
    /* empty or non-JSON body */
  }
  if (!response.ok) {
    throw new ApiError(response.status, data?.error || `Something went wrong (${response.status}).`, data);
  }
  return data;
}

export const api = {
  get: (path) => request("GET", path),
  post: (path, body = {}) => request("POST", path, body),
  patch: (path, body = {}) => request("PATCH", path, body),
  put: (path, body = {}) => request("PUT", path, body),
  delete: (path, body) => request("DELETE", path, body),
};
