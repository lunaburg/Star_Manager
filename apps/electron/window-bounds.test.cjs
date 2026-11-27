const { test } = require("node:test");
const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const { initialWindowBounds, fitWindowBounds, watchWindowWorkArea } = require("./window-bounds.cjs");

test("startup fits 4K/300% logical work area, including taskbar", () => {
  const workArea = { x: 0, y: 0, width: 1280, height: 672 };
  assert.deepEqual(initialWindowBounds(workArea), { ...workArea, minWidth: 800, minHeight: 480 });
});

test("startup centers on a negative-coordinate monitor and supports tiny work areas", () => {
  assert.deepEqual(initialWindowBounds({ x: -2560, y: 40, width: 2560, height: 1400 }), {
    x: -1990, y: 290, width: 1420, height: 900, minWidth: 800, minHeight: 480
  });
  assert.deepEqual(initialWindowBounds({ x: 0, y: 24, width: 720, height: 420 }), {
    x: 0, y: 24, width: 720, height: 420, minWidth: 720, minHeight: 420
  });
});

test("moving to a smaller display shrinks and repositions; ordinary resizing is preserved", () => {
  const workArea = { x: -1280, y: 20, width: 1280, height: 652 };
  assert.deepEqual(fitWindowBounds({ x: -1600, y: -100, width: 1420, height: 900 }, workArea), workArea);
  const bounds = { x: -1100, y: 60, width: 900, height: 540 };
  assert.deepEqual(fitWindowBounds(bounds, workArea), bounds);
});

test("live DPI/work-area changes refit, respect maximization and remove listeners on close", async () => {
  const screen = new EventEmitter();
  const win = new EventEmitter();
  let bounds = { x: 100, y: 100, width: 1420, height: 900 };
  let area = { x: 0, y: 0, width: 1280, height: 672 };
  let maximized = false;
  let minimum;
  Object.assign(win, {
    isDestroyed: () => false, getBounds: () => bounds,
    setBounds: next => { bounds = next; }, setMinimumSize: (...value) => { minimum = value; },
    isMaximized: () => maximized, isFullScreen: () => false, isMinimized: () => false
  });
  screen.getDisplayMatching = () => ({ workArea: area });
  watchWindowWorkArea(win, screen);
  screen.emit("display-metrics-changed");
  await new Promise(resolve => setTimeout(resolve, 190));
  assert.deepEqual(bounds, area);
  maximized = true;
  area = { x: 0, y: 24, width: 720, height: 420 };
  screen.emit("display-removed");
  await new Promise(resolve => setTimeout(resolve, 190));
  assert.deepEqual(minimum, [720, 420]);
  assert.equal(bounds.width, 1280);
  maximized = false;
  win.emit("unmaximize");
  await new Promise(resolve => setTimeout(resolve, 190));
  assert.deepEqual(bounds, area);
  win.emit("closed");
  assert.equal(screen.listenerCount("display-metrics-changed"), 0);
  assert.equal(screen.listenerCount("display-removed"), 0);
});
