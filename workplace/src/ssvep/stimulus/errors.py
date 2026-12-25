"""刺激模块的异常定义（独立模块以避免循环导入）。"""

from __future__ import annotations


class ParadigmError(ValueError):
    """范式参数在给定刷新率/硬件条件下不可实现。"""
