/*
Copyright (c) 2026 BUAA BHB. All rights reserved.

文件功能: 英文字典片段——阻抗检测页（impedance.js、impedance_topomap.js）
作者: Spoon
*/

export default {
  imp: {
    start: 'Start Impedance',
    stop: 'Stop Impedance',
    mapTitle: 'Impedance Visualization',
    sub: 'Electrode contact check before recording',
    listLabel: 'Impedance List (*10 Ω)',
    listAria: 'Impedance channel list, scroll for more',
    configHint: 'Configure channel selection and order in the topographic map on the Device page, then click Apply',
    legendTitle: 'Thresholds:',
    legendDefault: 'Default',
    listTitleMain: 'Working Electrode Impedance',
    listTitleExtra: 'Reference Electrode Impedance',
    stateGood: 'Good',
    stateWarn: 'Fair',
    stateBad: 'High',
    stateUnknown: 'Unknown',
    statusNoDevice: 'Device not connected (connect on the Device page first)',
    statusParsing: 'Data link: parsing (waiting for data){extra}',
    statusNotStarted: 'Data link: not started (click "Start Impedance Check"){extra}',
    statusLslError: '; LSL: {error}',
    statusStreamOk: 'Data link: connected (streaming)',
    statusStreamDelay: 'Data link: connected (delayed)',
    statusStreamWait: 'Data link: connected (waiting for data)',
    ariaEnableChannel: 'Enable channel {name}',
    ariaDisableChannel: 'Disable channel {name}',
    ariaSelectChannel: 'Select channel {name}',
  },
};
