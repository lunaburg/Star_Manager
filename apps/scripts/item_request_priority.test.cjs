const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { test } = require("node:test");
const source = fs.readFileSync(path.join(__dirname, "../src/App.vue"), "utf8");
const from = source.indexOf("function itemPageOffset(");
const to = source.indexOf("function waitForAnimationFrame(", from);
assert.ok(from > 0 && to > from);

function harness() {
  const calls = [], cancelled = [], timers = new Map(), errors = [];
  const state = vm.createContext({
    itemRowsRequestSeq: 1, itemPrefetchEpoch: 0, itemPrefetchTimer: null, itemRequestSerial: 0,
    itemRequestSession: "test", itemViewportPages: null, itemResetPromise: {},
    itemLoadedPages: new Set(), itemPageRequests: new Map(),
    itemDatabase: { exists: true, total: 1000, limit: 100, loadedCount: 0, offset: 0, error: "" },
    itemRows: { value: Array(1000).fill(null) },
    activeView: { value: "mods" }, libraryMode: { value: "items" },
    buildItemRowsQuery: ({offset}) => new URLSearchParams({offset}),
    mapModItemRow: row => row, log: message => errors.push(message),
    window: {
      setTimeout: (fn, ms) => { const id = Symbol(); timers.set(id, {fn, ms}); return id; },
      clearTimeout: id => timers.delete(id),
      desktopApi: {
        backendRequest: (url, options) => new Promise(resolve => { calls.push({offset: Number(new URL(url, "http://mock").searchParams.get("offset")), id: options.requestId, resolve}); }),
        cancelBackendRequest: id => cancelled.push(id)
      }
    }
  });
  vm.runInContext(source.slice(from, to), state);
  const finish = call => call.resolve({ ok: true, data: { exists: true, total: null, rows: Array.from({length:100}, (_, i) => ({id:call.offset+i+1})) } });
  return {state, calls, cancelled, timers, errors, finish};
}

test("a distant viewport cancels old reads immediately and ignores late results", async () => {
  const h = harness();
  const old = h.state.ensureItemRowsRange(200, 230);
  const current = h.state.ensureItemRowsRange(800, 830);
  assert.deepEqual(h.calls.map(call => call.offset), [200, 800]);
  assert.deepEqual(h.cancelled, [h.calls[0].id]);
  h.finish(h.calls[0]); await old;
  assert.equal(h.state.itemRows.value[200], null);
  h.finish(h.calls[1]); await current;
  assert.equal(h.state.itemRows.value[800].id, 801);
  assert.deepEqual(h.errors, []);
});

test("nearby page reads are reused without cancellation or duplicate requests", async () => {
  const h = harness();
  const first = h.state.ensureItemRowsRange(200, 230);
  const second = h.state.ensureItemRowsRange(250, 350);
  assert.deepEqual(h.calls.map(call => call.offset), [200, 300]);
  assert.deepEqual(h.cancelled, []);
  h.calls.forEach(h.finish); await Promise.all([first, second]);
});

test("stale completions cannot schedule prefetch while the current viewport is pending", async () => {
  const h = harness();
  const old = h.state.ensureItemRowsRange(200, 230);
  const current = h.state.ensureItemRowsRange(800, 830);
  h.finish(h.calls[0]); await old;
  assert.equal(h.timers.size, 0);
  h.finish(h.calls[1]); await current;
  assert.equal(h.timers.size, 1);
});

test("scrolling within a loaded page still cancels distant background work", async () => {
  const h = harness();
  const initial = h.state.ensureItemRowsRange(500, 530);
  h.finish(h.calls[0]); await initial;
  const background = h.state.loadItemPage(0, {showError:false});
  await h.state.ensureItemRowsRange(520, 550);
  assert.deepEqual(h.cancelled, [h.calls[1].id]);
  assert.equal(h.calls.length, 2);
  h.finish(h.calls[1]); await background;
  assert.equal(h.state.itemRows.value[0], null);
  assert.equal(h.state.itemRows.value[500].id, 501);
});

test("leaving the view clears requests/timers; cancelled pages can be requested again", async () => {
  const h = harness();
  const old = h.state.ensureItemRowsRange(200, 230);
  h.state.cancelAllItemPageRequests();
  assert.equal(h.state.itemPageRequests.size, 0);
  assert.equal(h.timers.size, 0);
  assert.equal(h.state.itemResetPromise, null);
  assert.equal(h.state.itemDatabase.loading, false);
  const current = h.state.ensureItemRowsRange(200, 230);
  assert.equal(h.calls.length, 2);
  h.finish(h.calls[0]); await old;
  assert.equal(h.state.itemRows.value[200], null);
  assert.equal(h.state.itemPageRequests.size, 1);
  h.finish(h.calls[1]); await current;
  assert.equal(h.state.itemRows.value[200].id, 201);
});

test("prefetch waits for foreground and starts next to the viewport on idle", async () => {
  const h = harness();
  const foreground = h.state.ensureItemRowsRange(500, 530);
  await h.state.prefetchRemainingItemPages();
  assert.deepEqual(h.calls.map(call => call.offset), [500]);
  h.finish(h.calls[0]); await foreground;
  const timer = [...h.timers.values()].find(timer => timer.ms === 500);
  assert.ok(timer); timer.fn();
  assert.deepEqual(h.calls.map(call => call.offset), [500, 600]);
  h.state.cancelAllItemPageRequests(); h.finish(h.calls[1]);
});

test("background failures stop instead of retrying the same page forever", async () => {
  const h = harness();
  const pending = h.state.prefetchRemainingItemPages();
  h.calls[0].resolve({ok:false,error:"unavailable"});
  await pending;
  assert.equal(h.calls.length, 1);
  assert.equal(h.state.itemDatabase.prefetching, false);
  assert.equal(h.state.itemDatabase.error, "");
});

test("late range events and explicit loads cannot start reads after leaving", async () => {
  const h = harness();
  h.state.activeView.value = "overview";
  await h.state.ensureItemRowsRange(200, 230);
  await h.state.loadItemPage(200);
  assert.equal(h.calls.length, 0);
  assert.equal(h.timers.size, 0);
});

test("idle prefetch resumes after a retained adjacent request settles", async () => {
  const h = harness();
  const initial = h.state.ensureItemRowsRange(500, 530);
  h.finish(h.calls[0]); await initial;
  const adjacent = h.state.loadItemPage(600, {showError:false});
  await h.state.ensureItemRowsRange(520, 550);
  const timer = [...h.timers.values()].find(timer => timer.ms === 500);
  timer.fn();
  assert.equal(h.calls.length, 2);
  assert.equal(h.cancelled.length, 0);
  h.finish(h.calls[1]); await adjacent;
  const next = [...h.timers.values()].find(timer => timer.ms === 500);
  assert.ok(next); next.fn();
  assert.equal(h.calls.length, 3);
  h.state.cancelAllItemPageRequests(); h.finish(h.calls[2]);
});
