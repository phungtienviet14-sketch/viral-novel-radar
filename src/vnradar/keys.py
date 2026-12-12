"""Khóa ổn định. Không dùng hash() của Python: nó đổi giá trị mỗi lần chạy (PYTHONHASHSEED)."""
import hashlib


def stable_id(*parts: str, length: int = 16) -> str:
    raw = "\x1f".join(parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:length]
