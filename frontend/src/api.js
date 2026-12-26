// Thin client for both services. Paths go through the nginx prefixes /api/control and /api/data.
const CONTROL = "/api/control";
const DATA = "/api/data";

async function call(base, path, { method = "GET", token, body } = {}) {
  const headers = { Accept: "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  try {
    const response = await fetch(`${base}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const text = await response.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch { data = text; }
    return { ok: response.ok, status: response.status, data };
  } catch (error) {
    return { ok: false, status: 0, data: { detail: "service unreachable", code: "NETWORK" } };
  }
}

export const control = {
  principals: () => call(CONTROL, "/v1/principals"),
  login: (principal_id) => call(CONTROL, "/v1/auth/login", { method: "POST", body: { principal_id } }),
  entities: (token, type) => call(CONTROL, `/v1/entities${type ? `?entity_type=${type}` : ""}`, { token }),
  facts: (token, params) => call(CONTROL, `/v1/facts?${new URLSearchParams(params)}`, { token }),
  fact: (token, id) => call(CONTROL, `/v1/facts/${id}`, { token }),
  history: (token, id) => call(CONTROL, `/v1/facts/${id}/history`, { token }),
  assert: (token, body) => call(CONTROL, "/v1/facts", { method: "POST", token, body }),
  correct: (token, id, body) => call(CONTROL, `/v1/facts/${id}/correct`, { method: "POST", token, body }),
  retract: (token, id, body) => call(CONTROL, `/v1/facts/${id}/retract`, { method: "POST", token, body }),
  conflicts: (token, member, known) => call(CONTROL, `/v1/conflicts?${new URLSearchParams({ member_id: member, ...(known ? { known_as_of: known } : {}) })}`, { token }),
  resolve: (token, body) => call(CONTROL, "/v1/conflicts/resolve", { method: "POST", token, body }),
  createEntity: (token, body) => call(CONTROL, "/v1/entities", { method: "POST", token, body }),
  erase: (token, member, reason) => call(CONTROL, `/v1/members/${member}/erase`, { method: "POST", token, body: { reason } }),
  erasures: (token) => call(CONTROL, "/v1/erasure-requests", { token }),
  audit: (token) => call(CONTROL, "/v1/audit/events?limit=100", { token }),
  events: (token) => call(CONTROL, "/v1/fact-events?limit=100", { token }),
  openapi: () => call(CONTROL, "/openapi.json"),
  health: () => call(CONTROL, "/health"),
};

export const data = {
  ask: (token, body) => call(DATA, "/v1/temporal-query", { method: "POST", token, body }),
  neighbourhood: (token, member, valid, known) => call(DATA, `/v1/members/${member}/neighbourhood?${new URLSearchParams({ valid_at: valid, ...(known ? { known_as_of: known } : {}) })}`, { token }),
  documents: (token) => call(DATA, "/v1/documents", { token }),
  ingest: (token) => call(DATA, "/v1/ingest", { method: "POST", token }),
  status: () => call(DATA, "/v1/status"),
  openapi: () => call(DATA, "/openapi.json"),
  health: () => call(DATA, "/health"),
};
