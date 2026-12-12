"""SQLite store; mỗi video là một dòng JSON, đổi stage qua một hàm duy nhất."""
import json
import sqlite3
from .models import Stage, Video


class Store:
    def __init__(self, path: str = ":memory:"):
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS videos(key TEXT PRIMARY KEY, stage TEXT, data TEXT)")

    @staticmethod
    def key(v: Video) -> str:
        return f"{v.platform}:{v.video_id}"

    def upsert(self, v: Video) -> bool:
        """Trả True nếu là video mới."""
        k = self.key(v)
        new = self.db.execute("SELECT 1 FROM videos WHERE key=?", (k,)).fetchone() is None
        if new:
            self.db.execute("INSERT INTO videos VALUES(?,?,?)", (k, v.stage.value, v.model_dump_json()))
            self.db.commit()
        return new

    def save(self, v: Video) -> None:
        self.db.execute("UPDATE videos SET stage=?, data=? WHERE key=?", (v.stage.value, v.model_dump_json(), self.key(v)))
        self.db.commit()

    def by_stage(self, stage: Stage) -> list[Video]:
        rows = self.db.execute("SELECT data FROM videos WHERE stage=?", (stage.value,)).fetchall()
        return [Video(**json.loads(r[0])) for r in rows]
