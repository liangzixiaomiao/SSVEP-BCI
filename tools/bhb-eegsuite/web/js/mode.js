/*
Copyright (c) 2026 BUAA BHB. All rights reserved.

文件功能: 模式选择页逻辑（进入 EEG/阻抗/tDCS 页面）
作者: Spoon
*/

import { getConfig, getStatus, modeSelect } from './api.js';
import { navigate } from './router.js';
import { t, onLangChange } from './i18n/i18n.js';

function ensureDefaultDesc(btn) {
  if (!btn) return '';
  const desc = btn.querySelector('.mode-desc');
  if (!desc) return '';
  if (!btn.dataset.defaultDesc) btn.dataset.defaultDesc = desc.textContent || '';
  return btn.dataset.defaultDesc || '';
}

function setModeUnavailable(btn, unavailable, reason) {
  if (!btn) return;
  const defaultDesc = ensureDefaultDesc(btn);
  const state = btn.querySelector('.mode-card__state');
  const stateLabel = state ? state.querySelector('span') : null;
  if (stateLabel && !stateLabel.dataset.defaultLabel) {
    stateLabel.dataset.defaultLabel = stateLabel.textContent || 'READY';
  }
  // 保持卡片可点击，设备不可用时由应用内弹窗解释原因。
  btn.disabled = false;
  btn.dataset.unavailable = unavailable ? 'true' : 'false';
  if (state) state.classList.toggle('mode-card__state--unavailable', !!unavailable);
  if (stateLabel) {
    stateLabel.textContent = unavailable
      ? 'UNAVAILABLE'
      : (stateLabel.dataset.defaultLabel || 'READY');
  }
  const desc = btn.querySelector('.mode-desc');
  if (!desc) return;
  if (unavailable) {
    desc.textContent = reason || t('mode.unavailable');
    return;
  }
  desc.textContent = defaultDesc || desc.textContent;
}

function bindNoticeModal() {
  const modal = document.getElementById('mode-notice-modal');
  const title = document.getElementById('mode-notice-modal-title');
  const desc = document.getElementById('mode-notice-modal-desc');
  const confirmBtn = document.getElementById('mode-notice-modal-confirm');
  if (!modal || !title || !desc || !confirmBtn) return () => {};

  let returnFocus = null;

  const closeModal = () => {
    modal.hidden = true;
    if (returnFocus && typeof returnFocus.focus === 'function') {
      returnFocus.focus();
    }
    returnFocus = null;
  };

  const openModal = (nextTitle, nextDesc, trigger) => {
    title.textContent = nextTitle;
    desc.textContent = nextDesc;
    returnFocus = trigger || document.activeElement;
    modal.hidden = false;
    window.requestAnimationFrame(() => {
      confirmBtn.focus();
    });
  };

  confirmBtn.addEventListener('click', closeModal);
  modal.addEventListener('click', (event) => {
    if (event.target === modal) closeModal();
  });
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && !modal.hidden) closeModal();
  });

  return openModal;
}

function applyTdcsAvailability(btn, cfg, st) {
  if (!btn || !cfg) return;
  const nChannels = cfg && cfg.n_channels ? Number(cfg.n_channels) : 8;
  const configEnabled = !!(cfg && cfg.tdcs && cfg.tdcs.enabled);
  const effectiveEnabled = (cfg && cfg.tdcs && typeof cfg.tdcs.effective_enabled === 'boolean')
    ? !!cfg.tdcs.effective_enabled
    : configEnabled;

  const statusCapable = Boolean(st && st.device && st.device.capabilities && st.device.capabilities.tdcs);
  const statusKnown = Boolean(st && st.device && st.device.module && typeof st.device.module === 'object');

  if (!effectiveEnabled || (configEnabled && statusKnown && !statusCapable)) {
    let reason = t('mode.unavailable');
    if (!configEnabled) {
      reason = t('mode.tdcsDisabledConfig');
    } else if (cfg && cfg.tdcs && cfg.tdcs.capable === false) {
      reason = t('mode.tdcsNoModule');
    } else if (statusKnown && !statusCapable) {
      reason = t('mode.tdcsNoModule');
    }
    setModeUnavailable(btn, true, reason);
    return;
  }

  const supported = (cfg && cfg.tdcs && Array.isArray(cfg.tdcs.supported_channel_modes))
    ? cfg.tdcs.supported_channel_modes.map(Number).filter(Number.isFinite)
    : [];
  if (supported.length && !supported.includes(nChannels)) {
    setModeUnavailable(btn, true, t('mode.tdcsUnsupportedChannels', { n: nChannels, modes: supported.join(', ') }));
    return;
  }

  setModeUnavailable(btn, false);
}

