"""Thư mục chờ đăng (bán tự động): mỗi video một thư mục có script + meta + video.mp4; bạn xem rồi tự kéo thả vào
YouTube Studio. Không đăng gì. Không làm gói đăng cho truyện chưa đủ chương dịch (chỉ làm được bản XEM THỬ)."""
from __future__ import annotations
import json
from pathlib import Path
from ..keys import stable_id
from ..models import NovelIdea
from .render import TTS, render_video
from .script import ScriptResult
from .similarity import ngram_overlap

MAX_OVERLAP = 0.10


def write_package(root: Path, idea: NovelIdea, script: ScriptResult, novel_url: str,
                  translated_chapters: int, min_chapters: int = 20, tts: TTS | None = None,
                  preview: bool = False) -> Path | None:
    if not preview and translated_chapters < min_chapters:
        return None
    d = root / stable_id(idea.key)
    d.mkdir(parents=True, exist_ok=True)
    (d / "script.txt").write_text(script.text, encoding="utf-8")
    (d / "video.mp4").unlink(missing_ok=True)          # không để video của kịch bản cũ nằm cạnh kịch bản mới
    title = idea.title_vi or idea.title_zh_guess or ""
    if tts is not None and not script.needs_review:
        render_video(script.text, tts, d / "video.mp4", title=title)
    status = "needs_review" if script.needs_review else ("preview" if preview else "pending_review")
    meta = {"idea_key": idea.key, "title": title,
            "description": "BẢN XEM THỬ, truyện chưa đủ chương dịch: đừng đăng." if preview else f"Đọc truyện tại: {novel_url}",
            "pinned_comment": "" if preview else novel_url, "overlap": round(script.overlap, 3),
            "has_video": (d / "video.mp4").exists(), "status": status}
    _save_meta(d, meta)
    return d


def rebuild_video(d: Path, tts: TTS, reference: str = "") -> Path:
    """Dựng lại video từ script.txt (sau khi người sửa kịch bản trên trang quản lý). Kiểm lại độ giống."""
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    text = (d / "script.txt").read_text(encoding="utf-8").strip()
    if reference:
        meta["overlap"] = round(ngram_overlap(text, reference), 3)
    if meta.get("overlap", 0) > MAX_OVERLAP and meta.get("status") != "approved":
        raise ValueError(f"độ giống {meta['overlap']} vượt {MAX_OVERLAP}: sửa kịch bản hoặc duyệt trên trang quản lý trước")
    out = render_video(text, tts, d / "video.mp4", title=meta.get("title", ""))
    meta["has_video"] = True
    meta.pop("video_stale", None)
    _save_meta(d, meta)
    return out


def _save_meta(d: Path, meta: dict) -> None:
    (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
