"""Trích text theo thứ tự rẻ nhất: phụ đề có sẵn (yt-dlp, không tải video) -> ASR local (faster-whisper,
chỉ tải âm thanh) -> OCR chữ trên hình (extract/ocr.py). Mỗi bước là một Extractor; trả None nếu không làm được."""
from __future__ import annotations
import logging
import os
import re
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Callable, Optional

from .ytdlp import YOUTUBE_HOSTS, allowed, base_cmd

Extractor = Callable[[str], Optional[str]]
log = logging.getLogger(__name__)
# Đo trên video review 223 giây (i7-10610U, không GPU), lệch so với phụ đề tự động của YouTube: large-v3-turbo 9%
# (chạy 1,8 lần thời lượng), small 19% và sai tên nhân vật (0,7 lần), PhoWhisper-small 34% và rơi chữ. Tên truyện/nhân vật sai thì tra truyện gốc hỏng,
# nên mặc định dùng turbo; máy yếu hoặc cần nhanh: VNR_ASR_MODEL=small.
DEFAULT_ASR_MODEL = "large-v3-turbo"
MAX_ASR_MINUTES = 10             # bước rút ý tưởng đọc khoảng 9 nghìn ký tự đầu...
TAIL_ASR_MINUTES = 3             # ...cộng đoạn cuối, vì tên truyện hay được nói ở cuối video
MIN_SPEECH_WORDS = 30            # ít hơn thế coi như video không có lời (nhạc nền): để OCR thử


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
    if not allowed(url, YOUTUBE_HOSTS):
        return None
    order = langs.split(",")
    for batch in (order[:1], order[1:]):
        if not batch:
            continue
        with tempfile.TemporaryDirectory() as tmp:
            cmd = base_cmd() + ["--skip-download", "--write-subs", "--write-auto-subs", "--sub-langs", ",".join(batch),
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


def head_and_tail(samples, max_minutes: int, rate: int = 16000) -> list:
    """Đoạn đầu; phần còn lại dài hơn đoạn cuối thì lấy đầu + cuối, không nghe lặp phần nào."""
    head, tail = max_minutes * 60 * rate, TAIL_ASR_MINUTES * 60 * rate
    if len(samples) <= head + tail:
        return [samples]
    return [samples[:head], samples[-tail:]]


@lru_cache(maxsize=1)
def _load_model(name: str):
    from faster_whisper import WhisperModel      # phụ thuộc tùy chọn: pip install vnradar[asr]
    return WhisperModel(name, device="cpu", compute_type="int8")


def _faster_whisper_transcribe(audio: Path, max_minutes: int = MAX_ASR_MINUTES) -> str:
    """Nhận dạng `max_minutes` phút đầu, video dài hơn thì thêm TAIL_ASR_MINUTES phút cuối."""
    from faster_whisper.audio import decode_audio
    parts = head_and_tail(decode_audio(str(audio), sampling_rate=16000), max_minutes)
    model = _load_model(os.environ.get("VNR_ASR_MODEL") or DEFAULT_ASR_MODEL)
    texts: list[str] = []
    for samples in parts:
        segments, _ = model.transcribe(samples, language=os.environ.get("VNR_ASR_LANG", "vi") or None,
                                       vad_filter=True, beam_size=1, condition_on_previous_text=False)
        texts += [seg.text.strip() for seg in segments]
    text = " ".join(texts)
    return text if len(text.split()) >= MIN_SPEECH_WORDS else ""


def asr_extractor(url: str, runner: Callable = subprocess.run,
                  transcribe: Callable[[Path], str] = _faster_whisper_transcribe,
                  max_minutes: int = MAX_ASR_MINUTES, full_limit_minutes: int = 60) -> Optional[str]:
    """Chỉ dùng khi video không có phụ đề. Tải RIÊNG ÂM THANH (TikTok không có luồng riêng thì tải cả video),
    nhận dạng bằng faster-whisper chạy local (0 đồng). Video dài hơn full_limit_minutes chỉ tải đoạn đầu
    (chậm hơn vì yt-dlp cắt qua ffmpeg). File nằm trong thư mục tạm, xóa ngay sau khi xong."""
    if not allowed(url):
        return None
    with tempfile.TemporaryDirectory() as tmp:
        common = base_cmd() + ["--no-playlist", "-f", "ba/b", "-o", str(Path(tmp) / "audio.%(ext)s")]
        files: list[Path] = []
        for limit in (["--match-filter", f"duration<{full_limit_minutes * 60}"],
                      ["--download-sections", f"*0-{max_minutes * 60}"]):
            try:
                res = runner(common + limit + ["--", url], capture_output=True, timeout=1800, check=False)
            except (OSError, subprocess.TimeoutExpired):
                return None
            if getattr(res, "returncode", 1) != 0:
                return None
            files = sorted(Path(tmp).glob("audio.*"))
            if files:
                break
        if not files:
            return None
        try:
            return transcribe(files[0]) or None
        except ImportError:
            return None
        except Exception as e:      # file hỏng, hết bộ nhớ, tải model lỗi: bỏ video này, không sập cả lô
            log.warning("ASR lỗi cho %s: %s", url, e)
            return None
