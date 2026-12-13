"""Bước cuối để lấy chữ: video không phụ đề, không lời đọc (chỉ chữ trên hình). Tải bản hình cỡ vừa, lấy một khung
mỗi vài giây bằng ffmpeg, đọc bằng Tesseract tiếng Việt chạy local (0 đồng). Cần `tesseract` + `vie.traineddata`.
(RapidOCR đã thử và bỏ: model latin làm rơi dấu tiếng Việt.)"""
from __future__ import annotations
import logging
import shutil
import subprocess
import tempfile
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable, Optional

from .ytdlp import allowed, base_cmd

log = logging.getLogger(__name__)
MIN_OCR_WORDS = 15
MIN_CONFIDENCE = 60          # tesseract chấm từng chữ 0-100; hình vẽ bị đọc nhầm thành chữ thường dưới ngưỡng này


def available() -> bool:
    return shutil.which("tesseract") is not None and shutil.which("ffmpeg") is not None


def merge_lines(frames: list[str], similar: float = 0.8, window: int = 30) -> str:
    """Gộp chữ của nhiều khung: chữ đứng yên (tiêu đề, logo) lặp lại ở mọi khung chỉ giữ một lần;
    dòng rác (ít chữ cái) bị bỏ."""
    kept: list[str] = []
    for text in frames:
        for line in text.splitlines():
            line = " ".join(line.split())
            letters = sum(c.isalpha() for c in line)
            if letters < 4 or letters < len(line) * 0.6 or len(line.split()) < 2:
                continue
            low = line.lower()
            if any(SequenceMatcher(None, low, k.lower()).ratio() >= similar for k in kept[-window:]):
                continue
            kept.append(line)
    return " ".join(kept)


def confident_lines(tsv: str, min_conf: float = MIN_CONFIDENCE) -> str:
    """Đầu ra TSV của tesseract -> các dòng chữ, chỉ giữ chữ đọc đủ chắc."""
    lines: dict[tuple, list[str]] = {}
    for row in tsv.splitlines()[1:]:
        cols = row.split("\t")
        if len(cols) < 12 or cols[0] != "5" or not cols[11].strip():
            continue
        try:
            conf = float(cols[10])
        except ValueError:
            continue
        if conf >= min_conf:
            lines.setdefault(tuple(cols[1:5]), []).append(cols[11].strip())
    return "\n".join(" ".join(words) for words in lines.values())


def _tesseract(image: Path, runner: Callable = subprocess.run) -> str:
    r = runner(["tesseract", str(image), "stdout", "-l", "vie", "--psm", "11", "tsv"],
               capture_output=True, timeout=60, check=False)
    return confident_lines((r.stdout or b"").decode("utf-8", errors="replace"))


def ocr_extractor(url: str, runner: Callable = subprocess.run, recognize: Callable[[Path], str] | None = None,
                  max_minutes: int = 10, every_sec: float = 2.0) -> Optional[str]:
    """Chỉ đọc video ngắn (mặc định dưới 10 phút): video chữ trên hình thường ngắn, video dài thì quá tốn CPU."""
    if not allowed(url) or (recognize is None and not available()):
        return None
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        cmd = base_cmd() + ["--no-playlist", "--match-filter", f"duration<{max_minutes * 60}",
                            "-f", "bv*[height<=720]/b[height<=720]/b", "-o", str(d / "video.%(ext)s"), "--", url]
        try:
            res = runner(cmd, capture_output=True, timeout=900, check=False)
            files = sorted(d.glob("video.*"))
            if getattr(res, "returncode", 1) != 0 or not files:
                return None
            runner(["ffmpeg", "-v", "error", "-i", str(files[0]), "-vf", f"fps=1/{every_sec},scale=720:-2",
                    "-q:v", "3", str(d / "f%05d.jpg")], capture_output=True, timeout=900, check=True)
            read = recognize or _tesseract
            text = merge_lines([read(f) for f in sorted(d.glob("f*.jpg"))])
        except (OSError, subprocess.SubprocessError) as e:
            log.warning("OCR lỗi cho %s: %s", url, e)
            return None
    return text if len(text.split()) >= MIN_OCR_WORDS else None
