"""透明悬浮 TXT 电子书阅读器。

模块：
    chapters  智能分章（正则识别 + 篇幅回退）
    encoding  TXT 编码探测（BOM / charset-normalizer / 回退链）
    storage   阅读状态持久化（窗口、字号、进度、百分比）
    app       透明悬浮主窗口（tkinter）
"""

__version__ = "1.0.0"
