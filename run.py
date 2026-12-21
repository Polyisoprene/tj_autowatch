"""PyInstaller 打包入口。

不用 python -m 的形式，因为 PyInstaller 需要真正的脚本入口文件。
"""

import sys

from auto_watch.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
