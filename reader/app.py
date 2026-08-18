"""透明悬浮 TXT 电子书阅读器主窗口（tkinter，Windows）。

特性：
- 无背景：利用 Windows 透明色（-transparentcolor），窗口只显示文字本身
- 悬浮：置顶 + 无边框 + 无任务栏（overrideredirect + toolwindow）
- 拖动：左键按住任意位置拖动窗口；Alt+左键拖动可选中文字
- 缩放：拖动窗口四边/四角调整大小（含右下角把手提示）
- 智能分章：上一章 / 下一章 / 目录跳转
- 进度记录：自动保存每本书的章节、字符偏移、阅读百分比；状态栏显示百分比并可点击跳转
"""

from __future__ import annotations

import os
import re
import sys
import time
import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox

from .chapters import detect_chapters
from .encoding import read_text
from .storage import load_state, save_state

# ---- 颜色常量 ----
TRANS_COLOR = "#010101"  # 透明色：窗口中该颜色的区域完全透明（文字颜色勿用此色）
FG = "#FFFFFF"           # 正文颜色（纯白，配合阴影层在任何背景下可读）
FG_DIM = "#8F8F8F"       # 次要文字
SHADOW_COLOR = "#262626" # 阴影层颜色：1px 偏移的深色文字，保证白字叠在浅色背景上也可读
ACCENT = "#E8E8E8"       # 进度条高亮
BAR_BG = "#4A4A4A"       # 进度条底色

# ---- 几何常量 ----
MIN_W, MIN_H = 240, 140
EDGE = 7                 # 边缘热区宽度（像素）
STATUS_H = 18            # 底部状态栏高度

# ---- 全局热键（隐藏/恢复窗口）----
HOTKEY_ID = 0x4D48
HOTKEY_MOD = 0x0002 | 0x0001   # MOD_CONTROL | MOD_ALT
HOTKEY_VK = ord("H")           # Ctrl+Alt+H
WM_HOTKEY = 0x0312
GWLP_WNDPROC = -4

FONT_CANDIDATES = ("Microsoft YaHei UI", "微软雅黑", "Microsoft YaHei",
                   "Segoe UI", "SimHei", "Arial")

# 纯修饰键/锁定键：按下时不应被当作翻页键
_MODIFIER_KEYS = {
    "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R",
    "Meta_L", "Meta_R", "Super_L", "Super_R", "Caps_Lock", "Num_Lock",
    "Scroll_Lock",
}


