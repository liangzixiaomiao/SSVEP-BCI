/*
Copyright (c) 2026 BUAA BHB. All rights reserved.

文件功能: 离线存储页面逻辑（停止采集后导出 CSV/EDF，可选带通滤波另存）
作者: Spoon
*/

import { getConfig, offlineExport, offlineOpenFolder, offlineSession } from './api.js';
import { navigate } from './router.js';
import { t, onLangChange } from './i18n/i18n.js';
import { setStatusBoxText } from './ui.js';

let pageActive = false;
let lastSessionId = '';
let statusState = { key: 'offline.statusIdle', kind: '', params: null };
let metricsState = null;
let metricsFailed = false;
let notchHz = 50;

function getLastSessionId() {
  try { return sessionStorage.getItem('bhb_last_eeg_session') || ''; } catch (_) {}
  return '';
}

function getLastSessionDir() {
  try { return sessionStorage.getItem('bhb_last_eeg_session_dir') || ''; } catch (_) {}
  return '';
}

function renderStatus() {
  const box = document.getElementById('offline-status');
  if (!box) return;
  box.classList.remove('success', 'error');
  if (statusState.kind === 'success') box.classList.add('success');
  else box.classList.add('error');
  setStatusBoxText(box, t('offline.statusLine', { msg: t(statusState.key, statusState.params || undefined) }));
}

function setStatus(key, kind, params) {
  statusState = { key, kind: kind || '', params: params || null };
  renderStatus();
}

function setOpenFolderButtonVisible(visible) {
  const btn = document.getElementById('btn-offline-open-folder');
  if (!btn) return;
  btn.style.display = visible ? '' : 'none';
  btn.disabled = !visible;
}

function setMetricsVisible(visible) {
  const el = document.getElementById('offline-metrics');
  if (!el) return;
  el.style.display = visible ? '' : 'none';
}

function setMetricValue(id, value) {
  const el = document.getElementById(id);
  if (el) el.textContent = value || '--';
}

function setMetricsData({ samples, channels, size, duration }) {
  const el = document.getElementById('offline-metrics');
  const message = document.getElementById('offline-metrics-message');
  if (!el) return;
  el.classList.remove('has-message');
  if (message) {
    message.style.display = 'none';
    message.textContent = '';
  }
  setMetricValue('offline-metric-samples', samples);
  setMetricValue('offline-metric-channels', channels);
  setMetricValue('offline-metric-size', size);
  setMetricValue('offline-metric-duration', duration);
}

function setMetricsMessage(text) {
  const el = document.getElementById('offline-metrics');
  const message = document.getElementById('offline-metrics-message');
  if (!el || !message) return;
  el.classList.add('has-message');
  message.textContent = text || '';
  message.style.display = '';
}

function setSessionInfo(session) {
  const dirEl = document.getElementById('offline-session-dir');
  if (dirEl) {
    const path = session && session.session_dir ? String(session.session_dir) : '--';
    dirEl.textContent = path;
    dirEl.title = path === '--' ? '' : path;
  }
}

function setFilterVisible(enabled) {
  const blocks = [
    document.getElementById('offline-filter-block'),
    document.getElementById('offline-filtered-block'),
  ];
  const toggle = document.getElementById('offline-filter-enable');
  for (const block of blocks) {
    if (!block) continue;
    block.setAttribute('aria-disabled', String(!enabled));
    block.querySelectorAll('input').forEach(input => { input.disabled = !enabled; });
  }
  if (toggle) toggle.setAttribute('aria-expanded', String(enabled));
}

function buildTargets() {
  const rawCsv = !!document.getElementById('offline-raw-csv')?.checked;
  const rawEdf = !!document.getElementById('offline-raw-edf')?.checked;
  const filterEnabled = !!document.getElementById('offline-filter-enable')?.checked;
  const filCsv = filterEnabled && !!document.getElementById('offline-fil-csv')?.checked;
  const filEdf = filterEnabled && !!document.getElementById('offline-fil-edf')?.checked;
  const out = [];
  if (rawCsv) out.push({ kind: 'raw', fmt: 'csv' });
  if (rawEdf) out.push({ kind: 'raw', fmt: 'edf' });
  if (filCsv) out.push({ kind: 'filtered', fmt: 'csv' });
  if (filEdf) out.push({ kind: 'filtered', fmt: 'edf' });
  return out;
}

function readNumber(id, fallback) {
  const el = document.getElementById(id);
  if (!el) return fallback;
  const v = Number(el.value);
  if (!Number.isFinite(v)) return fallback;
  return v;
}

