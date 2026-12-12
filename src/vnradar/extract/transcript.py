"""Trích text từ video theo thứ tự ưu tiên: phụ đề có sẵn -> ASR (Whisper) -> OCR khung hình.
Mỗi bước là một Extractor; trả None nếu không làm được thì chuyển bước kế."""
from typing import Callable, Optional

Extractor = Callable[[str], Optional[str]]


def extract_text(url: str, extractors: list[Extractor]) -> str:
    for ex in extractors:
        text = ex(url)
        if text and text.strip():
            return text.strip()
    return ""


def captions_extractor(url: str) -> Optional[str]:
    """TODO: yt-dlp --write-auto-subs (chỉ để lấy phụ đề, không tải video)."""
    return None


def asr_extractor(url: str) -> Optional[str]:
    """TODO: tải âm thanh + faster-whisper."""
    return None


def ocr_extractor(url: str) -> Optional[str]:
    """TODO: lấy khung hình + OCR cho video chỉ có chữ trên hình."""
    return None
