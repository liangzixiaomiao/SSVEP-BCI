/*
Copyright (c) 2026 BUAA BHB. All rights reserved.

文件功能: tDCS 控制面板（根据后端下发的两级指令元数据生成按钮，并支持带参指令编码与下发）
作者: Spoon
*/

import { getTwoLevelCommands, sendTwoLevelCommand } from './api.js';
import { t, onLangChange, getLang } from './i18n/i18n.js';

let bound = false;
let commands = null;
let containerEl = null;
let reportFn = null;

const TDCS_L1 = 0x07;

function normalizeInt(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return null;
  return Math.trunc(n);
}

function clampInt(n, min, max) {
  const x = normalizeInt(n);
  if (x === null) return null;
  if (x < min) return min;
  if (x > max) return max;
  return x;
}

function toU16beBytes(u16) {
  const v = clampInt(u16, 0, 65535);
  if (v === null) return null;
  return [(v >> 8) & 0xFF, v & 0xFF];
}

function setReport(fn) {
  reportFn = typeof fn === 'function' ? fn : null;
}

function report(text, kind) {
  if (reportFn) reportFn(text, kind);
}

function el(tag, className, text) {
  const e = document.createElement(tag);
  if (className) e.className = className;
  if (text !== undefined) e.textContent = String(text);
  return e;
}

async function doSend(l1, l2, data, label) {
  const cmdLabel = label || t('tdcs.cmdDefaultLabel');
  try {
    report(t('tdcs.cmdSending', { label: cmdLabel }), '');
    const res = await sendTwoLevelCommand(l1, l2, data || null);
    const ok = !!(res && res.status === 'success');
    if (ok) {
      report(t('tdcs.cmdSent', { label: cmdLabel }), 'success');
    } else {
      const msg = res && res.message ? String(res.message) : t('tdcs.cmdFailedShort');
      report(t('tdcs.cmdFailed', { msg }), 'error');
    }
  } catch (e) {
    report(t('tdcs.cmdFailed', { msg: String(e && e.message ? e.message : e) }), 'error');
  }
}

function buildTdcsParamEncoder(l2) {
  const v = intOrNull(l2);
  if (v === 0x10) {
    return {
      label: t('tdcs.param.currentLabel'),
      placeholder: t('tdcs.param.currentPh'),
      encode: (text) => {
        const n = Number(String(text || '').trim());
        if (!Number.isFinite(n) || n < 0) return null;
        const u16 = Math.round((n * 65536) / 20.0);
        return toU16beBytes(u16);
      },
      preview: (text) => {
        const n = Number(String(text || '').trim());
        if (!Number.isFinite(n) || n < 0) return null;
        return Math.round((n * 65536) / 20.0);
      },
    };
  }
  if (v === 0x20) {
    return {
      label: t('tdcs.param.rampUpLabel'),
      placeholder: t('tdcs.param.rampUpPh'),
      encode: (text) => {
        const n = Number(String(text || '').trim());
        if (!Number.isFinite(n) || n < 0) return null;
        const u16 = Math.round(n * 10.0);
        return toU16beBytes(u16);
      },
      preview: (text) => {
        const n = Number(String(text || '').trim());
        if (!Number.isFinite(n) || n < 0) return null;
        return Math.round(n * 10.0);
      },
    };
  }
  if (v === 0x21) {
    return {
      label: t('tdcs.param.holdLabel'),
      placeholder: t('tdcs.param.holdPh'),
      encode: (text) => {
        const n = Number(String(text || '').trim());
        if (!Number.isFinite(n) || n < 0) return null;
        const u16 = Math.round(n);
        return toU16beBytes(u16);
      },
      preview: (text) => {
        const n = Number(String(text || '').trim());
        if (!Number.isFinite(n) || n < 0) return null;
        return Math.round(n);
      },
    };
  }
  if (v === 0x22) {
    return {
      label: t('tdcs.param.rampDownLabel'),
      placeholder: t('tdcs.param.rampDownPh'),
      encode: (text) => {
        const n = Number(String(text || '').trim());
        if (!Number.isFinite(n) || n < 0) return null;
        const u16 = Math.round(n * 10.0);
        return toU16beBytes(u16);
      },
      preview: (text) => {
        const n = Number(String(text || '').trim());
        if (!Number.isFinite(n) || n < 0) return null;
        return Math.round(n * 10.0);
      },
    };
  }
  if (v === 0x23) {
    return {
      label: t('tdcs.param.alarmLabel'),
      placeholder: t('tdcs.param.alarmPh'),
      encode: (text) => {
        const n = Number(String(text || '').trim());
        if (!Number.isFinite(n) || n < 0) return null;
        const u16 = Math.round(n * 8000.0);
        return toU16beBytes(u16);
      },
      preview: (text) => {
        const n = Number(String(text || '').trim());
        if (!Number.isFinite(n) || n < 0) return null;
        return Math.round(n * 8000.0);
      },
    };
  }
  return null;
}

function intOrNull(v) {
  const n = normalizeInt(v);
  return n === null ? null : (n & 0xFF);
}

