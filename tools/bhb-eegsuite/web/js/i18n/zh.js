/*
Copyright (c) 2026 BUAA BHB. All rights reserved.

文件功能: 中文字典入口（深度合并 dict/ 下各模块中文片段）
作者: Spoon
*/

import common from './dict/common.zh.js';
import device from './dict/device.zh.js';
import topomap from './dict/topomap.zh.js';
import eeg from './dict/eeg.zh.js';
import psd from './dict/psd.zh.js';
import impedance from './dict/impedance.zh.js';
import offline from './dict/offline.zh.js';
import tdcs from './dict/tdcs.zh.js';
import mode from './dict/mode.zh.js';

/**
 * 深度合并多个字典片段（后者覆盖前者同名叶子）。
 * @param  {...Object} parts 字典片段
 * @returns {Object} 合并后的字典
 */
function merge(...parts) {
  const out = {};
  for (const part of parts) {
    if (!part || typeof part !== 'object') continue;
    for (const [k, v] of Object.entries(part)) {
      if (v && typeof v === 'object' && out[k] && typeof out[k] === 'object') {
        out[k] = merge(out[k], v);
      } else {
        out[k] = v;
      }
    }
  }
  return out;
}

export default merge(common, device, topomap, eeg, psd, impedance, offline, tdcs, mode);
