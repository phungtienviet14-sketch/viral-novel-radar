"""Nhận ý định "hỏi tên/nơi đọc truyện" bằng luật trước (0 đồng). Phần mơ hồ để người hoặc Jev/DeepSeek xử lý."""
import re
import unicodedata


def fold(text: str) -> str:
    """Hạ chữ thường, bỏ dấu tiếng Việt để khớp cả khi người ta gõ không dấu."""
    t = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


_PATTERNS = [re.compile(p) for p in (
    r"\bten truyen\b", r"\btruyen (gi|nao)\b", r"\bten (gi|bo nay|bo truyen|truyen)\b",
    r"\bdoc o (dau|dau vay)\b", r"\bxin (link|ten)\b", r"\bcho (xin|minh xin) (link|ten)\b",
    r"\btruyen nay (ten|la gi)\b", r"\bbo nay (ten|la gi)\b", r"\bten (cua )?(bo|truyen) (nay|do)\b",
)]


def asks_novel_name(text: str) -> bool:
    t = fold(text)
    return any(p.search(t) for p in _PATTERNS)
