const { test } = require("node:test");
const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const { PipeClient, validateCommand, createUnityPreview } = require("./unity-preview.cjs");

class FakeSocket extends EventEmitter {
  write(value) { this.written = value; }
  destroy() { this.destroyed = true; this.emit("close"); }
}
test("pipe response survives a fragmented binary header and multi-byte JSON", async () => {
  const socket = new FakeSocket();
  const client = new PipeClient(socket);
  const response = client.request({ action: "frame" });
  const body = Buffer.from(JSON.stringify({ ok: true, error: "物品", image: "abc" }));
  const bytes = Buffer.alloc(body.length + 4);
  bytes.writeInt32LE(body.length); body.copy(bytes, 4);
  for (const part of [bytes.subarray(0, 2), bytes.subarray(2, 7), bytes.subarray(7)]) socket.emit("data", part);
  assert.equal((await response).error, "物品");
  client.close();
});
test("oversize responses fail and release an outstanding request", async () => {
  const socket = new FakeSocket();
  const client = new PipeClient(socket);
  const response = client.request({ action: "frame" });
  const bytes = Buffer.alloc(4); bytes.writeInt32LE(100 * 1024 * 1024);
  socket.emit("data", bytes);
  await assert.rejects(response, /无效/);
  assert.ok(socket.destroyed);
});
test("renderer cannot send file paths or unbounded render dimensions", () => {
  assert.throws(() => validateCommand({ action: "load", path: "C:/anything" }));
  assert.throws(() => validateCommand({ action: "frame", width: Infinity }));
  const command = validateCommand({ action: "frame", width: 100000, height: -1, path: "untrusted" });
  assert.equal(command.width, 1280); assert.equal(command.height, 64);
  assert.equal(command.path, undefined);
  assert.equal(validateCommand({ action: "background", waitForReady: true }).waitForReady, true);
  assert.equal(validateCommand({ action: "background", background: "#A1B2C3" }).background, "#a1b2c3");
  assert.equal(validateCommand({ action: "background", background: "#zzzzzz" }).background, "black");
  assert.equal(validateCommand({ action: "orbit", waitForReady: true }).waitForReady, undefined);
  assert.equal(validateCommand({ action: "frame", requestPath: "C:/anything" }).requestPath, undefined);
});
test("item previews cannot switch away from original materials", () => {
  assert.throws(() => validateCommand({ action: "fallback", enabled: true }), /无效预览操作/);
  assert.equal(validateCommand({ action: "frame", enabled: true }).enabled, undefined);
});
test("close before open cancels a renderer view without starting a process", async () => {
  const manager = createUnityPreview({ getPlayer: () => { throw Error("must not run"); } });
  const id = "12345678-1234-1234-1234-123456789abc";
  await manager.close(7, id);
  await assert.rejects(manager.open(7, id, 42), /关闭/);
  await manager.stopAll(true);
});
