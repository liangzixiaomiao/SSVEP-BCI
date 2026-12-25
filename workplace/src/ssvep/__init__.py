"""SSVEP 解码工程核心包。

分层：stimulus（刺激呈现与 trigger） -> data（数据接入） -> preprocess（预处理/分段） ->
models（解码器） -> evaluation（离线评估） / realtime（在线推理） -> control（防抖与控制指令）。
"""

__version__ = "0.1.0"
