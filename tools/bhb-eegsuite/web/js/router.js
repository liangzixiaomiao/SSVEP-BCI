/*
Copyright (c) 2026 BUAA BHB. All rights reserved.

文件功能: 简单前端路由（hash 驱动页面显示 + 进入/离开钩子）
作者: Spoon
*/

import { setActivePage } from './ui.js';
import { applyLangFit } from './i18n/fit.js';

const routes = new Map();
let currentHash = '';

export function registerRoute(hash, cfg) {
  routes.set(hash, cfg);
}

function normalizeHash(h) {
  const v = String(h || '').trim();
  if (!v) return '#device';
  if (v.startsWith('#')) return v;
  return `#${v}`;
}

export async function navigate(hash) {
  window.location.hash = normalizeHash(hash);
}

async function applyRoute(nextHash) {
  const nh = normalizeHash(nextHash);
  if (nh === currentHash) return;

  const next = routes.get(nh) || routes.get('#device');
  if (!next) return;
  if (typeof next.beforeEnter === 'function' && !await next.beforeEnter()) return;
  if (normalizeHash(window.location.hash) !== nh) return;

  const prev = routes.get(currentHash);
  if (prev && typeof prev.onLeave === 'function') {
    try { await prev.onLeave(); } catch (_) {}
  }

  currentHash = nh;
  setActivePage(next.pageId);
  // 页面由隐藏转为可见后才能量到真实尺寸，因此进入页面后重新锁定英文按钮尺寸。
  applyLangFit();
  if (typeof next.onEnter === 'function') {
    try {
      await next.onEnter();
    } catch (error) {
      // 页面进入失败只记录日志，禁止把错误堆栈写入业务按钮等界面元素。
      console.error('route enter failed', nh, error);
    }
  }
  applyLangFit();
}

export function startRouter() {
  window.addEventListener('hashchange', () => { applyRoute(window.location.hash); });
  applyRoute(window.location.hash);
}