export function initModePage() {
  const eeg = document.getElementById('mode-eeg');
  const imp = document.getElementById('mode-impedance');
  const tdcs = document.getElementById('mode-tdcs');
  const ssvep = document.getElementById('mode-ssvep');
  const mi = document.getElementById('mode-mi');
  if (!eeg || !imp || !tdcs) return;

  ensureDefaultDesc(tdcs);
  const openNotice = bindNoticeModal();
  let lastCfg = null;
  let lastStatus = null;
  let lastNoticeRender = null;

  const showNotice = (render, trigger) => {
    lastNoticeRender = render;
    const content = render();
    openNotice(content.title, content.desc, trigger);
  };

  const applyLatest = () => {
    if (!lastCfg) return;
    applyTdcsAvailability(tdcs, lastCfg, lastStatus);
  };

  // 语言切换：重填已打开的提示弹窗；并在静态文案刷新后重新捕获卡片默认描述。
  onLangChange(() => {
    const modal = document.getElementById('mode-notice-modal');
    if (modal && !modal.hidden && lastNoticeRender) {
      const content = lastNoticeRender();
      openNotice(content.title, content.desc, null);
    }
    setTimeout(() => {
      delete tdcs.dataset.defaultDesc;
      applyLatest();
    }, 0);
  });

  void (async () => {
    try {
      const results = await Promise.allSettled([getConfig(), getStatus()]);
      if (results[0].status === 'fulfilled') lastCfg = results[0].value;
      if (results[1].status === 'fulfilled') lastStatus = results[1].value;
      applyLatest();
    } catch (_) {}
  })();

  window.addEventListener('app:config', (e) => {
    lastCfg = e && e.detail ? e.detail : null;
    applyLatest();
  });

  window.addEventListener('app:status', (e) => {
    lastStatus = e && e.detail ? e.detail : null;
    applyLatest();
  });

  eeg.addEventListener('click', async () => {
    try { await modeSelect('eeg'); } catch (_) {}
    await navigate('#eeg');
  });

  imp.addEventListener('click', async () => {
    try { await modeSelect('impedance'); } catch (_) {}
    await navigate('#impedance');
  });

  tdcs.addEventListener('click', async () => {
    if (tdcs.dataset.unavailable === 'true') {
      showNotice(() => ({ title: t('mode.noticeUnavailTitle'), desc: t('mode.noticeUnavailDesc') }), tdcs);
      return;
    }
    try { await modeSelect('tdcs'); } catch (_) {}
    await navigate('#tdcs');
  });

  const bindComingSoon = (btn, labelKey) => {
    if (!btn) return;
    btn.addEventListener('click', () => {
      showNotice(() => ({ title: t('mode.noticeDevTitle'), desc: t('mode.noticeDevDesc', { label: t(labelKey) }) }), btn);
    });
  };

  bindComingSoon(ssvep, 'mode.ssvep.full');
  bindComingSoon(mi, 'mode.mi.full');

  const track = document.getElementById('mode-secondary');
  const prev = document.getElementById('mode-scroll-prev');
  const next = document.getElementById('mode-scroll-next');
  const updateScrollEdges = () => {
    if (!track) return;
    track.classList.toggle('mode-carousel__track--compact', track.querySelectorAll('.mode-card').length <= 3);
    const max = Math.max(0, track.scrollWidth - track.clientWidth);
    if (prev) prev.classList.toggle('can-scroll', track.scrollLeft > 2);
    if (next) next.classList.toggle('can-scroll', track.scrollLeft < max - 2);
  };
  const scroll = (direction) => {
    if (!track) return;
    const card = track.querySelector('.mode-card');
    const styles = getComputedStyle(track);
    const gap = Number.parseFloat(styles.columnGap || styles.gap) || 14;
    const step = card ? card.getBoundingClientRect().width + gap : track.clientWidth * 0.28;
    track.scrollBy({ left: direction * step, behavior: 'smooth' });
  };
  if (prev) prev.onclick = () => scroll(-1);
  if (next) next.onclick = () => scroll(1);
  if (track) {
    window.addEventListener('app:modules-changed', updateScrollEdges);
    track.addEventListener('scroll', updateScrollEdges, { passive: true });
    track.addEventListener('keydown', (event) => {
      if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
        event.preventDefault();
        scroll(event.key === 'ArrowLeft' ? -1 : 1);
      }
    });
    if (typeof ResizeObserver === 'function') {
      const observer = new ResizeObserver(updateScrollEdges);
      observer.observe(track);
    }
    window.requestAnimationFrame(updateScrollEdges);
  }
}
