import { computed, reactive } from "vue";

const state = reactive({ enabled: false, currentVersion: "", version: "", status: "disabled", percent: 0, error: "",
  releaseNotes: "", ignored: false, prompt: false, promptId: 0 });
let revision = 0;

export function connectAppUpdates() {
  const api = window.desktopApi;
  const unsubscribe = api?.onAppUpdateState?.((next) => { revision += 1; Object.assign(state, next); });
  const initialRevision = revision;
  void api?.getAppUpdateState?.().then((next) => {
    if (next && revision === initialRevision) Object.assign(state, next);
  }).catch(() => {});
  return () => unsubscribe?.();
}

export function useAppUpdate() {
  const busy = computed(() => ["checking", "downloading", "installing"].includes(state.status));
  const message = computed(() => {
    if (state.error) return state.error;
    return {
      disabled: "请使用安装版检查更新", idle: "从 GitHub Releases 检查更新",
      checking: "正在检查更新…", "not-available": "已是最新版本",
      available: `发现新版本 ${state.version}`, downloading: `正在下载 ${Math.round(state.percent)}%`,
      downloaded: `${state.version} 已下载，重启后更新`, installing: "正在准备重启…", error: "检查更新失败，请重试"
    }[state.status] || "";
  });
  async function invoke(method) {
    try {
      const result = await window.desktopApi?.[method]?.();
      if (result?.state) Object.assign(state, result.state);
      if (!result?.ok) state.error = result?.error || "更新服务暂不可用";
    } catch (error) { state.error = error.message; }
  }
  return {
    state, busy, message,
    check: () => invoke("checkAppUpdate"), download: () => invoke("downloadAppUpdate"), install: () => invoke("installAppUpdate"),
    ignore: () => invoke("ignoreAppUpdate")
  };
}
