"""Trích text theo thứ tự rẻ nhất: phụ đề có sẵn (yt-dlp, không tải video) -> ASR (faster-whisper, TODO).
Mỗi bước là một Extractor; trả None nếu không làm được thì chuyển bước kế. v1 bỏ OCR."""
from __future__ import annotations
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlparse

Extractor = Callable[[str], Optional[str]]
YOUTUBE_HOSTS = {"www.youtube.com", "youtube.com", "m.youtube.com", "youtu.be"}


def extract_text(url: str, extractors: list[Extractor]) -> str:
    for ex in extractors:
        text = ex(url)
        if text and text.strip():
            return text.strip()
    return ""


_TS = re.compile(r"^\d{2}:\d{2}:\d{2}[.,]\d{3}\s+-->")
_TAG = re.compile(r"<[^>]+>")


def vtt_to_text(vtt: str) -> str:
    """WebVTT -> văn bản thường. Phụ đề tự động lặp dòng giữa các cue nên khử lặp liên tiếp."""
    lines: list[str] = []
    for raw in vtt.splitlines():
        s = raw.strip()
        if not s or s == "WEBVTT" or _TS.match(s) or s.startswith(("Kind:", "Language:", "NOTE")) or s.isdigit():
            continue
        s = _TAG.sub("", s).strip()
        if s and (not lines or lines[-1] != s):
            lines.append(s)
    return " ".join(lines)


def captions_extractor(url: str, runner: Callable = subprocess.run, langs: str = "vi,zh-Hans,zh,en") -> Optional[str]:
    """yt-dlp --skip-download --write-auto-subs. Chỉ nhận URL YouTube https (không đưa URL lạ vào subprocess)."""
    p = urlparse(url)
    if p.scheme != "https" or p.hostname not in YOUTUBE_HOSTS:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        cmd = ["yt-dlp", "--skip-download", "--write-subs", "--write-auto-subs", "--sub-langs", langs,
               "--sub-format", "vtt", "-o", str(Path(tmp) / "%(id)s"), "--", url]
        try:
            res = runner(cmd, capture_output=True, timeout=120, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if getattr(res, "returncode", 1) != 0:
            return None
        for f in sorted(Path(tmp).glob("*.vtt")):
            text = vtt_to_text(f.read_text(encoding="utf-8", errors="replace"))
            if text:
                return text
    return None


def asr_extractor(url: str) -> Optional[str]:
    """TODO: tải âm thanh + faster-whisper chạy local (cần cài thêm, chỉ khi video không có phụ đề)."""
    return None