function setDefaultsFromConfig(cfg) {
  const offline = cfg && cfg.offline ? cfg.offline : null;
  const fd = offline && offline.filter_defaults ? offline.filter_defaults : null;
  const low = fd && typeof fd.lowcut_hz_default === 'number' ? fd.lowcut_hz_default : 3.0;
  const high = fd && typeof fd.highcut_hz_default === 'number' ? fd.highcut_hz_default : 50.0;

  const lowEl = document.getElementById('offline-lowcut');
  const highEl = document.getElementById('offline-highcut');
  if (lowEl) lowEl.value = String(low);
  if (highEl) highEl.value = String(high);
}

function fmtSeconds(sec) {
  const v = Number(sec);
  if (!Number.isFinite(v) || v < 0) return '--';
  if (v < 60) return `${v.toFixed(2)}s`;
  const m = Math.floor(v / 60);
  const s = v - m * 60;
  return `${m}m ${s.toFixed(1)}s`;
}

function fmtInt(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return '--';
  return String(Math.trunc(n));
}

function fmtMiB(miB) {
  const v = Number(miB);
  if (!Number.isFinite(v) || v < 0) return '--';
  return v.toFixed(2);
}

function getEegChannelCount(session, dataChannelCount) {
  const names = session && Array.isArray(session.channel_names) ? session.channel_names : [];
  if (names.length) {
    const eegNames = names.filter((name) => !/^(trig|trigger|marker)$/i.test(String(name || '').trim()));
    if (eegNames.length === 8 || eegNames.length === 16) return eegNames.length;
  }
  const count = Number(dataChannelCount);
  if (count === 9 || count === 17) return count - 1;
  return Number.isFinite(count) ? count : null;
}

function tryGetCachedSessionMeta(sid) {
  try {
    const raw = sessionStorage.getItem('bhb_last_eeg_session_meta') || '';
    if (!raw) return null;
    const obj = JSON.parse(raw);
    if (!obj || typeof obj !== 'object') return null;
    if (obj.session_id && String(obj.session_id) === String(sid)) return obj;
  } catch (_) {}
  return null;
}

function cacheSessionMeta(obj) {
  try { sessionStorage.setItem('bhb_last_eeg_session_meta', JSON.stringify(obj || {})); } catch (_) {}
}

function renderMetrics() {
  if (metricsFailed) {
    setMetricsMessage(t('offline.metricsLoadFailed'));
    return;
  }
  if (!metricsState) return;
  setMetricsData({
    samples: t('offline.metricSamplesValue', { n: fmtInt(metricsState.samples) }),
    channels: t('offline.metricChannelsValue', { n: fmtInt(metricsState.eegChannels) }),
    size: `${metricsState.estMiB !== null ? fmtMiB(metricsState.estMiB) : '--'} MiB`,
    duration: metricsState.dataSec !== null ? fmtSeconds(metricsState.dataSec) : '--',
  });
}

function renderNotchHint() {
  const el = document.getElementById('offline-notch-hint');
  if (el) el.textContent = t('offline.notchHint', { hz: notchHz });
}

async function loadAndRenderMetrics(sessionId) {
  if (!sessionId) {
    setMetricsVisible(false);
    return;
  }
  const cached = tryGetCachedSessionMeta(sessionId);
  if (cached) {
    const sr = cached.sampling_rate_hz ? Number(cached.sampling_rate_hz) : null;
    const dataChannels = Array.isArray(cached.channel_names) ? cached.channel_names.length : null;
    const samples = cached.total_samples ? Number(cached.total_samples) : null;
    metricsState = {
      samples,
      eegChannels: getEegChannelCount(cached, dataChannels),
      estMiB: (samples && dataChannels) ? ((samples * dataChannels * 4) / (1024.0 * 1024.0)) : null,
      dataSec: (sr && samples && sr > 0) ? (samples / sr) : null,
    };
    metricsFailed = false;
    renderMetrics();
    setMetricsVisible(true);
  }
  try {
    const res = await offlineSession(sessionId);
    const sess = res && res.session ? res.session : null;
    const d = res && res.derived ? res.derived : null;
    if (sess && sess.session_id) cacheSessionMeta(sess);
    const samples = sess && typeof sess.total_samples === 'number' ? sess.total_samples : null;
    const dataChannels = d && typeof d.channels === 'number' ? d.channels : (sess && Array.isArray(sess.channel_names) ? sess.channel_names.length : null);
    metricsState = {
      samples,
      eegChannels: getEegChannelCount(sess, dataChannels),
      estMiB: (samples && dataChannels) ? ((samples * dataChannels * 4) / (1024.0 * 1024.0)) : null,
      dataSec: d && typeof d.data_duration_sec === 'number' ? d.data_duration_sec : null,
    };
    metricsFailed = false;
    renderMetrics();
    setMetricsVisible(true);
    setSessionInfo({ session_id: sess && sess.session_id ? sess.session_id : sessionId, session_dir: sess && sess.session_dir ? sess.session_dir : getLastSessionDir() });
  } catch (_) {
    if (!cached) {
      metricsFailed = true;
      renderMetrics();
      setMetricsVisible(true);
    }
  }
}

