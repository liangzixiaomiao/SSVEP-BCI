/*
Copyright (c) 2026 BUAA BHB. All rights reserved.

文件功能: 前端 UI 小组件（Toast、连接徽章、页面切换）
作者: Spoon
*/

export function toast(message) {
  void message;
}

export function setActivePage(pageId) {
  const body = document.querySelector('.app-body');
  if (body) body.classList.toggle('no-scroll', pageId === 'page-mode');
  const pages = document.querySelectorAll('.page');
  pages.forEach(p => p.classList.remove('active'));
  const el = document.getElementById(pageId);
  if (el) el.classList.add('active');
}

export function setConnBadge(mode, text) {
  const badge = document.getElementById('conn-badge');
  const label = document.getElementById('conn-text');
  if (!badge || !label) return;
  badge.classList.remove('active');
  badge.classList.remove('error');
  if (mode === 'active') badge.classList.add('active');
  if (mode === 'error') badge.classList.add('error');
  label.textContent = String(text || '');
}

/**
 * 写入状态提示条文案：把「标签：说明」拆成标签与内容两层，
 * 两段之间的固定间隔由样式表提供，避免冒号与正文粘连；
 * 无「标签：」前缀的文案（如 tDCS 的提示语）仍整体写入。
 * @param {HTMLElement|null} el 目标状态条元素
 * @param {string} text 已完成翻译的状态文案
 */
export function setStatusBoxText(el, text) {
  if (!el) return;
  const raw = String(text || '');
  const match = raw.match(/^([^：:]{1,10}[：:])\s*([\s\S]+)$/);
  if (!match) {
    el.textContent = raw;
    return;
  }
  const content = document.createElement('span');
  content.className = 'status-box__content';
  const label = document.createElement('span');
  label.className = 'status-box__label';
  label.textContent = match[1];
  const msg = document.createElement('span');
  msg.className = 'status-box__msg';
  msg.textContent = match[2];
  content.append(label, msg);
  el.replaceChildren(content);
}
