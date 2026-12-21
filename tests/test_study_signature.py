"""签名与编码：必须与播放器 JS 的行为一致。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json

import pytest

from auto_watch.adapters.study_signature import (
    ALPHABET,
    KEY_PREFIX,
    build_body,
    decode_bytes,
    encode_bytes,
    sign,
)


def test_alphabet_is_60_chars():
    assert len(ALPHABET) == 60
    assert ALPHABET[0] == "0"
    assert ALPHABET[59] == "x"  # 0-9A-Za-z 的前 60 个


def test_encode_decode_roundtrip():
    """无前导零字节的数据必须能往返。"""
    samples = [
        b"",
        b"a",
        b"{}",
        b'{"x":1}',
        "中文测试".encode(),
        bytes(range(1, 41)),  # 从 1 开始，避免前导零
    ]
    for sample in samples:
        encoded = encode_bytes(sample)
        assert decode_bytes(encoded) == sample, sample


def test_leading_zero_bytes_are_lost_by_design():
    """大数编码的固有特性，播放器 JS 同样如此。

    上报体是 JSON，恒以 "{" (0x7b) 开头，所以实际不受影响。
    """
    assert decode_bytes(encode_bytes(b"\x00\x01")) == b"\x01"
    assert decode_bytes(encode_bytes(b"\x00")) == b""
    # 真实上报体不应触发这条路径
    body = build_body("deadbeefdeadbeefdeadbeefdeadbeef", 30)
    assert decode_bytes(body.decode()).startswith(b"{")


def test_encode_zero_returns_first_alphabet_char():
    assert encode_bytes(b"\x00") == ALPHABET[0]


def test_encode_is_base60_not_base64():
    """确认不是标准 base64（播放器特意用 60 进制）。"""
    data = b"hello world"
    encoded = encode_bytes(data)
    assert encoded != base64.b64encode(data).decode()
    assert all(ch in ALPHABET for ch in encoded)


def test_sign_produces_expected_hmac():
    token = "ad331a726363540e10f7f9df5117cf54"
    play_time = 60
    timestamp = 1700000000000

    payload = sign(token, play_time, timestamp_ms=timestamp)

    key = (KEY_PREFIX + token[1:5]).encode()
    expected = hmac.new(
        key, f"{token}{play_time}{timestamp}".encode(), hashlib.sha256
    ).digest()
    assert payload["signature"] == base64.b64encode(expected).decode()
    assert payload["token"] == token
    assert payload["time"] == play_time
    assert payload["timestamp"] == timestamp


def test_sign_key_uses_token_slice():
    """key 必须取 token[1:5]，不是整个 token。"""
    a = sign("aa1111", 1, timestamp_ms=1)
    b = sign("aa2222", 1, timestamp_ms=1)
    assert a["signature"] != b["signature"]

    c = sign("Xa1111", 1, timestamp_ms=1)  # 只改第 0 位，不应影响 key
    d = sign("Ya1111", 1, timestamp_ms=1)
    assert c["signature"] != d["signature"]  # 但 token 本身进 HMAC 消息，所以仍不同


def test_sign_rejects_short_token():
    with pytest.raises(ValueError):
        sign("abc", 1)


def test_build_body_roundtrips_to_expected_json():
    token = "deadbeefdeadbeefdeadbeefdeadbeef"
    body = build_body(token, 30, timestamp_ms=1700000000000)

    raw = decode_bytes(body.decode())
    payload = json.loads(raw)

    assert payload["token"] == token
    assert payload["time"] == 30
    assert payload["timestamp"] == 1700000000000
    assert set(payload) == {"token", "time", "timestamp", "signature"}


def test_build_body_is_ascii_alphabet():
    body = build_body("deadbeefdeadbeefdeadbeefdeadbeef", 30)
    assert all(chr(b) in ALPHABET for b in body)
