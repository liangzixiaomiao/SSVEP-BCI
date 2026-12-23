/*
Copyright (c) 2026 BUAA BHB. All rights reserved.

文件功能: EEG 频谱与频带特征视图：展示实时 Welch PSD、频带能量、微分熵及多/单通道切换
作者: Spoon
*/

import {
  getSignalQuality,
  getSignalQualitySnapshot,
  setSignalQuality,
  setSignalQualityManualChannels,
  triggerStart,
  triggerStop,
} from './api.js';
import { createSelectableTopomap } from './impedance_topomap.js';
import { t, onLangChange } from './i18n/i18n.js';

const PSD_DISPLAY_MIN_HZ = 1;
const PSD_DISPLAY_MAX_HZ = 45;
const VARIANCE_TREND_WINDOW_MS = 30000;
const VARIANCE_BANDS_STORAGE_KEY = 'bhb_eeg_variance_bands';
const VARIANCE_YAXIS_FIXED_MAX_KEY = 'bhb_eeg_variance_yaxis_fixed_max_raw';
const VARIANCE_YAXIS_EXPONENT_MIN = -12;
const VARIANCE_YAXIS_EXPONENT_MAX = 12;
const VARIANCE_YAXIS_EXPONENT_STEP = 0.1;
const VARIANCE_YAXIS_FIXED_MAX_DEFAULT = 1e5;

let activePsdView = null;

onLangChange(() => {
  if (activePsdView && !activePsdView.disposed) activePsdView.refreshLocale();
});

const GEAR_SVG = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>';
const CLOSE_SVG = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>';

const FALLBACK_BANDS = [
  { key: 'delta', name: 'Delta', symbol: '', fmin_hz: 1, fmax_hz: 4 },
  { key: 'theta', name: 'Theta', symbol: '', fmin_hz: 4, fmax_hz: 8 },
  { key: 'alpha', name: 'Alpha', symbol: '', fmin_hz: 8, fmax_hz: 13 },
  { key: 'beta', name: 'Beta', symbol: '', fmin_hz: 13, fmax_hz: 30 },
  { key: 'gamma', name: 'Gamma', symbol: '', fmin_hz: 30, fmax_hz: 45 },
];

// 与 attention_monitor.py 保持一致，图例、频谱底色和柱状图共用这组颜色。
// 五色参考 Tableau 分类色：蓝、绿、黄、紫红、红，色相互相错开且明暗有别，避免冷色互混。
const BAND_COLORS = {
  delta: '#4E79A7',
  theta: '#59A14F',
  alpha: '#EDC948',
  beta: '#B07AA1',
  gamma: '#E15759',
};

