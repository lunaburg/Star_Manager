"""Quiesce HTTP requests and the pending-delete worker before an update."""
from __future__ import annotations

from contextlib import contextmanager
from threading import Lock


class UpdateMaintenance:
    def __init__(self) -> None:
        self._lock = Lock()
        self._active = 0
        self._prepared = False

    @contextmanager
    def operation(self):
        with self._lock:
            allowed = not self._prepared
            if allowed:
                self._active += 1
        try:
            yield allowed
        finally:
            if allowed:
                with self._lock:
                    self._active -= 1

    def prepare(self, list_tasks) -> dict:
        with self._lock:
            if self._prepared:
                return {"ok": True}
            if self._active:
                return {"ok": False, "error": "仍有资源请求或文件操作进行中，请稍后重试"}
            if any(task.get("status") not in {"completed", "failed", "cancelled"} for task in list_tasks()):
                return {"ok": False, "error": "仍有后台任务，请完成或取消后再重启"}
            self._prepared = True
            return {"ok": True}

    def cancel(self) -> dict:
        with self._lock:
            self._prepared = False
        return {"ok": True}


update_maintenance = UpdateMaintenance()
