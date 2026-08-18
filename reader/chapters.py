"""智能分章：从 TXT 全文识别章节标题并按章节切分。

策略：
1. 用一组正则逐行匹配常见章节标题（整行匹配，避免正文误判）：
   - 中文：第X章 / 第X回 / 第X节 / 第X卷 / 卷X / 第一部 等
   - 特殊：序章 / 楔子 / 前言 / 尾声 / 后记 / 番外 等
   - 英文：Chapter 1 / CHAPTER XII / Chapter One 等
2. 识别到 >= 2 个章节时按标题切分；
3. 否则回退为"按篇幅分章"（约 2000 字一段，尽量在段落边界切断）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# 中文字数/数字（支持阿拉伯数字、全角数字、中文数字、零〇、两）
_CN_NUM = r"[0-9０-９零〇一二三四五六七八九十百千万两]+"
# 常见中文章节单位
_CN_UNIT = r"[章回节卷部集篇]"
# 标题尾部允许出现的内容（排除句末标点，避免把正文句子当标题）
_TITLE_TAIL = r'[^\n。！？!?，,；;]{0,40}'

_PATTERNS: list[re.Pattern] = [
    # 第一章 / 第一百二十三章 / 第 1 章 标题
    re.compile(rf"^\s*第\s*{_CN_NUM}\s*{_CN_UNIT}\s*{_TITLE_TAIL}\s*$"),
    # 卷一 / 卷三 风云 / 第一部 江湖
    re.compile(rf"^\s*{_CN_UNIT}\s*{_CN_NUM}\s*{_TITLE_TAIL}\s*$"),
    # 序章 / 楔子 / 前言 / 引子 / 尾声 / 终章 / 后记 / 番外 等
    re.compile(
        rf"^\s*(?:序章|楔子|前言|引子|引言|序言|序|尾声|终章|最终章|后记|结语|"
        rf"番外(?:篇|外传)?)\s*{_TITLE_TAIL}\s*$"
    ),
    # Chapter 1 / Chapter 4: Reunion / CHAPTER I / Chapter One
    re.compile(
        r"^\s*[Cc][Hh][Aa][Pp][Tt][Ee][Rr]\s+"
        r"(?:\d+|[IVXLCDM]+|one|two|three|four|five|six|seven|eight|nine|ten|"
        r"first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\b"
        + _TITLE_TAIL
        + r"\s*$"
    ),
]

MAX_TITLE_LEN = 50


@dataclass
class Chapter:
    """一章的标题与在全文中的字符区间 [start, end)。"""

    title: str
    start: int
    end: int


def _match_title(line: str) -> str | None:
    """若整行是一个章节标题，返回清洗后的标题，否则返回 None。"""
    t = line.strip().strip("\ufeff")
    if not t or len(t) > MAX_TITLE_LEN:
        return None
    for pat in _PATTERNS:
        if pat.match(t):
            return t
    return None


def _fallback_split(text: str, target_chars: int = 2000) -> list[Chapter]:
    """未识别到章节时，按篇幅均匀分章（尽量在段落边界切断）。"""
    n = len(text)
    parts: list[Chapter] = []
    start = 0
    idx = 1
    while start < n:
        if n - start <= target_chars:
            parts.append(Chapter(f"第{idx}部分", start, n))
            break
        cut = start + target_chars
        end = text.find("\n\n", cut)          # 优先段落边界
        if end == -1 or end - cut > target_chars:
            end = text.find("\n", cut)        # 其次行尾
        if end == -1 or end - cut > target_chars * 1.5:
            end = cut                         # 否则硬切
        end = max(end, start + 1)
        parts.append(Chapter(f"第{idx}部分", start, end))
        start = end
        idx += 1
    if not parts:
        parts.append(Chapter("全文", 0, n))
    return parts


def detect_chapters(text: str, fallback_chars: int = 2000) -> list[Chapter]:
    """从全文识别章节。返回按出现顺序排列的 Chapter 列表，覆盖 [0, len(text))。"""
    candidates: list[tuple[int, str]] = []
    start = 0
    n = len(text)
    while start < n:
        end = text.find("\n", start)
        if end == -1:
            end = n
        line = text[start:end]
        title = _match_title(line)
        if title is not None:
            candidates.append((start, title))
        start = end + 1

    if len(candidates) >= 2:
        chapters: list[Chapter] = []
        for i, (pos, title) in enumerate(candidates):
            nxt = candidates[i + 1][0] if i + 1 < len(candidates) else n
            chapters.append(Chapter(title, pos, nxt))
        return chapters
    return _fallback_split(text, fallback_chars)