export async function enterOfflinePage() {
  pageActive = true;
  lastSessionId = getLastSessionId();
  const lastSessionDir = getLastSessionDir();
  setStatus(lastSessionId ? 'offline.statusReady' : 'offline.statusNoSession', lastSessionId ? 'success' : 'error');
  setSessionInfo(null);
  setMetricsVisible(false);

  const backBtn = document.getElementById('btn-offline-back');
  const exportBtn = document.getElementById('btn-offline-export');
  const openFolderBtn = document.getElementById('btn-offline-open-folder');
  const filterToggle = document.getElementById('offline-filter-enable');
  const baseRaw = document.getElementById('offline-base-raw');
  const baseFil = document.getElementById('offline-base-filtered');

  setOpenFolderButtonVisible(!!lastSessionId);

  if (baseRaw && !baseRaw.value) baseRaw.value = 'eeg';
  if (baseFil && !baseFil.value) baseFil.value = 'eeg_filtered';

  if (filterToggle) {
    filterToggle.onchange = () => {
      setFilterVisible(!!filterToggle.checked);
    };
    setFilterVisible(!!filterToggle.checked);
  }

  if (backBtn) backBtn.onclick = async () => { await navigate('#mode'); };

  if (openFolderBtn) {
    openFolderBtn.onclick = async () => {
      if (!lastSessionId) return;
      openFolderBtn.disabled = true;
      setStatus('offline.statusOpeningFolder', '');
      try {
        await offlineOpenFolder(lastSessionId);
        setStatus('offline.statusFolderOpened', 'success');
      } catch (e) {
        setStatus('offline.statusOpenFolderFailed', 'error', { error: e && e.message ? e.message : t('offline.errorUnknown') });
      } finally {
        setOpenFolderButtonVisible(!!lastSessionId);
      }
    };
  }

  if (exportBtn) {
    exportBtn.disabled = !lastSessionId;
    exportBtn.onclick = async () => {
      if (!lastSessionId) return;
      const targets = buildTargets();
      if (!targets.length) {
        setStatus('offline.statusNeedTarget', 'error');
        return;
      }

      const filterEnabled = !!document.getElementById('offline-filter-enable')?.checked;
      const wantFiltered = targets.some((target) => target.kind === 'filtered');
      if (wantFiltered && !filterEnabled) {
        setStatus('offline.statusNeedFilterEnable', 'error');
        return;
      }

      const baseNameRaw = String(document.getElementById('offline-base-raw')?.value || 'eeg').trim();
      const baseNameFiltered = String(document.getElementById('offline-base-filtered')?.value || 'eeg_filtered').trim();

      const lowcut = readNumber('offline-lowcut', 3.0);
      const highcut = readNumber('offline-highcut', 50.0);
      if (filterEnabled) {
        if (!(lowcut > 0) || !(highcut > 0) || !(highcut > lowcut)) {
          setStatus('offline.statusBadFilter', 'error');
          return;
        }
      }

      exportBtn.disabled = true;
      setStatus('offline.statusExporting', '');
      try {
        const payload = {
          session_id: lastSessionId,
          base_name_raw: baseNameRaw,
          base_name_filtered: baseNameFiltered,
          targets,
          bandpass: { enabled: filterEnabled, lowcut_hz: lowcut, highcut_hz: highcut },
        };
        const res = await offlineExport(payload);
        const outputs = res && res.result && Array.isArray(res.result.outputs) ? res.result.outputs : [];
        if (!outputs.length) {
          setStatus('offline.statusNoOutput', 'error');
          return;
        }
        setStatus('offline.statusExportOk', 'success');
      } catch (e) {
        setStatus('offline.statusExportFailed', 'error', { error: e && e.message ? e.message : t('offline.errorUnknown') });
      } finally {
        exportBtn.disabled = false;
      }
    };
  }

  try {
    const cfg = await getConfig();
    setDefaultsFromConfig(cfg);
    const notch = cfg && cfg.signal && cfg.signal.notch ? cfg.signal.notch : null;
    notchHz = notch && typeof notch.freq_hz === 'number' ? notch.freq_hz : 50;
  } catch (_) {}
  renderNotchHint();

  if (!lastSessionId) return;
  try {
    setSessionInfo({ session_id: lastSessionId, session_dir: lastSessionDir });
  } catch (_) {}
  await loadAndRenderMetrics(lastSessionId);
}

onLangChange(() => {
  if (!pageActive) return;
  renderStatus();
  renderMetrics();
  renderNotchHint();
});

export async function leaveOfflinePage() {
  pageActive = false;
}
