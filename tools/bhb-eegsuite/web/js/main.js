/*
Copyright (c) 2026 BUAA BHB. All rights reserved.

文件功能: 前端入口（初始化路由、页面模块、状态轮询与顶部导航）
作者: Spoon , Fengye
*/

import { appShutdown, getConfig, getStatus } from './api.js';
import { initDevicePage } from './device.js';
import { initModePage } from './mode.js';
import { enterEegPage, leaveEegPage } from './eeg.js';
import { enterImpedancePage, leaveImpedancePage } from './impedance.js';
import { enterOfflinePage, leaveOfflinePage } from './offline.js';
import { enterTdcsPage, leaveTdcsPage } from './tdcs.js';
import { initOptionalModules } from './modules.js';
import { registerRoute, startRouter, navigate } from './router.js';
import { setConnBadge } from './ui.js';
import { initLang, initLangToggle, applyStatic, onLangChange, t } from './i18n/i18n.js';
import { applyLangFit } from './i18n/fit.js';

let statusTimer = null;
let navLocked = false;
let musicLocked = false;
let serverMusicLocked = false;
const btnShineTimers = new WeakMap();
let btnShineTimeoutMs = 1100;
let lastStatusSnapshot = null;
let lastTdcsCapabilityKey = null;
let configRefreshInFlight = false;

const THEME_ICON_MOON = `
  <svg class="theme-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
    <path d="M21 14.5a8.5 8.5 0 0 1-11.5-11A9 9 0 1 0 21 14.5z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/>
  </svg>
`;

const THEME_ICON_SUN = `
  <svg class="theme-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
    <circle cx="12" cy="12" r="4" fill="none" stroke="currentColor" stroke-width="2"/>
    <path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M19.8 4.2l-2.1 2.1M6.3 17.7l-2.1 2.1" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>
  </svg>
`;

function stripTrailingParenSuffix(text) {
  let s = String(text || '').trim();
  for (let i = 0; i < 3; i++) {
    const next = s.replace(/\s*[\(\（][^()\（\）]{0,64}[\)\）]\s*$/g, '').trim();
    if (next === s) break;
    s = next;
  }
  return s;
}

function normalizeDeviceName(name) {
  const raw = String(name || '').trim();
  const cleaned = stripTrailingParenSuffix(raw);
  return cleaned || raw || t('conn.unknownDevice');
}

function setHeaderStatusText(text, tone = 'idle') {
  const el = document.getElementById('header-status-text');
  const value = String(text || t('conn.waiting'));
  if (el) el.textContent = value;
  const context = el ? el.closest('.header-context') : null;
  if (!context) return;
  context.classList.toggle('is-ready', tone === 'ready');
  context.classList.toggle('is-alert', tone === 'alert');
}

function updateHeaderPageMeta() {
  const titleEl = document.getElementById('header-page-title');
  const descEl = document.getElementById('header-page-desc');
  if (!titleEl || !descEl) return;

  const raw = String(window.location.hash || '').trim();
  const hash = raw ? (raw.startsWith('#') ? raw : `#${raw}`) : '#device';
  const pageId = `page-${hash.replace(/^#/, '')}`;
  const pageEl = document.getElementById(pageId);

  const title = pageEl && pageEl.dataset && pageEl.dataset.pageTitle
    ? String(pageEl.dataset.pageTitle)
    : t('page.device.title');
  const desc = pageEl && pageEl.dataset && pageEl.dataset.pageDesc
    ? String(pageEl.dataset.pageDesc)
    : t('page.device.desc');

  titleEl.textContent = title;
  descEl.textContent = desc;
}

function applyConnBadge(deviceStatus) {
  const last = deviceStatus && deviceStatus.last ? deviceStatus.last : null;
  const configured = deviceStatus && deviceStatus.configured_name ? String(deviceStatus.configured_name) : '';
  const name = normalizeDeviceName(last && last.name ? String(last.name) : (configured || t('conn.unknownDevice')));
  const type = last && last.type ? String(last.type) : 'idle';

  if (type === 'connected' || type === 'ready') {
    setConnBadge('active', t('conn.connected', { name }));
    setHeaderStatusText(t('conn.connectedNoColon', { name }), 'ready');
    return;
  }
  if (type === 'connecting') {
    setConnBadge('error', t('conn.connecting', { name }));
    setHeaderStatusText(t('conn.connectingNoColon', { name }), 'idle');
    return;
  }
  if (type === 'error') {
    setConnBadge('error', t('conn.failed', { name }));
    setHeaderStatusText(t('conn.failedNoColon', { name }), 'alert');
    return;
  }
  if (type === 'disconnected' || type === 'stopped') {
    setConnBadge('error', t('conn.disconnected', { name }));
    setHeaderStatusText(t('conn.disconnectedNoColon', { name }), 'alert');
    return;
  }
  void configured;
  setConnBadge('error', t('conn.idle'));
  setHeaderStatusText(t('conn.waiting'), 'idle');
}

