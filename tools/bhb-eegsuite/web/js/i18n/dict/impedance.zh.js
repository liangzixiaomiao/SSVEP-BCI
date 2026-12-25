/*
Copyright (c) 2026 BUAA BHB. All rights reserved.

文件功能: 中文字典片段——阻抗检测页（impedance.js、impedance_topomap.js）
作者: Spoon
*/

export default {
  imp: {
    start: '开启阻抗检测',
    stop: '停止阻抗检测',
    mapTitle: '阻抗可视化',
    sub: '用于上机前的电极接触检查',
    listLabel: '阻抗列表（*10 Ω）',
    listAria: '阻抗通道列表，可滚动查看更多',
    configHint: '通道选择与顺序请在“设备”页地形图中配置并应用到系统',
    legendTitle: '阈值：',
    legendDefault: '默认',
    listTitleMain: '工作电极阻抗',
    listTitleExtra: '参考电极阻抗',
    stateGood: '良好',
    stateWarn: '可用',
    stateBad: '偏高',
    stateUnknown: '未知',
    statusNoDevice: '设备未连接（请先在设备页连接）',
    statusParsing: '数据连接：解析中（等待数据）{extra}',
    statusNotStarted: '数据连接：未启动（请点击“开启阻抗检测”）{extra}',
    statusLslError: '；LSL：{error}',
    statusStreamOk: '数据连接：已连接（数据流）',
    statusStreamDelay: '数据连接：已连接（数据延迟）',
    statusStreamWait: '数据连接：已连接（等待数据）',
    ariaEnableChannel: '启用通道 {name}',
    ariaDisableChannel: '停用通道 {name}',
    ariaSelectChannel: '选择通道 {name}',
  },
};
