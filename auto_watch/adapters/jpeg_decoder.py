"""纯标准库 JPEG 解码器。

只解出 Y（亮度）分量即可满足验证码识别需要，因此跳过色度重建，
代码量和耗时就比完整解码器小得多。

支持：Baseline（SOF0）、3 分量、任意采样因子（4:4:4 / 4:2:2 / 4:2:0）。
不支持：渐进式（SOF2）、算术编码、CMYK。验证码图片是 Baseline，够用。
"""


from __future__ import annotations

import struct

ZIGZAG = [
    0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5,
    12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28,
    35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51,
    58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63,
]

# 构建 Huffman 查表用
class Huffman:
    __slots__ = ("lookup", "maxcode", "valptr", "mincode")

    def __init__(self, counts: list[int], symbols: list[int]) -> None:
        self.lookup: dict[tuple[int, int], int] = {}
        code = 0
        k = 0
        for length in range(1, 17):
            for _ in range(counts[length - 1]):
                self.lookup[(length, code)] = symbols[k]
                k += 1
                code += 1
            code <<= 1


def _idct_1d(v: list[int]) -> list[int]:
    """8 点 IDCT（浮点版，够用）。"""
    import math

    out = []
    for x in range(8):
        s = 0.0
        for u in range(8):
            cu = (1 / math.sqrt(2)) if u == 0 else 1.0
            s += cu * v[u] * math.cos((2 * x + 1) * u * math.pi / 16)
        out.append(s / 2)
    return out


def idct2(block: list[int]) -> list[list[int]]:
    """二维 IDCT：先行后列。"""
    rows = [_idct_1d(block[i * 8:(i + 1) * 8]) for i in range(8)]
    out = [[0.0] * 8 for _ in range(8)]
    for x in range(8):
        col = [rows[y][x] for y in range(8)]
        vals = _idct_1d(col)
        for y in range(8):
            out[y][x] = vals[y]
    return out


