/*
Copyright (c) 2026 BUAA BHB. All rights reserved.

文件功能: 英文态按钮容器尺寸对齐（以中文渲染尺寸作为统一盒子，仅英文态写入，必要时仅缩小英文字号，中文态不写入任何样式）
作者: Spoon
*/

import { getLang, tIn } from './i18n.js';

const FIT_PROPS = ['width', 'min-width', 'max-width', 'font-size', 'letter-spacing', 'white-space', 'display', 'text-align', 'padding-left', 'padding-right', 'gap'];
const MIN_FONT_RATIO = 0.8;
const MIN_SIDE_PADDING = 6;
const MAX_PADDING_CUT = 9;

/**
 * 读取按钮的多状态文案 key（data-i18n-width 优先，其次 data-i18n）。
 * @param {HTMLElement} el 按钮元素
 * @returns {string[]} 文案 key 列表
 */
function keyList(el) {
  const raw = el.getAttribute('data-i18n-width') || el.getAttribute('data-i18n') || '';
  return raw.trim().split(/\s+/).filter(Boolean);
}

/**
 * 找到承载按钮文案的节点：按钮自身文本节点，或按钮内最深的文本叶子元素。
 * @param {HTMLElement} el 按钮元素
 * @returns {HTMLElement|null} 文案承载节点
 */
function labelTarget(el) {
  for (const node of el.childNodes) {
    if (node.nodeType === 3 && node.nodeValue.trim()) return el;
  }
  let found = null;
  el.querySelectorAll('*').forEach((desc) => {
    if (!desc.textContent.trim()) return;
    if ([...desc.children].some((child) => child.textContent.trim())) return;
    if (!found) found = desc;
  });
  return found;
}

/**
 * 写入按钮文案：按钮直排文本只替换首个非空文本节点，避免破坏内部图标。
 * @param {HTMLElement} el 按钮元素
 * @param {HTMLElement} target 文案承载节点
 * @param {string} text 目标文案
 */
function writeLabel(el, target, text) {
  if (target !== el) {
    target.textContent = text;
    return;
  }
  let applied = false;
  for (const node of el.childNodes) {
    if (node.nodeType !== 3 || !node.nodeValue.trim() || applied) continue;
    node.nodeValue = text;
    applied = true;
  }
}

/**
 * 用真实排版测量按钮在多套中文/英文文案下的渲染宽度（同一轮任务内同步换文，不产生可见闪烁）。
 * @param {HTMLElement} el 按钮或按钮内文案元素
 * @param {string[]} keys 文案 key 列表
 * @returns {{zh: number, en: number}} 中文/英文渲染宽度
 */
function measureBoxes(el, keys) {
  const target = labelTarget(el);
  if (!target) return { zh: 0, en: 0 };
  const isSelf = target === el;
  const textNodes = isSelf ? [...el.childNodes].filter((n) => n.nodeType === 3) : [];
  const savedValues = textNodes.map((node) => node.nodeValue);
  const savedText = isSelf ? null : target.textContent;
  const restore = () => {
    if (isSelf) {
      textNodes.forEach((node, i) => { node.nodeValue = savedValues[i]; });
      return;
    }
    target.textContent = savedText;
  };

  let zh = 0;
  let en = 0;
  for (const key of keys) {
    const zhText = tIn('zh', key);
    const enText = tIn('en', key);
    if (!zhText || !enText) continue;
    writeLabel(el, target, zhText);
    zh = Math.max(zh, el.getBoundingClientRect().width);
    writeLabel(el, target, enText);
    en = Math.max(en, el.getBoundingClientRect().width);
  }
  restore();
  return { zh, en };
}

/**
 * 把一个按钮或文案元素锁定为中文态容器尺寸。
 * 仅英文态写入；容器固定为中文宽度，英文超出时先借用内边距与字距余量，再按需缩小字号，均不改变容器尺寸。
 * @param {HTMLElement} el 按钮或按钮内文案元素
 * @param {string[]} keys 文案 key 列表
 * @param {boolean} isButton 是否为按钮本体
 */
