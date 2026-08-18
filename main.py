"""悬浮 TXT 阅读器入口。

用法：
    python main.py                # 打开最近阅读的书（或显示提示）
    python main.py 小说.txt       # 直接打开指定文件
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from reader.app import FloatingReaderApp  # noqa: E402


def main() -> None:
    path = sys.argv[1] if len(sys.argv) > 1 else None
    app = FloatingReaderApp(start_file=path)
    app.run()


if __name__ == "__main__":
    main()