function applyNavLock(deviceStatus) {
  const running = Boolean(deviceStatus && deviceStatus.task_running) || musicLocked || serverMusicLocked;
  navLocked = running;
  const navDevice = document.getElementById('nav-device');
  const navMode = document.getElementById('nav-mode');
  if (navDevice) navDevice.disabled = running;
  if (navMode) navMode.disabled = running;
}

function getTdcsCapabilityKey(status) {
  const device = status && status.device ? status.device : null;
  const last = device && device.last ? device.last : null;
  const moduleInfo = device && device.module && typeof device.module === 'object' ? device.module : null;
  const cap = device && device.capabilities ? device.capabilities.tdcs : undefined;
  const t = last && last.type ? String(last.type) : '';
  const name = last && last.name ? String(last.name) : '';
  const eeg = moduleInfo && Number.isFinite(Number(moduleInfo.eeg_channels)) ? Number(moduleInfo.eeg_channels) : null;
  const stim = moduleInfo && Number.isFinite(Number(moduleInfo.stim_channels)) ? Number(moduleInfo.stim_channels) : null;
  const capStr = cap === undefined ? 'u' : String(cap);
  const eegStr = eeg === null ? 'n' : String(eeg);
  const stimStr = stim === null ? 'n' : String(stim);
  return `${t}|${name}|${capStr}|${eegStr}|${stimStr}`;
}

async function refreshConfigAndBroadcast() {
  if (configRefreshInFlight) return;
  configRefreshInFlight = true;
  try {
    const cfg = await getConfig();
    try {
      window.dispatchEvent(new CustomEvent('app:config', { detail: cfg }));
    } catch (_) {}
  } catch (_) {
  } finally {
    configRefreshInFlight = false;
  }
}

async function refreshStatusOnce() {
  try {
    const data = await getStatus();
    lastStatusSnapshot = data;
    serverMusicLocked = !!data?.music?.active;
    if (data && data.device) {
      applyConnBadge(data.device);
      applyNavLock(data.device);
    }
    try {
      window.dispatchEvent(new CustomEvent('app:status', { detail: data }));
    } catch (_) {}
    const nextKey = getTdcsCapabilityKey(data);
    if (nextKey !== lastTdcsCapabilityKey) {
      lastTdcsCapabilityKey = nextKey;
      await refreshConfigAndBroadcast();
    }
  } catch (_) {
    setConnBadge('error', t('conn.backendNoResponse'));
    setHeaderStatusText(t('conn.backendNoResponse'), 'alert');
  }
}

function startStatusPolling() {
  if (statusTimer) clearInterval(statusTimer);
  refreshStatusOnce();
  statusTimer = setInterval(refreshStatusOnce, 1000);
}

function bindHeaderNav() {
  const navDevice = document.getElementById('nav-device');
  const navMode = document.getElementById('nav-mode');
  if (navDevice) {
    navDevice.onclick = () => {
      if (navLocked) return;
      navigate('#device');
    };
  }
  if (navMode) {
    navMode.onclick = () => {
      if (navLocked) return;
      navigate('#mode');
    };
  }
}

function attemptCloseCurrentWindow() {
  // 浏览器仅允许脚本关闭部分由脚本拉起的窗口，这里做兼容性兜底尝试。
  window.requestAnimationFrame(() => {
    window.close();
    window.open('', '_self');
    window.close();
  });
}

