const test = require("node:test");
const assert = require("node:assert/strict");

const { fetchBackendRequest, createItemRequestRegistry } = require("./backend-request.cjs");

test("retries a failed GET request", async () => {
  let calls = 0;
  const result = await fetchBackendRequest("http://127.0.0.1:8765/trash", { method: "GET" }, {
    fetchImpl: async () => {
      calls += 1;
      if (calls === 1) throw new Error("temporary network failure");
      return { json: async () => ({ ok: true }) };
    },
    sleepImpl: async () => {}
  });

  assert.equal(calls, 2);
  assert.deepEqual(result, { ok: true });
});

test("does not retry a failed restore mutation", async () => {
  let calls = 0;
  const result = await fetchBackendRequest("http://127.0.0.1:8765/trash/mods/entry/restore", { method: "POST" }, {
    fetchImpl: async () => {
      calls += 1;
      throw new Error("response connection closed");
    }
  });

  assert.equal(calls, 1);
  assert.equal(result.ok, false);
  assert.match(result.error, /response connection closed/);
});

test("aborting an item fetch stops retries and its retry delay", async () => {
  const controller = new AbortController();
  let calls = 0;
  const result = await fetchBackendRequest("http://localhost/mods/items", { signal: controller.signal }, {
    fetchImpl: async () => { calls++; throw new Error("offline"); },
    sleepImpl: async (_ms, signal) => { assert.equal(signal, controller.signal); controller.abort(); }
  });
  assert.equal(calls, 1);
  assert.deepEqual(result, { ok: false, cancelled: true });
});

test("aborting while decoding JSON is returned as cancellation", async () => {
  const controller = new AbortController();
  const result = await fetchBackendRequest("http://localhost/mods/items", { signal: controller.signal }, {
    fetchImpl: async () => ({ json: async () => { controller.abort(); throw new DOMException("Aborted", "AbortError"); } })
  });
  assert.deepEqual(result, { ok: false, cancelled: true });
});

test("item cancellation is scoped to its renderer and removed after settlement", async () => {
  const signals = [];
  const registry = createItemRequestRegistry((_route, options) => new Promise(resolve => {
    signals.push(options.signal);
    options.signal.addEventListener("abort", () => resolve({ ok: false, cancelled: true }), { once: true });
  }));
  const first = registry.run(1, "/mods/items?offset=0", { requestId: "same-id" });
  const second = registry.run(2, "/mods/items?offset=0", { requestId: "same-id" });
  assert.equal(registry.cancel(3, "same-id"), false);
  registry.cancel(1, "same-id");
  assert.equal(signals[0].aborted, true);
  assert.equal(signals[1].aborted, false);
  await first;
  assert.equal(registry.cancel(1, "same-id"), false);
  registry.clear(2);
  await second;
});

test("registry never registers mutations or other routes for cancellation", async () => {
  const registry = createItemRequestRegistry(async (_route, options) => ({ ok: !options.signal }));
  assert.equal((await registry.run(1, "/tasks", { requestId: "task", method: "POST" })).ok, true);
  assert.equal(registry.cancel(1, "task"), false);
  assert.equal((await registry.run(1, "/mods/items/1/delete", { requestId: "delete", method: "POST" })).ok, true);
  assert.equal(registry.cancel(1, "delete"), false);
});

test("item cancellation closes a real HTTP connection before the response", async () => {
  const http = require("node:http");
  let received;
  const ready = new Promise(resolve => { received = resolve; });
  let closed;
  const disconnected = new Promise(resolve => { closed = resolve; });
  const server = http.createServer((req, res) => {
    req.socket.once("close", closed);
    received();
  });
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  try {
    const registry = createItemRequestRegistry((route, options) => fetchBackendRequest(`http://127.0.0.1:${server.address().port}${route}`, options));
    const request = registry.run(1, "/mods/items?offset=10000", { requestId: "obsolete" });
    await ready;
    registry.cancel(1, "obsolete");
    assert.deepEqual(await request, { ok: false, cancelled: true });
    await Promise.race([disconnected, new Promise((_resolve, reject) => { const timer=setTimeout(() => reject(new Error("HTTP connection stayed open")), 2000); timer.unref(); })]);
  } finally { server.closeAllConnections(); await new Promise(resolve => server.close(resolve)); }
});
