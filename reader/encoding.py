"""TXT 编码探测与读取。

优先级：
1. BOM（UTF-8 / UTF-16 / UTF-32）
2. 字节特征（\\x00 密集 → UTF-16 / UTF-32）
3. 严格 UTF-8 校验（合法即视为 UTF-8，避免误判）
4. 其余编码打分比较：charset-normalizer 候选 + 内置链（gb18030 / big5 / gbk），
   按解码后"汉字 vs 谚文/假名"的分布打分，防止 GBK 被误判为韩文编码
5. 兜底 utf-8（errors=replace）
"""

from __future__ import annotations


def _cjk_score(decoded: str) -> int:
    """给解码结果打分：汉字 +2，谚文/假名/控制字符扣分。

    同一段 CJK 字节流用正确编码解码时汉字密度最高；
    GBK 文本误按 cp949 解码会出现大量谚文音节，得分骤降。
    """
    score = 0
    for ch in decoded:
        o = ord(ch)
        if 0x4E00 <= o <= 0x9FFF:
            score += 2          # CJK 统一汉字
        elif 0xAC00 <= o <= 0xD7A3:
            score -= 4          # 谚文（韩文）
        elif 0x3040 <= o <= 0x30FF:
            score -= 2          # 假名（日文）
        elif o < 32 and ch not in "\n\r\t":
            score -= 4          # 异常控制字符
    return score


def detect_encoding(raw: bytes) -> str:
    """根据文件内容判断文本编码，返回可传给 str.decode 的编码名。"""
    sample = raw[: 1 << 20]  # 探测用前 1MB 足够

    # 1. BOM
    if sample.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    if sample[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return "utf-16"

    # 2. 大量 NUL 字节 → UTF-16 / UTF-32
    if b"\x00" in sample[:4096]:
        for enc in ("utf-16", "utf-32"):
            try:
                sample.decode(enc)
                return enc
            except UnicodeDecodeError:
                continue

    # 3. 严格 UTF-8：能完整解码即视为 UTF-8（GBK 等几乎必然校验失败）
    try:
        sample.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        pass

    # 4. 其余编码打分比较
    candidates: list[str] = []
    try:
        from charset_normalizer import from_bytes

        best = from_bytes(sample).best()
        if best and best.encoding:
            enc = best.encoding.lower()
            if enc not in ("ascii", "utf_8", "utf-8"):
                candidates.append(best.encoding)
    except Exception:
        pass
    candidates += ["gb18030", "big5", "gbk"]

    best_enc, best_score = candidates[0] if candidates else "gb18030", -1
    for enc in candidates:
        try:
            dec = sample.decode(enc)
        except UnicodeDecodeError:
            continue
        score = _cjk_score(dec)
        if score > best_score:
            best_enc, best_score = enc, score
    return best_enc


def read_text(path: str) -> tuple[str, str]:
    """读取 TXT 文件，返回 (文本, 探测到的编码)。自动去掉 BOM。"""
    with open(path, "rb") as f:
        raw = f.read()
    encoding = detect_encoding(raw)
    text = raw.decode(encoding, errors="replace")
    if text.startswith("\ufeff"):
        text = text[1:]
    return text, encoding