function bindPowerButton() {
  const powerBtn = document.getElementById('app-power');
  const modal = document.getElementById('power-modal');
  const confirmBtn = document.getElementById('power-modal-confirm');
  const cancelBtn = document.getElementById('power-modal-cancel');
  if (!powerBtn || !modal || !confirmBtn || !cancelBtn) return;

  const closeModal = () => {
    modal.hidden = true;
  };

  const openModal = () => {
    modal.hidden = false;
    window.requestAnimationFrame(() => {
      confirmBtn.focus();
    });
  };

  powerBtn.addEventListener('click', () => {
    if (powerBtn.disabled) return;
    openModal();
  });

  cancelBtn.addEventListener('click', () => {
    closeModal();
  });

  modal.addEventListener('click', (event) => {
    if (event.target === modal) closeModal();
  });

  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && !modal.hidden) {
      closeModal();
    }
  });

  confirmBtn.addEventListener('click', async () => {
    closeModal();
    powerBtn.disabled = true;
    setConnBadge('error', t('power.shutting'));
    setHeaderStatusText(t('power.shuttingShort'), 'idle');
    try {
      await appShutdown();
    } catch (_) {
      setConnBadge('error', t('power.shutdownFailed'));
      setHeaderStatusText(t('power.shutdownFailed'), 'alert');
      powerBtn.disabled = false;
      return;
    }
    window.clearInterval(statusTimer);
    statusTimer = null;
    setConnBadge('error', t('power.closed'));
    setHeaderStatusText(t('power.closed'), 'idle');
    powerBtn.setAttribute('aria-label', t('power.shuttingShort'));
    attemptCloseCurrentWindow();
  });
}

function updateHeaderNavActive() {
  const navDevice = document.getElementById('nav-device');
  const navMode = document.getElementById('nav-mode');
  const raw = String(window.location.hash || '').trim();
  const hash = raw ? (raw.startsWith('#') ? raw : `#${raw}`) : '#device';
  const deviceActive = hash === '#device';
  const modeActive = ['#mode', '#eeg', '#offline', '#impedance', '#tdcs', '#music', '#music-export'].includes(hash);

  const applyBtnShine = (btn, type) => {
    if (!btn) return;
    const last = btnShineTimers.get(btn);
    if (last) clearTimeout(last);
    btn.classList.remove('btn-shine-in', 'btn-shine-out');
    void btn.offsetWidth;
    btn.classList.add(type);
    const timer = setTimeout(() => {
      btn.classList.remove(type);
      btnShineTimers.delete(btn);
    }, btnShineTimeoutMs);
    btnShineTimers.set(btn, timer);
  };

  if (navDevice) {
    const wasActive = navDevice.classList.contains('is-active');
    navDevice.classList.toggle('is-active', deviceActive);
    navDevice.setAttribute('aria-pressed', deviceActive ? 'true' : 'false');
    if (deviceActive) navDevice.setAttribute('aria-current', 'page');
    else navDevice.removeAttribute('aria-current');
    if (wasActive && !deviceActive) applyBtnShine(navDevice, 'btn-shine-out');
    if (!wasActive && deviceActive) applyBtnShine(navDevice, 'btn-shine-in');
  }
  if (navMode) {
    const wasActive = navMode.classList.contains('is-active');
    navMode.classList.toggle('is-active', modeActive);
    navMode.setAttribute('aria-pressed', modeActive ? 'true' : 'false');
    if (modeActive) navMode.setAttribute('aria-current', 'page');
    else navMode.removeAttribute('aria-current');
    if (wasActive && !modeActive) applyBtnShine(navMode, 'btn-shine-out');
    if (!wasActive && modeActive) applyBtnShine(navMode, 'btn-shine-in');
  }

  updateHeaderPageMeta();
}

function parseDurationMs(value, fallbackMs) {
  const raw = String(value || '').trim();
  if (!raw) return fallbackMs;
  if (raw.endsWith('ms')) {
    const n = Number(raw.slice(0, -2).trim());
    return Number.isFinite(n) ? n : fallbackMs;
  }
  if (raw.endsWith('s')) {
    const n = Number(raw.slice(0, -1).trim());
    return Number.isFinite(n) ? n * 1000 : fallbackMs;
  }
  const n = Number(raw);
  return Number.isFinite(n) ? n : fallbackMs;
}