def _enable_dpi_awareness() -> None:
    """启用 Windows 每显示器 DPI 感知，保证文字清晰。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            import ctypes

            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


class FloatingReaderApp:
    def __init__(self, start_file: str | None = None):
        _enable_dpi_awareness()
        self.state = load_state()
        self.start_file = start_file

        self.root = tk.Tk()
        self.root.title("悬浮阅读器")
        self.root.configure(bg=TRANS_COLOR)
        # 无边框、置顶、不占任务栏
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", bool(self.state.get("always_on_top", True)))
        try:
            self.root.attributes("-toolwindow", True)
        except tk.TclError:
            pass
        self._apply_opacity(float(self.state.get("opacity", 1.0)))

        # 字体
        self.font_family = self._pick_font()
        self.font_size = max(8, int(self.state.get("font_size", 15)))
        self.font = (self.font_family, self.font_size)
        self.small_font = (self.font_family, 8)

        # ---- 控件 ----
        # 双层文字渲染：下层是 1px 偏移的深色文字（阴影），上层是白色正文。
        # 白色正文悬浮在浅色窗口（白底网页/Word 等）上时笔画会"隐形"，
        # 阴影层让文字在任何背景下都清晰可读。
        self.reader_frame = tk.Frame(self.root, bg=TRANS_COLOR)
        self.reader_frame.pack(fill="both", expand=True)

        self.shadow = tk.Text(
            self.reader_frame,
            bg=TRANS_COLOR, fg=SHADOW_COLOR, insertbackground=SHADOW_COLOR,
            font=self.font, wrap="word",
            relief="flat", borderwidth=0, highlightthickness=0,
            padx=14, pady=10, spacing1=2, spacing3=6,
            undo=False, state="disabled",
        )
        self.shadow.place(x=1, y=1, relwidth=1.0, relheight=1.0)
        self.shadow.lower()

        self.text = tk.Text(
            self.reader_frame,
            bg=TRANS_COLOR, fg=FG, insertbackground=FG,
            font=self.font, wrap="word",
            relief="flat", borderwidth=0, highlightthickness=0,
            padx=14, pady=10, spacing1=2, spacing3=6,
            undo=False,
        )
        self.text.place(x=0, y=0, relwidth=1.0, relheight=1.0)
        self.text.lift()
        self.text.tag_config("hint", foreground=FG_DIM, spacing1=6, spacing3=6)

        self.status = tk.Canvas(
            self.root, height=STATUS_H, bg=TRANS_COLOR,
            highlightthickness=0, borderwidth=0,
        )
        self.status.pack(fill="x")
        self.status.bind("<Configure>", lambda e: self._draw_status())

        # ---- 阅读状态 ----
        self.book_path: str | None = None
        self.encoding: str | None = None
        self.text_content = ""
        self.total_len = 0
        self.chapters: list = []
        self.chapter_idx = 0
        self._drag = None
        self._theme = "dark"          # 当前文字主题（dark=白字 / light=黑字）
        self._configure_job = None

        self._bind_events()
        self._build_menu()
        self._apply_key_bindings()

        # 恢复窗口位置与大小
        win = self.state.get("window", {})
        w, h = int(win.get("w", 430)), int(win.get("h", 600))
        x, y = win.get("x"), win.get("y")
        geo = f"{max(w, MIN_W)}x{max(h, MIN_H)}"
        if x is not None and y is not None:
            geo += f"+{int(x)}+{int(y)}"
        self.root.geometry(geo)

        self.root.protocol("WM_DELETE_WINDOW", self.quit)

        self._show_hint()

    # ---------------------------------------------------------------- 初始化
    def _pick_font(self) -> str:
        families = set(tkfont.families(self.root))
        for name in FONT_CANDIDATES:
            if name in families:
                return name
        return "TkDefaultFont"

    def _apply_opacity(self, val: float) -> None:
        val = max(0.4, min(1.0, val))
        try:
            self.root.attributes("-alpha", val)
        except tk.TclError:
            pass

    def _bind_events(self) -> None:
        for w in (self.text, self.status):
            w.bind("<Motion>", self._on_motion)
            w.bind("<ButtonPress-1>", self._on_press)
            w.bind("<B1-Motion>", self._on_drag)
            w.bind("<ButtonRelease-1>", self._on_release)
            w.bind("<Button-3>", self._on_menu)
            w.bind("<Alt-ButtonPress-1>", self._on_alt_press)
            w.bind("<Alt-B1-Motion>", self._on_alt_drag)
            w.bind("<MouseWheel>", self._on_wheel)
        r = self.root
        r.bind("<Control-o>", lambda e: self.open_file())
        r.bind("<Control-t>", lambda e: self.show_toc())
        r.bind("<Control-q>", lambda e: self.quit())
        r.bind("<Control-equal>", lambda e: self.change_font(1))
        r.bind("<Control-plus>", lambda e: self.change_font(1))
        r.bind("<Control-minus>", lambda e: self.change_font(-1))
        r.bind("<Control-Prior>", lambda e: self.goto_chapter(self.chapter_idx - 1))
        r.bind("<Control-Next>", lambda e: self.goto_chapter(self.chapter_idx + 1))
        r.bind("<F5>", lambda e: self.reload_file())
        r.bind("<Control-a>", self._select_all)
        r.bind("<Control-h>", lambda e: self._hide_window())
        # 窗口移动/缩放后，延迟采样背景亮度以更新文字颜色
        r.bind("<Configure>", self._on_configure)

    def _build_menu(self) -> None:
        self.menu = tk.Menu(self.root, tearoff=0)
        self.menu.add_command(label="打开 TXT 文件…", accelerator="Ctrl+O",
                              command=lambda: self.open_file())
        self.recent_menu = tk.Menu(self.menu, tearoff=0)
        self.menu.add_cascade(label="最近阅读", menu=self.recent_menu)
        self.menu.add_separator()
        self.menu.add_command(label="目录…", accelerator="Ctrl+T", command=self.show_toc)
        self.menu.add_command(label="上一章", accelerator="Ctrl+PgUp",
                              command=lambda: self.goto_chapter(self.chapter_idx - 1))
        self.menu.add_command(label="下一章", accelerator="Ctrl+PgDn",
                              command=lambda: self.goto_chapter(self.chapter_idx + 1))
        self.menu.add_separator()
        self.menu.add_command(label="字号放大", accelerator="Ctrl++",
                              command=lambda: self.change_font(1))
        self.menu.add_command(label="字号缩小", accelerator="Ctrl+-",
                              command=lambda: self.change_font(-1))
        self.menu.add_command(label="透明度增加", command=lambda: self.change_opacity(+0.05))
        self.menu.add_command(label="透明度降低", command=lambda: self.change_opacity(-0.05))
        self.menu.add_separator()
        self.menu.add_command(label="重新加载文件", accelerator="F5", command=self.reload_file)
        self.menu.add_command(label="复制选中文字", command=self._copy_selection)
        self.menu.add_command(label="翻页按键设置…", command=self.show_key_settings)
        self.menu.add_separator()
        # 文字颜色：自动适配背景 / 手动覆盖
        self._theme_var = tk.StringVar(value=self.state.get("text_theme", "auto"))
        theme_menu = tk.Menu(self.menu, tearoff=0)
        theme_menu.add_radiobutton(label="自动适配背景（推荐）", value="auto",
                                   variable=self._theme_var, command=self._on_theme_choice)
        theme_menu.add_radiobutton(label="白色文字（深色背景）", value="dark",
                                   variable=self._theme_var, command=self._on_theme_choice)
        theme_menu.add_radiobutton(label="黑色文字（浅色背景）", value="light",
                                   variable=self._theme_var, command=self._on_theme_choice)
        self.menu.add_cascade(label="文字颜色", menu=theme_menu)
        self.menu.add_separator()
        self._topmost_var = tk.BooleanVar(value=bool(self.state.get("always_on_top", True)))
        self.menu.add_checkbutton(label="固定在最前", variable=self._topmost_var,
                                  command=self._toggle_topmost)
        self.menu.add_command(label="清除全部阅读记录", command=self._clear_records)
        self.menu.add_separator()
        self.menu.add_command(label="隐藏窗口", accelerator="Ctrl+H", command=self._hide_window)
        self.menu.add_command(label="退出", accelerator="Ctrl+Q", command=self.quit)

    # ---------------------------------------------------------------- 窗口拖动/缩放
    def _hit_test(self, x: int, y: int, w: int, h: int) -> tuple[bool, bool, bool, bool]:
        """返回 (left, right, top, bottom) 是否位于边缘热区。"""
        return (x <= EDGE, x >= w - EDGE, y <= EDGE, y >= h - EDGE)

    def _on_motion(self, e) -> None:
        if self._drag:
            return
        w, h = e.widget.winfo_width(), e.widget.winfo_height()
        l, r, t, b = self._hit_test(e.x, e.y, w, h)
        if l and t or r and b:
            cursor = "size_nw_se"
        elif r and t or l and b:
            cursor = "size_ne_sw"
        elif l or r:
            cursor = "size_we"
        elif t or b:
            cursor = "size_ns"
        else:
            cursor = ""
        e.widget.config(cursor=cursor or "arrow")

    def _on_press(self, e) -> None:
        w, h = e.widget.winfo_width(), e.widget.winfo_height()
        l, r, t, b = self._hit_test(e.x, e.y, w, h)
        gx, gy = self.root.winfo_x(), self.root.winfo_y()
        gw, gh = self.root.winfo_width(), self.root.winfo_height()
        self._drag = {
            "mode": "resize" if any((l, r, t, b)) else "move",
            "rx": e.x_root, "ry": e.y_root,
            "x": gx, "y": gy, "w": gw, "h": gh,
            "edges": (l, r, t, b),
        }

    def _on_drag(self, e) -> None:
        d = self._drag
        if not d:
            return
        dx, dy = e.x_root - d["rx"], e.y_root - d["ry"]
        if d["mode"] == "move":
            self.root.geometry(f"+{d['x'] + dx}+{d['y'] + dy}")
        else:
            l, r, t, b = d["edges"]
            x, y, w, h = d["x"], d["y"], d["w"], d["h"]
            if r:
                w = max(MIN_W, d["w"] + dx)
            if l:
                w = max(MIN_W, d["w"] - dx)
                x = d["x"] + (d["w"] - w)
            if b:
                h = max(MIN_H, d["h"] + dy)
            if t:
                h = max(MIN_H, d["h"] - dy)
                y = d["y"] + (d["h"] - h)
            self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _on_release(self, e) -> None:
        d, self._drag = self._drag, None
        if d and d["mode"] == "move":
            dx, dy = e.x_root - d["rx"], e.y_root - d["ry"]
            # 在状态栏上原地点击 = 跳转到对应百分比位置
            if abs(dx) <= 3 and abs(dy) <= 3 and e.widget is self.status:
                self._status_click(e)
        self._save_progress(quiet=True)

    # ---------------------------------------------------------------- 选中文字（Alt+拖动）
    def _on_alt_press(self, e) -> None:
        idx = self.text.index(f"@{e.x},{e.y}")
        self.text.mark_set("sel_start", idx)
        self.text.mark_set("insert", idx)

    def _on_alt_drag(self, e) -> None:
        try:
            idx = self.text.index(f"@{e.x},{e.y}")
        except tk.TclError:
            return
        start = self.text.index("sel_start")
        self.text.tag_remove("sel", "1.0", "end")
        if self.text.compare(idx, "<", start):
            self.text.tag_add("sel", idx, start)
        else:
            self.text.tag_add("sel", start, idx)
        return "break"

    def _select_all(self, e) -> str:
        self.text.tag_add("sel", "1.0", "end")
        return "break"

    def _copy_selection(self) -> None:
        self.text.event_generate("<<Copy>>")

    # ---------------------------------------------------------------- 滚轮 / 字号
    def _on_wheel(self, e) -> str:
        if e.state & 0x4:  # Ctrl 按下 → 调整字号
            self.change_font(1 if e.delta > 0 else -1)
        else:
            steps = -int(e.delta / 120) if e.delta else (-1 if e.num == 4 else 1)
            for w in (self.text, self.shadow):
                w.yview_scroll(steps, "units")
            self._draw_status()
            self._save_progress(quiet=True)  # 翻页（滚动）即保存
        return "break"

    def change_font(self, delta: int) -> None:
        new = max(8, min(48, self.font_size + delta))
        if new == self.font_size:
            return
        frac = self.text.yview()[0]
        self.font_size = new
        self.font = (self.font_family, new)
        for w in (self.text, self.shadow):
            w.config(font=self.font)
        self.root.after_idle(lambda: [w.yview_moveto(frac) for w in (self.shadow, self.text)])
        self._draw_status()
        self._save_progress(quiet=True)

    def change_opacity(self, delta: float) -> None:
        val = max(0.4, min(1.0, float(self.state.get("opacity", 1.0)) + delta))
        self.state["opacity"] = val
        self._apply_opacity(val)
        save_state(self.state)

    def _toggle_topmost(self) -> None:
        on = self._topmost_var.get()
        self.root.attributes("-topmost", on)
        self.state["always_on_top"] = on
        save_state(self.state)

    # ---------------------------------------------------------------- 文字颜色自适应
    def _theme_colors(self) -> tuple[str, str]:
        """返回当前主题的 (正文色, 阴影色)。"""
        if getattr(self, "_theme", "dark") == "light":
            return ("#1A1A1A", "#FFFFFF")   # 浅色背景：黑字 + 白色描边
        return ("#FFFFFF", "#262626")        # 深色背景：白字 + 深色阴影

    def _apply_theme(self) -> None:
        """把当前主题应用到主文字层与阴影层。"""
        fg, sh = self._theme_colors()
        self.text.config(fg=fg, insertbackground=fg)
        self.shadow.config(fg=sh)
        hint = "#8F8F8F" if self._theme == "dark" else "#5A5A5A"
        self.text.tag_config("hint", foreground=hint)

    def _sample_background_luminance(self) -> float | None:
        """采样窗口背后屏幕区域的平均亮度（0-255）；失败或窗口未映射时返回 None。

        跳过与当前文字/阴影颜色相近的像素，避免文字本身干扰测量。
        """
        try:
            import ctypes
            from ctypes import wintypes

            w = self.root.winfo_width()
            h = self.root.winfo_height()
            if w < 8 or h < 8:
                return None
            x, y = self.root.winfo_x(), self.root.winfo_y()

            user32 = ctypes.windll.user32
            gdi32 = ctypes.windll.gdi32

            class _BIH(ctypes.Structure):
                _fields_ = [
                    ("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long),
                    ("biHeight", ctypes.c_long), ("biPlanes", wintypes.WORD),
                    ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                    ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD),
                ]

            hdc = user32.GetDC(0)
            mem = gdi32.CreateCompatibleDC(hdc)
            bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
            gdi32.SelectObject(mem, bmp)
            gdi32.BitBlt(mem, 0, 0, w, h, hdc, x, y, 0x00CC0020)
            bi = _BIH()
            bi.biSize = ctypes.sizeof(_BIH)
            bi.biWidth = w
            bi.biHeight = -h
            bi.biPlanes = 1
            bi.biBitCount = 32
            buf = ctypes.create_string_buffer(w * h * 4)
            gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bi), 0)
            gdi32.DeleteObject(bmp)
            gdi32.DeleteDC(mem)
            user32.ReleaseDC(0, hdc)
            raw = buf.raw  # bytes，按索引取整数像素值
        except Exception:
            return None

        fg_hex, sh_hex = self._theme_colors()
        fg_rgb = tuple(int(fg_hex[i:i + 2], 16) for i in (1, 3, 5))
        sh_rgb = tuple(int(sh_hex[i:i + 2], 16) for i in (1, 3, 5))
        tol = 45

        def _near(r, g, b, ref):
            return abs(r - ref[0]) <= tol and abs(g - ref[1]) <= tol and abs(b - ref[2]) <= tol

        step = max(2, min(w, h) // 40)
        row_bytes = w * 4
        total = 0
        count = 0
        limit_y = h - STATUS_H  # 跳过底部状态栏区域
        for yy in range(0, limit_y, step):
            base = yy * row_bytes
            for xx in range(0, w, step):
                i = base + xx * 4
                b, g, r = raw[i], raw[i + 1], raw[i + 2]
                if _near(r, g, b, fg_rgb) or _near(r, g, b, sh_rgb):
                    continue
                total += (r * 3 + g * 6 + b) // 10
                count += 1
        if count == 0:
            return None
        return total / count

    def _update_auto_theme(self) -> None:
        """根据背景亮度自动切换文字主题（带迟滞，避免临界处闪烁）。"""
        mode = self.state.get("text_theme", "auto")
        if mode == "dark":
            want = "dark"
        elif mode == "light":
            want = "light"
        else:
            lum = self._sample_background_luminance()
            if lum is None:
                return
            current = getattr(self, "_theme", "dark")
            if current == "dark":
                want = "dark" if lum < 145 else "light"   # 变亮到 145 才切黑字
            else:
                want = "light" if lum > 115 else "dark"   # 变暗到 115 才切白字
        if want != getattr(self, "_theme", None):
            self._theme = want
            self._apply_theme()

    def _on_theme_choice(self) -> None:
        """文字颜色菜单选择：持久化并立即生效。"""
        self.state["text_theme"] = self._theme_var.get()
        save_state(self.state)
        self._theme = None  # 强制重新评估
        self._update_auto_theme()

    def _theme_tick(self) -> None:
        self._update_auto_theme()
        self.root.after(1000, self._theme_tick)

    def _on_configure(self, e) -> None:
        """窗口移动/缩放后延迟采样（防抖），避免拖动过程中频繁采样。"""
        try:
            self.root.after_cancel(self._configure_job)
        except Exception:
            pass
        self._configure_job = self.root.after(200, self._update_auto_theme)

    # ---------------------------------------------------------------- 键盘翻页（按键可自定义）
    def _page_turn(self, direction: int) -> str:
        """键盘翻页：direction=-1 上一页，+1 下一页。翻页后立即保存进度。"""
        for w in (self.text, self.shadow):
            w.yview_scroll(direction, "pages")
        self._draw_status()
        self._save_progress(quiet=True)
        return "break"

    def _apply_key_bindings(self) -> None:
        """按 state["keys"] 绑定翻页按键（先解除旧绑定，避免重复触发）。"""
        for w, seq in getattr(self, "_page_binds", []):
            try:
                w.unbind(seq)
            except tk.TclError:
                pass
        self._page_binds = []
        keys = self.state.get("keys", {}) or {}
        up = keys.get("page_up") or ["Prior"]
        down = keys.get("page_down") or ["Next"]
        for pattern in up:
            seq = f"<KeyPress-{pattern}>"
            for w in (self.text, self.root):
                w.bind(seq, lambda e, d=-1: self._page_turn(d))
                self._page_binds.append((w, seq))
        for pattern in down:
            seq = f"<KeyPress-{pattern}>"
            for w in (self.text, self.root):
                w.bind(seq, lambda e, d=+1: self._page_turn(d))
                self._page_binds.append((w, seq))

    def show_key_settings(self) -> None:
        """翻页按键设置对话框：点击输入框后按下新按键即生效。"""
        keys = self.state.setdefault("keys", {"page_up": ["Prior"], "page_down": ["Next"]})
        dlg = tk.Toplevel(self.root)
        dlg.title("翻页按键设置")
        dlg.attributes("-topmost", True)
        dlg.configure(bg="#1E1E20")
        try:
            dlg.attributes("-toolwindow", True)
        except tk.TclError:
            pass

        entries: dict[str, tk.Entry] = {}
        row = 0
        for label_text, action in (("上一页：", "page_up"), ("下一页：", "page_down")):
            tk.Label(dlg, text=label_text, bg="#1E1E20", fg=FG,
                     font=(self.font_family, 11)).grid(row=row, column=0, sticky="e", padx=(14, 6), pady=6)
            cur = (keys.get(action) or ["Prior"])[0]
            var = tk.StringVar(value=cur)
            ent = tk.Entry(dlg, textvariable=var, state="normal",
                           bg="#26262A", fg=ACCENT, insertwidth=0,
                           relief="flat", justify="center",
                           font=(self.font_family, 11), width=18)
            ent.grid(row=row, column=1, padx=(0, 14), pady=6)
            ent.bind("<KeyPress>", lambda e, a=action, v=var: self._capture_key(dlg, e, a, v))
            entries[action] = ent
            row += 1

        tk.Label(dlg, text="点击上方输入框，然后按下新按键（支持 Ctrl/Shift/Alt 组合）",
                 bg="#1E1E20", fg=FG_DIM, font=(self.font_family, 9)
                 ).grid(row=row, column=0, columnspan=2, padx=14, pady=(2, 8))
        row += 1

        btns = tk.Frame(dlg, bg="#1E1E20")
        btns.grid(row=row, column=0, columnspan=2, pady=(0, 10))
        tk.Button(btns, text="恢复默认", command=lambda: self._reset_keys(dlg, entries),
                  bg="#26262A", fg=FG, activebackground="#3D3D40", activeforeground=FG,
                  relief="flat", font=(self.font_family, 10)).pack(side="left", padx=8)
        tk.Button(btns, text="关闭", command=dlg.destroy,
                  bg="#26262A", fg=FG, activebackground="#3D3D40", activeforeground=FG,
                  relief="flat", font=(self.font_family, 10)).pack(side="left", padx=8)

        dlg.update_idletasks()
        dlg.geometry(f"+{self.root.winfo_x() + 30}+{self.root.winfo_y() + 30}")
        entries["page_up"].focus_set()

    def _capture_key(self, dlg, e, action, var) -> str:
        """捕获用户按下的按键，校验冲突后写入 state 并立即生效。"""
        ks = e.keysym
        if not ks or ks in _MODIFIER_KEYS:
            return "break"
        mods = []
        if e.state & 0x1:
            mods.append("Shift")
        if e.state & 0x4:
            mods.append("Control")
        if e.state & 0x8:
            mods.append("Alt")
        pattern = "-".join(mods + [ks])

        reserved = {"Control-o", "Control-t", "Control-q", "Control-equal",
                    "Control-plus", "Control-minus", "Control-a", "F5",
                    "Control-Prior", "Control-Next"}
        if pattern in reserved:
            messagebox.showwarning("按键冲突", f"{pattern} 已被其它功能占用，请换一个按键。", parent=dlg)
            return "break"
        other = "page_down" if action == "page_up" else "page_up"
        other_keys = self.state.setdefault("keys", {}).get(other) or []
        if pattern in other_keys:
            name = "下一页" if other == "page_down" else "上一页"
            messagebox.showwarning("按键冲突", f"{pattern} 已分配给{name}，请换一个按键。", parent=dlg)
            return "break"

        self.state.setdefault("keys", {})[action] = [pattern]
        var.set(pattern)
        save_state(self.state)
        self._apply_key_bindings()
        return "break"

    def _reset_keys(self, dlg, entries) -> None:
        self.state["keys"] = {"page_up": ["Prior"], "page_down": ["Next"]}
        save_state(self.state)
        self._apply_key_bindings()
        for action, default in (("page_up", "Prior"), ("page_down", "Next")):
            ent = entries[action]
            ent.delete(0, "end")
            ent.insert(0, default)

    # ---------------------------------------------------------------- 打开 / 章节导航
    def open_file(self, path: str | None = None, jump: bool = True) -> None:
        if not path:
            path = filedialog.askopenfilename(
                title="打开 TXT 文件",
                filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")],
            )
        if not path:
            return
        path = os.path.abspath(path)
        try:
            text, enc = read_text(path)
        except Exception as exc:
            messagebox.showerror("打开失败", f"无法读取文件：\n{path}\n\n{exc}")
            return
        self._save_progress(quiet=True)  # 先保存当前书籍进度

        self.book_path = path
        self.encoding = enc
        self.text_content = text
        self.total_len = len(text)
        self.chapters = detect_chapters(text)

        rec = self.state.get("books", {}).get(path)
        if jump and rec and 0 <= int(rec.get("chapter", 0)) < len(self.chapters):
            idx = int(rec["chapter"])
            off = int(rec.get("offset", 0))
        else:
            idx, off = 0, 0

        self.root.title(os.path.basename(path))
        self._show_chapter(idx, off)

        recent = self.state.setdefault("recent", [])
        if path in recent:
            recent.remove(path)
        recent.insert(0, path)
        del recent[8:]
        save_state(self.state)
        self.root.focus_force()

    def _fill_text(self, widget, content: str, tag: str | None = None) -> None:
        """向文字控件写入内容并设为只读；tag 非空时给全文打标签。"""
        widget.config(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", content)
        if tag:
            widget.tag_add(tag, "1.0", "end")
        widget.config(state="disabled")

    def _show_chapter(self, idx: int, offset: int = 0) -> None:
        if not self.chapters:
            return
        idx = max(0, min(idx, len(self.chapters) - 1))
        ch = self.chapters[idx]
        slice_len = ch.end - ch.start
        self.chapter_idx = idx

        content = self.text_content[ch.start:ch.end]
        for w in (self.shadow, self.text):
            self._fill_text(w, content)

        offset = max(0, min(offset, slice_len))
        for w in (self.shadow, self.text):
            w.mark_set("insert", f"1.0+{offset}c")
        self._jump_view_to_offset(offset)
        self._draw_status()

    def goto_chapter(self, idx: int, offset: int = 0) -> None:
        if not self.chapters:
            return
        self._save_progress(quiet=True)
        self._show_chapter(idx, offset)

    def reload_file(self) -> None:
        if not self.book_path:
            return
        offset = self._visible_offset()
        try:
            text, enc = read_text(self.book_path)
        except Exception as exc:
            messagebox.showerror("重新加载失败", str(exc))
            return
        self.text_content = text
        self.total_len = len(text)
        self.encoding = enc
        self.chapters = detect_chapters(text)
        idx = min(self.chapter_idx, max(0, len(self.chapters) - 1))
        self._show_chapter(idx, offset)
        self._draw_status()

    # ---------------------------------------------------------------- 目录
    def show_toc(self) -> None:
        if not self.chapters:
            messagebox.showinfo("目录", "尚未打开书籍或未识别到章节。")
            return
        dlg = tk.Toplevel(self.root)
        dlg.title("目录")
        dlg.attributes("-topmost", True)
        dlg.configure(bg="#1E1E20")
        try:
            dlg.attributes("-toolwindow", True)
        except tk.TclError:
            pass

        frame = tk.Frame(dlg, bg="#1E1E20")
        frame.pack(fill="both", expand=True)
        lb = tk.Listbox(
            frame, bg="#1E1E20", fg=FG, selectbackground="#3D3D40",
            activestyle="none", highlightthickness=0, borderwidth=0,
            font=(self.font_family, 11), width=46, height=20,
        )
        sb = tk.Scrollbar(frame, orient="vertical", command=lb.yview,
                          bg="#1E1E20", troughcolor="#1E1E20", width=10)
        lb.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        lb.pack(side="left", fill="both", expand=True, padx=(4, 0), pady=4)

        for i, ch in enumerate(self.chapters):
            lb.insert("end", f"{i + 1}. {ch.title}")
        lb.selection_set(self.chapter_idx)
        lb.see(self.chapter_idx)

        def jump(_e=None) -> None:
            sel = lb.curselection()
            if sel:
                self._save_progress(quiet=True)
                self._show_chapter(int(sel[0]), 0)
            dlg.destroy()

        lb.bind("<Double-Button-1>", jump)
        lb.bind("<Return>", jump)
        dlg.bind("<Escape>", lambda e: dlg.destroy())

        # 定位到主窗口附近
        dlg.update_idletasks()
        x = self.root.winfo_x() + 30
        y = self.root.winfo_y() + 30
        dlg.geometry(f"+{x}+{y}")
        lb.focus_set()

    # ---------------------------------------------------------------- 进度 / 百分比
    def _current_offset(self) -> int:
        """当前光标在所在章节内的字符偏移（用 get 长度计算，兼容各种 Tk 版本）。"""
        try:
            idx = self.text.index("insert")
            return len(self.text.get("1.0", idx))
        except tk.TclError:
            return 0

    def _visible_offset(self) -> int:
        """当前视野顶端字符在章节内的偏移。

        阅读位置以视野顶端为准：滚动即更新，即使从未点击过文字也能准确续读。
        """
        try:
            idx = self.text.index("@0,0")
            return len(self.text.get("1.0", idx))
        except tk.TclError:
            return self._current_offset()

    def _jump_view_to_offset(self, offset: int) -> None:
        """恢复阅读位置：让指定偏移的字符位于视野顶端（主层+阴影层同步）。"""
        try:
            pos = f"1.0+{offset}c"
            line = int(self.text.index(pos).split(".")[0])
            total = int(self.text.index("end-1c").split(".")[0])
            if total > 1:
                frac = max(0.0, min(1.0, (line - 1) / (total - 1)))
                for w in (self.shadow, self.text):
                    w.yview_moveto(frac)
        except tk.TclError:
            pass

    def _current_abs(self) -> int:
        """当前视野顶端字符在全文中绝对位置。"""
        if not self.chapters:
            return 0
        return self.chapters[self.chapter_idx].start + self._visible_offset()

    def _percent(self) -> float:
        if self.total_len <= 0:
            return 0.0
        return self._current_abs() / self.total_len * 100.0

    def _draw_status(self) -> None:
        """绘制底部进度条 + 百分比 + 章节信息 + 右下角缩放手柄。"""
        c = self.status
        w = max(c.winfo_width(), 1)
        h = c.winfo_height()
        c.delete("all")
        if not self.chapters:
            return
        pct = self._percent()
        y = h // 2
        c.create_line(4, y, w - 4, y, fill=BAR_BG, width=2)
        pw = max(1, int((w - 8) * min(pct, 100.0) / 100.0))
        c.create_line(4, y, 4 + pw, y, fill=ACCENT, width=2)
        label = f"{pct:5.1f}%   第{self.chapter_idx + 1}/{len(self.chapters)}章"
        c.create_text(w - 22, y, text=label, anchor="e", fill=FG_DIM, font=self.small_font)
        # 右下角缩放把手
        c.create_line(w - 14, h - 5, w - 6, h - 5, fill=FG_DIM)
        c.create_line(w - 14, h - 5, w - 14, h - 13, fill=FG_DIM)

    def _status_click(self, e) -> None:
        """点击底部进度条 → 跳转到对应百分比位置。"""
        if not self.chapters:
            return
        w = max(self.status.winfo_width(), 1)
        frac = max(0.0, min(1.0, e.x / w))
        target = int(frac * self.total_len)
        # 找到目标绝对位置所属章节
        lo, hi = 0, len(self.chapters) - 1
        idx = 0
        while lo <= hi:
            mid = (lo + hi) // 2
            if self.chapters[mid].start <= target:
                idx = mid
                lo = mid + 1
            else:
                hi = mid - 1
        self._save_progress(quiet=True)
        self._show_chapter(idx, target - self.chapters[idx].start)

    def _save_progress(self, quiet: bool = False) -> None:
        """把当前阅读位置（章节+偏移）、百分比、窗口几何写入状态。"""
        self._save_window_geometry()
        if not self.book_path:
            save_state(self.state)
            return
        rec = {
            "chapter": self.chapter_idx,
            "offset": self._visible_offset(),
            "percent": round(self._percent(), 2),
            "updated": time.time(),
            "encoding": self.encoding,
        }
        self.state.setdefault("books", {})[self.book_path] = rec
        save_state(self.state)

    def _save_window_geometry(self) -> None:
        try:
            self.state["window"] = {
                "w": self.root.winfo_width(),
                "h": self.root.winfo_height(),
                "x": self.root.winfo_x(),
                "y": self.root.winfo_y(),
            }
            self.state["font_size"] = self.font_size
        except tk.TclError:
            pass

    # ---------------------------------------------------------------- 菜单辅助
    def _on_menu(self, e) -> None:
        self._refresh_recent_menu()
        try:
            self.menu.tk_popup(e.x_root, e.y_root)
        finally:
            self.menu.grab_release()

    def _refresh_recent_menu(self) -> None:
        self.recent_menu.delete(0, "end")
        recent = self.state.get("recent", [])
        if not recent:
            self.recent_menu.add_command(label="（无）", state="disabled")
            return
        for path in recent[:8]:
            name = os.path.basename(path)
            rec = self.state.get("books", {}).get(path, {})
            pct = rec.get("percent")
            label = f"{name}  {pct:.1f}%" if pct is not None else name
            self.recent_menu.add_command(
                label=label, command=lambda p=path: self.open_file(p)
            )

    def _clear_records(self) -> None:
        if not messagebox.askyesno("清除记录", "确定清除全部阅读进度记录？\n（窗口设置会保留）"):
            return
        self.state["books"] = {}
        self.state["recent"] = []
        save_state(self.state)

    # ---------------------------------------------------------------- 提示 / 隐藏 / 生命周期
    def _show_hint(self) -> None:
        hint = (
            "  悬浮 TXT 阅读器\n\n"
            "  右键 或 Ctrl+O  打开 TXT 文件\n"
            "  左键按住拖动窗口，拖动边缘可调整大小\n"
            "  Ctrl+滚轮 调整字号，滚轮翻页\n"
            "  Ctrl+H 隐藏窗口，Ctrl+Alt+H 恢复\n"
            "  点击底部进度条可跳转，阅读位置自动保存"
        )
        for w in (self.shadow, self.text):
            self._fill_text(w, hint, tag="hint" if w is self.text else None)
        self._draw_status()

    def _hide_window(self) -> None:
        """隐藏悬浮窗口（先保存进度；用全局热键 Ctrl+Alt+H 恢复）。"""
        self._save_progress()
        try:
            self.root.withdraw()
        except tk.TclError:
            pass

    def _show_window(self) -> None:
        """恢复显示悬浮窗口（重新应用置顶与透明色）。"""
        try:
            self.root.deiconify()
        except tk.TclError:
            pass
        self.root.attributes("-topmost", bool(self.state.get("always_on_top", True)))
        self.root.lift()
        self.root.focus_force()
        self.root.after(10, lambda: self.root.attributes("-transparentcolor", TRANS_COLOR))
        self.root.after(120, self._update_auto_theme)  # 恢复显示后重新适配背景

    def _setup_hotkey(self) -> None:
        """注册全局热键 Ctrl+Alt+H：窗口隐藏后可用其恢复（Windows，纯 ctypes 无依赖）。"""
        self._hotkey_ok = False
        if sys.platform != "win32":
            return
        try:
            import ctypes
            from ctypes import wintypes

            u = ctypes.windll.user32
            u.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_uint, ctypes.c_uint]
            u.RegisterHotKey.restype = wintypes.BOOL
            u.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
            u.GetWindowLongPtrW.restype = ctypes.c_void_p
            u.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
            u.SetWindowLongPtrW.restype = ctypes.c_void_p
            u.CallWindowProcW.argtypes = [
                ctypes.c_void_p, wintypes.HWND, wintypes.UINT,
                wintypes.WPARAM, wintypes.LPARAM,
            ]
            u.CallWindowProcW.restype = ctypes.c_longlong

            self._user32 = u
            self._hotkey_hwnd = self.root.winfo_id()
            if not u.RegisterHotKey(self._hotkey_hwnd, HOTKEY_ID, HOTKEY_MOD, HOTKEY_VK):
                # 部分 Tk 版本 winfo_id 返回内层窗口，尝试其父窗口句柄
                self._hotkey_hwnd = u.GetParent(self.root.winfo_id())
                if not self._hotkey_hwnd or not u.RegisterHotKey(self._hotkey_hwnd, HOTKEY_ID, HOTKEY_MOD, HOTKEY_VK):
                    raise OSError(f"RegisterHotKey 失败 (err={ctypes.get_last_error()})")

            WNDPROC = ctypes.WINFUNCTYPE(
                ctypes.c_longlong, wintypes.HWND, wintypes.UINT,
                wintypes.WPARAM, wintypes.LPARAM,
            )
            self._orig_wndproc = u.GetWindowLongPtrW(self._hotkey_hwnd, GWLP_WNDPROC)

            def wndproc(hwnd, msg, wparam, lparam):
                try:
                    if msg == WM_HOTKEY and wparam == HOTKEY_ID:
                        if self.root.state() == "withdrawn":
                            self._show_window()
                        else:
                            self._hide_window()
                        return 0
                except Exception:
                    pass
                return u.CallWindowProcW(self._orig_wndproc, hwnd, msg, wparam, lparam)

            self._wndproc_ref = WNDPROC(wndproc)
            u.SetWindowLongPtrW(self._hotkey_hwnd, GWLP_WNDPROC, self._wndproc_ref)
            self._hotkey_ok = True
        except Exception as exc:
            print(f"[提示] 全局热键 Ctrl+Alt+H 注册失败（隐藏后需重新启动程序恢复窗口）: {exc}",
                  file=sys.stderr)

    def _teardown_hotkey(self) -> None:
        if not getattr(self, "_hotkey_ok", False):
            return
        try:
            self._user32.SetWindowLongPtrW(self._hotkey_hwnd, GWLP_WNDPROC, self._orig_wndproc)
            self._user32.UnregisterHotKey(self._hotkey_hwnd, HOTKEY_ID)
        except Exception:
            pass

    def quit(self) -> None:
        self._save_progress()
        self._teardown_hotkey()
        self.root.destroy()

    def run(self) -> None:
        # Windows 透明色需在窗口映射后再次设置才稳定生效
        self.root.after(10, lambda: self.root.attributes("-transparentcolor", TRANS_COLOR))
        self.root.after(30, self._open_initial)
        self.root.after(60, self._setup_hotkey)
        self.root.after(500, self._update_auto_theme)
        self.root.after(1000, self._autosave_tick)  # 兜底自动保存：1 秒
        self.root.after(1000, self._theme_tick)     # 文字颜色自适应：1 秒
        self.root.mainloop()

    def _open_initial(self) -> None:
        if self.start_file and os.path.isfile(self.start_file):
            self.open_file(self.start_file)
        elif self.state.get("recent"):
            last = self.state["recent"][0]
            if os.path.isfile(last):
                self.open_file(last, jump=True)

    def _autosave_tick(self) -> None:
        self._save_progress(quiet=True)
        if self.book_path:
            self._draw_status()
        self.root.after(1000, self._autosave_tick)
