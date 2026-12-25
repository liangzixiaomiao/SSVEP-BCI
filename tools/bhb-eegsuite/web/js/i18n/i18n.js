/*
Copyright (c) 2026 BUAA BHB. All rights reserved.

文件功能: 前端中英双语核心（字典查找、语言切换、静态文案批量应用、语言变更事件）
作者: Spoon
*/

import zh from './zh.js';
import en from './en.js';

const DICTS = { zh, en };
const STORAGE_KEY = 'bhb_lang';
const LANG_EVENT = 'bhb-lang-change';

let currentLang = 'zh';

/**
 * 获取当前语言代码。
 * @returns {'zh'|'en'} 当前语言
 */
export function getLang() {
  return currentLang;
}

/**
 * 按点分 key 在指定字典中查找文案。
 * @param {Object} dict 字典对象
 * @param {string} key 点分 key，如 'page.device.scan'
 * @returns {string|undefined} 命中文案或 undefined
 */
function lookup(dict, key) {
  let node = dict;
  for (const part of String(key).split('.')) {
    if (!node || typeof node !== 'object') return undefined;
    node = node[part];
  }
  return typeof node === 'string' ? node : undefined;
}

/**
 * 翻译指定 key，支持 {name} 形式占位符替换。
 * 查找顺序：当前语言 -> 中文 -> key 本身。
 * @param {string} key 点分 key
 * @param {Object} [params] 占位符参数
 * @returns {string} 翻译结果
 */
export function t(key, params) {
  return tIn(currentLang, key, params);
}

/**
 * 按指定语言翻译（不依赖当前语言状态）。
 * @param {'zh'|'en'} lang 目标语言
 * @param {string} key 点分 key
 * @param {Object} [params] 占位符参数
 * @returns {string} 翻译结果
 */
export function tIn(lang, key, params) {
  let text = lookup(DICTS[lang], key);
  if (text === undefined) text = lookup(DICTS.zh, key);
  if (text === undefined) return String(key);
  if (params && typeof params === 'object') {
    for (const [k, v] of Object.entries(params)) {
      text = text.split(`{${k}}`).join(String(v));
    }
  }
  return text;
}

/**
 * 构造语言切换控件内容：显示将要切换到的语言（中文页面显示 en，英文页面显示 中）。
 * @param {'zh'|'en'} lang 当前语言
 * @returns {string} 可写入按钮的 HTML 片段
 */
function buildLangSwitch(lang) {
  return lang === 'zh'
    ? '<span class="lang-label lang-label--latin">EN</span>'
    : '<span class="lang-label">中</span>';
}

/**
 * 更新顶栏语言按钮的目标语言文字与无障碍标签。
 */
function renderLangButton() {
  const btn = document.getElementById('lang-toggle');
  if (!btn) return;
  btn.innerHTML = buildLangSwitch(currentLang);
  const label = t(currentLang === 'zh' ? 'lang.toEn' : 'lang.toZh');
  btn.setAttribute('aria-label', label);
  btn.setAttribute('title', label);
}

/**
 * 切换语言并持久化，派发 bhb-lang-change 事件。
 * @param {string} lang 目标语言（'zh' 或 'en'）
 * @param {boolean} [silent=false] 为 true 时不派发事件（初始化用）
 */
export function setLang(lang, silent = false) {
  currentLang = lang === 'en' ? 'en' : 'zh';
  document.documentElement.setAttribute('lang', currentLang === 'zh' ? 'zh-CN' : 'en');
  try { localStorage.setItem(STORAGE_KEY, currentLang); } catch (_) {}
  renderLangButton();
  if (!silent) {
    try { window.dispatchEvent(new CustomEvent(LANG_EVENT, { detail: { lang: currentLang } })); } catch (_) {}
  }
}

/**
 * 注册语言变更监听。
 * @param {(e: CustomEvent) => void} fn 回调
 */
export function onLangChange(fn) {
  window.addEventListener(LANG_EVENT, fn);
}

/**
 * 批量应用静态文案：扫描 data-i18n / data-i18n-placeholder /
 * data-i18n-title / data-i18n-aria / data-i18n-attr 属性并写入翻译。
 * data-i18n-attr 格式: "pageTitle:page.device.title,pageDesc:page.device.desc"，
 * 用于写入 el.dataset.pageTitle 等数据集属性。
 * @param {ParentNode} [root=document] 扫描根节点
 */
export function applyStatic(root = document) {
  root.querySelectorAll('[data-i18n]').forEach((el) => {
    el.textContent = t(el.getAttribute('data-i18n'));
  });
  root.querySelectorAll('[data-i18n-placeholder]').forEach((el) => {
    el.setAttribute('placeholder', t(el.getAttribute('data-i18n-placeholder')));
  });
  root.querySelectorAll('[data-i18n-title]').forEach((el) => {
    el.setAttribute('title', t(el.getAttribute('data-i18n-title')));
  });
  root.querySelectorAll('[data-i18n-aria]').forEach((el) => {
    el.setAttribute('aria-label', t(el.getAttribute('data-i18n-aria')));
  });
  root.querySelectorAll('[data-i18n-alt]').forEach((el) => {
    el.setAttribute('alt', t(el.getAttribute('data-i18n-alt')));
  });
  root.querySelectorAll('[data-i18n-attr]').forEach((el) => {
    const spec = el.getAttribute('data-i18n-attr');
    spec.split(',').forEach((pair) => {
      const idx = pair.indexOf(':');
      if (idx <= 0) return;
      const attr = pair.slice(0, idx).trim();
      const key = pair.slice(idx + 1).trim();
      if (attr && key) el.dataset[attr] = t(key);
    });
  });
}

/**
 * 初始化语言：读取 localStorage（默认简体中文），应用静态文案但不派发事件。
 */
export function initLang() {
  let stored = 'zh';
  try { stored = localStorage.getItem(STORAGE_KEY) || 'zh'; } catch (_) {}
  const q = new URLSearchParams(location.search).get('lang');
  if (q === 'en' || q === 'zh') stored = q;
  setLang(stored, true);
  applyStatic();
}

/**
 * 绑定顶栏语言切换按钮点击事件（中文 <-> English 循环切换）。
 */
export function initLangToggle() {
  const btn = document.getElementById('lang-toggle');
  if (!btn) return;
  renderLangButton();
  btn.onclick = () => {
    setLang(currentLang === 'zh' ? 'en' : 'zh');
    applyStatic();
  };
}

