"""零依赖 OCR 与 JPEG 解码器测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

from auto_watch.adapters.captcha_data import GLYPH_H, GLYPH_W, TEMPLATES
from auto_watch.adapters.jpeg_decoder import decode_gray
from auto_watch.adapters.template_ocr import (
    JpegDecodeError,
    TemplateOcr,
    _normalize,
    _split_characters,
    _to_binary_grid,
)

SAMPLE_DIR = Path("/tmp/captcha_bench2/images")


def test_builtin_templates_loaded():
    """内置模板必须完整：20 类字符，每类位图尺寸正确。"""
    assert len(TEMPLATES) == 20, f"应有 20 类字符，实际 {len(TEMPLATES)}"
    for char, (bits, ratio) in TEMPLATES.items():
        assert len(bits) == GLYPH_W * GLYPH_H, f"{char!r} 位图长度错误"
        assert set(bits) <= {"0", "1"}, f"{char!r} 含非法字符"
        assert ratio > 0, f"{char!r} 宽高比异常"


def test_builtin_templates_character_set():
    expected = set("2345678abcdefgmnpwxy")
    assert set(TEMPLATES) == expected


def test_ocr_returns_empty_for_empty_image():
    assert TemplateOcr().recognize(b"") == ""


def test_ocr_raises_on_invalid_jpeg():
    with pytest.raises(JpegDecodeError):
        TemplateOcr().recognize(b"not a jpeg at all")


def test_decode_gray_rejects_non_jpeg():
    with pytest.raises(ValueError):
        decode_gray(b"\x89PNG\r\n\x1a\n")


def test_normalize_preserves_aspect_ratio():
    """等比缩放：宽字符和窄字符归一化后应有不同宽高比。"""
    wide = [[1] * 5 for _ in range(10)]      # 10x5
    tall = [[1] * 20 for _ in range(5)]      # 5x20
    bits_wide, ratio_wide = _normalize(wide)
    bits_tall, ratio_tall = _normalize(tall)
    assert len(bits_wide) == GLYPH_W * GLYPH_H
    assert len(bits_tall) == GLYPH_W * GLYPH_H
    assert ratio_wide > ratio_tall


def test_normalize_handles_empty():
    bits, ratio = _normalize([])
    assert bits == [0] * (GLYPH_W * GLYPH_H)
    assert ratio == 0.0


def test_split_returns_five_chunks():
    """合成一张 5 个字符的图，应切出 5 块。"""
    height = 20
    width = 100
    grid = [[0] * height for _ in range(width)]
    # 在 5 个等宽区间各画一竖条
    for i in range(5):
        x = i * 20 + 8
        for y in range(5, 15):
            grid[x][y] = 1
    chunks = _split_characters(grid, width, height, 5)
    assert len(chunks) == 5


def test_split_empty_grid():
    grid = [[0] * 10 for _ in range(10)]
    assert _split_characters(grid, 10, 10, 5) == []


@pytest.mark.skipif(not SAMPLE_DIR.exists(), reason="没有样本图片")
def test_ocr_on_real_samples():
    """在真实样本上跑一遍，准确率应显著高于随机猜测。"""
    import json

    label_file = SAMPLE_DIR.parent / "labels.json"
    if not label_file.exists():
        pytest.skip("没有标签文件")
    labels = json.loads(label_file.read_text(encoding="utf-8"))

    ocr = TemplateOcr()
    full = total = 0
    for item in labels[:100]:
        path = SAMPLE_DIR / item["file"]
        if not path.exists():
            continue
        pred = ocr.recognize(path.read_bytes())
        total += 1
        if pred == item["label"]:
            full += 1

    if total == 0:
        pytest.skip("没有可用样本")

    accuracy = full / total
    # 20 种字符 5 位，随机猜中的概率约 1/3.2e6
    assert accuracy > 0.6, f"准确率过低：{accuracy:.1%}"


@pytest.mark.skipif(not SAMPLE_DIR.exists(), reason="没有样本图片")
def test_jpeg_decoder_matches_expected_dimensions():
    sample = next(SAMPLE_DIR.glob("*.jpg"), None)
    if sample is None:
        pytest.skip("没有样本")
    gray, width, height = decode_gray(sample.read_bytes())
    assert (width, height) == (120, 35)
    assert len(gray) == height
    assert len(gray[0]) == width
    # 灰度值应在合理范围内（轻微越界是 IDCT 精度导致）
    flat = [v for row in gray for v in row]
    assert min(flat) > -60
    assert max(flat) < 320


@pytest.mark.skipif(not SAMPLE_DIR.exists(), reason="没有样本图片")
def test_ocr_speed():
    """单张识别应在 100ms 内完成。"""
    import time

    sample = next(SAMPLE_DIR.glob("*.jpg"), None)
    if sample is None:
        pytest.skip("没有样本")
    data = sample.read_bytes()
    ocr = TemplateOcr()
    ocr.recognize(data)  # 预热

    start = time.monotonic()
    for _ in range(10):
        ocr.recognize(data)
    per_call = (time.monotonic() - start) / 10 * 1000
    assert per_call < 100, f"单张识别 {per_call:.1f}ms，太慢"