function escapeHtml(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

function formatHz(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return '--';
  return Number.isInteger(n) ? String(n) : String(Number(n.toFixed(1)));
}

function formatPower(value) {
  const n = Number(value);
  if (!Number.isFinite(n) || n < 0) return '--';
  if (n >= 10000) return n.toExponential(1);
  if (n >= 100) return n.toFixed(1);
  if (n >= 1) return n.toFixed(2);
  return n.toFixed(3);
}

function formatScientific(value, precision = 1) {
  const n = Number(value);
  if (!Number.isFinite(n)) return '--';
  return n.toExponential(precision);
}

function hexToRgba(hex, alpha) {
  const raw = String(hex || '').replace('#', '');
  if (!/^[0-9a-fA-F]{6}$/.test(raw)) return `rgba(56, 189, 248, ${alpha})`;
  const r = Number.parseInt(raw.slice(0, 2), 16);
  const g = Number.parseInt(raw.slice(2, 4), 16);
  const b = Number.parseInt(raw.slice(4, 6), 16);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

export class EegPsdView {
  constructor({
    channelNames,
    triggerEnabled = false,
    triggerActive = null,
    electrodePositions = null,
    electrodeAliases = null,
  }) {
    this.channelNames = Array.isArray(channelNames) ? channelNames.map(String) : [];
    this.mode = 'time';
    // Keep the original default: the frequency view starts with all-channel analysis.
    this.scopeMode = 'average';
    this.bandMetricMode = 'energy';
    // 方差趋势勾选的频带 key 集合：非空时仅展示这些频带并按其数据自动适配 Y 轴；
    // 为空时展示全部频带，Y 轴使用下方滑条的手动量程。默认勾选 delta。
    this.varianceSelectedBands = [FALLBACK_BANDS[0].key];
    this.varianceYAxisFixedMax = VARIANCE_YAXIS_FIXED_MAX_DEFAULT;
    this.activeChannels = this.channelNames.length ? [this.channelNames[0]] : [];
    this.psdWs = null;
    this.varianceWs = null;
    this.psdReconnectTimer = null;
    this.varianceReconnectTimer = null;
    this.psdReconnectAttempt = 0;
    this.varianceReconnectAttempt = 0;
    this.disposed = false;
    this.psdPayload = null;
    this.variancePayload = null;
    this.varianceHistory = [];
    this.channelQuality = null;
    this.qualityPolicy = null;
    this.manualQualityMode = false;
    this.qualityBusy = false;
    this.qualityError = '';
    this.theme = document.documentElement.getAttribute('data-theme') === 'light' ? 'light' : 'dark';

    this.elControls = null;
    this.elTimeView = null;
    this.elPsdView = null;
    this.elToolbar = null;
    this.elScopeControls = null;
    this.elYAxisControls = null;
    this.elSignalTitle = null;
    this.elSpectrumChart = null;
    this.elBandChart = null;
    this.elVarianceChart = null;
    this.elBandTitle = null;
    this.elBandMetricControls = null;
    this.elVarianceLegend = null;
    this.elSettingsPopover = null;
    this.elLegend = null;
    this.elAnalysisModeSection = null;
    this.elVarianceBandControls = null;
    this.elVarianceYAxisRange = null;
    this.elVarianceYAxisPill = null;
    this.elTopomapSection = null;
    this.elQualitySettings = null;
    this.elQualityAutomatic = null;
    this.elQualitySummary = null;
    this.elQualityDetails = null;
    this.elQualityManage = null;
    this.elQualityError = null;

    this.spectrumChart = null;
    this.bandChart = null;
    this.varianceChart = null;
    this.topomap = null;
    this.toggleBtn = null;
    this.settingsToggleBtn = null;
    this.elMapHint = null;
    this.hintWarnTimer = null;
    this.triggerStartBtn = null;
    this.triggerStopBtn = null;
    this.bandMetricButtons = [];
    this.varianceBandChips = [];
    this.onModeChange = null;
    this.legendSignature = '';

    this.triggerEnabled = !!triggerEnabled;
    this.triggerActive = triggerActive === null || triggerActive === undefined ? null : !!triggerActive;
    this.triggerPending = false;
    this.electrodePositions = electrodePositions && typeof electrodePositions === 'object' ? electrodePositions : null;
    this.electrodeAliases = electrodeAliases && typeof electrodeAliases === 'object' ? electrodeAliases : null;
    try {
      const storedBands = localStorage.getItem(VARIANCE_BANDS_STORAGE_KEY);
      if (storedBands !== null) {
        let parsed = null;
        try { parsed = JSON.parse(storedBands); } catch (_) { parsed = null; }
        if (Array.isArray(parsed)) {
          const validKeys = new Set(FALLBACK_BANDS.map((band) => band.key));
          const next = parsed.map(String).filter((key, index, arr) => validKeys.has(key) && arr.indexOf(key) === index);
          this.varianceSelectedBands = next;
        }
      }
      const storedMax = localStorage.getItem(VARIANCE_YAXIS_FIXED_MAX_KEY);
      if (storedMax !== null) {
        const value = Number(storedMax);
        if (Number.isFinite(value) && value > 0) {
          this.varianceYAxisFixedMax = Math.min(
            10 ** VARIANCE_YAXIS_EXPONENT_MAX,
            Math.max(10 ** VARIANCE_YAXIS_EXPONENT_MIN, value),
          );
        }
      }
    } catch (_) {}
  }

  mount({ controlsId, timeViewId, psdViewId, chartId, bandChartId, varianceChartId, toolbarId, scopeControlsId, yAxisControlsId, onModeChange }) {
    this.disposed = false;
    activePsdView = this;
    this.elControls = document.getElementById(controlsId);
    this.elTimeView = document.getElementById(timeViewId);
    this.elPsdView = document.getElementById(psdViewId);
    this.elToolbar = document.getElementById(toolbarId);
    this.elScopeControls = document.getElementById(scopeControlsId);
    this.elYAxisControls = document.getElementById(yAxisControlsId);
    this.elSignalTitle = document.getElementById('eeg-signal-title');
    this.elSpectrumChart = document.getElementById(chartId);
    this.elBandChart = document.getElementById(bandChartId);
    this.elVarianceChart = document.getElementById(varianceChartId);
    this.elBandTitle = document.getElementById('band-power-title');
    this.elBandMetricControls = document.getElementById('band-metric-controls');
    this.elVarianceLegend = document.getElementById('variance-channel-legend');
    this.onModeChange = typeof onModeChange === 'function' ? onModeChange : null;

    this._buildControls();
    this._buildToolbar();
    this._buildSettingsPopover();
    this._buildBandMetricControls();
    this._initTopomap();
    this._syncScopeControls();
    this._initCharts();
    this.setMode(this.mode, true);
    this._loadChannelQuality();
  }

  setTheme(theme) {
    this.theme = String(theme || 'light') === 'light' ? 'light' : 'dark';
    this._renderIfReady();
  }

  /**
   * 语言切换后重渲染本视图的全部动态文案与图表（不重启 WebSocket/采集）。
   */
  refreshLocale() {
    if (this.disposed) return;
    this._renderSignalTitle();
    this._syncButtons();
    if (this.triggerStartBtn) this.triggerStartBtn.textContent = t('psd.triggerStart');
    if (this.triggerStopBtn) this.triggerStopBtn.textContent = t('psd.triggerStop');
    if (this.elLegend) this.elLegend.setAttribute('aria-label', t('psd.bandLegendAria'));
    this.legendSignature = '';
    this._refreshSettingsTexts();
    this._syncBandMetricControls();
    this._renderChannelQuality();
    this._renderIfReady();
  }

  /**
   * 刷新频谱设置弹层中的静态文案（弹层含地形图小组件，不能整体重建）。
   */
  _refreshSettingsTexts() {
    if (this.settingsToggleBtn) this.settingsToggleBtn.title = t('psd.settings');
    if (this.elSettingsHeadTitle) this.elSettingsHeadTitle.textContent = t('psd.settings');
    if (this.elAnalysisLabel) this.elAnalysisLabel.textContent = t('psd.fullChannelAnalysis');
    if (this.elAnalysisSwitch) this.elAnalysisSwitch.title = t('psd.fullChannelHint');
    if (this.scopeToggle) this.scopeToggle.setAttribute('aria-label', t('psd.fullChannelAnalysis'));
    if (this.elVarianceTitle) this.elVarianceTitle.textContent = t('psd.varianceYAxis');
    if (this.elVarianceBandControls) this.elVarianceBandControls.setAttribute('aria-label', t('psd.varianceBandsAria'));
    for (const chip of this.varianceBandChips) {
      chip.input.setAttribute('aria-label', t('psd.varianceBandAria', { band: chip.name }));
    }
    if (this.elVarianceRangeLabel) this.elVarianceRangeLabel.textContent = t('psd.varianceFixedMax');
    if (this.elVarianceYAxisRange) this.elVarianceYAxisRange.setAttribute('aria-label', t('psd.varianceFixedMaxAria'));
    if (this.elSelectChannelsTitle) this.elSelectChannelsTitle.textContent = t('psd.selectChannels');
    if (this.elQualityTitle) this.elQualityTitle.textContent = t('psd.channelQuality');
    if (this.elQualityAutoLabel) this.elQualityAutoLabel.textContent = t('psd.autoExclude');
    if (this.elQualityAutomatic) this.elQualityAutomatic.setAttribute('aria-label', t('psd.autoExclude'));
  }

  _renderSignalTitle() {
    if (!this.elSignalTitle) return;
    this.elSignalTitle.textContent = this.mode === 'psd'
      ? t('psd.signalTitle')
      : t('eeg.signalTitle');
  }

  resize() {
    for (const chart of [this.spectrumChart, this.bandChart, this.varianceChart]) {
      if (!chart) continue;
      try { chart.resize(); } catch (_) {}
    }
  }

  setMode(mode, silent = false) {
    const next = mode === 'psd' ? 'psd' : 'time';
    this.mode = next;
    this._setSettingsPopoverOpen(false);
    if (this.elTimeView) this.elTimeView.classList.toggle('eeg-view--hidden', next !== 'time');
    if (this.elPsdView) this.elPsdView.classList.toggle('eeg-view--hidden', next !== 'psd');
    this._renderSignalTitle();
    this._syncButtons();
    if (!silent && this.onModeChange) this.onModeChange(next);
    if (next === 'psd') this.connect();
    else this.close();
    if (next === 'psd') this._renderIfReady();
    requestAnimationFrame(() => this.resize());
  }

  connect() {
    this._connectStream('psd');
    this._connectStream('variance');
  }

  _connectStream(kind) {
    if (this.disposed || this.mode !== 'psd') return;
    const socketKey = kind === 'variance' ? 'varianceWs' : 'psdWs';
    const timerKey = kind === 'variance' ? 'varianceReconnectTimer' : 'psdReconnectTimer';
    const attemptKey = kind === 'variance' ? 'varianceReconnectAttempt' : 'psdReconnectAttempt';
    if (this[socketKey]) return;
    this._clearReconnectTimer(kind);
    const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
    let socket;
    try {
      socket = new WebSocket(`${proto}://${window.location.host}/ws/${kind}`);
    } catch (_) {
      this._scheduleReconnect(kind);
      return;
    }
    this[socketKey] = socket;
    socket.onmessage = (event) => {
      if (this[socketKey] !== socket || this.disposed || this.mode !== 'psd') return;
      try {
        const msg = JSON.parse(event.data);
        if (kind === 'psd' && msg && msg.type === 'psd_data' && msg.data) {
          this[attemptKey] = 0;
          this.psdPayload = msg.data;
          this._renderIfReady();
        }
        if (kind === 'variance' && msg && msg.type === 'variance_data' && msg.data) {
          this[attemptKey] = 0;
          this.variancePayload = msg.data;
          if (msg.data.quality && typeof msg.data.quality === 'object') {
            this.channelQuality = msg.data.quality;
            this._renderChannelQuality();
          }
          this._appendVarianceHistory(msg.data);
          this._renderIfReady();
        }
      } catch (_) {}
    };
    socket.onclose = () => {
      if (this[socketKey] !== socket) return;
      this[socketKey] = null;
      if (this.mode === 'psd' && !this.disposed) this._scheduleReconnect(kind);
    };
    this[timerKey] = null;
  }

  close() {
    this._clearReconnectTimer('psd');
    this._clearReconnectTimer('variance');
    this.psdReconnectAttempt = 0;
    this.varianceReconnectAttempt = 0;
    for (const key of ['psdWs', 'varianceWs']) {
      const socket = this[key];
      this[key] = null;
      if (socket) {
        try { socket.close(); } catch (_) {}
      }
    }
    this._setSettingsPopoverOpen(false);
  }

  dispose() {
    this.disposed = true;
    if (activePsdView === this) activePsdView = null;
    this.close();
    this._clearMapHintWarn();
    for (const chart of [this.spectrumChart, this.bandChart, this.varianceChart]) {
      if (!chart) continue;
      try { chart.dispose(); } catch (_) {}
    }
    this.spectrumChart = null;
    this.bandChart = null;
    this.varianceChart = null;
    this.topomap = null;
  }

  _clearReconnectTimer(kind) {
    const timerKey = kind === 'variance' ? 'varianceReconnectTimer' : 'psdReconnectTimer';
    if (this[timerKey] === null) return;
    window.clearTimeout(this[timerKey]);
    this[timerKey] = null;
  }

  _scheduleReconnect(kind) {
    const socketKey = kind === 'variance' ? 'varianceWs' : 'psdWs';
    const timerKey = kind === 'variance' ? 'varianceReconnectTimer' : 'psdReconnectTimer';
    const attemptKey = kind === 'variance' ? 'varianceReconnectAttempt' : 'psdReconnectAttempt';
    if (this.disposed || this.mode !== 'psd' || this[socketKey] || this[timerKey] !== null) return;
    const delayMs = Math.min(5000, 750 * (2 ** Math.min(this[attemptKey], 3)));
    this[attemptKey] += 1;
    this[timerKey] = window.setTimeout(() => {
      this[timerKey] = null;
      this._connectStream(kind);
    }, delayMs);
  }

  _buildControls() {
    if (!this.elControls) return;
    this.elControls.innerHTML = '';
    const wrap = document.createElement('div');
    wrap.className = 'eeg-view-controls-row';

    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'btn btn--ghost eeg-mode-toggle-btn';
    btn.setAttribute('aria-pressed', 'false');
    btn.setAttribute('data-i18n', 'psd.modeToggle');
    btn.textContent = t('psd.modeToggle');
    btn.onclick = () => this.setMode(this.mode === 'psd' ? 'time' : 'psd');
    wrap.appendChild(btn);

    const btnStart = document.createElement('button');
    btnStart.type = 'button';
    btnStart.className = 'btn btn--ghost eeg-view-btn eeg-trigger-start-btn';
    btnStart.setAttribute('data-i18n', 'psd.triggerStart');
    btnStart.textContent = t('psd.triggerStart');
    btnStart.onclick = async () => this._sendTriggerStart();
    wrap.appendChild(btnStart);

    const btnStop = document.createElement('button');
    btnStop.type = 'button';
    btnStop.className = 'btn btn--ghost eeg-view-btn eeg-trigger-stop-btn';
    btnStop.setAttribute('data-i18n', 'psd.triggerStop');
    btnStop.textContent = t('psd.triggerStop');
    btnStop.onclick = async () => this._sendTriggerStop();
    wrap.appendChild(btnStop);

    this.elControls.appendChild(wrap);
    this.toggleBtn = btn;
    this.triggerStartBtn = btnStart;
    this.triggerStopBtn = btnStop;
    this._syncTriggerButtons();
  }

  _buildToolbar() {
    if (!this.elToolbar) return;
    this.elToolbar.innerHTML = '';
    if (this.elScopeControls) this.elScopeControls.innerHTML = '';
    const row = document.createElement('div');
    row.className = 'band-toolbar-row';

    const legend = document.createElement('div');
    legend.className = 'band-legend';
    legend.setAttribute('aria-label', t('psd.bandLegendAria'));

    const metaArea = document.createElement('div');
    metaArea.className = 'spectrum-toolbar-meta';
    metaArea.appendChild(legend);

    row.appendChild(metaArea);
    this.elToolbar.appendChild(row);

    this.elLegend = legend;
    this._renderBandLegend(FALLBACK_BANDS);
  }

  _buildSettingsPopover() {
    const wrap = this.elScopeControls;
    if (!wrap) return;
    wrap.innerHTML = '';

    const toggleBtn = document.createElement('button');
    toggleBtn.type = 'button';
    toggleBtn.className = 'btn btn--sm btn--icon btn--ghost eeg-settings-toggle-btn';
    toggleBtn.innerHTML = GEAR_SVG;
    toggleBtn.title = t('psd.settings');
    toggleBtn.setAttribute('aria-expanded', 'false');
    wrap.appendChild(toggleBtn);

    const popover = document.createElement('aside');
    popover.className = 'eeg-settings-popover eeg-psd-settings-popover';
    popover.hidden = true;

    const head = document.createElement('div');
    head.className = 'eeg-settings-popover-head';
    const headTitle = document.createElement('div');
    headTitle.className = 'band-panel-title';
    headTitle.textContent = t('psd.settings');
    head.appendChild(headTitle);
    popover.appendChild(head);

    const body = document.createElement('div');
    body.className = 'eeg-settings-popover-body';

    const analysisRow = document.createElement('div');
    analysisRow.className = 'eeg-settings-row eeg-analysis-mode-row';
    const analysisLabel = document.createElement('span');
    analysisLabel.className = 'eeg-settings-label';
    analysisLabel.textContent = t('psd.fullChannelAnalysis');
    const analysisSwitch = document.createElement('label');
    analysisSwitch.className = 'ios-switch';
    analysisSwitch.title = t('psd.fullChannelHint');
    const analysisInput = document.createElement('input');
    analysisInput.type = 'checkbox';
    analysisInput.checked = this.scopeMode === 'average';
    analysisInput.setAttribute('role', 'switch');
    analysisInput.setAttribute('aria-label', t('psd.fullChannelAnalysis'));
    analysisInput.onchange = () => this._setScopeMode(analysisInput.checked ? 'average' : 'channel');
    const analysisSlider = document.createElement('span');
    analysisSlider.className = 'ios-slider';
    analysisSwitch.append(analysisInput, analysisSlider);
    analysisRow.append(analysisLabel, analysisSwitch);
    body.appendChild(analysisRow);

    const varianceSection = document.createElement('div');
    varianceSection.className = 'eeg-settings-section eeg-variance-yaxis-section';
    const varianceTitle = document.createElement('div');
    varianceTitle.className = 'eeg-settings-section-title';
    varianceTitle.textContent = t('psd.varianceYAxis');
    varianceSection.appendChild(varianceTitle);

    // 频带多选：勾选的频带参与曲线展示并按其数据自动适配 Y 轴；全部取消则切到手动量程。
    const chipWrap = document.createElement('div');
    chipWrap.className = 'variance-band-chips';
    chipWrap.setAttribute('role', 'group');
    chipWrap.setAttribute('aria-label', t('psd.varianceBandsAria'));
    this.varianceBandChips = [];
    FALLBACK_BANDS.forEach((band) => {
      const bandColor = BAND_COLORS[band.key] || '#38BDF8';
      const chip = document.createElement('label');
      chip.className = 'variance-band-chip';
      chip.style.setProperty('--band-color', bandColor);
      chip.style.setProperty('--band-color-soft', hexToRgba(bandColor, 0.16));
      chip.title = `${band.name} ${formatHz(band.fmin_hz)}–${formatHz(band.fmax_hz)} Hz`;
      const input = document.createElement('input');
      input.type = 'checkbox';
      input.checked = this.varianceSelectedBands.includes(band.key);
      input.setAttribute('aria-label', t('psd.varianceBandAria', { band: band.name }));
      const text = document.createElement('span');
      text.className = 'variance-band-chip-text';
      text.textContent = band.name;
      chip.append(input, text);
      chipWrap.appendChild(chip);
      this.varianceBandChips.push({ key: band.key, input, name: band.name });
      input.onchange = () => {
        const selected = new Set(this.varianceSelectedBands);
        if (input.checked) selected.add(band.key);
        else selected.delete(band.key);
        this.varianceSelectedBands = FALLBACK_BANDS
          .map((item) => item.key)
          .filter((key) => selected.has(key));
        try { localStorage.setItem(VARIANCE_BANDS_STORAGE_KEY, JSON.stringify(this.varianceSelectedBands)); } catch (_) {}
        this._syncVarianceYAxisUi();
        this._renderIfReady();
      };
    });
    varianceSection.appendChild(chipWrap);

    const varianceRangeRow = document.createElement('div');
    varianceRangeRow.className = 'eeg-settings-row';
    const varianceRangeLabel = document.createElement('span');
    varianceRangeLabel.className = 'eeg-settings-label';
    varianceRangeLabel.textContent = t('psd.varianceFixedMax');
    const varianceRangeInput = document.createElement('input');
    varianceRangeInput.type = 'range';
    varianceRangeInput.min = String(VARIANCE_YAXIS_EXPONENT_MIN);
    varianceRangeInput.max = String(VARIANCE_YAXIS_EXPONENT_MAX);
    varianceRangeInput.step = String(VARIANCE_YAXIS_EXPONENT_STEP);
    varianceRangeInput.value = String(Math.log10(this.varianceYAxisFixedMax));
    varianceRangeInput.setAttribute('aria-label', t('psd.varianceFixedMaxAria'));
    const variancePill = document.createElement('span');
    variancePill.className = 'eeg-settings-pill';
    variancePill.textContent = formatScientific(this.varianceYAxisFixedMax);
    varianceRangeRow.append(varianceRangeLabel, varianceRangeInput, variancePill);
    varianceSection.appendChild(varianceRangeRow);
    body.appendChild(varianceSection);

    this.elVarianceBandControls = chipWrap;
    this.elVarianceYAxisRange = varianceRangeInput;
    this.elVarianceYAxisPill = variancePill;

    varianceRangeInput.oninput = () => {
      const exponent = Number(varianceRangeInput.value);
      if (!Number.isFinite(exponent)) return;
      const clampedExponent = Math.min(
        VARIANCE_YAXIS_EXPONENT_MAX,
        Math.max(VARIANCE_YAXIS_EXPONENT_MIN, exponent),
      );
      this.varianceYAxisFixedMax = 10 ** clampedExponent;
      varianceRangeInput.value = String(clampedExponent);
      variancePill.textContent = formatScientific(this.varianceYAxisFixedMax);
      try { localStorage.setItem(VARIANCE_YAXIS_FIXED_MAX_KEY, String(this.varianceYAxisFixedMax)); } catch (_) {}
      // 仅在手动量程模式（无勾选频带）下滑杆才影响图表。
      if (!this.varianceSelectedBands.length) this._renderIfReady();
    };
    this._syncVarianceYAxisUi();

    const sec2 = document.createElement('div');
    sec2.className = 'eeg-settings-section eeg-settings-topomap-section';
    const sec2Title = document.createElement('div');
    sec2Title.className = 'eeg-settings-section-title';
    sec2Title.textContent = t('psd.selectChannels');
    sec2.appendChild(sec2Title);

    const mapHint = document.createElement('div');
    mapHint.className = 'eeg-settings-hint';
    mapHint.textContent = t('psd.mapHintDefault');
    sec2.appendChild(mapHint);

    const mapWrap = document.createElement('div');
    mapWrap.className = 'band-channel-map topomap-canvas';
    const mapHost = document.createElement('div');
    mapHost.id = 'band-channel-topomap';
    mapHost.className = 'topomap-svg band-power-map';
    mapWrap.appendChild(mapHost);
    sec2.appendChild(mapWrap);

    const quality = document.createElement('div');
    quality.className = 'eeg-quality-settings';
    quality.hidden = this.scopeMode !== 'average';

    const qualityTitle = document.createElement('div');
    qualityTitle.className = 'eeg-settings-section-title eeg-quality-settings-title';
    qualityTitle.textContent = t('psd.channelQuality');
    quality.appendChild(qualityTitle);

    const automaticRow = document.createElement('label');
    automaticRow.className = 'eeg-quality-toggle-row';
    const automaticLabel = document.createElement('span');
    automaticLabel.textContent = t('psd.autoExclude');
    const automaticInput = document.createElement('input');
    automaticInput.type = 'checkbox';
    automaticInput.setAttribute('aria-label', t('psd.autoExclude'));
    automaticInput.onchange = () => this._setQualityAutomatic(automaticInput.checked);
    automaticRow.append(automaticLabel, automaticInput);
    quality.appendChild(automaticRow);

    const summary = document.createElement('div');
    summary.className = 'eeg-quality-summary-line';
    summary.textContent = t('psd.qualitySummary', { valid: '--', total: '--' });
    quality.appendChild(summary);

    const details = document.createElement('div');
    details.className = 'eeg-quality-details';
    details.textContent = t('psd.qualityWaiting');
    quality.appendChild(details);

    const manage = document.createElement('button');
    manage.type = 'button';
    manage.className = 'btn btn--ghost eeg-quality-manage-btn';
    manage.setAttribute('data-i18n', 'psd.manageManual');
    manage.textContent = t('psd.manageManual');
    manage.setAttribute('aria-pressed', 'false');
    manage.onclick = () => this._setManualQualityMode(!this.manualQualityMode);
    quality.appendChild(manage);

    const error = document.createElement('div');
    error.className = 'eeg-quality-error';
    error.hidden = true;
    error.setAttribute('role', 'status');
    quality.appendChild(error);

    sec2.appendChild(quality);
    body.appendChild(sec2);

    popover.appendChild(body);
    wrap.appendChild(popover);

    toggleBtn.onclick = () => this._setSettingsPopoverOpen(popover.hidden);

    this.settingsToggleBtn = toggleBtn;
    this.elSettingsPopover = popover;
    this.elSettingsHeadTitle = headTitle;
    this.elAnalysisLabel = analysisLabel;
    this.elAnalysisSwitch = analysisSwitch;
    this.elVarianceTitle = varianceTitle;
    this.elVarianceRangeLabel = varianceRangeLabel;
    this.elSelectChannelsTitle = sec2Title;
    this.elQualityTitle = qualityTitle;
    this.elQualityAutoLabel = automaticLabel;
    this.elMapHint = mapHint;
    this.elAnalysisModeSection = analysisRow;
    this.elVarianceYAxisRange = varianceRangeInput;
    this.elVarianceYAxisPill = variancePill;
    this.elTopomapSection = sec2;
    this.scopeToggle = analysisInput;
    this.elQualitySettings = quality;
    this.elQualityAutomatic = automaticInput;
    this.elQualitySummary = summary;
    this.elQualityDetails = details;
    this.elQualityManage = manage;
    this.elQualityError = error;
  }

  /**
   * 同步方差趋势 Y 轴设置区状态：
   * 勾选频带时滑杆禁用并置灰、提示自动量程；全部取消时滑杆启用、提示手动量程。
   */
  _syncVarianceYAxisUi() {
    const auto = this.varianceSelectedBands.length > 0;
    for (const chip of this.varianceBandChips) {
      chip.input.checked = this.varianceSelectedBands.includes(chip.key);
    }
    if (this.elVarianceYAxisRange) this.elVarianceYAxisRange.disabled = auto;
    if (this.elVarianceYAxisPill) {
      this.elVarianceYAxisPill.classList.toggle('is-dim', auto);
      this.elVarianceYAxisPill.textContent = formatScientific(this.varianceYAxisFixedMax);
    }
    const rangeRow = this.elVarianceYAxisRange
      ? this.elVarianceYAxisRange.closest('.eeg-settings-row')
      : null;
    if (rangeRow) rangeRow.classList.toggle('is-dim', auto);
  }

  _buildBandMetricControls() {
    if (!this.elBandMetricControls) return;
    this.elBandMetricControls.innerHTML = '';
    this.bandMetricButtons = [];

    const options = [
      { key: 'energy', label: '%' },
      { key: 'de', label: 'DE' },
    ];
    for (const option of options) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'btn seg-btn band-metric-btn';
      button.dataset.metric = option.key;
      button.textContent = option.label;
      button.onclick = () => this._setBandMetricMode(option.key);
      this.elBandMetricControls.appendChild(button);
      this.bandMetricButtons.push(button);
    }
    this._syncBandMetricControls();
  }

  _setBandMetricMode(mode) {
    const next = ['energy', 'de'].includes(mode) ? mode : 'energy';
    if (this.bandMetricMode === next) return;
    this.bandMetricMode = next;
    this._syncBandMetricControls();
    this._renderIfReady();
  }

  _syncBandMetricControls() {
    const titles = {
      energy: t('psd.bandTitle'),
      de: t('psd.bandTitleDe'),
    };
    const ariaLabels = {
      energy: t('psd.metricEnergyAria'),
      de: t('psd.metricDeAria'),
    };
    const btnTitles = {
      energy: t('psd.metricEnergyTitle'),
      de: t('psd.metricDeTitle'),
    };
    if (this.elBandTitle) {
      this.elBandTitle.textContent = titles[this.bandMetricMode] || titles.energy;
    }
    for (const button of this.bandMetricButtons) {
      const metricKey = button.dataset.metric;
      const active = metricKey === this.bandMetricMode;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-pressed', active ? 'true' : 'false');
      if (ariaLabels[metricKey]) button.setAttribute('aria-label', ariaLabels[metricKey]);
      if (btnTitles[metricKey]) button.title = btnTitles[metricKey];
    }
  }

  _initTopomap() {
    const host = document.getElementById('band-channel-topomap');
    this.topomap = createSelectableTopomap(
      host,
      this.channelNames,
      this.electrodePositions,
      this.electrodeAliases,
      { maxCount: 2, minCount: 1, onReject: () => this._flashMapHintWarn() },
    );
    if (!this.topomap) return;
    this.topomap.setOnSelect((list) => this._setActiveChannels(list));
    this.topomap.setOnManualToggle((name) => this._toggleManualQualityChannel(name));
    this.topomap.setSelected(this.activeChannels);
    this._syncTopomapQuality();
  }

  _syncTopomapQuality() {
    if (!this.topomap) return;
    // 全通道平均模式下图表展示的是平均结果，不应再保留双通道对比的选中色环。
    this.topomap.setSelectionVisible(this.scopeMode !== 'average');
    this.topomap.setQuality(this.scopeMode === 'average' ? this.channelQuality : null);
  }

  async _loadChannelQuality() {
    try {
      const [policy, snapshot] = await Promise.all([
        getSignalQuality(),
        getSignalQualitySnapshot(),
      ]);
      if (this.disposed) return;
      this.qualityPolicy = policy && typeof policy === 'object' ? policy : {};
      this.channelQuality = snapshot && typeof snapshot === 'object' ? snapshot : null;
      this.qualityError = '';
    } catch (error) {
      if (this.disposed) return;
      this.qualityError = error instanceof Error ? error.message : 'psd.qualityLoadFailed';
    }
    this._renderChannelQuality();
  }

  async _setQualityAutomatic(enabled) {
    if (this.qualityBusy) return;
    this.qualityBusy = true;
    this.qualityError = '';
    this._renderChannelQuality();
    try {
      const policy = await setSignalQuality({ automatic_enabled: !!enabled });
      if (this.disposed) return;
      this.qualityPolicy = policy && typeof policy === 'object' ? policy : {};
      if (this.channelQuality) this.channelQuality.automatic_enabled = !!enabled;
    } catch (error) {
      if (this.disposed) return;
      this.qualityError = error instanceof Error ? error.message : 'psd.autoExcludeFailed';
    } finally {
      this.qualityBusy = false;
      this._renderChannelQuality();
    }
  }

  _setManualQualityMode(enabled) {
    this.manualQualityMode = !!enabled;
    this.qualityError = '';
    if (this.topomap) {
      this.topomap.setInteractionMode(this.manualQualityMode ? 'manual-quality' : 'select');
    }
    this._syncScopeControls();
    this._renderChannelQuality();
  }

  async _toggleManualQualityChannel(name) {
    if (!this.manualQualityMode || this.qualityBusy) return;
    const snapshot = this.channelQuality && typeof this.channelQuality === 'object'
      ? this.channelQuality
      : {};
    const current = Array.isArray(snapshot.manual_excluded_channels)
      ? snapshot.manual_excluded_channels.map(String)
      : [];
    const next = current.includes(name)
      ? current.filter((item) => item !== name)
      : [...current, name];
    this.qualityBusy = true;
    this.qualityError = '';
    this._renderChannelQuality();
    try {
      const result = await setSignalQualityManualChannels(next);
      if (this.disposed) return;
      this.channelQuality = result && typeof result === 'object' ? result : snapshot;
    } catch (error) {
      if (this.disposed) return;
      this.qualityError = error instanceof Error ? error.message : 'psd.manualExcludeFailed';
    } finally {
      this.qualityBusy = false;
      if (!this.disposed) this._renderChannelQuality();
    }
  }

  _renderChannelQuality() {
    const snapshot = this.channelQuality && typeof this.channelQuality === 'object'
      ? this.channelQuality
      : {};
    const policy = this.qualityPolicy && typeof this.qualityPolicy === 'object'
      ? this.qualityPolicy
      : {};
    const automaticEnabled = typeof snapshot.automatic_enabled === 'boolean'
      ? snapshot.automatic_enabled
      : !!policy.automatic_enabled;
    const total = Number.isFinite(Number(snapshot.total_channel_count))
      ? Number(snapshot.total_channel_count)
      : this.channelNames.length;
    const valid = Number.isFinite(Number(snapshot.valid_channel_count))
      ? Number(snapshot.valid_channel_count)
      : total;
    const automatic = Array.isArray(snapshot.automatic_bad_channels)
      ? snapshot.automatic_bad_channels.map(String)
      : [];
    const manual = Array.isArray(snapshot.manual_excluded_channels)
      ? snapshot.manual_excluded_channels.map(String)
      : [];
    if (this.elQualityAutomatic) {
      this.elQualityAutomatic.checked = automaticEnabled;
      this.elQualityAutomatic.disabled = this.qualityBusy;
    }
    if (this.elQualitySummary) {
      this.elQualitySummary.textContent = t('psd.qualitySummary', { valid, total });
    }
    if (this.elQualityDetails) {
      if (snapshot.ready === false) {
        this.elQualityDetails.textContent = t('psd.qualityWarmingUp');
      } else {
        this.elQualityDetails.innerHTML = '';
        const sep = t('psd.listSep');
        const automaticRow = document.createElement('div');
        automaticRow.className = 'eeg-quality-details-row';
        automaticRow.textContent = t('psd.autoExcludedRow', { list: automatic.length ? automatic.join(sep) : t('psd.none') });
        const manualRow = document.createElement('div');
        manualRow.className = 'eeg-quality-details-row';
        manualRow.textContent = t('psd.manualExcludedRow', { list: manual.length ? manual.join(sep) : t('psd.none') });
        this.elQualityDetails.append(automaticRow, manualRow);
      }
    }
    if (this.elQualityManage) {
      this.elQualityManage.disabled = this.qualityBusy;
      this.elQualityManage.classList.toggle('is-active', this.manualQualityMode);
      this.elQualityManage.setAttribute('aria-pressed', this.manualQualityMode ? 'true' : 'false');
      this.elQualityManage.textContent = this.manualQualityMode ? t('psd.manageDone') : t('psd.manageManual');
    }
    if (this.elQualityError) {
      this.elQualityError.hidden = !this.qualityError;
      this.elQualityError.textContent = this.qualityError.startsWith('psd.') ? t(this.qualityError) : this.qualityError;
    }
    if (this.elMapHint && this.manualQualityMode) {
      this.elMapHint.textContent = t('psd.mapHintManual');
      this.elMapHint.classList.remove('is-warn');
    } else if (this.elMapHint && this.hintWarnTimer === null) {
      this._restoreMapHint();
    }
    this._syncTopomapQuality();
  }

  _setSettingsPopoverOpen(open) {
    const shouldOpen = !!open;
    if (this.elSettingsPopover) this.elSettingsPopover.hidden = !shouldOpen;
    if (this.settingsToggleBtn) {
      this.settingsToggleBtn.innerHTML = shouldOpen ? CLOSE_SVG : GEAR_SVG;
      this.settingsToggleBtn.setAttribute('aria-expanded', shouldOpen ? 'true' : 'false');
    }
    if (shouldOpen && this.topomap) this.topomap.setSelected(this.activeChannels);
    if (!shouldOpen) {
      this._setManualQualityMode(false);
      this._clearMapHintWarn();
    }
  }

  _setScopeMode(mode) {
    const next = mode === 'channel' ? 'channel' : 'average';
    this.scopeMode = next;
    if (!this.activeChannels.length && this.channelNames.length) this.activeChannels = [this.channelNames[0]];
    this._syncScopeControls();
    this._renderIfReady();
    requestAnimationFrame(() => this.resize());
  }

  _syncScopeControls() {
    const isFullChannel = this.scopeMode === 'average';
    if (this.scopeToggle) this.scopeToggle.checked = isFullChannel;
    if (this.elTopomapSection) {
      this.elTopomapSection.classList.toggle('is-dim', isFullChannel && !this.manualQualityMode);
    }
    if (this.elQualitySettings) this.elQualitySettings.hidden = !isFullChannel;
    if (!isFullChannel && this.manualQualityMode) {
      this.manualQualityMode = false;
      if (this.topomap) this.topomap.setInteractionMode('select');
    }
    this._syncTopomapQuality();
    if (this.elMapHint && this.hintWarnTimer === null && !this.manualQualityMode) {
      this._restoreMapHint();
    }
  }

  _initCharts() {
    if (!window.echarts || typeof window.echarts.init !== 'function') return;
    if (this.elSpectrumChart) this.spectrumChart = window.echarts.init(this.elSpectrumChart, null, { renderer: 'canvas' });
    if (this.elBandChart) this.bandChart = window.echarts.init(this.elBandChart, null, { renderer: 'canvas' });
    if (this.elVarianceChart) this.varianceChart = window.echarts.init(this.elVarianceChart, null, { renderer: 'canvas' });
    this._renderWaitingCharts(t('psd.waitingSpectrum'));
  }

  _setActiveChannels(list) {
    const names = (Array.isArray(list) ? list : [list])
      .map((name) => String(name || ''))
      .filter((name, index, arr) => (
        name && this.channelNames.includes(name) && arr.indexOf(name) === index
      ));
    if (!names.length) return;
    this.activeChannels = names;
    if (this.topomap) this.topomap.setSelected(names);
    this._renderIfReady();
  }

  _flashMapHintWarn() {
    if (!this.elMapHint) return;
    if (this.hintWarnTimer !== null) window.clearTimeout(this.hintWarnTimer);
    this.elMapHint.textContent = t('psd.mapHintWarn');
    this.elMapHint.classList.add('is-warn');
    this.hintWarnTimer = window.setTimeout(() => {
      this.hintWarnTimer = null;
      this._restoreMapHint();
    }, 1200);
  }

  _restoreMapHint() {
    if (!this.elMapHint) return;
    this.elMapHint.textContent = this.scopeMode === 'average'
      ? t('psd.mapHintFullChannel')
      : t('psd.mapHintDefault');
    this.elMapHint.classList.remove('is-warn');
  }

  _clearMapHintWarn() {
    if (this.hintWarnTimer !== null) {
      window.clearTimeout(this.hintWarnTimer);
      this.hintWarnTimer = null;
    }
    this._restoreMapHint();
  }

  _syncButtons() {
    const isMonitor = this.mode === 'psd';
    if (this.toggleBtn) {
      this.toggleBtn.setAttribute('aria-pressed', isMonitor ? 'true' : 'false');
      this.toggleBtn.textContent = t('psd.modeToggle');
    }
    if (this.elToolbar) this.elToolbar.style.display = isMonitor ? '' : 'none';
    if (this.elScopeControls) this.elScopeControls.hidden = !isMonitor;
    if (this.elYAxisControls) this.elYAxisControls.hidden = isMonitor;
    this._syncTriggerButtons();
  }

  _syncTriggerButtons() {
    const enabled = !!this.triggerEnabled;
    const active = this.triggerActive;
    const pending = !!this.triggerPending;
    if (this.triggerStartBtn) this.triggerStartBtn.disabled = !enabled || pending || active === true;
    if (this.triggerStopBtn) this.triggerStopBtn.disabled = !enabled || pending || active === false;
  }

  async _sendTriggerStart() {
    if (!this.triggerEnabled || this.triggerPending) return;
    this.triggerPending = true;
    this._syncTriggerButtons();
    try {
      await triggerStart();
      this.triggerActive = true;
    } catch (error) {
      try { console.warn(error); } catch (_) {}
    } finally {
      this.triggerPending = false;
      this._syncTriggerButtons();
    }
  }

  async _sendTriggerStop() {
    if (!this.triggerEnabled || this.triggerPending) return;
    this.triggerPending = true;
    this._syncTriggerButtons();
    try {
      await triggerStop();
      this.triggerActive = false;
    } catch (error) {
      try { console.warn(error); } catch (_) {}
    } finally {
      this.triggerPending = false;
      this._syncTriggerButtons();
    }
  }

  _appendVarianceHistory(payload) {
    if (!payload || !payload.warmup || !payload.warmup.ready) return;
    const timestamp = Number(payload.ts);
    const tsMs = Number.isFinite(timestamp) ? timestamp * 1000 : Date.now();
    const average = Array.isArray(payload.average) ? payload.average.map(Number) : [];
    const channels = {};
    if (payload.channels && typeof payload.channels === 'object') {
      for (const [name, values] of Object.entries(payload.channels)) {
        if (Array.isArray(values)) channels[name] = values.map(Number);
      }
    }
    this.varianceHistory.push({ tsMs, average, channels });
    const cutoff = tsMs - VARIANCE_TREND_WINDOW_MS;
    this.varianceHistory = this.varianceHistory.filter((entry) => entry.tsMs >= cutoff);
  }

  _varianceSources() {
    if (this.scopeMode === 'average') return [{ name: t('psd.allChannelAvg'), key: 'average' }];
    return this.activeChannels.map((name) => ({ name, key: name }));
  }

  /**
   * 渲染方差趋势标题栏的通道线型说明。
   * 双通道对比时图中“颜色=频段、线型=通道”，因此图例只用统一中性色展示
   * 实线/虚线样例与对应通道名，避免与频段颜色混淆。
   * 参数 sources 为 _varianceSources() 的返回值。
   */
  _renderVarianceChannelLegend(sources) {
    const el = this.elVarianceLegend;
    if (!el) return;
    const list = Array.isArray(sources) ? sources : [];
    if (list.length < 2) {
      el.hidden = true;
      el.innerHTML = '';
      el.dataset.signature = '';
      return;
    }
    const signature = list.map((source) => source.name).join('|');
    if (el.dataset.signature === signature) return;
    el.dataset.signature = signature;
    el.innerHTML = '';
    list.forEach((source, index) => {
      const item = document.createElement('span');
      item.className = 'variance-channel-item';
      // 用内联 SVG 绘制线型样例，显式控制点划间隔，避免 CSS dashed 在短线条上退化成实线。
      const svgNs = 'http://www.w3.org/2000/svg';
      const swatch = document.createElementNS(svgNs, 'svg');
      swatch.setAttribute('class', 'variance-channel-swatch');
      swatch.setAttribute('viewBox', '0 0 28 8');
      swatch.setAttribute('aria-hidden', 'true');
      const line = document.createElementNS(svgNs, 'line');
      line.setAttribute('x1', '1');
      line.setAttribute('y1', '4');
      line.setAttribute('x2', '27');
      line.setAttribute('y2', '4');
      // 虚线样例与图内第二通道曲线使用相同的点划间隔。
      if (index === 1) line.setAttribute('stroke-dasharray', '5 3.5');
      swatch.appendChild(line);
      const label = document.createElement('span');
      label.textContent = source.name;
      item.append(swatch, label);
      el.appendChild(item);
    });
    el.hidden = false;
  }

  _renderVarianceChart(bands) {
    if (!this.varianceChart) return;
    this._renderVarianceChannelLegend(this._varianceSources());
    if (!this.varianceHistory.length) {
      this.varianceChart.setOption(this._waitingOption(t('psd.waitingVariance')), true, false);
      return;
    }
    const colors = this._chartTheme();
    const sources = this._varianceSources();
    const latestTs = this.varianceHistory[this.varianceHistory.length - 1].tsMs;
    // 勾选了频带时只展示这些频带并按其数据自动适配量程；未勾选时展示全部频带并使用手动量程。
    const autoRange = this.varianceSelectedBands.length > 0;
    const visibleBands = bands
      .map((band, bandIndex) => ({ band, bandIndex }))
      .filter((item) => !autoRange || this.varianceSelectedBands.includes(item.band.key));
    const series = [];
    let observedMax = 0;
    sources.forEach((source, sourceIndex) => {
      visibleBands.forEach(({ band, bandIndex }) => {
        const data = this.varianceHistory.map((entry) => {
          const values = source.key === 'average' ? entry.average : entry.channels[source.key];
          const value = Array.isArray(values) ? Number(values[bandIndex]) : NaN;
          return Number.isFinite(value)
            ? [(entry.tsMs - latestTs) / 1000, value]
            : null;
        }).filter(Boolean);
        for (const point of data) {
          const value = Number(point[1]);
          if (Number.isFinite(value)) observedMax = Math.max(observedMax, value);
        }
        series.push({
          name: sources.length > 1 ? `${source.name} · ${band.name}` : band.name,
          type: 'line',
          data,
          showSymbol: false,
          smooth: 0.12,
          connectNulls: false,
          lineStyle: {
            width: sourceIndex === 0 ? 2 : 1.8,
            // 第二通道使用与标题图例一致的自定义点划间隔，默认 dashed 在细线上不明显。
            type: sourceIndex === 0 ? 'solid' : [5, 3.5],
            color: BAND_COLORS[band.key] || '#38BDF8',
          },
          itemStyle: { color: BAND_COLORS[band.key] || '#38BDF8' },
        });
      });
    });
    const yAxisMax = autoRange
      ? (observedMax > 0 ? observedMax * 1.25 : 1)
      : Math.max(10 ** VARIANCE_YAXIS_EXPONENT_MIN, Number(this.varianceYAxisFixedMax) || VARIANCE_YAXIS_FIXED_MAX_DEFAULT);
    this.varianceChart.setOption({
      backgroundColor: 'transparent',
      grid: { top: 18, right: 18, bottom: 42, left: 58, containLabel: false },
      legend: { show: false },
      tooltip: {
        trigger: 'axis',
        backgroundColor: colors.tooltipBg,
        borderColor: colors.tooltipBorder,
        textStyle: { color: colors.axis },
        formatter: (params) => {
          const items = Array.isArray(params) ? params : [params];
          if (!items.length) return '';
          const seconds = Number(items[0].value[0]);
          const heading = seconds >= -0.05
            ? t('psd.tooltipNow')
            : t('psd.tooltipSecondsAgo', { seconds: Math.abs(seconds).toFixed(1) });
          const rows = items.map((item) => `${item.marker || ''}${escapeHtml(item.seriesName)}: <strong>${formatScientific(item.value[1])}</strong>`).join('<br>');
          return `<div class="band-tooltip-title">${heading}</div>${rows}`;
        },
      },
      xAxis: {
        type: 'value',
        min: -30,
        max: 0,
        axisLine: { lineStyle: { color: colors.split } },
        axisTick: { show: false },
        axisLabel: { color: colors.axis, formatter: (value) => (Number(value) === 0 ? t('psd.axisNow') : `${Math.abs(Number(value))}s`) },
        splitLine: { lineStyle: { color: colors.split, type: 'dashed' } },
      },
      yAxis: {
        type: 'value',
        min: 0,
        max: yAxisMax,
        scale: false,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: colors.axis, formatter: (value) => formatScientific(value, 1) },
        splitLine: { lineStyle: { color: colors.split, type: 'dashed' } },
      },
      series,
      animation: false,
    }, true, false);
  }

  _bandsFromPayload() {
    const raw = this.psdPayload && this.psdPayload.band_power
      ? this.psdPayload.band_power.bands
      : (this.variancePayload ? this.variancePayload.bands : null);
    if (!Array.isArray(raw) || !raw.length) return FALLBACK_BANDS;
    return raw.map((band, index) => ({
      key: String(band && band.key ? band.key : `band-${index}`),
      name: String(band && band.name ? band.name : `Band ${index + 1}`),
      symbol: String(band && band.symbol ? band.symbol : ''),
      fmin_hz: Number(band && band.fmin_hz),
      fmax_hz: Number(band && band.fmax_hz),
    }));
  }

  _renderBandLegend(bands) {
    if (!this.elLegend) return;
    const signature = bands.map((band) => `${band.key}:${band.name}:${band.fmin_hz}:${band.fmax_hz}`).join('|');
    if (signature === this.legendSignature) return;
    this.legendSignature = signature;
    this.elLegend.innerHTML = '';
    for (const band of bands) {
      const item = document.createElement('span');
      item.className = 'band-legend-item';
      const dot = document.createElement('span');
      dot.className = 'band-legend-dot';
      dot.style.backgroundColor = BAND_COLORS[band.key] || '#38BDF8';
      const label = document.createElement('span');
      label.textContent = `${band.name} ${formatHz(band.fmin_hz)}–${formatHz(band.fmax_hz)} Hz`;
      item.appendChild(dot);
      item.appendChild(label);
      this.elLegend.appendChild(item);
    }
  }

  _displayRange() {
    return { fmin: PSD_DISPLAY_MIN_HZ, fmax: PSD_DISPLAY_MAX_HZ };
  }

  _normalizeBandRow(row, bandCount) {
    if (!row || typeof row !== 'object') return null;
    const absolute = Array.isArray(row.absolute)
      ? row.absolute.slice(0, bandCount).map((value) => Math.max(0, Number(value) || 0))
      : [];
    let values = Array.isArray(row.relative_pct)
      ? row.relative_pct.slice(0, bandCount).map((value) => Math.max(0, Number(value) || 0))
      : [];
    if (values.length < bandCount && absolute.length >= bandCount) {
      const sum = absolute.reduce((total, value) => total + value, 0);
      values = absolute.map((value) => (sum > 0 ? (value * 100) / sum : 0));
    }
    if (values.length < bandCount) return null;
    const sum = values.reduce((total, value) => total + value, 0);
    if (sum > 0) values = values.map((value) => (value * 100) / sum);
    const normalizeMetric = (raw) => (Array.isArray(raw)
      ? raw.slice(0, bandCount).map((value) => {
        if (value === null || value === undefined) return null;
        const number = Number(value);
        return Number.isFinite(number) ? number : null;
      })
      : []);
    const causalVariance = normalizeMetric(row.causal_variance);
    const differentialEntropy = normalizeMetric(row.differential_entropy);
    return {
      values,
      absolute: absolute.length >= bandCount ? absolute : new Array(bandCount).fill(null),
      causalVariance: causalVariance.length >= bandCount
        ? causalVariance
        : new Array(bandCount).fill(null),
      differentialEntropy: differentialEntropy.length >= bandCount
        ? differentialEntropy
        : new Array(bandCount).fill(null),
      totalPower: Number.isFinite(Number(row.total)) ? Number(row.total) : null,
    };
  }

  _averageBandData(bandCount) {
    const average = this.psdPayload && this.psdPayload.average;
    if (average && average.band_power) {
      const normalized = this._normalizeBandRow(average.band_power, bandCount);
      if (normalized) return normalized;
    }

    const channels = this.psdPayload && this.psdPayload.band_power
      ? this.psdPayload.band_power.channels
      : null;
    if (!channels || typeof channels !== 'object') return null;
    const rows = this.channelNames
      .map((name) => channels[name])
      .filter((row) => row && Array.isArray(row.absolute) && row.absolute.length >= bandCount);
    if (!rows.length) return null;
    const absolute = new Array(bandCount).fill(0);
    for (const row of rows) {
      for (let i = 0; i < bandCount; i++) absolute[i] += Math.max(0, Number(row.absolute[i]) || 0);
    }
    for (let i = 0; i < bandCount; i++) absolute[i] /= rows.length;
    const total = absolute.reduce((sum, value) => sum + value, 0);
    const averageMetric = (field) => {
      const result = new Array(bandCount).fill(null);
      for (let i = 0; i < bandCount; i++) {
        const values = rows
          .map((row) => Array.isArray(row[field]) ? row[field][i] : null)
          .filter((value) => value !== null && value !== undefined && Number.isFinite(Number(value)))
          .map(Number);
        if (values.length) result[i] = values.reduce((sum, value) => sum + value, 0) / values.length;
      }
      return result;
    };
    return this._normalizeBandRow({
      absolute,
      causal_variance: averageMetric('causal_variance'),
      differential_entropy: averageMetric('differential_entropy'),
      total,
    }, bandCount);
  }

  _sourceBandData(bandCount) {
    if (this.scopeMode === 'average') {
      const row = this._averageBandData(bandCount);
      return row ? [{ name: t('psd.allChannelAvg'), bandPower: row }] : null;
    }
    const channels = this.psdPayload && this.psdPayload.band_power
      ? this.psdPayload.band_power.channels
      : null;
    const rows = [];
    for (const name of this.activeChannels) {
      const row = this._normalizeBandRow(channels ? channels[name] : null, bandCount);
      if (!row) return null;
      rows.push({ name, bandPower: row });
    }
    return rows.length ? rows : null;
  }

  _sourceSpectrum() {
    const payload = this.psdPayload;
    if (!payload || !Array.isArray(payload.freq_hz)) return null;
    const targetLength = payload.freq_hz.length;
    if (this.scopeMode === 'channel') {
      const sources = [];
      for (const name of this.activeChannels) {
        const values = payload.channels && payload.channels[name];
        if (!Array.isArray(values) || values.length !== targetLength) return null;
        sources.push({ name, data: values.map(Number) });
      }
      return sources.length ? sources : null;
    }
    const average = payload.average && payload.average.spectrum;
    if (Array.isArray(average) && average.length === targetLength) {
      return [{ name: t('psd.allChannelAvg'), data: average.map(Number) }];
    }

    const rows = this.channelNames
      .map((name) => payload.channels && payload.channels[name])
      .filter((values) => Array.isArray(values) && values.length === targetLength);
    if (!rows.length) return null;
    const isDb = String(payload.unit || '').toLowerCase() === 'db';
    const result = new Array(targetLength).fill(0);
    for (let i = 0; i < targetLength; i++) {
      let sum = 0;
      for (const values of rows) {
        const value = Number(values[i]);
        sum += isDb ? 10 ** (value / 10) : value;
      }
      const mean = sum / rows.length;
      result[i] = isDb ? 10 * Math.log10(Math.max(mean, 1e-20)) : mean;
    }
    return [{ name: t('psd.allChannelAvg'), data: result }];
  }

  _chartTheme() {
    const isLight = this.theme === 'light';
    return {
      axis: isLight ? '#273449' : 'rgba(236, 242, 255, 0.78)',
      muted: isLight ? '#64748B' : 'rgba(196, 210, 230, 0.62)',
      split: isLight ? 'rgba(39, 52, 73, 0.11)' : 'rgba(210, 226, 248, 0.09)',
      tooltipBg: isLight ? 'rgba(255, 255, 255, 0.98)' : 'rgba(8, 13, 23, 0.97)',
      tooltipBorder: isLight ? 'rgba(39, 52, 73, 0.16)' : 'rgba(148, 184, 225, 0.22)',
      line: isLight ? '#118AB2' : '#38BDF8',
    };
  }

  // 双通道对比专用：蓝/橙色盲友好组合，与 BAND_COLORS 频段色不重叠
  _channelPairColors() {
    return this.theme === 'light' ? ['#118AB2', '#F76707'] : ['#38BDF8', '#FB923C'];
  }

  _waitingOption(message) {
    const colors = this._chartTheme();
    return {
      backgroundColor: 'transparent',
      title: {
        text: message,
        left: 'center',
        top: 'middle',
        textStyle: { color: colors.muted, fontSize: 13, fontWeight: 650 },
      },
      xAxis: { show: false },
      yAxis: { show: false },
      series: [],
      animation: false,
    };
  }

  _renderWaitingCharts(message) {
    const option = this._waitingOption(message);
    if (this.spectrumChart) this.spectrumChart.setOption(option, true, false);
    if (this.bandChart) this.bandChart.setOption(option, true, false);
    if (this.varianceChart) this.varianceChart.setOption(this._waitingOption(t('psd.waitingVariance')), true, false);
  }

  _renderIfReady() {
    const payload = this.psdPayload;
    if (!payload || !Array.isArray(payload.freq_hz) || !payload.freq_hz.length) {
      this._renderWaitingCharts(t('psd.waitingSpectrum'));
      return;
    }
    const bands = this._bandsFromPayload();
    const sources = this._sourceSpectrum();
    const bandRows = this._sourceBandData(bands.length);
    if (!sources || !sources.length || !bandRows || !bandRows.length) {
      this._renderWaitingCharts(t('psd.noData'));
      return;
    }
    this._renderBandLegend(bands);
    this._renderSpectrumChart(bands, sources);
    this._renderBandChart(bands, bandRows);
    this._renderVarianceChart(bands);
  }

  _renderSpectrumChart(bands, sources) {
    if (!this.spectrumChart || !this.psdPayload) return;
    const frequencies = this.psdPayload.freq_hz;
    const range = this._displayRange();
    const unit = String(this.psdPayload.unit || '');
    const colors = this._chartTheme();
    const pair = sources.length > 1;
    const seriesColors = pair ? this._channelPairColors() : [colors.line];
    const markAreaData = bands.map((band) => ([
      {
        name: band.name,
        xAxis: Number(band.fmin_hz),
        itemStyle: { color: hexToRgba(BAND_COLORS[band.key] || '#38BDF8', this.theme === 'light' ? 0.12 : 0.09) },
      },
      { xAxis: Number(band.fmax_hz) },
    ]));

    const series = sources.map((source, seriesIndex) => ({
      name: source.name,
      type: 'line',
      data: frequencies.map((frequency, index) => [Number(frequency), Number(source.data[index])]),
      showSymbol: false,
      smooth: 0.08,
      sampling: 'lttb',
      lineStyle: { width: 2, color: seriesColors[seriesIndex] },
      itemStyle: { color: seriesColors[seriesIndex] },
      markArea: seriesIndex === 0
        ? { silent: true, label: { show: false }, data: markAreaData }
        : undefined,
    }));

    this.spectrumChart.setOption({
      backgroundColor: 'transparent',
      title: { show: false },
      grid: { top: pair ? 26 : 12, right: 18, bottom: 42, left: 58, containLabel: false },
      legend: pair ? {
        show: true,
        right: 6,
        top: 2,
        icon: 'roundRect',
        itemWidth: 12,
        itemHeight: 3,
        itemGap: 12,
        textStyle: { color: colors.axis, fontSize: 11, fontWeight: 700 },
      } : { show: false },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'cross', label: { backgroundColor: colors.axis } },
        backgroundColor: colors.tooltipBg,
        borderColor: colors.tooltipBorder,
        textStyle: { color: colors.axis },
        formatter: (params) => {
          const items = (Array.isArray(params) ? params : [params])
            .filter((item) => item && Array.isArray(item.value));
          if (!items.length) return '';
          const freqLabel = `${Number(items[0].value[0]).toFixed(1)} Hz`;
          if (items.length === 1) {
            return `<div class="band-tooltip-title">${escapeHtml(items[0].seriesName)}</div><div>${freqLabel}</div><strong>${Number(items[0].value[1]).toFixed(2)} ${escapeHtml(unit)}</strong>`;
          }
          const rows = items.map((item) => (
            `<div>${item.marker || ''}${escapeHtml(item.seriesName)}: <strong>${Number(item.value[1]).toFixed(2)} ${escapeHtml(unit)}</strong></div>`
          )).join('');
          return `<div class="band-tooltip-title">${freqLabel}</div>${rows}`;
        },
      },
      xAxis: {
        type: 'value',
        min: range.fmin,
        max: range.fmax,
        name: t('psd.axisFreqHz'),
        nameLocation: 'middle',
        nameGap: 28,
        nameTextStyle: { color: colors.axis, fontWeight: 750 },
        axisLine: { lineStyle: { color: colors.split } },
        axisTick: { show: false },
        axisLabel: { color: colors.axis },
        splitLine: { lineStyle: { color: colors.split, type: 'dashed' } },
      },
      yAxis: {
        type: unit.toLowerCase() === 'db' ? 'value' : 'log',
        scale: true,
        name: unit ? `PSD (${unit})` : 'PSD',
        nameLocation: 'middle',
        nameGap: 42,
        nameTextStyle: { color: colors.axis, fontWeight: 750 },
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: colors.axis },
        splitLine: { lineStyle: { color: colors.split, type: 'dashed' } },
      },
      series,
      animation: false,
    }, true, false);
  }

  _renderBandChart(bands, rows) {
    if (!this.bandChart) return;
    const colors = this._chartTheme();
    const isDe = this.bandMetricMode === 'de';
    const isVariance = this.bandMetricMode === 'variance';
    const metricUnit = isDe ? 'nat' : '%';
    const metricOf = (entry) => {
      if (isDe) return entry.bandPower.differentialEntropy;
      if (isVariance) return entry.bandPower.causalVariance;
      return entry.bandPower.values;
    };
    const usable = rows.every((entry) => {
      const metricValues = metricOf(entry);
      return Array.isArray(metricValues)
        && metricValues.length >= bands.length
        && !metricValues.some((value) => (
          value === null || value === undefined || !Number.isFinite(Number(value))
        ));
    });
    if (!usable) {
      const message = isDe
        ? t('psd.cannotComputeDe')
        : (isVariance ? t('psd.cannotComputeVariance') : t('psd.noData'));
      this.bandChart.setOption(this._waitingOption(message), true, false);
      return;
    }

    // 合并所有数据源（单通道或双通道）的极值计算 y 轴范围
    const allValues = rows.flatMap((entry) => metricOf(entry).map(Number));
    let yMin = 0;
    let yMax = 100;
    if (isDe) {
      const minValue = Math.min(...allValues);
      const maxValue = Math.max(...allValues);
      const padding = Math.max(0.5, (maxValue - minValue) * 0.18);
      yMin = minValue < 0 ? Math.floor((minValue - padding) * 2) / 2 : 0;
      yMax = maxValue > 0 ? Math.ceil((maxValue + padding) * 2) / 2 : 0;
      if (yMax <= yMin) yMax = yMin + 1;
    } else if (isVariance) {
      const maxValue = Math.max(0, ...allValues);
      yMax = maxValue > 0 ? maxValue * 1.25 : 1;
    } else {
      const maxValue = Math.max(0, ...allValues);
      yMax = Math.min(100, Math.max(50, Math.ceil((maxValue * 1.25) / 10) * 10));
    }

    const pair = rows.length > 1;
    const pairColors = pair ? this._channelPairColors() : [];
    const categories = bands.map((band) => `${band.name}`);
    const labelFormatter = (item) => {
      if (isDe) return Number(item.value).toFixed(2);
      if (isVariance) return formatScientific(item.value);
      return `${Number(item.value).toFixed(1)}%`;
    };

    const buildBarData = (entry, seriesColor) => bands.map((band, index) => {
      const rawValue = Number(metricOf(entry)[index]);
      const value = isVariance ? rawValue : Number(rawValue.toFixed(3));
      return {
        value,
        itemStyle: {
          color: seriesColor || BAND_COLORS[band.key] || '#38BDF8',
          borderRadius: value >= 0 ? [7, 7, 2, 2] : [2, 2, 7, 7],
        },
        label: isDe ? { position: value >= 0 ? 'top' : 'bottom' } : undefined,
      };
    });

    const series = pair
      ? rows.map((entry, seriesIndex) => ({
        name: entry.name,
        type: 'bar',
        data: buildBarData(entry, pairColors[seriesIndex]),
        // series 级颜色：供图例与 tooltip marker 使用（柱体本身仍由 data item 级 itemStyle 设色）
        itemStyle: { color: pairColors[seriesIndex] },
        barGap: '35%',
        barMaxWidth: 44,
        label: {
          show: true,
          position: 'top',
          fontSize: 10,
          color: pairColors[seriesIndex],
          fontWeight: 800,
          formatter: labelFormatter,
        },
      }))
      : [{
        name: rows[0].name,
        type: 'bar',
        data: buildBarData(rows[0], null),
        barMaxWidth: 68,
        label: {
          show: true,
          position: 'top',
          color: colors.axis,
          fontWeight: 800,
          formatter: labelFormatter,
        },
      }];

    const tooltip = pair
      ? {
        trigger: 'axis',
        axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(148, 184, 225, 0.08)' } },
        backgroundColor: colors.tooltipBg,
        borderColor: colors.tooltipBorder,
        textStyle: { color: colors.axis },
        formatter: (params) => {
          const items = Array.isArray(params) ? params : [params];
          if (!items.length) return '';
          const band = bands[items[0].dataIndex];
          if (!band) return '';
          const detail = items.map((item) => {
            const entry = rows.find((row) => row.name === item.seriesName) || rows[item.seriesIndex];
            const absolute = entry ? entry.bandPower.absolute[item.dataIndex] : null;
            const power = (absolute === null || absolute === undefined)
              ? ''
              : ` · ${t('psd.powerLabel', { value: formatPower(absolute) })}`;
            const metric = isDe
              ? `${Number(item.value).toFixed(3)} ${metricUnit}`
              : (isVariance
                ? formatScientific(item.value)
                : `${Number(item.value).toFixed(1)}${metricUnit}`);
            return `<div>${item.marker || ''}${escapeHtml(item.seriesName)}: <strong>${metric}</strong>${power}</div>`;
          }).join('');
          return `<div class="band-tooltip-title">${escapeHtml(band.name)}</div><div>${formatHz(band.fmin_hz)}–${formatHz(band.fmax_hz)} Hz</div>${detail}`;
        },
      }
      : {
        trigger: 'item',
        backgroundColor: colors.tooltipBg,
        borderColor: colors.tooltipBorder,
        textStyle: { color: colors.axis },
        formatter: (item) => {
          const band = bands[item.dataIndex];
          const absolute = rows[0].bandPower.absolute[item.dataIndex];
          const power = absolute === null ? '' : `<div>${t('psd.powerLabel', { value: formatPower(absolute) })}</div>`;
          const metric = isDe
            ? `<strong>DE ${Number(item.value).toFixed(3)} ${metricUnit}</strong>`
            : (isVariance
              ? `<strong>Var ${formatScientific(item.value)}</strong>`
              : `<strong>${Number(item.value).toFixed(1)}${metricUnit}</strong>`);
          return `<div class="band-tooltip-title">${escapeHtml(rows[0].name)} · ${escapeHtml(band.name)}</div><div>${formatHz(band.fmin_hz)}–${formatHz(band.fmax_hz)} Hz</div>${power}${metric}`;
        },
      };

    this.bandChart.setOption({
      backgroundColor: 'transparent',
      title: { show: false },
      grid: { top: pair ? 30 : 28, right: 18, bottom: 42, left: 54, containLabel: false },
      legend: pair ? {
        show: true,
        right: 6,
        top: 0,
        icon: 'roundRect',
        itemWidth: 12,
        itemHeight: 8,
        itemGap: 12,
        textStyle: { color: colors.axis, fontSize: 11, fontWeight: 700 },
      } : { show: false },
      tooltip,
      xAxis: {
        type: 'category',
        data: categories,
        axisLine: { lineStyle: { color: colors.split } },
        axisTick: { show: false },
        // 对比模式：x 轴刻度文字按频段着色（ECharts 5 支持 axisLabel.color 回调），保留频段语义
        axisLabel: pair
          ? {
            color: (value, index) => {
              const band = bands[index];
              return (band && BAND_COLORS[band.key]) || colors.axis;
            },
            fontWeight: 750,
            interval: 0,
            margin: 13,
          }
          : { color: colors.axis, fontWeight: 750, interval: 0, margin: 13 },
      },
      yAxis: {
        type: 'value',
        min: yMin,
        max: yMax,
        name: isDe
          ? t('psd.axisDe')
          : (isVariance ? '' : t('psd.axisRelPower')),
        nameLocation: 'middle',
        nameGap: 38,
        nameTextStyle: { color: colors.axis, fontWeight: 750 },
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: {
          color: colors.axis,
          formatter: isVariance ? (value) => formatScientific(value, 1) : (isDe ? '{value}' : '{value}%'),
        },
        splitLine: { lineStyle: { color: colors.split, type: 'dashed' } },
      },
      series,
      animation: true,
      animationDuration: 220,
      animationDurationUpdate: 320,
      animationEasingUpdate: 'cubicOut',
    }, true, false);
  }
}
