"""学时上报的签名与编码。

协议来自播放器 hrtplayer.min.js 里的 send() 实现，逐行复刻：

    key  = "chaXs2--c" + token[1:5]
    ts   = 当前毫秒时间戳
    sig  = base64( HMAC_SHA256(key, token + time + ts) )
    body = base60( JSON({token, time, timestamp, signature}) )

注意 body 不是标准 base64，而是把整个 JSON 字节串当成大整数、
用 60 个字符的字母表做进制转换（见 encodeBytes）。

注意 encode_bytes 会丢失前导零字节（大数编码的固有特性，播放器的 JS
实现同样如此）。上报体是 JSON，恒以 "{" (0x7b) 开头，因此不受影响。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

#: encodeBytes 用的字母表，是 0-9 + A-Z + a-z 的前 60 个字符
ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"[:60]

#: 硬编码在播放器里的 HMAC 密钥前缀
KEY_PREFIX = "chaXs2--c"


def encode_bytes(data: bytes) -> str:
    """把字节串当大整数，转成 60 进制字符串（复刻 encodeBytes）。

    与播放器行为一致：前导零字节不参与表示。
    """
    if not data:
        return ""
    value = int.from_bytes(data, "big")
    if value == 0:
        return ALPHABET[0]
    digits: list[str] = []
    while value > 0:
        value, remainder = divmod(value, 60)
        digits.append(ALPHABET[remainder])
    return "".join(reversed(digits))


def decode_bytes(text: str) -> bytes:
    """encode_bytes 的逆运算（用于验证上报体）。

    前导零字节无法恢复，这是大数编码的固有特性。
    """
    if not text:
        return b""
    value = 0
    for char in text:
        value = value * 60 + ALPHABET.index(char)
    if value == 0:
        return b""
    return value.to_bytes((value.bit_length() + 7) // 8, "big")


def sign(token: str, play_time: int, *, timestamp_ms: int | None = None) -> dict:
    """生成上报所需的签名字段。"""
    if len(token) < 5:
        raise ValueError("上报 token 长度不合法")
    timestamp = timestamp_ms if timestamp_ms is not None else int(time.time() * 1000)
    key = (KEY_PREFIX + token[1:5]).encode("utf-8")
    message = f"{token}{play_time}{timestamp}".encode("utf-8")
    digest = hmac.new(key, message, hashlib.sha256).digest()
    return {
        "token": token,
        "time": play_time,
        "timestamp": timestamp,
        "signature": base64.b64encode(digest).decode("ascii"),
    }


def build_body(token: str, play_time: int, *, timestamp_ms: int | None = None) -> bytes:
    """生成最终要 POST 的 body。"""
    payload = sign(token, play_time, timestamp_ms=timestamp_ms)
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    return encode_bytes(raw.encode("utf-8")).encode("ascii")
