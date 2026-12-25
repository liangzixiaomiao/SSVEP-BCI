/*
Copyright (c) 2026 BUAA BHB. All rights reserved.

文件功能: 英文字典片段——通用与 index.html 静态文案（顶栏/导航/modal/页面静态文本）
作者: Spoon
*/

export default {
  lang: {
    toggle: 'Switch language / 切换语言',
    toEn: 'Switch to English',
    toZh: 'Switch to Chinese',
  },
  theme: {
    toggle: 'Toggle day/night mode',
    toDark: 'Switch to night mode',
    toLight: 'Switch to day mode',
  },
  nav: {
    main: 'Main navigation',
    device: 'Device selection',
    deviceShort: 'Dev',
    mode: 'Mode',
    modeShort: 'Mode',
  },
  conn: {
    idle: 'Not connected',
    waiting: 'Waiting for connection',
    unknownDevice: 'Unknown device',
    connected: 'Connected: {name}',
    connectedNoColon: 'Connected {name}',
    connecting: 'Connecting: {name}',
    connectingNoColon: 'Connecting {name}',
    failed: 'Connection failed: {name}',
    failedNoColon: 'Connection failed {name}',
    disconnected: 'Disconnected: {name}',
    disconnectedNoColon: 'Disconnected {name}',
    backendNoResponse: 'Backend not responding',
  },
  power: {
    aria: 'Disconnect Bluetooth and shut down the system',
    modalTitle: 'Confirm Action',
    modalDesc: 'Disconnect Bluetooth and shut down the system?',
    shutting: 'Shutting down…',
    shuttingShort: 'Shutting down',
    shutdownFailed: 'Shutdown failed',
    closed: 'System shut down',
  },
  common: {
    confirm: 'OK',
    cancel: 'Cancel',
    close: 'Close',
    clear: 'Clear',
    pause: 'Pause',
    resume: 'Resume',
    filterPlaceholder: 'Filter keywords',
    debugTitle: 'Debug Output',
    debugSub: 'Structured debug events only; no network/Bluetooth connection info',
    hideDebug: 'Hide',
    showDebug: 'Show',
    noticeTitle: 'Notice',
  },
  page: {
    device: { title: 'Device Setup', desc: 'Complete device scanning, channel configuration and reference electrode setup' },
    mode: { title: 'Mode Selection', desc: 'Select a working mode such as impedance, EEG or stimulation' },
    eeg: { title: 'EEG Acquisition', desc: 'View real-time waveforms, PSD and band power with structured debug events' },
    offline: { title: 'Data Storage', desc: 'Export raw or filtered EEG data files by session' },
    impedance: { title: 'Impedance Check', desc: 'Quickly check electrode contact via topographic map and impedance list' },
    tdcs: { title: 'Stimulation Control', desc: 'Monitor stimulation status and send tDCS control commands in real time' },
  },
};
