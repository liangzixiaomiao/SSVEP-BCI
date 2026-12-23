/*
Copyright (c) 2026 BUAA BHB. All rights reserved.

文件功能: 英文字典入口（深度合并 dict/ 下各模块英文片段）
作者: Spoon
*/

import common from './dict/common.en.js';
import device from './dict/device.en.js';
import topomap from './dict/topomap.en.js';
import eeg from './dict/eeg.en.js';
import psd from './dict/psd.en.js';
import impedance from './dict/impedance.en.js';
import offline from './dict/offline.en.js';
import tdcs from './dict/tdcs.en.js';
import mode from './dict/mode.en.js';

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
