/*
Copyright (c) 2026 BUAA BHB. All rights reserved.

文件功能: 英文字典片段——EEG 采集页（eeg.js）
作者: Spoon
*/

export default {
  eeg: {
    debugSub: 'EEG packet-loss statistics only',
    start: 'Start EEG',
    stop: 'Stop EEG',
    signalTitle: 'Real-time EEG (Time Domain)',
    sub: 'Real-time push over WebSocket',
    settings: 'Oscilloscope Settings',
    hintNoDevice: 'Device not connected (connect it on the Device page first)',
    hintNoStream: 'Acquisition not started or data bus not ready (click "Start EEG"){extra}',
    hintLslSuffix: '; LSL: {error}',
    hintBackendDown: 'Backend not responding',
    hintStopping: 'Stopping acquisition...',
    hintEchartsMissing: 'Waveform visualization component (ECharts) failed to load. For offline use, avoid external CDN resources and bundle them locally.',
    lossRate: 'Packet loss',
    notchHint: ' ｜ {hz}Hz power-line notch on by default',
    settingsVertical: 'Vertical Scale (Amplitude)',
    settingsAutoRange: 'Auto range',
    settingsFixedRange: 'Fixed range',
    settingsHorizontal: 'Horizontal Time Base (Time Window)',
    settingsWindowSec: 'Window length (s)',
    settingsBandpass: 'Band-pass Filter',
    settingsFilterEnable: 'Enable filter',
    settingsLowCut: 'Low cutoff (Hz)',
    settingsHighCut: 'High cutoff (Hz)',
    settingsOrder: 'Filter order',
    apply: 'Apply',
  },
};
