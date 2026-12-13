"""Luồng trả lời người hỏi tên truyện (bước 7): chỉ SOẠN NHÁP vào hàng duyệt, không đăng.
Đáp án là truyện gắn với video (đã biết từ bước ý tưởng), không suy từ nội dung bình luận."""
from __future__ import annotations
from dataclasses import dataclass
from ..comment.moderation import DraftQueue
from ..models import NovelIdea, TranslationCheck, Video
from .compose import compose_existing_reply, compose_honest_reply, compose_reply
from .intent import asks_novel_name


@dataclass
class Comment:
    id: str
    text: str
    reply_count: int = 0


def plan_replies(queue: DraftQueue, video: Video, ideas: list[NovelIdea], novel_url: str | None,
                 comments: list[Comment], translated_chapters: int, min_chapters: int = 20,
                 honest_no_link: bool = False, min_confidence: float = 0.7,
                 existing: TranslationCheck | None = None) -> list[int]:
    """Trả danh sách id bản nháp mới. Bỏ qua: video nhiều truyện (câu hỏi mơ hồ), truyện chưa đủ chương dịch,
    video đã có trả lời còn hiệu lực, bình luận đã có người trả lời, công tắc dừng đang bật.
    `existing`: kết quả tra bản dịch công khai; web của mình chưa đủ chương thì nháp dẫn tối đa 2 link tin cậy cao."""
    if queue.store.stopped or len(ideas) != 1:
        return []
    ready = bool(novel_url) and translated_chapters >= min_chapters
    elsewhere: list[str] = []
    if not ready:
        # Chưa có truyện/bản dịch: mặc định BỎ QUA (im lặng tốt hơn bịa). Có bản dịch công khai khớp chắc thì dẫn link;
        # không thì bật honest_no_link để soạn nháp trung thực. Cả hai chỉ khi video nói rõ tên truyện.
        i = ideas[0]
        if not (i.title_vi and i.confidence >= min_confidence):
            return []
        if existing is not None and existing.status == "found":
            elsewhere = [x.url for x in existing.links if x.confidence == "high"][:2]
        if not (elsewhere or honest_no_link):
            return []
        novel_url = None
    if queue.store.has_live_draft(video.key, ("reply",)):
        return []
    for c in comments:
        if c.reply_count == 0 and asks_novel_name(c.text):
            if novel_url:
                text = compose_reply(ideas[0], novel_url, c.id)
            else:
                text = compose_existing_reply(ideas[0], elsewhere) if elsewhere else compose_honest_reply(ideas[0])
            did = queue.propose("reply", video.key, text, target_id=c.id)
            return [did] if did else []          # tối đa 1 trả lời mỗi video
    return []
