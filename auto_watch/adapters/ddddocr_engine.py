"""基于 ddddocr 的 OCR 适配器。"""

from __future__ import annotations

import ddddocr


class DdddOcrEngine:
    """实现 OcrEngine 协议。

    模型加载比较慢，所以延迟到第一次识别时才创建。
    """

    def __init__(self, *, show_ad: bool = False) -> None:
        self._show_ad = show_ad
        self._engine: ddddocr.DdddOcr | None = None

    def _ensure_engine(self) -> ddddocr.DdddOcr:
        if self._engine is None:
            self._engine = ddddocr.DdddOcr(show_ad=self._show_ad)
        return self._engine

    def recognize(self, image: bytes) -> str:
        if not image:
            return ""
        result = self._ensure_engine().classification(image)
        return (result or "").strip()
