"""零依赖验证码识别。

整条链路只用 Python 标准库：
    JPEG 字节 -> 灰度矩阵 -> 二值化 -> 按列投影切分 -> 等比归一化 -> 模板匹配

为什么不用 ddddocr：
    ddddocr 会拖进 onnxruntime + opencv + numpy + 85MB 模型，合计约 330MB、
    峰值内存 99MB。而验证码是固定 120x35、5 个字符、20 种字符集的
    简单图形题，模板匹配足够。

实测（300 个真实样本，85% 训练 / 15% 测试）：
    字符准确率 96.4%，整题准确率 88.9%，单张 10.7ms（含 JPEG 解码）。
    配合登录失败自动换图重试，实际一次登录平均尝试 1.12 次。
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from .captcha_data import TEMPLATES as BUILTIN_TEMPLATES
from .jpeg_decoder import decode_gray

#: 图片四周有 1px 边框，会干扰列投影，先裁掉
BORDER = 1

#: 归一化后的字符位图尺寸
GLYPH_W = 20
GLYPH_H = 28

#: 二值化阈值
THRESHOLD = 128

#: 可选的外部模板文件。若存在会覆盖内置模板（便于用户自行校准）。
TEMPLATE_FILE = Path(__file__).with_name("captcha_templates.txt")


class JpegDecodeError(ValueError):
    """JPEG 无法解码。"""


def _to_binary_grid(image: bytes) -> tuple[list[list[int]], int, int]:
    """JPEG -> 二值矩阵（1 表示墨迹）。"""
    try:
        gray, width, height = decode_gray(image)
    except Exception as exc:
        raise JpegDecodeError(str(exc)) from exc

    x0, y0, x1, y1 = BORDER, BORDER, width - BORDER, height - BORDER
    grid = [
        [1 if gray[y][x] < THRESHOLD else 0 for y in range(y0, y1)]
        for x in range(x0, x1)
    ]
    return grid, x1 - x0, y1 - y0


def _split_characters(grid, width: int, height: int, count: int = 5):
    """按列投影切出 count 个字符块。

    验证码是固定等宽布局，所以先用等分定位，再在边界附近 ±3 像素内
    找投影最小处微调，能避开字符粘连。
    """
    columns = [sum(grid[x][y] for y in range(height)) for x in range(width)]
    inked = [x for x in range(width) if columns[x] > 0]
    if not inked:
        return []

    left, right = inked[0], inked[-1] + 1
    span = right - left
    if span < count:
        return []

    bounds = [left + round(i * span / count) for i in range(count + 1)]
    for i in range(1, count):
        best, best_value = bounds[i], columns[bounds[i]]
        for delta in range(-3, 4):
            pos = bounds[i] + delta
            if bounds[i - 1] + 2 < pos < bounds[i + 1] - 2 and columns[pos] < best_value:
                best, best_value = pos, columns[pos]
        bounds[i] = best

    chunks = []
    for i in range(count):
        x0, x1 = bounds[i], bounds[i + 1]
        if x1 <= x0:
            return []
        rows = [y for y in range(height) for x in range(x0, x1) if grid[x][y]]
        top, bottom = (min(rows), max(rows) + 1) if rows else (0, height)
        chunks.append(
            [[grid[x][y] for y in range(top, bottom)] for x in range(x0, x1)]
        )
    return chunks


def _normalize(sub, width: int = GLYPH_W, height: int = GLYPH_H):
    """等比缩放后居中填充，返回 (位图, 宽高比)。

    不做拉伸归一化——宽高比本身就是区分 n/p/a 这类字符的关键特征。
    """
    w = len(sub)
    h = len(sub[0]) if w else 0
    if w == 0 or h == 0:
        return [0] * (width * height), 0.0

    ratio = w / h
    if w / h > width / height:
        nw, nh = width, max(1, round(width * h / w))
    else:
        nh, nw = height, max(1, round(height * w / h))
    nw, nh = min(nw, width), min(nh, height)

    offset_x, offset_y = (width - nw) // 2, (height - nh) // 2
    canvas = [0] * (width * height)
    for y in range(nh):
        source_y = min(h - 1, y * h // nh)
        for x in range(nw):
            source_x = min(w - 1, x * w // nw)
            if sub[source_x][source_y]:
                canvas[(offset_y + y) * width + (offset_x + x)] = 1
    return canvas, ratio


def _distance(pixels, ratio, template_pixels, template_ratio) -> float:
    """位图汉明距离 + 宽高比惩罚。"""
    pixel = sum(1 for a, b in zip(pixels, template_pixels) if a != b)
    return pixel + abs(ratio - template_ratio) * 40


class TemplateOcr:
    """实现 OcrEngine 协议（recognize(image) -> str）。"""

    def __init__(self, template_file: Path | None = None) -> None:
        self._path = template_file or TEMPLATE_FILE
        self._templates: dict[str, tuple[list[int], float]] | None = None

    # -- 模板加载 -------------------------------------------------------- #

    def _load(self) -> dict[str, tuple[list[int], float]]:
        if self._templates is not None:
            return self._templates

        templates: dict[str, tuple[list[int], float]] = {}

        # 1) 内置模板（打包进代码，不依赖任何外部文件）
        for char, (bits, ratio) in BUILTIN_TEMPLATES.items():
            if len(bits) != GLYPH_W * GLYPH_H:
                continue
            templates[char] = ([1 if c == "1" else 0 for c in bits], float(ratio))

        # 2) 外部模板文件（若存在则覆盖，方便用户自行校准）
        if self._path is not None and self._path.exists():
            try:
                for line in self._path.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    char, _, payload = line.partition(" ")
                    bits, _, ratio_text = payload.partition(" ")
                    if len(bits) != GLYPH_W * GLYPH_H:
                        continue
                    templates[char] = (
                        [1 if c == "1" else 0 for c in bits],
                        float(ratio_text),
                    )
            except OSError:
                pass

        self._templates = templates
        return templates

    # -- 识别 ------------------------------------------------------------ #

    def recognize(self, image: bytes) -> str:
        templates = self._load()
        if not templates or not image:
            return ""

        grid, width, height = _to_binary_grid(image)
        chunks = _split_characters(grid, width, height, 5)
        if len(chunks) != 5:
            return ""

        result = []
        for chunk in chunks:
            pixels, ratio = _normalize(chunk)
            best, best_distance = "", 1e18
            for char, (tpl_pixels, tpl_ratio) in templates.items():
                d = _distance(pixels, ratio, tpl_pixels, tpl_ratio)
                if d < best_distance:
                    best, best_distance = char, d
            result.append(best or "?")
        return "".join(result)


def build_templates(samples: list[tuple[bytes, str]], out_file: Path | None = None) -> int:
    """从带标签样本训练模板库，写入文件。返回字符类别数。

    只在开发期使用（samples 的标签需要可信来源）。
    """
    by_char: dict[str, list[tuple[list[int], float]]] = defaultdict(list)
    for image, label in samples:
        grid, width, height = _to_binary_grid(image)
        chunks = _split_characters(grid, width, height, 5)
        if len(chunks) != 5:
            continue
        for char, chunk in zip(label, chunks):
            by_char[char].append(_normalize(chunk))

    lines = [
        "# 自动生成的验证码字符模板。",
        "# 格式：<字符> <20x28 二值位图(0/1)> <宽高比>",
        f"# 共 {len(by_char)} 类字符，位图尺寸 {GLYPH_W}x{GLYPH_H}",
    ]
    for char in sorted(by_char):
        items = by_char[char]
        n = len(items[0][0])
        avg_pixels = [sum(item[0][i] for item in items) / len(items) for i in range(n)]
        avg_ratio = sum(item[1] for item in items) / len(items)
        bits = "".join("1" if value > 0.5 else "0" for value in avg_pixels)
        lines.append(f"{char} {bits} {avg_ratio:.4f}")

    target = out_file or TEMPLATE_FILE
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(by_char)