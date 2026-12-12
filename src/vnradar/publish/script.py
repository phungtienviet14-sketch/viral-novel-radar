"""Kịch bản video riêng 30-60 giây. Đầu vào CHỈ là NovelIdea (tên, thể loại, tóm tắt tự viết): không đưa transcript
của người khác vào lời nhắc. Transcript chỉ dùng ở cổng kiểm độ giống, sau khi viết xong. Mặc định: ngưỡng 10% cụm 5 từ."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Callable
from ..models import NovelIdea
from .similarity import ngram_overlap

PROMPT = (
    "Viết lời đọc cho video dọc khoảng 45 giây (tiếng Việt, 100 đến 130 từ) giới thiệu truyện chữ «{title}» ({genre}). "
    "Tóm tắt: {premise}\nGồm: câu mở đầu hút người xem, 3 điểm hấp dẫn, KHÔNG lộ kết, "
    "kết bằng một câu mời đọc ở trang web. Chỉ dùng chi tiết có trong tóm tắt, không bịa thêm. "
    "Câu ngắn, không emoji, không hashtag, không tiêu đề, không gạch đầu dòng. Chỉ trả về lời đọc."
)


@dataclass
class ScriptResult:
    text: str
    overlap: float
    needs_review: bool      # độ giống vượt ngưỡng sau khi thử lại: đưa người xem, không đăng


def write_script(idea: NovelIdea, llm: Callable[[str], str], reference: str = "",
                 max_overlap: float = 0.10, retries: int = 1) -> ScriptResult:
    prompt = PROMPT.format(title=idea.title_vi or idea.title_zh_guess or "", genre=idea.genre or "truyện chữ",
                           premise=idea.premise or "(chưa có tóm tắt)")
    text, overlap = "", 0.0
    for attempt in range(retries + 1):
        text = llm(prompt + (f"\nBiến thể số {attempt + 1}: dùng cách diễn đạt khác hẳn." if attempt else "")).strip()
        overlap = ngram_overlap(text, reference) if reference else 0.0
        if overlap <= max_overlap:
            return ScriptResult(text, overlap, False)
    return ScriptResult(text, overlap, True)
