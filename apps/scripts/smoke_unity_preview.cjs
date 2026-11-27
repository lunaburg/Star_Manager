// Real Unity GPU rendering through the same manager used by Electron; isolated resources.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const { execFile, spawn } = require("node:child_process");
const { promisify } = require("node:util");
const { createUnityPreview } = require("../electron/unity-preview.cjs");
const { terminateProcessTree } = require("../electron/backend-process.cjs");
const root = path.resolve(__dirname, "..");
const output = path.join(root, "artifacts", "unity-embedded-" + Date.now());
const runtime = path.join(output, "runtime");
fs.mkdirSync(output, { recursive: true });
const samples = process.argv.includes("--samples");
const packaged = process.argv.includes("--packaged");
const sourceBackend = process.argv.includes("--source-backend");
const maps = process.argv.includes("--maps");
const reuse = process.argv.includes("--reuse");
const expectRepair = process.argv.includes("--expect-texture-repair");
const expectKermo = process.argv.includes("--expect-kermo");
const expectMannequin = process.argv.includes("--expect-mannequin");
const expectDefaultHair = process.argv.includes("--expect-default-hair");
const expectHairCache = process.argv.includes("--expect-default-hair-cache");
if (expectHairCache && (!reuse || !expectDefaultHair)) {
  throw new Error("Default hair cache checks require --reuse and --expect-default-hair");
}
const expectHs2Skin = process.argv.includes("--expect-hs2-skin");
const legacyFirstFrame = process.argv.includes("--legacy-first-frame");
const itemOption = process.argv.indexOf("--item");
function parseItem(value) {
  if (/^builtin:[1-9]\d*$/.test(value) && samples && !packaged && !sourceBackend) return value;
  const item = Number(value);
  if (!Number.isSafeInteger(item) || item < 1) throw new Error("Use a positive indexed item ID or builtin:<id> with --samples");
  return item;
}
const selectedItem = itemOption < 0 ? null : parseItem(process.argv[itemOption + 1]);
const batchOption = process.argv.indexOf("--items");
const selectedItems = batchOption < 0 ? null : (process.argv[batchOption + 1] || "").split(",").map(parseItem);
if (selectedItems && selectedItem !== null) throw new Error("Use --items or --item");
const packageRoot = path.resolve(process.env.STAR_MANAGER_PREVIEW_PACKAGE || path.join(root, "release/unity6-preview/win-unpacked"));
let backend;
let backendUrl;
const python = process.env.PYTHON_EXECUTABLE || "D:/desktop_app/anaconda/envs/mm_env/python.exe";
const pythonEnv = { ...process.env, PYTHONPATH: path.join(root, "backend/.vendor") + path.delimiter + path.join(root, "backend"), STAR_MANAGER_RUNTIME_DIR: runtime };
const preparations = [];
async function prepare(item) {
  let prepared;
  if (packaged || sourceBackend) {
    const response = await fetch(`${backendUrl}/mods/items/${item}/unity-preview`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    prepared = await response.json();
  }
  else if (samples || maps) {
    const { stdout } = await promisify(execFile)(python, ["-c", "import json,sys;from pathlib import Path;from star_manager.services.unity_preview import prepare_unity_item_preview;print(json.dumps(prepare_unity_item_preview(sys.argv[1],Path('backend/runtime/star_manager.sqlite'))))", String(item)], {
      cwd: root, env: { ...process.env, PYTHONPATH: path.join(root, "backend/.vendor") + path.delimiter + path.join(root, "backend"), STAR_MANAGER_RUNTIME_DIR: runtime }, maxBuffer: 1024 * 1024
    });
    prepared = JSON.parse(stdout);
  }
  if (prepared) {
    preparations.push({ item, repairedTextures: prepared.repairedTextures, ...prepared.texturePreflight });
    return prepared;
  }
  const dir = path.join(runtime, "model_previews/unity", crypto.randomBytes(16).toString("hex"));
  fs.mkdirSync(dir, { recursive: true });
  const request = path.join(dir, "request.json");
  const build = JSON.parse(fs.readFileSync(path.join(playerDirectory, "build-info.json"), "utf8"));
  fs.writeFileSync(request, JSON.stringify({ schemaVersion: 1, bundlePath: build.smokeBundle, assetName: "PreviewSmoke", reportPath: path.join(dir, "report.json") }));
  return { ok: true, requestPath: request };
}
const playerDirectory = packaged ? path.join(packageRoot, "resources/unity-preview") : path.resolve(process.env.STAR_MANAGER_PREVIEW_PLAYER_DIR || path.join(root, "build/unity6-preview-builtin"));
const manager = createUnityPreview({ getPlayer: () => path.join(playerDirectory, "StarManager.Unity6Preview.exe"), getRuntime: () => runtime, prepare, idleMs: 1500 });
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const digest = image => crypto.createHash("sha256").update(image).digest("hex");
(async () => {
  const results = [];
  try {
    if (packaged || sourceBackend) {
      const selection = selectedItems ? selectedItems.flatMap(item => ["--item", String(item)]) : selectedItem !== null && !reuse ? ["--item", String(selectedItem)] : [];
      await promisify(execFile)(python, ["scripts/prepare_unity_preview_fixture.py", path.join(runtime, "star_manager.sqlite"), ...selection], { cwd: root, env: pythonEnv });
      const port = await new Promise(resolve => { const server = require("node:net").createServer(); server.listen(0, "127.0.0.1", () => { const selected = server.address().port; server.close(() => resolve(selected)); }); });
      const log = fs.openSync(path.join(output, "backend.log"), "w");
      const backendExecutable = packaged ? path.join(packageRoot, "resources/backend/star_manager_backend.exe") : python;
      const backendArguments = packaged ? [] : ["backend/app/server.py"];
      backend = spawn(backendExecutable, backendArguments, { cwd: root, env: { ...pythonEnv, STAR_MANAGER_BACKEND_PORT: String(port), STAR_MANAGER_PARENT_PID: String(process.pid) }, windowsHide: true, stdio: ["ignore", log, log] });
      fs.closeSync(log);
      backendUrl = `http://127.0.0.1:${port}`;
      let health;
      const deadline = Date.now() + 30000;
      while (Date.now() < deadline) {
        try { health = await (await fetch(backendUrl + "/health")).json(); break; } catch { await pause(150); }
      }
      assert.ok(health?.supported_api_routes.includes("/mods/items/<id>/unity-preview"), "backend must expose Unity preparation");
      if (packaged) {
        const asar = require("@electron/asar");
        assert.deepEqual(asar.extractFile(path.join(packageRoot, "resources/app.asar"), "electron/unity-preview.cjs"), fs.readFileSync(path.join(root, "electron/unity-preview.cjs")));
      }
    }
    const items = selectedItems || (expectRepair ? [selectedItem ?? 43947, selectedItem ?? 43947] : reuse ? [38821, 38819, 29326, 2, 38821] : selectedItem !== null ? [selectedItem] : maps ? [2] : samples || packaged || sourceBackend ? [38821, 38819, 29326] : [42]);
    const sessionRoot = path.join(runtime, "model_previews/unity");
    let warmDirectory;
    let firstClothingFrame;
    let hairMannequinCamera;
    let sawDefaultHair = false;
    if (reuse) {
      await manager.prewarm(1);
      const directories = fs.readdirSync(sessionRoot);
      assert.equal(directories.length, 1);
      [warmDirectory] = directories;
      assert.ok(fs.existsSync(path.join(sessionRoot, warmDirectory, "Player.log")));
    }
    for (const item of items) {
      const isMap = item === 2;
      const artifactName = String(item).replace(":", "-");
      const client = crypto.randomUUID();
      const start = Date.now();
      const opened = await manager.open(1, client, item);
      const sessionReadyMs = Date.now() - start;
      let frame;
      const deadline = Date.now() + 90000;
      do {
        frame = await manager.command(1, opened.sessionId, {
          action: legacyFirstFrame ? "frame" : "background", background: "white", waitForReady: !legacyFirstFrame, width: 640, height: 480
        });
        assert.ok(frame.ok, frame.error);
        if (!frame.ready) await pause(150);
      } while (!frame.ready && Date.now() < deadline);
      assert.ok(frame.ready, "Unity model did not become ready");
      assert.equal(frame.report.renderPipeline, "Built-in");
      const hair = frame.report.hairKind >= 300 ||
        (!frame.report.clothingKind && frame.report.compatibilityComponents.includes("AIChara.CmpHair"));
      const femalePose = frame.report.contentType === "female-pose";
      if (expectRepair) assert.ok(!frame.report.messages.some(message => message.includes("failed to create 2D texture shader resource view")));
      if (legacyFirstFrame) frame = await manager.command(1, opened.sessionId, { action: "background", background: "white", width: 640, height: 480 });
      const firstFrameMs = Date.now() - start;
      const clothes = frame.report.compatibilityComponents.includes("AIChara.CmpClothes");
      if (expectHairCache) {
        assert.equal(frame.report.mannequinHairCacheHit, Boolean(frame.report.mannequinHairAsset) && sawDefaultHair);
        sawDefaultHair ||= Boolean(frame.report.mannequinHairAsset);
      }
      assert.equal(frame.report.cameraOrthographic, femalePose);
      const useFrontView = frame.report.contentType === "prefab" && (clothes || hair);
      if (femalePose) {
        assert.ok(frame.report.cameraYaw >= 0 && frame.report.cameraYaw < 360);
        assert.equal(frame.report.cameraPitch, 0, "poses are viewed at eye level");
        assert.ok(Math.abs(frame.report.cameraPosition.y - frame.report.cameraTarget.y) < 0.0001);
      } else if (useFrontView) {
        assert.ok(frame.report.cameraPosition.z > frame.report.cameraTarget.z, "clothes and hair must initially be viewed from the +Z/front side");
        assert.equal(frame.report.cameraYaw, 180, "clothes and hair must initially face the camera directly");
        assert.equal(frame.report.cameraPitch, 0, "clothes and hair must initially use a level camera");
        assert.ok(Math.abs(frame.report.cameraPosition.x - frame.report.cameraTarget.x) < 0.0001);
        const cameraRise = frame.report.cameraPosition.y - frame.report.cameraTarget.y;
        const upperClothingMannequin = frame.report.mannequinVisible && [240, 242].includes(frame.report.clothingKind);
        if (upperClothingMannequin) {
          assert.ok(cameraRise > 0, "the camera must look at upper clothing from the mannequin's head height");
        } else {
          assert.ok(Math.abs(cameraRise) < 0.0001);
        }
      } else {
        assert.equal(frame.report.cameraYaw, 25, "generic item and map framing remains unchanged");
        assert.equal(frame.report.cameraPitch, 12);
      }
      if (isMap) {
        assert.equal(frame.report.contentType, "scene");
        assert.ok(frame.report.scenePath && frame.report.sceneRootCount > 0);
        assert.ok(frame.report.triangleCount > 1000);
      }
      assert.ok(frame.image.length > 3000);
      fs.writeFileSync(path.join(output, `${artifactName}-initial.jpg`), Buffer.from(frame.image, "base64"));
      fs.writeFileSync(path.join(output, `${artifactName}-initial.report.json`), JSON.stringify(frame.report, null, 2));
      assert.ok(frame.report.materials.length > 0);
      assert.ok(frame.report.materials.every(material => material.mode === "builtin-original" && material.renderedShader === material.shader));
      if (expectKermo) {
        const kermo = frame.report.materials.filter(material => material.shader.startsWith("Kermo/"));
        assert.ok(kermo.length > 0 && kermo.every(material => material.renderedSupported));
        assert.ok(!frame.report.messages.length, "Kermo rendering must not report native errors");
      }
      assert.equal(frame.report.materialMode, "builtin-original");
      if (item === 2075) {
        assert.ok(frame.report.compatibilityComponents.includes("AIChara.CmpHair"), "Baiken top exercises mixed components");
        assert.equal(frame.report.clothingKind, 240);
        assert.equal(frame.report.hairKind, 0);
        assert.ok(!frame.report.materialWarnings.some(warning => warning.startsWith("Hair texture/display context absent")));
      }
      if (item === 33921) {
        assert.equal(frame.report.drawableRendererCount, 2, "only the fully worn top and sleeves should render");
        assert.equal(frame.report.mannequinFittedRenderers, 2, "only the fully worn meshes should bind to the mannequin");
      }
      if (expectHs2Skin) {
        const skinShaders = frame.report.mannequinVisible ? ["AIT/Skin True Face", "AIT/Skin True"] : [];
        assert.deepEqual(frame.report.mannequinSkinShaders, skinShaders);
      }
      const first = digest(frame.image);
      if (femalePose) {
        assert.ok(frame.report.poseClip && frame.report.poseSkinnedRenderers > 0);
        assert.equal(frame.report.mannequinAvailable, false);
        assert.equal(frame.report.mannequinVisible, true);
        assert.equal(frame.report.mannequinVisibleOutfitParts, 3);
        assert.equal(frame.report.mannequinSkinWeights, 4);
        if (expectDefaultHair) {
          assert.equal(frame.report.mannequinHairAsset, "Hair0307");
          assert.equal(frame.report.mannequinHiddenHairParts, 2);
        }
      } else if (expectMannequin && (clothes || hair)) {
        assert.equal(frame.report.mannequinAvailable, true);
        assert.equal(frame.report.mannequinVisible, true);
        if (clothes) {
          assert.ok(frame.report.mannequinFittedRenderers > 0);
          assert.equal(frame.report.mannequinSkinWeights, 4);
        }
        if (item === 14424) {
          assert.equal(frame.report.mannequinAdditionalBoneRoots, 24);
          assert.equal(frame.report.mannequinFittedRenderers, 22);
        }
        if (clothes && expectDefaultHair) assert.equal(frame.report.mannequinHairAsset, "Hair0307");
        assert.equal(frame.report.mannequinHiddenHairParts, hair || frame.report.mannequinHairAsset ? 2 : 0);
        assert.equal(frame.report.mannequinVisibleOutfitParts, hair ? 3 : 0);
        if (hair) {
          assert.ok(frame.report.cameraTarget.y < frame.report.modelBoundsCenter.y,
            "the hair mannequin must be framed higher in the viewport");
          const camera = { position: frame.report.cameraPosition, target: frame.report.cameraTarget };
          hairMannequinCamera ??= camera;
          assert.deepEqual(camera, hairMannequinCamera, "changing hairstyles must preserve mannequin framing");
        }
        const itemOnly = await manager.command(1, opened.sessionId, { action: "mannequin", enabled: false, width: 640, height: 480 });
        assert.ok(itemOnly.ok && itemOnly.image, itemOnly.error);
        assert.equal(itemOnly.report.mannequinAvailable, true);
        assert.equal(itemOnly.report.mannequinVisible, false);
        assert.equal(itemOnly.report.cameraOrthographic, false);
        assert.equal(itemOnly.report.mannequinVisibleOutfitParts, 0);
        assert.equal(itemOnly.report.cameraTarget.y, itemOnly.report.modelBoundsCenter.y);
        assert.ok(Math.abs(itemOnly.report.cameraPosition.y - itemOnly.report.cameraTarget.y) < 0.0001);
        assert.notEqual(digest(itemOnly.image), first);
        if (hair || item === 14424) fs.writeFileSync(path.join(output, `${artifactName}-item-only.jpg`), Buffer.from(itemOnly.image, "base64"));
        const restored = await manager.command(1, opened.sessionId, { action: "mannequin", enabled: true, width: 640, height: 480 });
        assert.ok(restored.ok && restored.image, restored.error);
        assert.equal(restored.report.mannequinVisible, true);
        assert.equal(restored.report.cameraOrthographic, frame.report.cameraOrthographic);
        assert.deepEqual(restored.report.cameraPosition, frame.report.cameraPosition);
        assert.deepEqual(restored.report.cameraTarget, frame.report.cameraTarget);
        assert.notEqual(digest(restored.image), digest(itemOnly.image));
        assert.equal(restored.report.mannequinFittedRenderers, frame.report.mannequinFittedRenderers);
        if (item === 16114) {
          assert.ok(digest(restored.image) === first, "MiniCheongsam must finish rebinding before drawing the restored mannequin");
        }
      } else if (expectMannequin) {
        assert.equal(frame.report.mannequinAvailable, false);
        assert.equal(frame.report.mannequinFittedRenderers, 0);
      }
      if (reuse && item === 38821) {
        if (firstClothingFrame) assert.equal(first, firstClothingFrame, "the map must be fully unloaded when switching back to clothes");
        else firstClothingFrame = first;
      }
      const orbit = await manager.command(1, opened.sessionId, { action: "orbit", dx: 90, dy: 25, width: 640, height: 480 });
      assert.notEqual(digest(orbit.image), first, "orbit must change actual rendered pixels");
      if (femalePose) {
        assert.ok(Math.abs(orbit.report.cameraYaw - frame.report.cameraYaw - 27) < 0.0001);
        assert.equal(orbit.report.cameraPitch, 0, "pose orbit must stay level");
        fs.writeFileSync(path.join(output, `${artifactName}-orbit.jpg`), Buffer.from(orbit.image, "base64"));
      }
      const zoom = await manager.command(1, opened.sessionId, { action: "zoom", zoom: -2, width: 640, height: 480 });
      assert.notEqual(digest(zoom.image), digest(orbit.image));
      await manager.command(1, opened.sessionId, { action: "pan", dx: 20, dy: 10 });
      const reset = await manager.command(1, opened.sessionId, { action: "reset" });
      assert.ok(reset.ok && reset.ready && reset.image, reset.error);
      assert.equal(reset.report.cameraYaw, frame.report.cameraYaw, "reset must restore the initial viewing direction");
      assert.equal(reset.report.cameraPitch, frame.report.cameraPitch);
      for (const field of ["cameraTarget", "cameraPosition"]) {
        const initial = frame.report[field];
        const restored = reset.report[field];
        assert.ok(Math.hypot(restored.x - initial.x, restored.y - initial.y, restored.z - initial.z) < 0.0001,
          `reset must restore the initial ${field}`);
      }
      await manager.command(1, opened.sessionId, { action: "background", background: "white" });
      const capture = await manager.command(1, opened.sessionId, { action: "capture" });
      assert.equal(capture.mime, "image/png");
      assert.equal(capture.report.materialMode, "builtin-original");
      assert.deepEqual(capture.report.activeShaders, frame.report.activeShaders);
      const png = Buffer.from(capture.image, "base64");
      assert.equal(png.readUInt32BE(16), 512); assert.equal(png.readUInt32BE(20), 512);
      fs.writeFileSync(path.join(output, `${artifactName}.png`), png);
      fs.writeFileSync(path.join(output, `${artifactName}.report.json`), JSON.stringify(capture.report, null, 2));
      if (expectKermo) {
        await manager.command(1, opened.sessionId, { action: "background", background: "dark" });
        const dark = await manager.command(1, opened.sessionId, { action: "capture" });
        assert.ok(dark.ok && dark.image);
        fs.writeFileSync(path.join(output, `${item}-dark.png`), Buffer.from(dark.image, "base64"));
        await manager.command(1, opened.sessionId, { action: "background", background: "white" });
      }
      if (isMap) {
        const inside = await manager.command(1, opened.sessionId, { action: "inside", width: 640, height: 480 });
        assert.ok(inside.ok, inside.error);
        const interior = await manager.command(1, opened.sessionId, { action: "capture" });
        assert.ok(interior.ok, interior.error);
        assert.notEqual(digest(interior.image), digest(capture.image));
        fs.writeFileSync(path.join(output, `${item}-interior.png`), Buffer.from(interior.image, "base64"));
      }
      const resized = await manager.command(1, opened.sessionId, { action: "frame", width: 900, height: 300 });
      assert.ok(resized.image.length > 3000);
      if (femalePose) {
        const narrow = await manager.command(1, opened.sessionId, { action: "frame", width: 240, height: 480 });
        assert.ok(narrow.image.length > 3000);
        assert.equal(narrow.report.cameraYaw, frame.report.cameraYaw, "resizing must keep the pose facing");
        fs.writeFileSync(path.join(output, `${artifactName}-wide.jpg`), Buffer.from(resized.image, "base64"));
        fs.writeFileSync(path.join(output, `${artifactName}-narrow.jpg`), Buffer.from(narrow.image, "base64"));
      }
      results.push({ item, sessionReadyMs, firstFrameMs, loadAndChecksMs: Date.now() - start, contentType: capture.report.contentType, scene: capture.report.scenePath, roots: capture.report.sceneRootCount, cameraYaw: capture.report.cameraYaw, cameraPitch: capture.report.cameraPitch, triangles: capture.report.triangleCount, shaders: capture.report.activeShaders, mainBundleReused: frame.report.mainBundleReused });
      await manager.close(1, client);
      await assert.rejects(manager.command(1, opened.sessionId, { action: "frame" }));
      if (reuse) assert.deepEqual(fs.readdirSync(sessionRoot), [warmDirectory], "the same Player must remain, with the old model files removed");
      else await manager.closeOwner(1);
    }
    if (reuse) {
      const deadline = Date.now() + 5000;
      while (fs.readdirSync(sessionRoot).length && Date.now() < deadline) await pause(50);
    }
    assert.deepEqual(fs.readdirSync(sessionRoot), []);
    if (expectRepair) {
      assert.equal(preparations.length, 2, "exactly one preparation per open");
      assert.deepEqual(preparations[0], { item: items[0], repairedTextures: 2, checkedBundles: 1, cacheHits: 0 });
      assert.deepEqual(preparations[1], { item: items[1], repairedTextures: 2, checkedBundles: 0, cacheHits: 1 });
    }
    fs.writeFileSync(path.join(output, "summary.json"), JSON.stringify(results, null, 2));
    console.log(JSON.stringify({ ok: true, output, preparations, results }, null, 2));
  } finally { await manager.stopAll(true); await terminateProcessTree(backend); }
})().catch(error => { console.error(error); process.exitCode = 1; });
