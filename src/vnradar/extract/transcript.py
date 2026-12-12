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
    """yt-dlp --skip-download --write-auto-subs. Chỉ nhận URL YouTube https (không đưa URL lạ vào subprocess).
    Xin ngôn ngữ ưu tiên trước, không có mới xin phần còn lại: xin cả lô dễ bị YouTube trả 429 ở bản dịch máy."""
    p = urlparse(url)
    if p.scheme != "https" or p.hostname not in YOUTUBE_HOSTS:
        return None
    order = langs.split(",")
    for batch in (order[:1], order[1:]):
        if not batch:
            continue
        with tempfile.TemporaryDirectory() as tmp:
            cmd = ["yt-dlp", "--skip-download", "--write-subs", "--write-auto-subs", "--sub-langs", ",".join(batch),
                   "--sub-format", "vtt", "-o", str(Path(tmp) / "%(id)s"), "--", url]
            try:
                runner(cmd, capture_output=True, timeout=120, check=False)
            except (OSError, subprocess.TimeoutExpired):
                return None
            # Không xét mã thoát: một ngôn ngữ lỗi vẫn để lại file của ngôn ngữ đã tải được.
            for lang in batch:
                for f in sorted(Path(tmp).glob(f"*.{lang}.vtt")):
                    text = vtt_to_text(f.read_text(encoding="utf-8", errors="replace"))
                    if text:
                        return text
    return None


def _faster_whisper_transcribe(audio: Path, model_size: str = "small") -> str:
    from faster_whisper import WhisperModel      # phụ thuộc tùy chọn: pip install vnradar[asr]
    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    segments, _ = model.transcribe(str(audio), vad_filter=True)
    return " ".join(seg.text.strip() for seg in segments)


def asr_extractor(url: str, runner: Callable = subprocess.run,
                  transcribe: Callable[[Path], str] = _faster_whisper_transcribe, max_minutes: int = 15) -> Optional[str]:
    """Chỉ dùng khi video không có phụ đề. Tải RIÊNG ÂM THANH bằng yt-dlp (bỏ video dài hơn max_minutes),
    nhận dạng bằng faster-whisper chạy local trên PC (0 đồng). Âm thanh nằm trong thư mục tạm, xóa ngay sau khi xong."""
    p = urlparse(url)
    if p.scheme != "https" or p.hostname not in YOUTUBE_HOSTS:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        cmd = ["yt-dlp", "-x", "--audio-format", "mp3", "--match-filter", f"duration<{max_minutes * 60}",
               "--no-playlist", "-o", str(Path(tmp) / "audio.%(ext)s"), "--", url]
        try:
            res = runner(cmd, capture_output=True, timeout=600, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if getattr(res, "returncode", 1) != 0:
            return None
        files = sorted(Path(tmp).glob("audio.*"))
        if not files:
            return None
        try:
            return transcribe(files[0]) or None
        except ImportError:
            return None
