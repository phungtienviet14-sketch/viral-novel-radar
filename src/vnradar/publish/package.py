"""Thư mục chờ đăng (bán tự động): mỗi video một thư mục có script + meta; bạn kéo thả vào YouTube Studio.
Dựng hình/giọng đọc (TTS + ffmpeg) là TODO. Không đăng truyện chưa đủ chương dịch."""
from __future__ import annotations
import json
from pathlib import Path
from ..keys import stable_id
from ..models import NovelIdea
from .render import TTS, render_video
from .script import ScriptResult


def write_package(root: Path, idea: NovelIdea, script: ScriptResult, novel_url: str,
                  translated_chapters: int, min_chapters: int = 20, tts: TTS | None = None) -> Path | None:
    if translated_chapters < min_chapters:
        return None
    d = root / stable_id(idea.key)
    d.mkdir(parents=True, exist_ok=True)
    (d / "script.txt").write_text(script.text, encoding="utf-8")
    if tts is not None and not script.needs_review:
        render_video(script.text, tts, d / "video.mp4")
    meta = {"idea_key": idea.key, "title": idea.title_vi or idea.title_zh_guess, "description": f"Đọc truyện tại: {novel_url}",
            "pinned_comment": novel_url, "overlap": round(script.overlap, 3), "has_video": (d / "video.mp4").exists(),
            "status": "needs_review" if script.needs_review else "pending_review"}
    (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return d
