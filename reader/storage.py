"""阅读状态持久化：窗口位置/大小、字号、透明度、每本书的阅读进度与百分比。

状态文件：%APPDATA%\\TxtFloatingReader\\state.json
结构：
{
  "window": {"w": .., "h": .., "x": .., "y": ..},
  "font_size": 15, "opacity": 1.0, "always_on_top": true,
  "recent": ["path1", "path2", ...],
  "books": {
     "path": {"chapter": 3, "offset": 120, "percent": 12.5, "updated": 1700000000.0, "encoding": "utf-8"}
  }
}
"""

from __future__ import annotations

import json
import os

APP_DIR = os.path.join(
    os.environ.get("APPDATA") or os.path.expanduser("~"), "TxtFloatingReader"
)
STATE_FILE = os.path.join(APP_DIR, "state.json")
MAX_RECENT = 8


def default_state() -> dict:
    return {
        "window": {"w": 430, "h": 600, "x": None, "y": None},
        "font_size": 15,
        "opacity": 1.0,
        "always_on_top": True,
        "keys": {"page_up": ["Prior"], "page_down": ["Next"]},
        "text_theme": "auto",
        "recent": [],
        "books": {},
    }


def load_state() -> dict:
    state = default_state()
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return state
        for key, default in default_state().items():
            val = data.get(key)
            if isinstance(val, type(default)) or (isinstance(default, dict) and isinstance(val, dict)):
                state[key] = val
    except Exception:
        pass
    return state


def save_state(state: dict) -> None:
    """写回状态文件；失败时静默忽略（例如沙箱/无写权限环境）。"""
    try:
        os.makedirs(APP_DIR, exist_ok=True)
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        os.replace(tmp, STATE_FILE)
    except Exception:
        pass
