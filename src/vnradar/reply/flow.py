"""Luồng trả lời người hỏi tên truyện (bước 7): chỉ SOẠN NHÁP vào hàng duyệt, không đăng.
Đáp án là truyện gắn với video (đã biết từ bước ý tưởng), không suy từ nội dung bình luận."""
from __future__ import annotations
from dataclasses import dataclass
from ..comment.moderation import DraftQueue
from ..models import NovelIdea, Video
from .compose import compose_reply
from .intent import asks_novel_name


@dataclass
class Comment:
    id: str
    text: str
    reply_count: int = 0


def plan_replies(queue: DraftQueue, video: Video, ideas: list[NovelIdea], novel_url: str | None,
                 comments: list[Comment], translated_chapters: int, min_chapters: int = 20) -> list[int]:
    """Trả danh sách id bản nháp mới. Bỏ qua: video nhiều truyện (câu hỏi mơ hồ), truyện chưa đủ chương dịch,
    video đã có trả lời còn hiệu lực, bình luận đã có người trả lời, công tắc dừng đang bật."""
    if queue.store.stopped or len(ideas) != 1 or not novel_url or translated_chapters < min_chapters:
        return []
    if queue.store.has_live_draft(video.key, ("reply",)):
        return []
    for c in comments:
        if c.reply_count == 0 and asks_novel_name(c.text):
            did = queue.propose("reply", video.key, compose_reply(ideas[0], novel_url, c.id), target_id=c.id)
            return [did] if did else []          # tối đa 1 trả lời mỗi video
    return []
