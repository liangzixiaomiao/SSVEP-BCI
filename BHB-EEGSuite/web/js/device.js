/*
Copyright (c) 2026 BUAA BHB. All rights reserved.

文件功能: 设备选择页逻辑（扫描 -> 平铺选择 -> 连接/断开）
作者: Spoon
*/

import { bleConnect, bleDevices, bleDisconnect, eegChannelOptions, getStatus } from './api.js';
import { navigate } from './router.js';
import { initTopomapPanel } from './eeg_topomap.js';
import { t, onLangChange } from './i18n/i18n.js';
import { setStatusBoxText } from './ui.js';

const RECENT_BLE_KEY = 'bhb_recent_ble_address';

function getRecentBleAddress() {
  try { return String(localStorage.getItem(RECENT_BLE_KEY) || '').trim() || null; } catch (_) { return null; }
}

function setRecentBleAddress(address) {
  const v = String(address || '').trim();
  if (!v) return;
  try { localStorage.setItem(RECENT_BLE_KEY, v); } catch (_) {}
}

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
  return cleaned || raw || t('device.unknownDevice');
}

function normalizeDeviceMessage(msg) {
  const raw = stripTrailingParenSuffix(String(msg || '').trim());
  if (!raw) return '';
  const lower = raw.toLowerCase();
  if (lower === 'not connected' || lower === 'not_connected') return t('device.errNotConnected');
  const stripped = raw
    .replace(/not connected/ig, '')
    .replace(/timeout/ig, '')
    .replace(/disconnected/ig, '');
  if (/[a-zA-Z]/.test(stripped)) return '';
  return raw
    .replace(/not connected/ig, t('device.errNotConnected'))
    .replace(/timeout/ig, t('device.errTimeout'))
    .replace(/disconnected/ig, t('device.errDisconnected'));
}

function getSelectedDeviceInfo(selectEl) {
  const address = selectEl && selectEl.value ? String(selectEl.value || '').trim() : '';
  if (!address) return null;
  const selectedOpt = selectEl.selectedOptions && selectEl.selectedOptions[0] ? selectEl.selectedOptions[0] : null;
  const name = selectedOpt ? String(selectedOpt.dataset.name || '').trim() : '';
  return {
    address,
    name: name || null,
  };
}

function getSelectDisplayText(selectEl) {
  if (!selectEl) return '';
  const selectedOpt = selectEl.selectedOptions && selectEl.selectedOptions[0]
    ? selectEl.selectedOptions[0]
    : (selectEl.options && selectEl.options[0] ? selectEl.options[0] : null);
  return selectedOpt ? String(selectedOpt.textContent || '').trim() : '';
}

function buildDeviceOptionParts(opt) {
  const rawName = String(opt.dataset.name || '').trim();
  const displayName = normalizeDeviceName(rawName || t('device.unknownDevice'));
  const address = String(opt.dataset.address || '').trim() || '-';
  const rssi = String(opt.dataset.rssi || '').trim();
  const signal = rssi ? `｜${t('device.signalLabel')} ${rssi}` : '';
  const main = `${displayName}｜${address}${signal}`;
  const badge = String(opt.dataset.recent || '') === '1' ? ` ${t('device.recentBadgeBracket')}` : '';
  return { main, badge };
}

function setSelectEmptyOption(selectEl, i18nKey) {
  selectEl.innerHTML = '';
  const opt = document.createElement('option');
  opt.value = '';
  opt.selected = true;
  opt.dataset.i18nKey = i18nKey;
  opt.textContent = t(i18nKey);
  selectEl.appendChild(opt);
}

function refreshOptionTexts(selectEl) {
  for (const opt of Array.from((selectEl && selectEl.options) || [])) {
    if (opt.dataset.i18nKey) {
      opt.textContent = t(opt.dataset.i18nKey);
    } else if (opt.hasAttribute('data-i18n')) {
      opt.textContent = t(opt.getAttribute('data-i18n'));
    } else if (opt.dataset.address) {
      const parts = buildDeviceOptionParts(opt);
      opt.dataset.mainText = parts.main;
      opt.textContent = `${parts.main}${parts.badge}`;
    }
  }
}