function fitElement(el, keys, isButton) {
  if (!keys.length) return;
  const cs = getComputedStyle(el);
  if (Number.parseFloat(cs.flexGrow) > 0) return;
  const maxW = cs.maxWidth;
  if (maxW && maxW !== 'none' && Number.parseFloat(maxW) > 0) return;

  const { zh, en } = measureBoxes(el, keys);
  if (!zh || !en) return;
  const baseFont = Number.parseFloat(cs.fontSize) || 13;
  let overflow = en - zh;

  el.style.whiteSpace = 'nowrap';
  // 先借用按钮左右内边距的余量，让英文在原字号下也能排进中文容器（内容居中，观感不变）。
  if (overflow > 0.5) {
    const padL = Number.parseFloat(cs.paddingLeft) || 0;
    const padR = Number.parseFloat(cs.paddingRight) || 0;
    const cut = Math.min(overflow / 2, MAX_PADDING_CUT, padL - MIN_SIDE_PADDING, padR - MIN_SIDE_PADDING);
    if (cut > 0.5) {
      el.style.paddingLeft = `${(padL - cut).toFixed(2)}px`;
      el.style.paddingRight = `${(padR - cut).toFixed(2)}px`;
      overflow -= cut * 2;
    }
  }
  // 再收窄图标与文字的间距，进一步为英文让出空间。
  if (overflow > 0.5) {
    const gap = Number.parseFloat(cs.columnGap) || 0;
    const gapCut = Math.min(overflow, 3, gap);
    if (gapCut > 0.5) {
      el.style.gap = `${(gap - gapCut).toFixed(2)}px`;
      overflow -= gapCut;
    }
  }
  // 仍不足时微收字距，避免同一组按钮里出现不同字号（例如 Dev / Mode）。
  if (overflow > 0.5) {
    const enLongest = keys.map((key) => tIn('en', key) || '').reduce((a, b) => (a.length >= b.length ? a : b), '');
    const gaps = Math.max(1, enLongest.length - 1);
    const spacing = Math.min(0.3, overflow / gaps);
    if (spacing > 0.05) {
      el.style.letterSpacing = `-${spacing.toFixed(2)}px`;
      overflow -= spacing * gaps;
    }
  }
  // 仍不足时才按比例缩小英文字号，下限 0.8 倍，避免英文过小。
  let ratio = 1;
  if (overflow > 0.5) ratio = Math.max(zh / (zh + overflow), MIN_FONT_RATIO);
  if (ratio < 0.999) {
    el.style.fontSize = `${(baseFont * ratio).toFixed(2)}px`;
    el.style.letterSpacing = '0';
  }
  const px = `${zh.toFixed(2)}px`;
  if (isButton) {
    el.style.width = px;
    el.style.minWidth = px;
    el.style.maxWidth = px;
  } else {
    el.style.display = 'inline-block';
    el.style.textAlign = 'center';
    el.style.width = px;
  }
}

/**
 * 清空此前写入的尺寸覆盖，使元素回到样式表天然尺寸。
 * @param {HTMLElement|null} el 目标元素
 */
function clearFit(el) {
  if (!el) return;
  FIT_PROPS.forEach((prop) => el.style.removeProperty(prop));
}

/**
 * 收集需要锁定的元素：按钮本体（data-i18n / data-i18n-width）与按钮内文案元素。
 * @param {ParentNode} root 扫描根节点
 * @returns {Array<{el: HTMLElement, keys: string[], isButton: boolean}>} 待处理列表
 */
function collect(root) {
  const list = [];
  root.querySelectorAll('.btn').forEach((btn) => {
    const btnKeys = keyList(btn);
    if (btnKeys.length) {
      list.push({ el: btn, keys: btnKeys, isButton: true });
      return;
    }
    // 文案在按钮内部元素（如顶栏分段按钮的 span）时，锁定整个按钮盒子，
    // 这样图标、间距与文字一起参与中文尺寸基准，英文不会挤变形。
    const label = btn.querySelector('[data-i18n]');
    if (label) list.push({ el: btn, keys: keyList(label), isButton: true });
  });
  return list;
}

/**
 * 按当前语言刷新按钮尺寸：英文态锁定为中文尺寸，中文态清除覆盖。
 * @param {ParentNode} [root=document] 扫描根节点
 */
export function applyLangFit(root = document) {
  if (!root || typeof root.querySelectorAll !== 'function') return;
  const entries = collect(root);
  entries.forEach((entry) => clearFit(entry.el));
  if (getLang() !== 'en') return;
  entries.forEach((entry) => {
    try {
      fitElement(entry.el, entry.keys, entry.isButton);
    } catch (_) {}
  });
}
