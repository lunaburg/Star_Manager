const percent = value => Math.max(0, Math.min(100, Number(value) || 0));

export function applyRemoteModProgress(remote, task) {
  const guids = remote.taskGuids[task.id] || [];
  const files = task.file_progress || {};
  const transfers = { ...remote.transfers };
  const progress = { ...remote.progress };
  const statuses = { ...remote.statuses };
  for (const guid of guids) {
    if (remote.taskIds[guid] !== task.id) continue;
    const file = files[guid];
    // A single-file task can use its own summary. Never assign a batch
    // aggregate (or a different task's latest event) to an individual file.
    const fallback = guids.length === 1 ? {
      phase: task.phase,
      download_progress: task.phase === 'download' ? task.phase_progress
        : ['install', 'completed'].includes(task.phase) ? 100 : 0,
      install_progress: task.phase === 'install' ? task.phase_progress : task.phase === 'completed' ? 100 : 0,
      downloaded_bytes: task.downloaded_bytes,
      total_bytes: task.total_bytes
    } : null;
    const source = file || fallback;
    if (source) {
      transfers[guid] = { ...source };
      progress[guid] = (percent(source.download_progress) + percent(source.install_progress)) / 2;
    }
    statuses[guid] = task.status;
  }
  remote.transfers = transfers;
  remote.progress = progress;
  remote.statuses = statuses;
}

export function remoteModInlineProgress(remote, guid) {
  if (!guid || !remote.taskIds[guid]) return null;
  const file = remote.transfers[guid] || {};
  const phaseValue = file.phase || 'download';
  const phase = ['install', 'completed'].includes(phaseValue)
    || (phaseValue === 'failed' && percent(file.download_progress) === 100) ? 'install' : 'download';
  return {
    phase,
    downloadProgress: percent(file.download_progress),
    installProgress: percent(file.install_progress),
    downloadedBytes: Math.max(0, Number(file.downloaded_bytes) || 0),
    totalBytes: Math.max(0, Number(file.total_bytes) || Number(remote.byGuid?.[guid]?.candidates?.[0]?.file_size) || 0),
    message: phaseValue === 'downloaded' ? '等待安装'
      : phaseValue === 'completed' ? '索引完成'
        : phaseValue === 'failed' ? '处理失败'
          : phase === 'install' ? '正在写入索引' : ''
  };
}
