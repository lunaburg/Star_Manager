const RETRYABLE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);
const MAX_RETRY_ATTEMPTS = 20;

function sleep(milliseconds, signal) {
  return new Promise((resolve) => {
    const finish = () => { clearTimeout(timer); signal?.removeEventListener("abort", finish); resolve(); };
    const timer = setTimeout(finish, milliseconds);
    signal?.addEventListener("abort", finish, { once: true });
    if (signal?.aborted) finish();
  });
}

const cancelledResult = () => ({ ok: false, cancelled: true });

async function fetchBackendRequest(url, options = {}, dependencies = {}) {
  const method = String(options.method || "GET").toUpperCase();
  const fetchImpl = dependencies.fetchImpl || globalThis.fetch;
  const sleepImpl = dependencies.sleepImpl || sleep;
  const attempts = RETRYABLE_METHODS.has(method) ? MAX_RETRY_ATTEMPTS : 1;
  let lastError;

  for (let attempt = 0; attempt < attempts; attempt += 1) {
    if (options.signal?.aborted) return cancelledResult();
    try {
      const response = await fetchImpl(url, options);
      return await response.json();
    } catch (error) {
      if (options.signal?.aborted || error.name === "AbortError") return cancelledResult();
      lastError = error;
      if (attempt + 1 < attempts) await sleepImpl(250, options.signal);
    }
  }

  return {
    ok: false,
    error: `Python backend unavailable: ${lastError ? lastError.message : "unknown error"}`
  };
}

// Only opt-in item-list GET requests can be aborted. IDs are scoped to the
// renderer, so one window cannot cancel another window's work or a mutation.
function createItemRequestRegistry(request) {
  const owners = new Map();
  return {
    async run(owner, route, options = {}) {
      const id = options.requestId;
      if (typeof id !== "string" || !id || id.length > 128
          || String(options.method || "GET").toUpperCase() !== "GET"
          || !/^\/mods\/items(?:\?|$)/.test(route)) return request(route, options);
      let requests = owners.get(owner);
      if (!requests) owners.set(owner, requests = new Map());
      requests.get(id)?.abort();
      const controller = new AbortController();
      requests.set(id, controller);
      try {
        return await request(route, { ...options, signal: controller.signal });
      } finally {
        if (requests.get(id) === controller) requests.delete(id);
        if (!requests.size && owners.get(owner) === requests) owners.delete(owner);
      }
    },
    cancel(owner, id) {
      const controller = owners.get(owner)?.get(id);
      controller?.abort();
      return Boolean(controller);
    },
    clear(owner) {
      const requests = owners.get(owner);
      owners.delete(owner);
      for (const controller of requests?.values() || []) controller.abort();
    }
  };
}

module.exports = { fetchBackendRequest, createItemRequestRegistry };
