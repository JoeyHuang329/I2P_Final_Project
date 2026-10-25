"""WAV 讀寫與處理（只用標準函式庫 wave + numpy/scipy，不依賴音訊驅動）。

反射軌的每一毫秒都算數，所以合成後一律：
* 去掉開頭靜音（TTS 常在前面墊 50–300 ms 的空白——那會直接加進 T3.6 量到的延遲）
* 去掉結尾靜音、峰值正規化到 −3 dBFS、前後 5 ms 淡入淡出（避免爆音）
* 轉成 16-bit PCM、單聲道、24 kHz
"""

from __future__ import annotations

import hashlib
import io
import wave
from math import gcd
from pathlib import Path

import numpy as np


def read_wav(path_or_bytes) -> tuple[np.ndarray, int]:
    """回傳 (float32 單聲道 −1..1, 取樣率)。支援 8/16/24/32-bit PCM。"""
    src = io.BytesIO(path_or_bytes) if isinstance(path_or_bytes, bytes | bytearray) else str(path_or_bytes)
    with wave.open(src, "rb") as w:
        n, ch, sw, sr = w.getnframes(), w.getnchannels(), w.getsampwidth(), w.getframerate()
        raw = w.readframes(n)
    if sw == 1:
        x = (np.frombuffer(raw, np.uint8).astype(np.float32) - 128) / 128
    elif sw == 2:
        x = np.frombuffer(raw, "<i2").astype(np.float32) / 32768
    elif sw == 3:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3)
        v = (b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16))
        v = np.where(v >= 1 << 23, v - (1 << 24), v)
        x = v.astype(np.float32) / (1 << 23)
    elif sw == 4:
        x = np.frombuffer(raw, "<i4").astype(np.float32) / (1 << 31)
    else:
        raise ValueError(f"unsupported sample width {sw}")
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    return x.astype(np.float32), sr


def write_wav(path: Path, x: np.ndarray, sr: int) -> bytes:
    """寫 16-bit PCM 單聲道；回傳檔案位元組（算 SHA-256 用）。"""
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm)
    data = buf.getvalue()
    Path(path).write_bytes(data)
    return data


def resample(x: np.ndarray, sr_in: int, sr_out: int) -> np.ndarray:
    if sr_in == sr_out:
        return x.astype(np.float32)
    from scipy.signal import resample_poly

    g = gcd(int(sr_in), int(sr_out))
    return resample_poly(x, sr_out // g, sr_in // g).astype(np.float32)


def trim_silence(x: np.ndarray, sr: int, thresh_db: float = -40.0, keep_ms: float = 10.0
                 ) -> np.ndarray:
    if x.size == 0:
        return x
    peak = float(np.max(np.abs(x))) or 1.0
    thr = peak * 10 ** (thresh_db / 20)
    idx = np.flatnonzero(np.abs(x) > thr)
    if idx.size == 0:
        return x[:0]
    keep = int(sr * keep_ms / 1000)
    return x[max(idx[0] - keep, 0): min(idx[-1] + keep, x.size)]


def finish(x: np.ndarray, sr: int, peak_db: float = -3.0, fade_ms: float = 5.0) -> np.ndarray:
    x = trim_silence(x, sr)
    if x.size == 0:
        return x.astype(np.float32)
    x = x / (float(np.max(np.abs(x))) or 1.0) * 10 ** (peak_db / 20)
    n = min(int(sr * fade_ms / 1000), x.size // 2)
    if n > 0:
        ramp = np.linspace(0, 1, n, dtype=np.float32)
        x[:n] *= ramp
        x[-n:] *= ramp[::-1]
    return x.astype(np.float32)


def beep(sr: int, ms: float = 80.0, hz: float = 880.0, gain: float = 0.5) -> np.ndarray:
    """警示音：短正弦 + 5 ms 淡入淡出。先響它、語音後到——心理上的延遲感遠低於直接說話。"""
    n = int(sr * ms / 1000)
    if n <= 0:
        return np.zeros(0, np.float32)
    t = np.arange(n) / sr
    x = gain * np.sin(2 * np.pi * hz * t)
    f = min(int(sr * 0.005), n // 2)
    if f:
        x[:f] *= np.linspace(0, 1, f)
        x[-f:] *= np.linspace(1, 0, f)
    return x.astype(np.float32)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def text_sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