function setupDeviceList(selectEl) {
  const shell = document.getElementById('device-select-shell');
  const textEl = document.getElementById('device-select-text');
  const menuEl = document.getElementById('device-select-menu');

  if (!shell || !textEl || !menuEl || !selectEl) {
    return { sync() {} };
  }

  const renderList = () => {
    const currentValue = String(selectEl.value || '').trim();
    const options = Array.from(selectEl.options || []).filter((opt) => {
      const value = String(opt.value || '').trim();
      return !opt.hidden && !opt.disabled && !!value;
    });

    menuEl.innerHTML = '';

    for (const opt of options) {
      const item = document.createElement('button');
      const rawText = String(opt.textContent || '').trim();
      const recentAddress = getRecentBleAddress();
      const isRecent = String(opt.dataset.recent || '') === '1'
        || (!!recentAddress && String(opt.value || '').trim() === recentAddress);
      const mainText = String(opt.dataset.mainText || rawText).trim();
      const parts = mainText.split('｜');
      const name = parts.shift() || t('device.unknownDevice');
      const details = parts.join('｜');
      const isSelected = String(opt.value || '').trim() === currentValue;

      item.type = 'button';
      item.className = 'device-list__item';
      item.setAttribute('role', 'option');
      item.setAttribute('aria-selected', String(isSelected));
      if (isSelected) item.classList.add('is-selected');

      const marker = document.createElement('span');
      marker.className = 'device-list__marker';
      marker.setAttribute('aria-hidden', 'true');
      item.appendChild(marker);

      const content = document.createElement('span');
      content.className = 'device-list__content';

      const nameSpan = document.createElement('span');
      nameSpan.className = 'device-list__name';
      nameSpan.textContent = name;
      content.appendChild(nameSpan);

      if (details) {
        const detailSpan = document.createElement('span');
        detailSpan.className = 'device-list__details';
        detailSpan.textContent = details;
        content.appendChild(detailSpan);
      }
      item.appendChild(content);

      if (isRecent) {
        const badgeSpan = document.createElement('span');
        badgeSpan.className = 'device-list__badge';
        badgeSpan.textContent = t('device.recentBadge');
        item.appendChild(badgeSpan);
      }

      item.addEventListener('click', () => {
        selectEl.value = String(opt.value || '').trim();
        selectEl.dispatchEvent(new Event('change', { bubbles: true }));
      });

      menuEl.appendChild(item);
    }
  };

  const sync = () => {
    renderList();
    const hasItems = menuEl.childElementCount > 0;
    shell.classList.toggle('is-disabled', !!selectEl.disabled);
    shell.classList.toggle('has-items', hasItems);
    textEl.hidden = hasItems;
    textEl.textContent = getSelectDisplayText(selectEl) || t('device.selectPrompt');
  };

  sync();
  return { sync };
}

function renderSelect(selectEl, devices) {
  selectEl.innerHTML = '';

  const optPrompt = document.createElement('option');
  optPrompt.value = '';
  optPrompt.dataset.i18nKey = 'device.selectPrompt';
  optPrompt.textContent = t('device.selectPrompt');
  optPrompt.disabled = true;
  optPrompt.hidden = true;
  optPrompt.selected = true;
  selectEl.appendChild(optPrompt);

  const recentAddr = getRecentBleAddress();

  for (const d of devices) {
    const opt = document.createElement('option');
    opt.value = d.address || '';
    const rawName = String(d.name || '').trim();
    const isRecent = !!(recentAddr && d.address && String(d.address) === String(recentAddr));
    opt.dataset.name = rawName;
    opt.dataset.address = String(d.address || '');
    opt.dataset.rssi = (d.rssi === null || typeof d.rssi === 'undefined') ? '' : String(d.rssi);
    opt.dataset.recent = isRecent ? '1' : '';
    const parts = buildDeviceOptionParts(opt);
    opt.dataset.mainText = parts.main;
    opt.textContent = `${parts.main}${parts.badge}`;
    selectEl.appendChild(opt);
  }
}

function setDeviceStatus(level, text) {
  const box = document.getElementById('device-status');
  if (!box) return;
  box.classList.remove('success');
  box.classList.remove('error');
  if (level === 'success') box.classList.add('success');
  if (level === 'error') box.classList.add('error');
  setStatusBoxText(box, text);
}

