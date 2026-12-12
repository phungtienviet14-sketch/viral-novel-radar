"""Luồng trả lời người hỏi tên truyện (bước 7): chỉ SOẠN NHÁP vào hàng duyệt, không đăng.
Đáp án là truyện gắn với video (đã biết từ bước ý tưởng), không suy từ nội dung bình luận."""
from __future__ import annotations
from dataclasses import dataclass
from ..comment.moderation import DraftQueue
from ..models import NovelIdea, Video
from .compose import compose_honest_reply, compose_reply
from .intent import asks_novel_name


@dataclass
class Comment:
    id: str
    text: str
    reply_count: int = 0


def plan_replies(queue: DraftQueue, video: Video, ideas: list[NovelIdea], novel_url: str | None,
                 comments: list[Comment], translated_chapters: int, min_chapters: int = 20,
                 honest_no_link: bool = False, min_confidence: float = 0.7) -> list[int]:
    """Trả danh sách id bản nháp mới. Bỏ qua: video nhiều truyện (câu hỏi mơ hồ), truyện chưa đủ chương dịch,
    video đã có trả lời còn hiệu lực, bình luận đã có người trả lời, công tắc dừng đang bật."""
    if queue.store.stopped or len(ideas) != 1:
        return []
    ready = bool(novel_url) and translated_chapters >= min_chapters
    if not ready:
        # Chưa có truyện/bản dịch: mặc định BỎ QUA (im lặng tốt hơn bịa). Bật honest_no_link để soạn nháp trung thực,
        # chỉ khi video nói rõ tên truyện (không phải tên Trung do LLM đoán) và độ tin cậy đủ cao.
        i = ideas[0]
        if not (honest_no_link and i.title_vi and i.confidence >= min_confidence):
            return []
        novel_url = None
    if queue.store.has_live_draft(video.key, ("reply",)):
        return []
    for c in comments:
        if c.reply_count == 0 and asks_novel_name(c.text):
            text = compose_reply(ideas[0], novel_url, c.id) if novel_url else compose_honest_reply(ideas[0])
            did = queue.propose("reply", video.key, text, target_id=c.id)
            return [did] if did else []          # tối đa 1 trả lời mỗi video
    return []
