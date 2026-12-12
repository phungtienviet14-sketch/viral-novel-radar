"""Hàng nháp bình luận/trả lời: MẶC ĐỊNH dry-run + duyệt tay + giới hạn ngày + công tắc dừng.
Mọi trạng thái nằm trong SQLite nên khởi động lại không làm mất bản nháp hay đếm hạn mức.
Không có đường nào đăng mà không qua `approve`."""
from __future__ import annotations
from datetime import datetime
from typing import Callable
from ..store import Draft, Store

POSTING_KINDS = ("comment", "reply")      # chung một hạn mức ngày


class DraftQueue:
    def __init__(self, store: Store, daily_limit: int = 5, dry_run: bool = True):
        self.store, self.daily_limit, self.dry_run = store, daily_limit, dry_run

    def propose(self, kind: str, video_key: str, text: str, target_id: str = "") -> int | None:
        if kind not in POSTING_KINDS:
            raise ValueError(f"kind phải là một trong {POSTING_KINDS}")
        return self.store.add_draft(kind, video_key, text.strip(), target_id)

    def approve(self, draft_id: int) -> bool:
        d = self.store.get_draft(draft_id)
        if d is None or d.status != "pending":
            return False
        self.store.set_draft_status(draft_id, "approved")
        return True

    def reject(self, draft_id: int) -> bool:
        d = self.store.get_draft(draft_id)
        if d is None or d.status in ("posted", "dry_run"):
            return False
        self.store.set_draft_status(draft_id, "rejected")
        return True

    def post_approved(self, poster: Callable[[Draft], None], now: datetime | None = None) -> list[int]:
        """Đăng các bản đã duyệt tới khi chạm hạn mức ngày. Lỗi khi đăng: đánh dấu failed và dừng cả lô."""
        done: list[int] = []
        if self.store.stopped:
            return done
        for d in self.store.drafts("approved"):
            if self.store.used_today(POSTING_KINDS, now) >= self.daily_limit:
                break
            if d.kind == "reply" and self._replied(d):
                self.store.set_draft_status(d.id, "rejected", now)      # tối đa 1 trả lời mỗi video
                continue
            if self.dry_run:
                self.store.set_draft_status(d.id, "dry_run", now)       # không đăng, không tốn hạn mức
                done.append(d.id)
                continue
            try:
                poster(d)
            except Exception:
                self.store.set_draft_status(d.id, "failed", now)
                break
            self.store.set_draft_status(d.id, "posted", now)
            self.store.record(d.kind, 1, now)
            done.append(d.id)
        return done

    def _replied(self, d: Draft) -> bool:
        r = self.store.db.execute("SELECT 1 FROM drafts WHERE video_key=? AND kind='reply' AND status='posted' AND id<>?",
                                  (d.video_key, d.id)).fetchone()
        return r is not None

    def report_removed(self, draft_id: int) -> None:
        """Bình luận bị xóa/ẩn hoặc kênh bị cảnh báo: bật công tắc dừng, không tự bật lại."""
        self.store.stop(f"bình luận {draft_id} bị gỡ hoặc bị cảnh báo")
