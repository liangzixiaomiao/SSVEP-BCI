/*
Copyright (c) 2026 BUAA BHB. All rights reserved.

文件功能: 中文字典片段——EEG 采集页（eeg.js）
作者: Spoon
*/

export default {
  eeg: {
    debugSub: '仅展示 EEG 丢包率统计',
    start: '开始EEG采集',
    stop: '停止并导出',
    signalTitle: '实时脑电信号（时域）',
    sub: 'WebSocket 实时推送',
    settings: '示波器设置',
    hintNoDevice: '设备未连接（请先在设备页连接）',
    hintNoStream: '采集未启动或数据总线未就绪（请点击“开始采集”）{extra}',
    hintLslSuffix: '；LSL：{error}',
    hintBackendDown: '后端未响应',
    hintStopping: '正在停止采集...',
    hintEchartsMissing: '波形可视化组件未加载（ECharts）。若处于离线环境，请避免使用外部 CDN 资源，改为本地引入。',
    lossRate: '丢包率',
    notchHint: ' ｜ 默认开启 {hz}Hz 工频陷波',
    settingsVertical: '垂直量程（幅值）',
    settingsAutoRange: '自动量程',
    settingsFixedRange: '固定量程',
    settingsHorizontal: '水平时基（时间窗）',
    settingsWindowSec: '时窗长度（秒）',
    settingsBandpass: '带通滤波',
    settingsFilterEnable: '启用滤波器',
    settingsLowCut: '低截止频率（Hz）',
    settingsHighCut: '高截止频率（Hz）',
    settingsOrder: '滤波器阶数',
    apply: '应用',
  },
};
