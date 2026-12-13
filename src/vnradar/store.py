"""SQLite lưu bền: videos, ideas, matches, drafts, rate_log, account_state.
Hạn mức theo ngày tính từ bảng rate_log (không từ RAM) nên khởi động lại không làm mất đếm."""
from __future__ import annotations
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable
from .models import NovelIdea, SourceMatch, Stage, TranslationCheck, Unmatched, Video

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos(key TEXT PRIMARY KEY, stage TEXT NOT NULL, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS videos_stage ON videos(stage);
CREATE TABLE IF NOT EXISTS ideas(key TEXT PRIMARY KEY, video_key TEXT NOT NULL, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ideas_video ON ideas(video_key);
CREATE TABLE IF NOT EXISTS matches(idea_key TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS unmatched(idea_key TEXT PRIMARY KEY, status TEXT NOT NULL, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS unmatched_status ON unmatched(status);
CREATE TABLE IF NOT EXISTS aliases(title_key TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS translations(novel_key TEXT PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS drafts(
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, video_key TEXT NOT NULL,
  target_id TEXT NOT NULL DEFAULT '', text TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
  created_at TEXT NOT NULL, decided_at TEXT, UNIQUE(kind, video_key, target_id));
CREATE TABLE IF NOT EXISTS rate_log(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, units INTEGER NOT NULL, at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS rate_log_kind_at ON rate_log(kind, at);
CREATE TABLE IF NOT EXISTS account_state(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS exported(video_key TEXT PRIMARY KEY, sig TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS genres(video_key TEXT PRIMARY KEY, genre TEXT NOT NULL, channel_id TEXT NOT NULL, at TEXT NOT NULL);
"""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Draft:
    id: int
    kind: str            # comment | reply
    video_key: str
    target_id: str       # id bình luận được trả lời ('' với bình luận gốc)
    text: str
    status: str          # pending | approved | rejected | posted | dry_run | failed


class Store:
    def __init__(self, path: str = ":memory:"):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    # ---- videos ----
    def upsert(self, v: Video) -> bool:
        """Trả True nếu là video mới (video đã có thì giữ nguyên, không ghi đè tiến độ)."""
        cur = self.db.execute("INSERT OR IGNORE INTO videos VALUES(?,?,?)", (v.key, v.stage.value, v.model_dump_json()))
        self.db.commit()
        return cur.rowcount == 1

    def save(self, v: Video) -> None:
        self.db.execute("UPDATE videos SET stage=?, data=? WHERE key=?", (v.stage.value, v.model_dump_json(), v.key))
        self.db.commit()

    def get(self, key: str) -> Video | None:
        r = self.db.execute("SELECT data FROM videos WHERE key=?", (key,)).fetchone()
        return Video(**json.loads(r["data"])) if r else None

    def by_stage(self, stage: Stage) -> list[Video]:
        rows = self.db.execute("SELECT data FROM videos WHERE stage=? ORDER BY key", (stage.value,)).fetchall()
        return [Video(**json.loads(r["data"])) for r in rows]

    def purge_transcripts(self, older_than_days: int = 7, now: datetime | None = None) -> int:
        """Xóa transcript của người khác sau N ngày; chỉ giữ URL, số liệu và NovelIdea."""
        cutoff = (now or utcnow()) - timedelta(days=older_than_days)
        n = 0
        for r in self.db.execute("SELECT data FROM videos").fetchall():
            v = Video(**json.loads(r["data"]))
            if v.transcript and (v.transcript_at is None or v.transcript_at <= cutoff):
                v.transcript = ""
                self.save(v)
                n += 1
        return n

    # ---- thể loại video: nhớ để không trả tiền phân loại lại, và để biết kênh nào đăng truyện chữ ----
    def genre_of(self, video_key: str) -> str | None:
        r = self.db.execute("SELECT genre FROM genres WHERE video_key=?", (video_key,)).fetchone()
        return r["genre"] if r else None

    def save_genre(self, video_key: str, genre: str, channel_id: str = "", now: datetime | None = None) -> None:
        self.db.execute("INSERT OR REPLACE INTO genres VALUES(?,?,?,?)",
                        (video_key, genre, channel_id, (now or utcnow()).isoformat()))
        self.db.commit()

    def channels_of_genre(self, genre: str, min_videos: int = 2, min_share: float = 0.5, limit: int = 40) -> list[str]:
        """Kênh có ít nhất `min_videos` video thuộc thể loại và từ `min_share` số video đã phân loại trở lên."""
        rows = self.db.execute(
            "SELECT channel_id, SUM(genre=?) AS n FROM genres WHERE channel_id != '' GROUP BY channel_id "
            "HAVING n >= ? AND n * 1.0 / COUNT(*) >= ? ORDER BY n DESC, channel_id LIMIT ?",
            (genre, min_videos, min_share, limit)).fetchall()
        return [r["channel_id"] for r in rows]

    # ---- ideas / matches ----
    def replace_ideas(self, video_key: str, ideas: Iterable[NovelIdea]) -> None:
        self.db.execute("DELETE FROM ideas WHERE video_key=?", (video_key,))
        self.db.executemany("INSERT INTO ideas VALUES(?,?,?)",
                            [(i.key, video_key, i.model_dump_json()) for i in ideas])
        self.db.commit()

    def ideas_of(self, video_key: str) -> list[NovelIdea]:
        rows = self.db.execute("SELECT data FROM ideas WHERE video_key=? ORDER BY key", (video_key,)).fetchall()
        return [NovelIdea(**json.loads(r["data"])) for r in rows]

    def save_match(self, m: SourceMatch) -> None:
        self.db.execute("INSERT OR REPLACE INTO matches VALUES(?,?)", (m.idea_key, m.model_dump_json()))
        self.db.commit()

    def match_of(self, idea_key: str) -> SourceMatch | None:
        r = self.db.execute("SELECT data FROM matches WHERE idea_key=?", (idea_key,)).fetchone()
        return SourceMatch(**json.loads(r["data"])) if r else None

    # ---- hàng chờ duyệt: ý tưởng chưa tìm được truyện gốc ----
    def save_unmatched(self, u: Unmatched) -> None:
        self.db.execute("INSERT OR REPLACE INTO unmatched VALUES(?,?,?)", (u.idea_key, u.status, u.model_dump_json()))
        self.db.commit()

    def unmatched_of(self, idea_key: str) -> Unmatched | None:
        r = self.db.execute("SELECT data FROM unmatched WHERE idea_key=?", (idea_key,)).fetchone()
        return Unmatched(**json.loads(r["data"])) if r else None

    def unmatched(self, status: str = "open") -> list[Unmatched]:
        rows = self.db.execute("SELECT data FROM unmatched WHERE status=? ORDER BY idea_key", (status,)).fetchall()
        return [Unmatched(**json.loads(r["data"])) for r in rows]

    def clear_auto_results(self, video_key: str) -> None:
        """Xóa khớp tự động và hàng chờ của một video để giải lại; khớp do người nhập (manual, alias) giữ nguyên."""
        like = video_key.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "#%"
        for r in self.db.execute("SELECT idea_key, data FROM matches WHERE idea_key LIKE ? ESCAPE '\\'", (like,)).fetchall():
            if json.loads(r["data"]).get("method") not in ("manual", "alias"):
                self.db.execute("DELETE FROM matches WHERE idea_key=?", (r["idea_key"],))
        self.db.execute("DELETE FROM unmatched WHERE idea_key LIKE ? ESCAPE '\\' AND status != 'dismissed'", (like,))
        self.db.commit()

    # ---- đã xuất cho web: dấu vân từng dòng, để lần sau chỉ xuất video có kết quả đổi ----
    def exported_sig(self, video_key: str) -> str | None:
        r = self.db.execute("SELECT sig FROM exported WHERE video_key=?", (video_key,)).fetchone()
        return r["sig"] if r else None

    def mark_exported(self, sigs: dict[str, str], now: datetime | None = None) -> None:
        at = (now or utcnow()).isoformat()
        self.db.executemany("INSERT OR REPLACE INTO exported VALUES(?,?,?)", [(k, s, at) for k, s in sigs.items()])
        self.db.commit()

    # ---- bí danh: cặp (tên Việt -> truyện) do NGƯỜI xác nhận; lần sau tra thẳng, không tốn LLM ----
    def save_alias(self, title_key: str, m: SourceMatch) -> None:
        self.db.execute("INSERT OR REPLACE INTO aliases VALUES(?,?)", (title_key, m.model_dump_json()))
        self.db.commit()

    def alias_of(self, title_key: str) -> SourceMatch | None:
        r = self.db.execute("SELECT data FROM aliases WHERE title_key=?", (title_key,)).fetchone()
        return SourceMatch(**json.loads(r["data"])) if r else None

    # ---- bản dịch tiếng Việt đã có trên trang khác ----
    def save_translation(self, c: TranslationCheck) -> None:
        self.db.execute("INSERT OR REPLACE INTO translations VALUES(?,?)", (c.novel_key, c.model_dump_json()))
        self.db.commit()

    def translations(self) -> list[TranslationCheck]:
        rows = self.db.execute("SELECT data FROM translations ORDER BY novel_key").fetchall()
        return [TranslationCheck(**json.loads(r["data"])) for r in rows]

    def translation_of(self, title_zh: str = "", title_vi: str | None = None) -> TranslationCheck | None:
        """Theo tên Trung trước; không có thì theo tên Việt (bỏ dấu, không phân biệt hoa thường)."""
        if title_zh:
            r = self.db.execute("SELECT data FROM translations WHERE novel_key=?", (title_zh.strip(),)).fetchone()
            if r:
                return TranslationCheck(**json.loads(r["data"]))
        key = " ".join((title_vi or "").casefold().split())
        if not key:
            return None
        return next((c for c in self.translations() if " ".join(c.title_vi.casefold().split()) == key
                     and (not title_zh or not c.title_zh)), None)

    # ---- drafts ----
    def add_draft(self, kind: str, video_key: str, text: str, target_id: str = "", now: datetime | None = None) -> int | None:
        """Trả id; None nếu bản nháp cùng (kind, video, target) đã tồn tại."""
        cur = self.db.execute(
            "INSERT OR IGNORE INTO drafts(kind, video_key, target_id, text, created_at) VALUES(?,?,?,?,?)",
            (kind, video_key, target_id, text, (now or utcnow()).isoformat()))
        self.db.commit()
        return cur.lastrowid if cur.rowcount == 1 else None

    def get_draft(self, draft_id: int) -> Draft | None:
        r = self.db.execute("SELECT * FROM drafts WHERE id=?", (draft_id,)).fetchone()
        return Draft(r["id"], r["kind"], r["video_key"], r["target_id"], r["text"], r["status"]) if r else None

    def drafts(self, status: str) -> list[Draft]:
        rows = self.db.execute("SELECT * FROM drafts WHERE status=? ORDER BY id", (status,)).fetchall()
        return [Draft(r["id"], r["kind"], r["video_key"], r["target_id"], r["text"], r["status"]) for r in rows]

    def update_draft_text(self, draft_id: int, text: str) -> bool:
        """Sửa nội dung bản nháp; chỉ khi còn 'pending' (đã duyệt/đăng rồi thì không đổi chữ sau lưng người duyệt)."""
        cur = self.db.execute("UPDATE drafts SET text=? WHERE id=? AND status='pending'", (text, draft_id))
        self.db.commit()
        return cur.rowcount == 1

    def set_draft_status(self, draft_id: int, status: str, now: datetime | None = None) -> None:
        self.db.execute("UPDATE drafts SET status=?, decided_at=? WHERE id=?", (status, (now or utcnow()).isoformat(), draft_id))
        self.db.commit()

    def has_live_draft(self, video_key: str, kinds: tuple[str, ...]) -> bool:
        """Video đã có bản nháp/bài đăng còn hiệu lực (chưa bị bỏ)?"""
        q = ",".join("?" * len(kinds))
        r = self.db.execute(f"SELECT 1 FROM drafts WHERE video_key=? AND kind IN ({q}) "
                            "AND status NOT IN ('rejected','failed') LIMIT 1", (video_key, *kinds)).fetchone()
        return r is not None

    # ---- rate_log: hạn mức theo ngày UTC ----
    @staticmethod
    def _day_start(now: datetime) -> str:
        return now.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()

    def used_today(self, kinds: tuple[str, ...], now: datetime | None = None) -> int:
        q = ",".join("?" * len(kinds))
        r = self.db.execute(f"SELECT COALESCE(SUM(units),0) FROM rate_log WHERE kind IN ({q}) AND at>=?",
                            (*kinds, self._day_start(now or utcnow()))).fetchone()
        return int(r[0])

    def record(self, kind: str, units: int = 1, now: datetime | None = None) -> None:
        self.db.execute("INSERT INTO rate_log(kind, units, at) VALUES(?,?,?)", (kind, units, (now or utcnow()).isoformat()))
        self.db.commit()

    # ---- account_state: công tắc dừng khẩn cấp ----
    def get_flag(self, key: str, default: str = "") -> str:
        r = self.db.execute("SELECT value FROM account_state WHERE key=?", (key,)).fetchone()
        return r["value"] if r else default

    def set_flag(self, key: str, value: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO account_state VALUES(?,?)", (key, value))
        self.db.commit()

    @property
    def stopped(self) -> bool:
        return self.get_flag("stopped") == "1"

    def stop(self, reason: str) -> None:
        self.set_flag("stopped", "1")
        self.set_flag("stop_reason", reason)

    def resume(self) -> None:
        self.set_flag("stopped", "0")
        self.set_flag("stop_reason", "")
