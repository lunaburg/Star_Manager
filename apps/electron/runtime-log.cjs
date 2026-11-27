const fs = require("node:fs");
const path = require("node:path");
const { format } = require("node:util");

function createRuntimeLog(runtime) {
  fs.mkdirSync(runtime, { recursive: true });
  const file = path.join(runtime, "star-manager.log");
  // Only the primary Electron instance calls this, once per application launch.
  fs.writeFileSync(file, "", "utf8");
  let reportedWriteFailure = false;

  function write(message, source = "main", level = "info") {
    const prefix = `[${new Date().toISOString()}] [${source}/${level}] `;
    const lines = String(message).replace(/\r\n?/g, "\n").replace(/\n$/, "").split("\n");
    try {
      // Keep records on disk immediately, including shutdown/crash diagnostics.
      fs.appendFileSync(file, lines.map(line => prefix + line + "\n").join(""), "utf8");
    } catch (error) {
      if (!reportedWriteFailure) {
        reportedWriteFailure = true;
        process.stderr.write(`[runtime log] write failed: ${error.message}\n`);
      }
    }
  }

  function captureConsole(target = console) {
    const originals = new Map();
    for (const level of ["log", "info", "warn", "error", "debug"]) {
      const original = target[level];
      originals.set(level, original);
      target[level] = (...args) => {
        write(format(...args), "main", level);
        original.apply(target, args);
      };
    }
    return () => {
      for (const [level, original] of originals) target[level] = original;
    };
  }

  function captureStream(stream, level) {
    if (!stream) return;
    stream.setEncoding("utf8");
    let pending = "";
    stream.on("data", chunk => {
      pending += chunk;
      const lines = pending.split("\n");
      pending = lines.pop();
      for (const line of lines) write(line.replace(/\r$/, ""), "backend", level);
      if (pending.length >= 65536) {
        write(pending, "backend", level);
        pending = "";
      }
    });
    const flush = () => {
      if (pending) write(pending, "backend", level);
      pending = "";
    };
    stream.once("end", flush);
    stream.once("close", flush);
    stream.once("error", error => write(error.stack || error.message, "backend", "error"));
  }

  return { file, write, captureConsole, captureStream };
}

module.exports = { createRuntimeLog };
