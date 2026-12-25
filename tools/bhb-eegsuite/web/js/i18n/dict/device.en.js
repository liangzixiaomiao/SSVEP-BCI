/*
Copyright (c) 2026 BUAA BHB. All rights reserved.

文件功能: 英文字典片段——设备页（device.js、custom_select.js）
作者: Spoon
*/

export default {
  device: {
    cardTitle: 'Select Bluetooth Device',
    cardSub: 'Scan first, then select the target device to connect',
    scan: 'Scan',
    statusIdle: 'Status: Not connected',
    listLabel: 'Device List',
    scanFirst: 'Please click "Scan" first',
    listAria: 'Bluetooth device list',
    connect: 'Connect',
    disconnect: 'Stop',
    unknownDevice: 'Unknown device',
    defaultDeviceName: 'device',
    recentBadge: 'Recent',
    recentBadgeBracket: '[Recent]',
    signalLabel: 'RSSI',
    selectPrompt: 'Select a device',
    selectGeneric: 'Select',
    scanEmptyOption: 'No devices found',
    scanFailedOption: 'Scan failed',
    unknownError: 'Unknown error',
    detailSep: ': ',
    errNotConnected: 'Not connected',
    errTimeout: 'Timed out',
    errDisconnected: 'Disconnected',
    statusScanning: 'Status: Scanning…',
    statusScanFailed: 'Status: Scan failed: {msg}',
    statusScanFailedPlain: 'Status: Scan failed',
    statusScanEmpty: 'Status: No devices found. Power on the device and keep it nearby',
    statusSelected: 'Status: Selected: {name}',
    statusScanSuccess: 'Status: Found {count} device(s). Please select one',
    statusClickScan: 'Status: Please click "Scan"',
    statusSelectFirst: 'Status: Please select a device first',
    statusConnecting: 'Status: Connecting: {name}',
    statusConnectedNeedApply: 'Status: Connected. Confirm channels and click "Apply"',
    statusConnectedApplied: 'Status: Connected. Channels applied',
    statusConnectFailed: 'Status: Connection failed: {msg}',
    statusConnectFailedPlain: 'Status: Connection failed',
    statusDisconnecting: 'Status: Disconnecting…',
    statusDisconnectFailed: 'Status: Disconnect failed: {msg}',
    statusDisconnectFailedPlain: 'Status: Disconnect failed',
  },
};
