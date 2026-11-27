// Electron screen rectangles and BrowserWindow bounds are already in DIP.
// Multiplying by scaleFactor here would undo Windows accessibility scaling.
function windowLimits(workArea) {
  return {
    minWidth: Math.min(800, workArea.width),
    minHeight: Math.min(480, workArea.height)
  };
}

function fitWindowBounds(bounds, workArea) {
  const width = Math.min(bounds.width, workArea.width);
  const height = Math.min(bounds.height, workArea.height);
  return {
    x: Math.round(Math.max(workArea.x, Math.min(bounds.x, workArea.x + workArea.width - width))),
    y: Math.round(Math.max(workArea.y, Math.min(bounds.y, workArea.y + workArea.height - height))),
    width,
    height
  };
}

function initialWindowBounds(workArea) {
  const width = Math.min(1420, workArea.width);
  const height = Math.min(900, workArea.height);
  return {
    ...fitWindowBounds({
      x: workArea.x + (workArea.width - width) / 2,
      y: workArea.y + (workArea.height - height) / 2,
      width,
      height
    }, workArea),
    ...windowLimits(workArea)
  };
}

function watchWindowWorkArea(window, screen) {
  let timer;
  const fit = () => {
    if (window.isDestroyed()) return;
    const bounds = window.getBounds();
    const { workArea } = screen.getDisplayMatching(bounds);
    const limits = windowLimits(workArea);
    window.setMinimumSize(limits.minWidth, limits.minHeight);
    if (window.isMaximized() || window.isFullScreen() || window.isMinimized()) return;
    const fitted = fitWindowBounds(bounds, workArea);
    if (Object.keys(fitted).some(key => fitted[key] !== bounds[key])) window.setBounds(fitted);
  };
  const schedule = () => {
    clearTimeout(timer);
    timer = setTimeout(fit, 150);
  };
  const events = ["display-metrics-changed", "display-added", "display-removed"];
  for (const event of events) screen.on(event, schedule);
  window.on("moved", schedule);
  window.on("restore", schedule);
  window.on("unmaximize", schedule);
  window.once("closed", () => {
    clearTimeout(timer);
    for (const event of events) screen.removeListener(event, schedule);
  });
}

module.exports = { windowLimits, fitWindowBounds, initialWindowBounds, watchWindowWorkArea };