function initButtonShine() {
  const root = document.documentElement;
  const cssDuration = getComputedStyle(root).getPropertyValue('--btn-shine-duration');
  btnShineTimeoutMs = parseDurationMs(cssDuration, 900) + 160;

  const getBtn = (target) => {
    if (!target || typeof target.closest !== 'function') return null;
    return target.closest('.btn');
  };

  const applyBtnShine = (btn, type) => {
    if (!btn || btn.disabled) return;
    const last = btnShineTimers.get(btn);
    if (last) clearTimeout(last);
    btn.classList.remove('btn-shine-in', 'btn-shine-out');
    void btn.offsetWidth;
    btn.classList.add(type);
    const timer = setTimeout(() => {
      btn.classList.remove(type);
      btnShineTimers.delete(btn);
    }, btnShineTimeoutMs);
    btnShineTimers.set(btn, timer);
  };

  document.addEventListener('pointerover', (e) => {
    const btn = getBtn(e.target);
    if (!btn) return;
    if (e.relatedTarget && btn.contains(e.relatedTarget)) return;
    applyBtnShine(btn, 'btn-shine-in');
  });

  document.addEventListener('pointerout', (e) => {
    const btn = getBtn(e.target);
    if (!btn) return;
    if (e.relatedTarget && btn.contains(e.relatedTarget)) return;
    applyBtnShine(btn, 'btn-shine-out');
  });
}

function setTheme(theme) {
  const next = theme === 'light' ? 'light' : 'dark';
  document.documentElement.setAttribute('data-theme', next);
  const themeMeta = document.querySelector('meta[name="theme-color"]');
  if (themeMeta) themeMeta.setAttribute('content', next === 'light' ? '#eef3fa' : '#070b14');
  try { localStorage.setItem('bhb_theme', next); } catch (_) {}
  const btn = document.getElementById('theme-toggle');
  if (!btn) return;
  btn.innerHTML = next === 'light' ? THEME_ICON_MOON : THEME_ICON_SUN;
  const label = next === 'light' ? t('theme.toDark') : t('theme.toLight');
  btn.setAttribute('aria-label', label);
  btn.setAttribute('title', label);
  try {
    window.dispatchEvent(new CustomEvent('bhb-theme-change', { detail: { theme: next } }));
  } catch (_) {}
}

function initThemeToggle() {
  const btn = document.getElementById('theme-toggle');
  let initial = 'dark';
  try { initial = localStorage.getItem('bhb_theme') || 'dark'; } catch (_) {}
  setTheme(initial);
  if (btn) {
    btn.onclick = () => {
      const current = document.documentElement.getAttribute('data-theme') || 'dark';
      setTheme(current === 'light' ? 'dark' : 'light');
    };
  }
}

async function initVersionLabel() {
  const el = document.getElementById('brand-sub');
  if (!el) return;
  try {
    const cfg = await getConfig();
    const v = cfg && cfg.ui_version ? String(cfg.ui_version) : '--';
    el.textContent = `v${v}`;
  } catch (_) {}
}

function initRoutes() {
  registerRoute('#device', { pageId: 'page-device' });
  registerRoute('#mode', { pageId: 'page-mode' });
  registerRoute('#eeg', { pageId: 'page-eeg', onEnter: enterEegPage, onLeave: leaveEegPage });
  registerRoute('#offline', { pageId: 'page-offline', onEnter: enterOfflinePage, onLeave: leaveOfflinePage });
  registerRoute('#impedance', { pageId: 'page-impedance', onEnter: enterImpedancePage, onLeave: leaveImpedancePage });
  registerRoute('#tdcs', { pageId: 'page-tdcs', onEnter: enterTdcsPage, onLeave: leaveTdcsPage });
}


async function init() {
  // 语言初始化必须先于任何页面模块，保证所有文案首屏即为目标语言。
  initLang();
  initLangToggle();
  applyLangFit();
  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(() => applyLangFit()).catch(() => {});
  }
  bindPowerButton();
  initDevicePage();
  initModePage();
  initRoutes();
  bindHeaderNav();
  window.addEventListener('app:music-lock', (event) => {
    musicLocked = !!event.detail;
    applyNavLock(lastStatusSnapshot?.device);
  });
  updateHeaderNavActive();
  window.addEventListener('hashchange', updateHeaderNavActive);
  initButtonShine();
  initThemeToggle();
  initVersionLabel();
  // 语言切换：重刷静态文案、连接徽标、页面元信息与主题按钮无障碍标签。
  onLangChange(() => {
    applyStatic();
    applyLangFit();
    if (lastStatusSnapshot && lastStatusSnapshot.device) {
      applyConnBadge(lastStatusSnapshot.device);
    }
    updateHeaderPageMeta();
    const currentTheme = document.documentElement.getAttribute('data-theme') || 'dark';
    setTheme(currentTheme);
  });
  startStatusPolling();
  await initOptionalModules();
  startRouter();
}

init();
