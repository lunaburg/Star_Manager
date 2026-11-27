const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { PassThrough } = require("node:stream");
const { once } = require("node:events");
const test = require("node:test");
const { createRuntimeLog } = require("./runtime-log.cjs");

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "star-manager-log-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  return path.join(root, "runtime");
}

test("each launch replaces the previous log and preserves other runtime files", t => {
  const runtime = fixture(t);
  const first = createRuntimeLog(runtime);
  first.write("old session");
  fs.writeFileSync(path.join(runtime, "star_manager.sqlite"), "keep database");
  const second = createRuntimeLog(runtime);
  second.write("新会话", "renderer", "info");
  second.write("task completed", "renderer", "info");
  const content = fs.readFileSync(second.file, "utf8");
  assert.doesNotMatch(content, /old session/);
  assert.match(content, /^\[\d{4}-\d{2}-\d{2}T[^\]]+Z\] \[renderer\/info\] 新会话\n/);
  assert.match(content, /task completed\n$/);
  assert.equal(fs.readFileSync(path.join(runtime, "star_manager.sqlite"), "utf8"), "keep database");
  assert.deepEqual(fs.readdirSync(runtime).sort(), ["star-manager.log", "star_manager.sqlite"]);
});

test("main console messages retain formatting, stacks and terminal output", t => {
  const logger = createRuntimeLog(fixture(t));
  const calls = [];
  const original = (...args) => calls.push(args);
  const target = Object.fromEntries(["log", "info", "warn", "error", "debug"].map(level => [level, original]));
  const restore = logger.captureConsole(target);
  target.log("progress %d%%", 42);
  target.warn("第一行\r\n第二行");
  target.error(new Error("test failure"));
  restore();
  assert.equal(target.log, original);
  assert.equal(calls.length, 3);
  const content = fs.readFileSync(logger.file, "utf8");
  assert.match(content, /\[main\/log\] progress 42%/);
  assert.match(content, /\[main\/warn\] 第一行\n[^\n]+\[main\/warn\] 第二行/);
  assert.match(content, /\[main\/error\] Error: test failure\n[^\n]+\[main\/error\].*at /);
});

test("backend output preserves split UTF-8 characters and flushes trailing text once", async t => {
  const logger = createRuntimeLog(fixture(t));
  const stdout = new PassThrough();
  const stderr = new PassThrough();
  logger.captureStream(stdout, "info");
  logger.captureStream(stderr, "stderr");
  const text = Buffer.from("后端就绪\r\n没有换行");
  stdout.write(text.subarray(0, 2));
  stdout.write(text.subarray(2, 8));
  stdout.end(text.subarray(8));
  stderr.end("backend error\n");
  await Promise.all([once(stdout, "close"), once(stderr, "close")]);
  const content = fs.readFileSync(logger.file, "utf8");
  assert.match(content, /\[backend\/info\] 后端就绪\n/);
  assert.equal(content.match(/没有换行/g).length, 1);
  assert.match(content, /\[backend\/stderr\] backend error\n/);
  assert.doesNotMatch(content, /�/);
});