function renderTdcsButtons(cmds) {
  const root = el('div', 'tdcs-controls');
  const all = Array.isArray(cmds && cmds.commands) ? cmds.commands : [];
  const tdcs = all.find((x) => intOrNull(x && x.l1) === TDCS_L1) || null;
  const children = Array.isArray(tdcs && tdcs.children) ? tdcs.children : [];
  const preferredOrder = new Map([
    [0x10, 0],
    [0x21, 1],
    [0x15, 2],
    [0x16, 3],
    [0x20, 4],
    [0x22, 5],
    [0x23, 6],
  ]);
  const orderedChildren = [...children].sort((a, b) => {
    const la = intOrNull(a && a.l2);
    const lb = intOrNull(b && b.l2);
    const ka = la === null ? 9999 : (preferredOrder.has(la) ? preferredOrder.get(la) : 1000 + la);
    const kb = lb === null ? 9999 : (preferredOrder.has(lb) ? preferredOrder.get(lb) : 1000 + lb);
    return ka - kb;
  });

  const grid = el('div', 'tdcs-ops-grid');
  for (const c of orderedChildren) {
    const l2 = intOrNull(c && c.l2);
    if (l2 === null) continue;
    if (l2 === 0x01 || l2 === 0x02) continue;
    const payloadSpec = String(c.payload_spec || 'none');
    // desc/name/help 为后端下发的指令元数据（后端文案）：中文原样展示；
    // 英文界面按指令短 key 映射本地化说明，避免英文页出现中文。
    const fullTitle = String(c.desc || c.name || '').trim() || t('tdcs.opDefault');

    const shortKey = (() => {
      if (l2 === 0x15) return 'tdcs.op.enableHv';
      if (l2 === 0x16) return 'tdcs.op.disableHv';
      if (l2 === 0x10) return 'tdcs.op.setCurrent';
      if (l2 === 0x20) return 'tdcs.op.rampUp';
      if (l2 === 0x21) return 'tdcs.op.hold';
      if (l2 === 0x22) return 'tdcs.op.rampDown';
      if (l2 === 0x23) return 'tdcs.op.alarm';
      return null;
    })();
    const shortTitle = shortKey ? t(shortKey) : fullTitle;
    const helpKey = shortKey ? `${shortKey}Help` : '';
    const help = (helpKey && getLang() === 'en') ? t(helpKey) : (String(c.help || '').trim() || '');

    const card = el('div', 'tdcs-op-card');
    const head = el('div', 'tdcs-op-head');
    const btn = el('button', 'btn tdcs-op-btn', shortTitle);
    if (shortKey) btn.setAttribute('data-i18n', shortKey);
    const desc = el('div', 'tdcs-op-desc', help || '');
    if (!help) desc.style.display = 'none';

    if (payloadSpec === 'none') {
      btn.onclick = async () => { await doSend(TDCS_L1, l2, null, fullTitle); };
      head.appendChild(btn);
      head.appendChild(el('div', 'tdcs-op-right'));
      card.appendChild(head);
      card.appendChild(desc);
      grid.appendChild(card);
      continue;
    }

    if (payloadSpec === 'u16be') {
      const encoder = buildTdcsParamEncoder(l2);
      const input = el('input', 'tdcs-op-input');
      input.type = 'text';
      input.inputMode = 'decimal';
      input.placeholder = encoder ? encoder.placeholder : '';
      btn.onclick = async () => {
        if (!encoder) {
          report(t('tdcs.errNoEncoder'), 'error');
          return;
        }
        const bytes = encoder.encode(input.value);
        if (!bytes) {
          report(t('tdcs.errBadParam'), 'error');
          return;
        }
        await doSend(TDCS_L1, l2, bytes, fullTitle);
      };
      head.appendChild(btn);
      const right = el('div', 'tdcs-op-right');
      if (encoder && encoder.label) {
        input.setAttribute('aria-label', String(encoder.label));
      }
      right.appendChild(input);
      head.appendChild(right);
      card.appendChild(head);
      card.appendChild(desc);
      grid.appendChild(card);
      continue;
    }

    btn.onclick = async () => {
      report(t('tdcs.errUnsupportedPayload'), 'error');
    };
    head.appendChild(btn);
    head.appendChild(el('div', 'tdcs-op-right'));
    card.appendChild(head);
    card.appendChild(desc);
    grid.appendChild(card);
  }

  root.appendChild(grid);
  return root;
}

async function ensureCommands() {
  if (commands) return commands;
  commands = await getTwoLevelCommands();
  return commands;
}

function rerenderPanel() {
  if (!containerEl || !commands) return;
  containerEl.innerHTML = '';
  containerEl.appendChild(renderTdcsButtons(commands));
}

export async function initTdcsControlPanel(opts) {
  if (bound) return;
  bound = true;
  containerEl = document.getElementById((opts && opts.containerId) || 'tdcs-controls');
  setReport(opts && opts.report);
  if (!containerEl) return;
  // 语言切换：按缓存的指令元数据重建面板，仅重置前端文案，不下发任何指令。
  onLangChange(() => { rerenderPanel(); });
  try {
    const cmds = await ensureCommands();
    containerEl.innerHTML = '';
    containerEl.appendChild(renderTdcsButtons(cmds));
  } catch (e) {
    containerEl.innerHTML = '';
    containerEl.appendChild(el('div', 'hint-strip error', t('tdcs.panelLoadFailed', { msg: String(e && e.message ? e.message : e) })));
  }
}
