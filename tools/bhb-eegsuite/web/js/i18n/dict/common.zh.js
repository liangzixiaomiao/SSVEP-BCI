/*
Copyright (c) 2026 BUAA BHB. All rights reserved.

文件功能: 中文字典片段——通用与 index.html 静态文案（顶栏/导航/modal/页面静态文本）
作者: Spoon
*/

export default {
  lang: {
    toggle: '切换语言 / Switch language',
    toEn: '切换到 English',
    toZh: '切换到中文',
  },
  theme: {
    toggle: '切换日夜模式',
    toDark: '切换到夜间模式',
    toLight: '切换到日间模式',
  },
  nav: {
    main: '主导航',
    device: '设备选择',
    deviceShort: '设备',
    mode: '模式',
    modeShort: '模式',
  },
  conn: {
    idle: '未连接',
    waiting: '等待连接',
    unknownDevice: '未知设备',
    connected: '已连接：{name}',
    connectedNoColon: '已连接 {name}',
    connecting: '连接中：{name}',
    connectingNoColon: '连接中 {name}',
    failed: '连接失败：{name}',
    failedNoColon: '连接失败 {name}',
    disconnected: '连接已断开：{name}',
    disconnectedNoColon: '连接已断开 {name}',
    backendNoResponse: '后端未响应',
  },
  power: {
    aria: '断开蓝牙并关闭系统',
    modalTitle: '确认操作',
    modalDesc: '确认断开蓝牙并关闭系统吗？',
    shutting: '系统关闭中…',
    shuttingShort: '系统关闭中',
    shutdownFailed: '关机失败',
    closed: '系统已关闭',
  },
  common: {
    confirm: '确定',
    cancel: '取消',
    close: '关闭',
    clear: '清空',
    pause: '暂停输出',
    resume: '继续输出',
    filterPlaceholder: '过滤关键字',
    debugTitle: '调试输出',
    debugSub: '仅展示结构化调试事件，不展示网络/蓝牙连接信息',
    hideDebug: '隐藏调试',
    showDebug: '显示调试',
    noticeTitle: '功能提示',
  },
  page: {
    device: { title: '设备准备', desc: '完成设备扫描、通道配置与参考电极设置' },
    mode: { title: '模式选择', desc: '选择阻抗、脑电或电刺激等工作模式' },
    eeg: { title: '脑电采集', desc: '查看实时波形、功率谱与频带能量及结构化调试事件' },
    offline: { title: '数据存储', desc: '按会话导出原始或滤波后的脑电数据文件' },
    impedance: { title: '阻抗检测', desc: '通过地形图与阻抗列表快速检查电极接触状态' },
    tdcs: { title: '电刺激控制', desc: '实时监测刺激状态并下发 tDCS 控制指令' },
  },
};
