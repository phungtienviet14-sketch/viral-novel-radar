"""TikTok: không có API đọc/trả lời bình luận video người khác. Radar chỉ in bảng để bạn dán tay."""
from ..store import Draft


def manual_sheet(drafts: list[Draft], urls: dict[str, str]) -> str:
    rows = []
    for d in drafts:
        rows.append(f"Video: {urls.get(d.video_key, d.video_key)}\nTrả lời bình luận #{d.target_id}:\n{d.text}\n")
    return "\n---\n".join(rows)
