const rendererBootStart = performance.now();

function formatDurationMs(durationMs) {
  return `${durationMs >= 100 ? durationMs.toFixed(0) : durationMs.toFixed(1)} ms`;
}

function logRendererBoot(step) {
  console.log(`[renderer-startup] ${step} at ${formatDurationMs(performance.now() - rendererBootStart)}`);
}

logRendererBoot("main.js module evaluation started");

import { createApp } from "vue";
import App from "./App.vue";
import { installI18n } from "./i18n/index.js";
import "./styles.css";
import "./responsive.css";

logRendererBoot("imports resolved");

const app = createApp(App);
app.config.errorHandler = (error, _instance, info) => {
  console.error(`[Vue Error] ${info}`, error?.stack || String(error));
};
window.addEventListener("error", event => {
  console.error("[Renderer Error]", event.error?.stack || event.message);
});
window.addEventListener("unhandledrejection", event => {
  console.error("[Unhandled Rejection]", event.reason?.stack || String(event.reason));
});
installI18n(app);
logRendererBoot("createApp completed");

app.mount("#app");
logRendererBoot("mount completed");
