const { spawn, execFile } = require("node:child_process");
const { promisify } = require("node:util");
const fs = require("node:fs");
const path = require("node:path");
const net = require("node:net");
const http = require("node:http");
const assert = require("node:assert/strict");

async function main() {
  const root = path.resolve(__dirname, "..");
  fs.mkdirSync(path.join(root, ".test-tmp"), { recursive: true });
  const runtime = fs.mkdtempSync(path.join(root, ".test-tmp", "update-backend-"));
  const server = net.createServer();
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  const port = server.address().port;
  await new Promise(resolve => server.close(resolve));
  const executable = path.join(root, "release/win-unpacked/resources/backend/star_manager_backend.exe");
  const child = spawn(executable, [], { windowsHide: true, env: {
    ...process.env, STAR_MANAGER_RUNTIME_DIR: runtime, STAR_MANAGER_BACKEND_PORT: String(port), STAR_MANAGER_PARENT_PID: String(process.pid)
  }, stdio: ["ignore", "pipe", "pipe"] });
  let output = "";
  child.stdout.on("data", data => { output += data; });
  child.stderr.on("data", data => { output += data; });
  const request = async (route, method = "GET", body = {}) => {
    const response = await fetch(`http://127.0.0.1:${port}${route}`, {
      method, body: method === "POST" ? JSON.stringify(body) : undefined,
      headers: { "Content-Type": "application/json" }, signal: AbortSignal.timeout(3000)
    });
    return { status: response.status, data: await response.json() };
  };
  try {
    let ready = false;
    for (let attempt = 0; attempt < 100; attempt++) {
      if (child.exitCode !== null) throw new Error(`Backend exited: ${child.exitCode}\n${output}`);
      try { ready = (await request("/health")).data.ok === true; } catch {}
      if (ready) break;
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    assert.ok(ready, output);
    assert.match((await request("/health")).data.backend_revision, /auto-update-v1$/);
    // Keep one real HTTP mutation in progress while attempting preparation.
    let finishRequest;
    const held = new Promise((resolve, reject) => {
      const pending = http.request({ hostname: "127.0.0.1", port, path: "/test-unknown", method: "POST", headers: { "Content-Length": 2 } }, response => {
        response.resume(); response.on("end", resolve);
      });
      pending.on("error", reject);
      pending.write("{");
      finishRequest = () => pending.end("}");
    });
    await new Promise(resolve => setTimeout(resolve, 150));
    assert.equal((await request("/app/prepare-update", "POST")).data.ok, false);
    finishRequest(); await held;
    assert.equal((await request("/app/prepare-update", "POST")).data.ok, true);
    assert.equal((await request("/health")).status, 503);
    assert.equal((await request("/tasks", "POST", { task_type: "build_mod_database" })).status, 503);
    assert.equal((await request("/app/cancel-update", "POST")).data.ok, true);
    assert.equal((await request("/health")).data.ok, true);
    console.log(JSON.stringify({ ok: true, checks: ["frozen backend health/revision", "active HTTP blocks update", "maintenance rejects new reads/writes", "cancel restores service"], runtime }));
  } finally {
    if (child.exitCode === null) await promisify(execFile)("taskkill.exe", ["/PID", String(child.pid), "/T", "/F"], { windowsHide: true }).catch(() => {});
    fs.writeFileSync(path.join(runtime, "backend-smoke.log"), output);
  }
}
main().catch(error => { console.error(error.stack); process.exitCode = 1; });