def decode_gray(data: bytes) -> tuple[list[list[int]], int, int]:
    """解码 JPEG，返回 (灰度矩阵[y][x], 宽, 高)。只解 Y 分量。"""
    if data[:2] != b"\xff\xd8":
        raise ValueError("不是 JPEG")

    qt = {}
    huff_dc = {}
    huff_ac = {}
    frame = None
    i = 2
    scan_start = None

    while i < len(data) - 1:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker == 0xD8:
            i += 2
            continue
        if marker == 0xD9:
            break
        length = int.from_bytes(data[i + 2:i + 4], "big")
        seg = data[i + 4:i + 2 + length]

        if marker == 0xDB:  # DQT
            p = 0
            while p < len(seg):
                pq = seg[p] >> 4
                tq = seg[p] & 0xF
                p += 1
                table = [0] * 64
                for k in range(64):
                    if pq:
                        table[ZIGZAG[k]] = int.from_bytes(seg[p:p + 2], "big")
                        p += 2
                    else:
                        table[ZIGZAG[k]] = seg[p]
                        p += 1
                qt[tq] = table

        elif marker == 0xC4:  # DHT
            p = 0
            while p < len(seg):
                tc = seg[p] >> 4
                th = seg[p] & 0xF
                counts = list(seg[p + 1:p + 17])
                p += 17
                total = sum(counts)
                symbols = list(seg[p:p + total])
                p += total
                h = Huffman(counts, symbols)
                if tc == 0:
                    huff_dc[th] = h
                else:
                    huff_ac[th] = h

        elif marker == 0xC0:  # SOF0
            prec = seg[0]
            h = int.from_bytes(seg[1:3], "big")
            w = int.from_bytes(seg[3:5], "big")
            nf = seg[5]
            comps = []
            for c in range(nf):
                cid = seg[6 + c * 3]
                samp = seg[7 + c * 3]
                tq = seg[8 + c * 3]
                comps.append({
                    "id": cid,
                    "h": samp >> 4,
                    "v": samp & 0xF,
                    "tq": tq,
                })
            frame = {"w": w, "h": h, "comps": comps, "prec": prec}

        elif marker == 0xDA:  # SOS
            n = seg[0]
            scan = []
            for c in range(n):
                cs = seg[1 + c * 2]
                td = seg[2 + c * 2] >> 4
                ta = seg[2 + c * 2] & 0xF
                scan.append({"id": cs, "td": td, "ta": ta})
            scan_map = {s["id"]: s for s in scan}
            scan_start = i + 2 + length
            break

        i += 2 + length

    if frame is None or scan_start is None:
        raise ValueError("缺少 SOF0/SOS")

    # ---- 熵解码（只解第一个分量 = Y） ----
    comp = frame["comps"][0]
    hmax = max(c["h"] for c in frame["comps"])
    vmax = max(c["v"] for c in frame["comps"])

    # 按 MCU 解码，但只保留 Y 的块
    mcu_w = 8 * hmax
    mcu_h = 8 * vmax
    mcus_x = (frame["w"] + mcu_w - 1) // mcu_w
    mcus_y = (frame["h"] + mcu_h - 1) // mcu_h

    # ---- 比特流读取：先去掉 0xFF00 填充，再按位读 ----
    raw = bytearray()
    buf = data[scan_start:]
    j = 0
    while j < len(buf):
        b = buf[j]
        if b == 0xFF:
            nxt = buf[j + 1] if j + 1 < len(buf) else 0
            if nxt == 0x00:
                raw.append(0xFF)
                j += 2
                continue
            break          # 遇到新的标记，扫描结束
        raw.append(b)
        j += 1

    state = {"bit": 0}
    total_bits = len(raw) * 8

    def read_bit() -> int:
        p = state["bit"]
        state["bit"] = p + 1
        if p >= total_bits:
            return 0
        byte_i = p >> 3
        return (raw[byte_i] >> (7 - (p & 7))) & 1

    def read_bits(n: int) -> int:
        v = 0
        for _ in range(n):
            v = (v << 1) | read_bit()
        return v

    def huff_decode(h) -> int:
        code = 0
        for length in range(1, 17):
            code = (code << 1) | read_bit()
            sym = h.lookup.get((length, code))
            if sym is not None:
                return sym
        return 0

    def extend(v: int, t: int) -> int:
        return v if v >= (1 << (t - 1)) else v - (1 << t) + 1

    dc_pred = 0
    y_data = [[0] * frame["w"] for _ in range(frame["h"])]

    dht_dc = huff_dc.get(0)
    dht_ac = huff_ac.get(0)
    qtable = qt.get(comp["tq"], [1] * 64)

    for my in range(mcus_y):
        for mx in range(mcus_x):
            # Y 分量有 comp["h"] x comp["v"] 个块
            for by in range(comp["v"]):
                for bx in range(comp["h"]):
                    block = [0] * 64
                    t = huff_decode(dht_dc)
                    diff = extend(read_bits(t), t) if t else 0
                    dc_pred += diff
                    block[0] = dc_pred * qtable[0]
                    k = 1
                    while k < 64:
                        rs = huff_decode(dht_ac)
                        r, s = rs >> 4, rs & 0xF
                        if s == 0:
                            if r == 15:
                                k += 16
                                continue
                            break
                        k += r
                        if k > 63:
                            break
                        block[ZIGZAG[k]] = extend(read_bits(s), s) * qtable[ZIGZAG[k]]
                        k += 1
                    # IDCT + 存到 y_data
                    pix = idct2(block)
                    x0 = mx * mcu_w + bx * 8
                    y0 = my * mcu_h + by * 8
                    for yy in range(8):
                        gy = y0 + yy
                        if gy >= frame["h"]:
                            break
                        row = y_data[gy]
                        for xx in range(8):
                            gx = x0 + xx
                            if gx >= frame["w"]:
                                break
                            row[gx] = int(pix[yy][xx] + 128)
            # 跳过 Cb/Cr 的块（仍需消费比特流）
            for c in frame["comps"][1:]:
                info = scan_map.get(c["id"], {"td": 0, "ta": 0})
                dc_tbl = huff_dc.get(info["td"], dht_dc)
                ac_tbl = huff_ac.get(info["ta"], dht_ac)
                nblocks = c["h"] * c["v"]
                for _ in range(nblocks):
                    t = huff_decode(dc_tbl)
                    if t:
                        read_bits(t)
                    k = 1
                    ac = ac_tbl
                    while k < 64:
                        rs = huff_decode(ac)
                        r, s = rs >> 4, rs & 0xF
                        if s == 0:
                            if r == 15:
                                k += 16
                                continue
                            break
                        k += r
                        if k > 63:
                            break
                        read_bits(s)
                        k += 1
    return y_data, frame["w"], frame["h"]