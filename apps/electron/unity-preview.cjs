const fs = require("node:fs");
const path = require("node:path");
const net = require("node:net");
const crypto = require("node:crypto");
const { spawn } = require("node:child_process");
const { terminateProcessTree } = require("./backend-process.cjs");

const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function connectPipe(pipe, timeout = 45000, canceled = () => false, startupRetryMs = 120) {
  const started = Date.now();
  const deadline = started + timeout;
  return (async () => {
    while (Date.now() < deadline && !canceled()) {
      const socket = await new Promise((resolve) => {
        const candidate = net.createConnection(pipe);
        candidate.once("connect", () => { candidate.removeAllListeners("error"); resolve(candidate); });
        candidate.once("error", () => { candidate.destroy(); resolve(null); });
      });
      if (socket) return socket;
      await delay(Date.now() - started < 2000 ? startupRetryMs : 120);
    }
    throw new Error(canceled() ? "预览已关闭" : "Unity 启动超时，请查看 Player.log");
  })();
}

class PipeClient {
  constructor(socket) {
    this.socket = socket;
    this.buffer = Buffer.alloc(0);
    this.pending = null;
    socket.on("data", (data) => this.receive(data));
    socket.on("error", (error) => this.fail(error));
    socket.on("close", () => { this.closed = true; this.fail(new Error("Unity 预览进程已断开")); });
  }
  fail(error) {
    if (!this.pending) return;
    clearTimeout(this.pending.timer);
    this.pending.reject(error);
    this.pending = null;
  }
  receive(data) {
    this.buffer = Buffer.concat([this.buffer, data]);
    if (this.buffer.length < 4) return;
    const length = this.buffer.readInt32LE(0);
    if (length < 2 || length > 12 * 1024 * 1024) {
      this.fail(new Error("无效的 Unity 画面响应"));
      this.socket.destroy();
      return;
    }
    if (this.buffer.length < length + 4) return;
    const pending = this.pending;
    this.pending = null;
    clearTimeout(pending?.timer);
    try { pending?.resolve(JSON.parse(this.buffer.subarray(4, length + 4).toString("utf8"))); }
    catch (error) { pending?.reject(error); }
    this.buffer = this.buffer.subarray(length + 4);
  }
  request(command) {
    if (this.closed || this.socket.destroyed) return Promise.reject(new Error("Unity 预览已关闭"));
    if (this.pending) return Promise.reject(new Error("Unity 预览请求尚未完成"));
    return new Promise((resolve, reject) => {
      this.pending = { resolve, reject, timer: setTimeout(() => {
        this.fail(new Error("Unity 渲染超时，请重新加载"));
        this.socket.destroy();
      }, 30000) };
      this.socket.write(JSON.stringify(command) + "\n");
    });
  }
  close() { this.socket.destroy(); }
}

