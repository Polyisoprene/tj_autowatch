"""OCR 端口：把验证码图片变成文本。

隔离开 ddddocr，测试时可以直接给一个返回固定字符串的替身。
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class OcrEngine(Protocol):
    def recognize(self, image: bytes) -> str:
        """识别图片中的文字，返回去掉空白的结果。"""
        ...
