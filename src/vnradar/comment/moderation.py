"""Bình luận: MẶC ĐỊNH dry-run + duyệt tay + giới hạn tần suất.
Không có đường nào đăng trực tiếp mà không qua `approve`."""
from dataclasses import dataclass, field
from datetime import date
from typing import Callable


@dataclass
class CommentQueue:
    daily_limit: int = 5
    dry_run: bool = True
    pending: dict[str, str] = field(default_factory=dict)
    approved: set[str] = field(default_factory=set)
    posted_today: dict[date, int] = field(default_factory=dict)

    def propose(self, video_key: str, novel_url: str, note: str = "") -> str:
        text = (note + " " if note else "") + novel_url
        self.pending[video_key] = text.strip()
        return self.pending[video_key]

    def approve(self, video_key: str) -> None:
        if video_key in self.pending:
            self.approved.add(video_key)

    def post_approved(self, poster: Callable[[str, str], None], today: date | None = None) -> list[str]:
        today = today or date.today()
        done = []
        for key in sorted(self.approved):
            if self.posted_today.get(today, 0) >= self.daily_limit:
                break
            if not self.dry_run:
                poster(key, self.pending[key])
            self.posted_today[today] = self.posted_today.get(today, 0) + 1
            done.append(key)
        for k in done:
            self.approved.discard(k)
            self.pending.pop(k)
        return done