function validateCommand(input = {}) {
  const actions = ["frame", "capture", "status", "orbit", "pan", "zoom", "reset", "inside", "background", "mannequin", "lighting", "pose"];
  if (!actions.includes(input.action)) throw new Error("无效预览操作");
  const backgroundValue = typeof input.background === "string" ? input.background.trim() : "";
  const customBackground = /^#[0-9a-f]{6}$/i.test(backgroundValue) ? backgroundValue.toLowerCase() : "";
  const result = { action: input.action, background: customBackground || (["white", "black", "tone"].includes(backgroundValue) ? backgroundValue : "black") };
  if (input.action === "mannequin") result.enabled = input.enabled === true;
  if (input.action === "pose") {
    result.poseTpose = input.poseTpose === true;
    result.poseDefault = input.poseDefault === true;
    for (const [key, limit] of [["poseBundlePath", 4096], ["poseAssetName", 256], ["poseClip", 256]]) {
      result[key] = typeof input[key] === "string" ? input[key].slice(0, limit) : "";
    }
    if (!result.poseTpose && !result.poseDefault && (!result.poseBundlePath || !result.poseAssetName))
      throw new Error("姿势参数不完整");
  }
  if (input.action === "lighting") {
    const presets = ["default", "studio", "soft", "hard", "warm", "cool", "flat", "custom"];
    result.preset = presets.includes(input.preset) ? input.preset : "default";
    if (result.preset === "custom" && input.tune && typeof input.tune === "object") {
      const tune = {};
      for (const [key, min, max] of [["bright", 0.7, 1.2], ["exposure", -1, 1], ["contrast", -1, 1], ["ambient", 0, 1], ["warm", -1, 1], ["soft", -1, 1], ["sat", -1, 3]]) {
        const value = Number(input.tune[key]);
        if (Number.isFinite(value)) tune[key] = Math.min(max, Math.max(min, value));
      }
      result.tune = tune;
    }
  }
  if (input.waitForReady === true && (input.action === "frame" || input.action === "background" || input.action === "lighting")) result.waitForReady = true;
  for (const [key, limit, fallback] of [["width", 1280, 640], ["height", 1280, 480], ["dx", 2000, 0], ["dy", 2000, 0], ["zoom", 5, 0]]) {
    const value = Number(input[key] ?? fallback);
    if (!Number.isFinite(value)) throw new Error("无效预览参数");
    result[key] = Math.min(limit, Math.max(key === "width" || key === "height" ? 64 : -limit, value));
  }
  return result;
}

