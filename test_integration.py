"""端到端集成测试：工作区临时状态目录下打开示例小说，
验证分章 / 跳转 / 百分比 / 落盘 / 续读 / 键盘翻页按键绑定与自定义。"""
import json
import os
import sys

tmp = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "_test_state"))
# 每次测试用全新状态目录（避免上次运行残留的配置干扰）
import shutil

if os.path.isdir(tmp):
    shutil.rmtree(tmp, ignore_errors=True)
os.environ["APPDATA"] = tmp
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from reader.app import FloatingReaderApp

book_path = os.path.abspath("sample/测试小说.txt")
state_file = os.path.join(tmp, "TxtFloatingReader", "state.json")


def read_state():
    return json.load(open(state_file, encoding="utf-8"))


app = FloatingReaderApp()
app.open_file("sample/测试小说.txt")
titles = [c.title for c in app.chapters]
print("章节数:", len(app.chapters), "| 标题:", titles)
assert len(app.chapters) == 8, titles

print("初始百分比: %.2f%%" % app._percent())

# 模拟滚动阅读：跳到第5章（index 4）并滚动到视野中部
app.goto_chapter(4)
app.text.yview_moveto(0.5)
pct = app._percent()
off = app._visible_offset()
print("第5章滚动到中部后: 章节内偏移=%d, 百分比=%.2f%%" % (off, pct))
assert off > 0 and pct > 0

app._save_progress()
st = read_state()
rec = st["books"][book_path]
print("落盘记录:", {k: rec[k] for k in ("chapter", "offset", "percent")})
assert rec["chapter"] == 4 and rec["offset"] == off and rec["percent"] > 0
app.quit()

# ---- 续读 ----
app2 = FloatingReaderApp()
app2.open_file("sample/测试小说.txt")
print("续读恢复: 章节=%d, 偏移=%d, 百分比=%.2f%%"
      % (app2.chapter_idx, app2._visible_offset(), app2._percent()))
assert app2.chapter_idx == 4
assert abs(app2._visible_offset() - rec["offset"]) <= 100  # 视野顶端按行恢复，允许一行内的列差

# ---- 默认翻页按键 ----
assert app2.text.bind("<KeyPress-Prior>"), "默认上一页键 PgUp 未绑定"
assert app2.text.bind("<KeyPress-Next>"), "默认下一页键 PgDn 未绑定"

# ---- 键盘翻页滚动 + 立即保存（用长文确保可滚动；映射窗口以获得真实布局） ----
long_book = os.path.join(tmp, "长文测试.txt")
with open(long_book, "w", encoding="utf-8") as f:
    f.write("第一章 长风\n" + ("这是一段用于测试翻页的正文内容。" * 400) + "\n")
    f.write("第二章 归途\n" + ("第二段测试正文。" * 400) + "\n")

app2.root.update()  # 映射窗口（测试期间窗口会短暂出现）
app2.open_file(long_book)
app2.text.yview_moveto(0.0)
before = app2._visible_offset()
app2._page_turn(1)  # 下一页
after = app2._visible_offset()
print("键盘翻页(PgDn): 偏移 %d -> %d" % (before, after))
assert after > before, "翻页后视野未下移"
rec_after = read_state()["books"][long_book]
assert rec_after["offset"] == after, "翻页后未立即保存进度"
app2._page_turn(-1)  # 上一页
print("键盘翻页(PgUp): 偏移 %d -> %d" % (after, app2._visible_offset()))
assert app2._visible_offset() < after, "上一页未回退"

# ---- 自定义翻页按键 ----
app2.state["keys"] = {"page_up": ["j"], "page_down": ["k"]}
app2._apply_key_bindings()
assert app2.text.bind("<KeyPress-j>"), "自定义上一页键 j 未生效"
assert app2.text.bind("<KeyPress-k>"), "自定义下一页键 k 未生效"
assert not app2.text.bind("<KeyPress-Prior>"), "旧绑定 PgUp 未解除"
assert not app2.text.bind("<KeyPress-Next>"), "旧绑定 PgDn 未解除"
app2._save_progress()
st_keys = read_state()["keys"]
print("自定义按键已持久化:", st_keys)
assert st_keys == {"page_up": ["j"], "page_down": ["k"]}

# ---- 阴影层与主文字层同步 ----
assert app2.shadow.get("1.0", "1.40") == app2.text.get("1.0", "1.40"), "阴影层与主层内容不同步"
print("阴影层内容与主层一致 OK")

# ---- 隐藏 / 恢复窗口 ----
app2._hide_window()
assert app2.root.state() == "withdrawn", "隐藏失败"
print("隐藏窗口 OK")
app2._show_window()
assert app2.root.state() != "withdrawn", "恢复失败"
print("恢复窗口 OK")

# ---- 文字颜色自适应 ----
app2._theme_var.set("dark")
app2._on_theme_choice()
assert app2._theme == "dark", "未切换到深色主题"
assert app2._theme_colors() == ("#FFFFFF", "#262626")
assert app2.text.cget("fg") == "#FFFFFF", "深色主题正文色错误"

app2._theme_var.set("light")
app2._on_theme_choice()
assert app2._theme == "light", "未切换到浅色主题"
assert app2._theme_colors() == ("#1A1A1A", "#FFFFFF")
assert app2.text.cget("fg") == "#1A1A1A", "浅色主题正文色错误"

app2._theme_var.set("auto")
app2._on_theme_choice()
app2._theme = None
app2._update_auto_theme()  # 自动模式不应崩溃
lum = app2._sample_background_luminance()
print("自动适配运行 OK | 当前主题:", app2._theme, "| 背景采样亮度:", lum)
assert app2._theme in ("dark", "light")

app2._save_progress()
assert read_state()["text_theme"] == "auto", "text_theme 未持久化"
print("文字颜色自适应 OK")
app2.quit()

print("集成测试通过 ✔")
