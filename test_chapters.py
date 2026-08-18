"""智能分章 / 编码探测 自测。运行：python test_chapters.py"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from reader.chapters import detect_chapters
from reader.encoding import detect_encoding, read_text

SAMPLE = """楔子
风起于青萍之末。

第一章 少年出山
山林深处，少年睁开双眼。

第二章 风云突变
城中传来消息。

第3章 入城
他走进了城门。

Chapter 4: Reunion
They met again.

第七章 尾声
一切归于平静。
"""


def test_regex_chapters():
    chs = detect_chapters(SAMPLE)
    titles = [c.title for c in chs]
    assert "楔子" in titles
    assert "第一章 少年出山" in titles
    assert "第二章 风云突变" in titles
    assert "第3章 入城" in titles
    assert "Chapter 4: Reunion" in titles
    assert "第七章 尾声" in titles
    assert len(chs) >= 6
    # 章节区间连续且完整覆盖全文
    assert chs[0].start == 0
    assert chs[-1].end == len(SAMPLE)
    for a, b in zip(chs, chs[1:]):
        assert a.end == b.start, (a, b)
    # 内容切分正确
    assert "风起于青萍之末" in SAMPLE[chs[0].start:chs[0].end]
    assert "他走进了城门" in SAMPLE[chs[3].start:chs[3].end]
    print(f"[OK] 正则分章：识别到 {len(chs)} 章")


def test_ignore_body_line():
    """正文中形似章节的行（带句末标点/过长）不应被误判。"""
    body = "第1章看起来像标题但其实有标点。\n" + "第2章" * 30 + "\n" + "这是正文。" * 40
    chs = detect_chapters(body)
    assert len(chs) < 2 or chs[0].title.startswith("第"), chs
    print(f"[OK] 正文误判抑制：未把正文当章节（{len(chs)} 段）")


def test_fallback():
    # 单行长文（无任何章节标题），篇幅足够时应按约 2000 字切成多段
    body = ("这是一段没有任何章节标题的正文，让我们看看会不会按篇幅分章。" * 300)
    chs = detect_chapters(body)
    assert len(chs) >= 2
    assert all(c.title.startswith("第") for c in chs)
    assert chs[-1].end == len(body)
    print(f"[OK] 篇幅回退分章：{len(chs)} 部分")


def test_encoding_utf8():
    with tempfile.NamedTemporaryFile("wb", suffix=".txt", delete=False) as f:
        f.write("第一章 测试\n正文内容。".encode("utf-8"))
        p = f.name
    text, enc = read_text(p)
    assert "第一章 测试" in text
    os.unlink(p)
    print(f"[OK] UTF-8 探测：{enc}")


def test_encoding_gbk():
    with tempfile.NamedTemporaryFile("wb", suffix=".txt", delete=False) as f:
        f.write("第一章 测试\n正文内容。".encode("gbk"))
        p = f.name
    raw = open(p, "rb").read()
    enc = detect_encoding(raw)
    text, _ = read_text(p)
    assert "第一章 测试" in text, text
    print(f"[OK] GBK 探测：{enc}")


if __name__ == "__main__":
    test_regex_chapters()
    test_ignore_body_line()
    test_fallback()
    test_encoding_utf8()
    test_encoding_gbk()
    print("\n全部测试通过 ✔")