export function initDevicePage() {
  const btnScan = document.getElementById('btn-scan');
  const btnConnect = document.getElementById('btn-connect');
  const btnDisconnect = document.getElementById('btn-disconnect');
  const selectEl = document.getElementById('device-select');

  if (!btnScan || !btnConnect || !btnDisconnect || !selectEl) return;

  const topomapPanel = initTopomapPanel();
  const deviceList = setupDeviceList(selectEl);

  let scanState = { status: 'idle', count: 0, message: '' };

  function renderIdleHint() {
    const sel = getSelectedDeviceInfo(selectEl);
    if (scanState.status === 'scanning') {
      setDeviceStatus('error', t('device.statusScanning'));
      return;
    }
    if (scanState.status === 'failed') {
      const err = normalizeDeviceMessage(scanState.message) || t('device.unknownError');
      setDeviceStatus('error', t('device.statusScanFailed', { msg: err }));
      return;
    }
    if (scanState.status === 'empty') {
      setDeviceStatus('error', t('device.statusScanEmpty'));
      return;
    }
    if (scanState.status === 'success') {
      if (sel) {
        const selectedLabel = sel.name ? normalizeDeviceName(sel.name) : sel.address;
        setDeviceStatus('error', t('device.statusSelected', { name: selectedLabel }));
      } else {
        setDeviceStatus('error', t('device.statusScanSuccess', { count: scanState.count }));
      }
      return;
    }
    setDeviceStatus('error', t('device.statusClickScan'));
  }

  renderIdleHint();
  selectEl.disabled = true;
  deviceList.sync();
  let autoNavigated = false;
  let lastChannelCheckAtMs = 0;
  let lastChannelReady = false;
  let lastConnReady = false;
  let channelAppliedOk = false;

  window.addEventListener('bhb-channel-selection-dirty', () => {
    channelAppliedOk = false;
    lastChannelCheckAtMs = 0;
    lastChannelReady = false;
    autoNavigated = false;
  });

  window.addEventListener('bhb-channel-applied', () => {
    channelAppliedOk = true;
    autoNavigated = false;
    if (lastConnReady && (location.hash === '#device' || !location.hash)) {
      void (async () => {
        const ok = await checkChannelReady(true);
        if (ok && channelAppliedOk && !autoNavigated) {
          autoNavigated = true;
          await navigate('#mode');
        }
      })();
    }
  });

  async function checkChannelReady(force = false) {
    const now = Date.now();
    if (!force && now - lastChannelCheckAtMs < 1200) return lastChannelReady;
    lastChannelCheckAtMs = now;
    try {
      const opt = await eegChannelOptions();
      const pending = opt && opt.pending ? opt.pending : null;
      const effective = opt && opt.effective ? opt.effective : null;
      const pMode = pending ? Number(pending.n_channels) : 0;
      const pNames = pending && Array.isArray(pending.channel_names) ? pending.channel_names : [];
      const pRef = pending ? String(pending.ref_channel_name || '') : '';
      const eMode = effective ? Number(effective.n_channels) : 0;
      const eNames = effective && Array.isArray(effective.channel_names) ? effective.channel_names : [];
      const eRef = effective ? String(effective.ref_channel_name || '') : '';
      const selectedFull = pMode > 0 && pNames.length === pMode && !!pRef;
      const applied = selectedFull
        && eMode === pMode
        && eNames.length === pNames.length
        && eNames.every((x, i) => String(x) === String(pNames[i]))
        && String(eRef) === String(pRef);
      lastChannelReady = !!applied;
      return lastChannelReady;
    } catch (_) {
      lastChannelReady = false;
      return false;
    }
  }

  btnScan.addEventListener('click', async () => {
    btnScan.disabled = true;
    selectEl.disabled = true;
    deviceList.sync();
    scanState = { status: 'scanning', count: 0, message: '' };
    renderIdleHint();
    try {
      const data = await bleDevices(3.0, true);
      const list = (data && Array.isArray(data.devices)) ? data.devices : [];
      if (list.length > 0) {
        renderSelect(selectEl, list);
        selectEl.disabled = false;
        deviceList.sync();
        scanState = { status: 'success', count: list.length, message: '' };
        renderIdleHint();
      } else {
        setSelectEmptyOption(selectEl, 'device.scanEmptyOption');
        deviceList.sync();
        scanState = { status: 'empty', count: 0, message: '' };
        renderIdleHint();
      }
    } catch (e) {
      setSelectEmptyOption(selectEl, 'device.scanFailedOption');
      deviceList.sync();
      scanState = { status: 'failed', count: 0, message: String((e && (e.message || e)) || '') };
      renderIdleHint();
    } finally {
      btnScan.disabled = false;
    }
  });

  btnConnect.addEventListener('click', async () => {
    btnConnect.disabled = true;
    const sel = getSelectedDeviceInfo(selectEl);
    try {
      if (!sel) {
        setDeviceStatus('error', t('device.statusSelectFirst'));
        return;
      }
      const selectedLabel = sel.name ? normalizeDeviceName(sel.name) : sel.address;
      setDeviceStatus('error', t('device.statusConnecting', { name: selectedLabel }));
      const res = await bleConnect(sel.address, sel.name);
      if (res && res.status === 'success') {
        setRecentBleAddress(sel.address);
        lastConnReady = true;
        setDeviceStatus('success', t('device.statusConnectedNeedApply'));
        autoNavigated = false;
        const channelAutoApplied = !!(
          res.channel_config
          && res.channel_config.auto_applied === true
        );
        if (channelAutoApplied && topomapPanel && typeof topomapPanel.refresh === 'function') {
          if (res.channel_config.changed === true) channelAppliedOk = false;
          await topomapPanel.refresh();
        }
        const ok = await checkChannelReady(true);
        if (ok && channelAppliedOk) {
          setDeviceStatus('success', t('device.statusConnectedApplied'));
          autoNavigated = true;
          await navigate('#mode');
        }
      } else {
        lastConnReady = false;
        const err = normalizeDeviceMessage(res && res.message ? res.message : '') || ((res && res.message) ? '' : t('device.unknownError'));
        setDeviceStatus('error', err ? t('device.statusConnectFailed', { msg: err }) : t('device.statusConnectFailedPlain'));
      }
    } catch (e) {
      lastConnReady = false;
      const err = normalizeDeviceMessage(e && (e.message || e)) || t('device.unknownError');
      setDeviceStatus('error', t('device.statusConnectFailed', { msg: err }));
    } finally {
      btnConnect.disabled = false;
    }
  });

  btnDisconnect.addEventListener('click', async () => {
    btnDisconnect.disabled = true;
    setDeviceStatus('error', t('device.statusDisconnecting'));
    try {
      const res = await bleDisconnect();
      if (res && res.status === 'success') {
        lastConnReady = false;
        autoNavigated = false;
        renderIdleHint();
      } else {
        const err = normalizeDeviceMessage(res && res.message ? res.message : '') || ((res && res.message) ? '' : t('device.unknownError'));
        setDeviceStatus('error', err ? t('device.statusDisconnectFailed', { msg: err }) : t('device.statusDisconnectFailedPlain'));
      }
    } catch (e) {
      lastConnReady = false;
      const err = normalizeDeviceMessage(e && (e.message || e)) || t('device.unknownError');
      setDeviceStatus('error', t('device.statusDisconnectFailed', { msg: err }));
    } finally {
      btnDisconnect.disabled = false;
    }
  });

  selectEl.addEventListener('change', () => {
    deviceList.sync();
    if (lastConnReady) return;
    if (scanState.status !== 'success') return;
    renderIdleHint();
  });

  let lastConnState = { type: 'idle', name: '', msg: '' };

  async function renderConnectionHint(type, name, msg) {
    if (type === 'connected' || type === 'ready') {
      lastConnReady = true;
      const ok = await checkChannelReady();
      if (ok && channelAppliedOk) {
        setDeviceStatus('success', t('device.statusConnectedApplied'));
        if (!autoNavigated && (location.hash === '#device' || !location.hash)) {
          autoNavigated = true;
          await navigate('#mode');
        }
      } else {
        setDeviceStatus('success', t('device.statusConnectedNeedApply'));
        autoNavigated = false;
      }
    }
    else if (type === 'connecting') setDeviceStatus('error', t('device.statusConnecting', { name: name || t('device.defaultDeviceName') }));
    else if (type === 'error') {
      const detail = [name, msg].filter(Boolean).join(t('device.detailSep'));
      setDeviceStatus('error', detail ? t('device.statusConnectFailed', { msg: detail }) : t('device.statusConnectFailedPlain'));
    }
    else if (type === 'disconnected' || type === 'stopped') {
      autoNavigated = false;
      lastConnReady = false;
      renderIdleHint();
    }
    else {
      lastConnReady = false;
      renderIdleHint();
    }
  }

  async function refreshHint() {
    try {
      const st = await getStatus();
      const last = st && st.device && st.device.last ? st.device.last : null;
      const type = last && last.type ? String(last.type) : 'idle';
      const name = last && last.name ? String(last.name) : '';
      const msg = last && last.message ? String(last.message) : '';
      lastConnState = { type, name, msg };
      await renderConnectionHint(type, normalizeDeviceName(name), normalizeDeviceMessage(msg));
    } catch (_) {}
  }

  onLangChange(() => {
    refreshOptionTexts(selectEl);
    deviceList.sync();
    void renderConnectionHint(lastConnState.type, normalizeDeviceName(lastConnState.name), normalizeDeviceMessage(lastConnState.msg));
  });

  setInterval(refreshHint, 1200);
  refreshHint();
}
