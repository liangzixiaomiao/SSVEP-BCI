/*
Copyright (c) 2026 BUAA BHB. All rights reserved.

文件功能: 中文字典片段——模式页与杂项（mode.js、modules.js、ui.js、router.js）
作者: Spoon
*/

export default {
  mode: {
    title: '模式选择',
    sub: '请选择本次会话需要进入的工作模式',
    moduleManager: '模块管理',
    scrollPrev: '向左查看更多功能',
    scrollNext: '向右查看更多功能',
    more: '更多功能',
    unavailable: '当前功能已禁用',
    tdcsDisabledConfig: '电刺激模式已在配置中禁用（tdcs.enabled=false）',
    tdcsNoModule: '当前设备不带电刺激模块，电刺激模式已禁用',
    tdcsUnsupportedChannels: '当前 {n} 通道模式不支持电刺激（tdcs.supported_channel_modes={modes}）',
    noticeUnavailTitle: '设备不可用',
    noticeUnavailDesc: '当前设备不可用，无法进入电刺激模式。',
    noticeDevTitle: '功能开发中',
    noticeDevDesc: '{label}功能正在开发中，敬请期待。',
    impedance: {
      title: '阻抗检测',
      desc: '用于上机前的电极接触检查：开启后实时接收各通道阻抗，并以地形图与列表展示，帮助快速定位接触不良通道，便于调整电极与导电介质。',
      alt: '阻抗检测模式',
    },
    eeg: {
      title: '脑电采集',
      desc: '用于实时脑电采集与可视化：开始采集后通过 WebSocket 显示多通道波形，并支持 PSD 分析和离线保存，可选择使用带通滤波器。',
      alt: '脑电采集模式',
    },
    tdcs: {
      title: '电刺激',
      desc: '用于经颅直流电刺激（tDCS）控制与监测：支持开启/停止刺激、下发电流/缓升/稳定/缓降/报警阈值等控制指令，并实时展示输出电流、高压电压、故障状态与电量；是否启用由配置开关控制。',
      alt: '电刺激 tDCS 模式',
    },
    ssvep: {
      title: '稳态视觉诱发电位',
      desc: '稳态视觉诱发电位：用于刺激参数配置、频率/相位设计与在线识别（预留）。',
      alt: '稳态视觉诱发电位模式',
      full: '稳态视觉诱发电位（SSVEP）',
    },
    mi: {
      title: '运动想象',
      desc: '运动想象：用于任务范式、训练流程与在线分类/反馈闭环（预留）。',
      alt: '运动想象模式',
      full: '运动想象（MI）',
    },
    music: {
      title: '文本-音频多模态',
      desc: '选择文本与音频，同步记录脑电和事件，逐项保存实验数据。',
      alt: '文本-音频多模态',
      aria: '打开文本-音频多模态模块管理',
      notInstalled: '未安装',
    },
  },
  module: {
    title: '模块管理',
    sub: '按需安装实验功能',
    musicName: '文本-音频多模态',
    musicDesc: '文本与音频同步呈现、脑电采集、实验事件记录与批量导出。',
    notInstalled: '未安装',
    ready: 'READY',
    progressAria: '模块下载进度',
    install: '安装',
    uninstall: '卸载',
    installedVer: '已安装 {version}',
    oldVersion: '旧版',
    installing: '正在安装',
    canInstall: '可安装 {version}',
    checking: '检查模块源中',
    installingShort: '安装中',
    updateTo: '更新至 {version}',
    downloadInstall: '下载并安装',
    uninstalling: '卸载中',
    musicAriaEnter: '进入文本-音频多模态',
    statusReadFailed: '状态读取失败',
    installFailed: '安装失败，请重试',
    uninstallFailed: '卸载失败，请重试',
    assetLoadFailed: '模块资源加载失败，请重新安装后重试',
    styleLoadFailed: '模块样式加载失败',
  },
};
