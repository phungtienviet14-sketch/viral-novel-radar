"""Phần dùng chung khi gọi yt-dlp: danh sách host được phép và lệnh nền."""
from __future__ import annotations
import shutil
import sys
from urllib.parse import urlparse

YOUTUBE_HOSTS = {"www.youtube.com", "youtube.com", "m.youtube.com", "youtu.be"}
TIKTOK_HOSTS = {"www.tiktok.com", "tiktok.com", "m.tiktok.com", "vt.tiktok.com", "vm.tiktok.com"}
VIDEO_HOSTS = YOUTUBE_HOSTS | TIKTOK_HOSTS


def allowed(url: str, hosts: set[str] = VIDEO_HOSTS) -> bool:
    """Chỉ URL https của host đã biết mới được đưa vào subprocess."""
    p = urlparse(url)
    return p.scheme == "https" and p.hostname in hosts


def base_cmd() -> list[str]:
    """yt-dlp trên PATH, không có thì bản trong chính venv này. YouTube cần một JS runtime: dùng node nếu không có deno."""
    cmd = ["yt-dlp"] if shutil.which("yt-dlp") else [sys.executable, "-m", "yt_dlp"]
    if not shutil.which("deno") and shutil.which("node"):
        cmd += ["--js-runtimes", "node"]
    return cmd
