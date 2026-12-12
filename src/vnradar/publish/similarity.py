"""Cổng kiểm độ giống: tỉ lệ cụm n từ liên tiếp của kịch bản xuất hiện trong văn bản tham chiếu."""
import re


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def ngram_overlap(script: str, reference: str, n: int = 5) -> float:
    s, r = _words(script), _words(reference)
    if len(s) < n or len(r) < n:
        return 0.0
    ref = {tuple(r[i:i + n]) for i in range(len(r) - n + 1)}
    grams = [tuple(s[i:i + n]) for i in range(len(s) - n + 1)]
    return sum(g in ref for g in grams) / len(grams)