function createUnityPreview({ getPlayer, getRuntime, prepare, idleMs = 30000 }) {
  const owners = new Map();
  const closed = new Set();
  let shutdowns = 0;
  let stoppedPermanently = false;

  function isShuttingDown() {
    return stoppedPermanently || shutdowns > 0;
  }

  function getOwner(owner) {
    let state = owners.get(owner);
    if (!state) {
      state = { cleanup: Promise.resolve() };
      owners.set(owner, state);
    }
    if (state.disposed) throw new Error("预览已关闭");
    return state;
  }

  function readCapabilities(player) {
    try { return JSON.parse(fs.readFileSync(path.join(path.dirname(player), "build-info.json"), "utf8")); }
    catch { return {}; }
  }

  function previewRoot() {
    return path.resolve(getRuntime(), "model_previews", "unity");
  }

  async function prepareRequest(session) {
    const prepared = await prepare(session.itemId, session.poseId);
    if (!prepared?.ok) throw new Error(prepared?.error || "准备 Unity 资源失败");
    const request = path.resolve(prepared.requestPath);
    const directory = path.dirname(request);
    if (path.dirname(directory).toLowerCase() !== session.root.toLowerCase() || !/^[a-f0-9]{32}$/.test(path.basename(directory)) || path.basename(request) !== "request.json") throw new Error("预览资源路径无效");
    session.directories.add(directory);
    return { request, directory, warnings: prepared.warnings || [] };
  }

  async function launch(worker, player, request) {
    const pipe = "star-manager-preview-" + crypto.randomBytes(16).toString("hex");
    const args = ["-batchmode", "-force-d3d11", "-screen-width", "64", "-screen-height", "64", "-logFile", path.join(worker.logDirectory, "Player.log"), "--ipc-pipe", pipe, "--parent-pid", String(process.pid)];
    if (request) args.push("--request", request);
    worker.child = spawn(player, args, { cwd: path.dirname(player), windowsHide: true, stdio: "ignore" });
    worker.child.on("error", (error) => { worker.error = error; });
    const socket = await connectPipe("\\\\.\\pipe\\" + pipe, 45000,
      () => worker.stopping || worker.error || worker.child.exitCode !== null, request ? 120 : 30);
    if (worker.stopping) { socket.destroy(); throw new Error("预览已关闭"); }
    worker.client = new PipeClient(socket);
  }

  async function removeDirectory(directory) {
    if (!directory) return;
    try { await fs.promises.rm(directory, { recursive: true, force: true, maxRetries: 3, retryDelay: 80 }); }
    catch (error) { console.warn("[unity-preview]", error.message); }
  }

  function stopWorker(state, worker = state.worker) {
    if (!worker) return state.stopping;
    if (worker.stopping) return worker.stopping;
    clearTimeout(state.idleTimer);
    if (state.worker === worker) state.worker = null;
    worker.stopping = (async () => {
      worker.client?.close();
      await Promise.allSettled([worker.started, terminateProcessTree(worker.child)]);
      if (worker.ownsLogDirectory) await removeDirectory(worker.logDirectory);
    })();
    return state.stopping = worker.stopping;
  }

  function scheduleIdle(state) {
    clearTimeout(state.idleTimer);
    if (state.session || state.disposed || !state.worker) return;
    state.idleTimer = setTimeout(() => { void stopWorker(state); }, idleMs);
    state.idleTimer.unref();
  }

  function workerFailed(worker) {
    return worker && (worker.error || worker.client?.socket.destroyed);
  }

  function startWorker(state, player, reusable, request, directory) {
    const ownsLogDirectory = !request;
    const logDirectory = ownsLogDirectory ? path.join(previewRoot(), crypto.randomBytes(16).toString("hex")) : directory;
    if (ownsLogDirectory) fs.mkdirSync(logDirectory, { recursive: true });
    const worker = { reusable, logDirectory, ownsLogDirectory };
    state.worker = worker;
    worker.started = launch(worker, player, request).catch((error) => {
      worker.error = error;
      throw error;
    });
    return worker;
  }

  function retire(state) {
    const session = state.session;
    if (!session) return state.cleanup;
    state.session = null;
    session.canceled = true;
    const worker = session.worker;
    if (worker && (!worker.reusable || (session.submitted && (!session.ready || worker.client?.pending)))) {
      stopWorker(state, worker);
    }
    const cleanup = state.cleanup.then(async () => {
      if (worker?.stopping) await worker.stopping;
      else if (worker && session.submitted) {
        try {
          const cleared = await worker.client.request({ action: "clear" });
          if (!cleared.ok) throw new Error(cleared.error);
        } catch { await stopWorker(state, worker); }
      }
      await session.preparation?.catch(() => {});
      await Promise.all([...session.directories].map(removeDirectory));
    });
    state.cleanup = cleanup;
    void cleanup.then(() => {
      if (state.cleanup === cleanup) scheduleIdle(state);
    });
    return cleanup;
  }

  function dispose(owner, state) {
    if (!state) return;
    if (state.disposing) return state.disposing;
    state.disposed = true;
    clearTimeout(state.idleTimer);
    const stopped = stopWorker(state);
    state.disposing = Promise.all([stopped, retire(state)]).then(() => {
      if (owners.get(owner) === state) owners.delete(owner);
    });
    return state.disposing;
  }

  return {
    async prewarm(owner) {
      if (isShuttingDown()) return;
      const player = getPlayer();
      if (!fs.existsSync(player)) return;
      const capabilities = readCapabilities(player);
      if (capabilities.embeddedReusable !== true || capabilities.embeddedDeferredLoad !== true) return;
      const state = getOwner(owner);
      const cleanup = state.cleanup;
      await cleanup;
      if (state.disposed || isShuttingDown() || state.session || state.cleanup !== cleanup) return;
      if (workerFailed(state.worker)) stopWorker(state);
      if (state.stopping) await state.stopping;
      if (state.disposed || isShuttingDown() || state.session || state.cleanup !== cleanup) return;
      if (state.worker) {
        if (state.worker.client && !workerFailed(state.worker)) scheduleIdle(state);
        return;
      }
      const worker = startWorker(state, player, true);
      try { await worker.started; }
      catch { await stopWorker(state, worker); }
      if (state.cleanup === cleanup && state.worker === worker) scheduleIdle(state);
    },
    async open(owner, clientId, itemId, poseId) {
      if (isShuttingDown()) throw new Error("应用正在关闭");
      if (!/^[a-f0-9-]{36}$/.test(String(clientId)) || !/^(builtin:)?\d+$/.test(String(itemId))) throw new Error("无效预览物品");
      const pose = poseId === undefined || poseId === null ? "" : String(poseId).trim();
      if (pose && pose !== "tpose" && !/^(builtin:)?\d+$/.test(pose)) throw new Error("无效姿势");
      const key = `${owner}:${clientId}`;
      if (closed.has(key)) throw new Error("预览已关闭");
      const state = getOwner(owner);
      const previous = retire(state);
      clearTimeout(state.idleTimer);
      const session = { key, id: crypto.randomUUID(), itemId, poseId: pose, directories: new Set(), canceled: false };
      state.session = session;
      try {
        const player = getPlayer();
        if (!fs.existsSync(player)) throw new Error("Unity 预览器尚未构建，请先运行 tools/unity6-preview/build.ps1");
        session.root = previewRoot();
        const capabilities = readCapabilities(player);
        const deferred = capabilities.embeddedDeferredLoad === true;
        const reusable = capabilities.embeddedReusable === true;
        session.preparation = prepareRequest(session);
        void session.preparation.catch(() => {});
        await previous;
        if (session.canceled) throw new Error("预览已关闭");
        if (workerFailed(state.worker)) stopWorker(state);
        if (state.stopping) await state.stopping;
        if (session.canceled) throw new Error("预览已关闭");
        if (deferred) {
          session.worker = state.worker || startWorker(state, player, reusable);
        }
        const [prepared] = await Promise.all([session.preparation, session.worker?.started]);
        if (session.canceled) throw new Error("预览已关闭");
        if (deferred) {
          session.submitted = true;
          const loaded = await session.worker.client.request({ action: "load", requestPath: prepared.request });
          if (!loaded.ok) throw new Error(loaded.error || "Unity 无法读取预览请求");
        } else {
          session.worker = startWorker(state, player, false, prepared.request, prepared.directory);
          await session.worker.started;
        }
        if (session.canceled) throw new Error("预览已关闭");
        return { ok: true, sessionId: session.id, warnings: prepared.warnings };
      } catch (error) {
        if (!session.canceled && session.worker) {
          try { console.warn("[unity-preview]", fs.readFileSync(path.join(session.worker.logDirectory, "Player.log"), "utf8").slice(-6000)); } catch {}
          if (!session.worker.client || session.worker.client.closed) stopWorker(state, session.worker);
        }
        if (state.session === session) await retire(state);
        throw error;
      }
    },
    async command(owner, id, command) {
      const session = owners.get(owner)?.session;
      if (!session || session.id !== id || !session.worker?.client) throw new Error("预览已关闭，请重新加载");
      const validated = validateCommand(command);
      const result = await session.worker.client.request(validated);
      if (session.canceled) throw new Error("预览已关闭，请重新加载");
      session.ready = result.ok && result.ready;
      return result;
    },
    async close(owner, clientId) {
      const key = `${owner}:${clientId}`;
      closed.add(key);
      // IDs are renderer-generated, bounded to avoid accumulating closed views forever.
      if (closed.size > 2048) closed.delete(closed.values().next().value);
      const state = owners.get(owner);
      if (state?.session?.key === key) await retire(state);
    },
    async closeOwner(owner) {
      await dispose(owner, owners.get(owner));
    },
    async stopAll(permanent = false) {
      stoppedPermanently ||= permanent;
      shutdowns++;
      try { await Promise.all([...owners].map(([owner, state]) => dispose(owner, state))); }
      finally { shutdowns--; }
    }
  };
}

module.exports = { createUnityPreview, PipeClient, validateCommand, connectPipe };
