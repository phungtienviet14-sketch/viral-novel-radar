"""Kho số liệu CŨ cho trang quản lý (mặc định `history.db` cạnh `vnr.db`): các lần chạy thử, thử nghiệm E1-E5,
file đề xuất và video bị loại lúc quét.

Cố ý tách khỏi `vnr.db`: các lệnh `extract`/`ideas`/`handoff` KHÔNG đọc kho này, nên nhập dữ liệu cũ không làm radar
tải lại video, gọi DeepSeek hay ghi lại đề xuất cũ. Nhập chỉ đọc file nguồn, không gọi mạng, và KHÔNG giữ transcript
của người khác."""
from __future__ import annotations
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from .models import Video

SCHEMA = "CREATE TABLE IF NOT EXISTS items(section TEXT NOT NULL, key TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(section, key));"
EXPERIMENTS = ("e2_channels", "e3_sites", "e4_fanqie", "e5_compare")
DESCRIPTION_MAX = 2000                  # đủ để bộ lọc đọc lại; không cần giữ cả mô tả dài


def history_path(db: str) -> str:
    """Đường dẫn kho số liệu cũ đi cùng một `vnr.db`."""
    return ":memory:" if db == ":memory:" else str(Path(db).with_name("history.db"))


class History:
    def __init__(self, path: str | Path):
        path = str(path)
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    def get(self, section: str, key: str) -> dict | None:
        r = self.db.execute("SELECT data FROM items WHERE section=? AND key=?", (section, key)).fetchone()
        return json.loads(r[0]) if r else None

    def put(self, section: str, key: str, data: dict) -> None:
        self.db.execute("INSERT OR REPLACE INTO items VALUES(?,?,?)", (section, key, json.dumps(data, ensure_ascii=False)))

    def section(self, section: str) -> dict[str, dict]:
        rows = self.db.execute("SELECT key, data FROM items WHERE section=? ORDER BY key", (section,))
        return {k: json.loads(d) for k, d in rows}

    def commit(self) -> None:
        self.db.commit()

    # ------------------------------------------------------------------ video
    def merge_video(self, key: str, new: dict) -> None:
        """Gộp một lần quan sát video. Số liệu lấy theo lần quan sát mới nhất; ý tưởng/khớp lấy theo lần xử lý mới
        nhất; trường trống không bao giờ xóa trường đã có."""
        old = self.get("video", key) or {"runs": []}
        seen_at = str(new.get("observed_at", ""))
        newer = seen_at >= str(old.get("observed_at", ""))
        out = dict(old)
        for k, v in new.items():
            if k in ("runs", "ideas", "matches", "queue", "ideas_at"):
                continue
            if v not in (None, "", [], {}) and (newer or out.get(k) in (None, "", [], {}, 0)):
                out[k] = v
        out["runs"] = sorted(set(old.get("runs", [])) | set(new.get("runs", [])))
        if new.get("ideas") and str(new.get("ideas_at", "")) >= str(old.get("ideas_at", "")):
            for k in ("ideas", "matches", "queue", "ideas_at"):
                out[k] = new.get(k)
        self.put("video", key, out)

    def merge_translation(self, key: str, new: dict) -> None:
        """Kết quả tra bản dịch: bản tra sau đè bản trước; "bạn đã có file" không bị kết quả tra đè mất."""
        old = self.get("translation", key)
        if old and new.get("status") != "owned":
            if old.get("status") == "owned" or str(new.get("checked_at") or "") < str(old.get("checked_at") or ""):
                return
        self.put("translation", key, new)

    def add_skipped(self, pairs: Iterable[tuple[str, Video]], now: datetime | None = None, run: str = "quét") -> int:
        """Ghi video bị bộ lọc bỏ lúc quét (trước đây chỉ in ra màn hình rồi mất)."""
        at = (now or datetime.now(timezone.utc)).isoformat()
        n = 0
        for reason, v in pairs:
            self.merge_video(v.key, {**_video_record(v.model_dump(mode="json")), "skip_reason": reason,
                                     "observed_at": at, "runs": [run]})
            n += 1
        self.commit()
        return n


def _video_record(d: dict) -> dict:
    """Chỉ giữ số liệu công khai của video. `transcript` bị bỏ có chủ ý."""
    keep = ("platform", "video_id", "url", "title", "channel", "views", "likes", "published_at", "duration", "tags", "stage")
    out = {k: d[k] for k in keep if d.get(k) not in (None, "", [])}
    if d.get("description"):
        out["description"] = str(d["description"])[:DESCRIPTION_MAX]
    return out


def _iso_mtime(p: Path) -> str:
    return datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat()


# ---------------------------------------------------------------------- nhập từ một vnr.db khác
def _read_db(p: Path) -> dict | None:
    """Đọc (chỉ đọc) một SQLite của radar. None nếu không phải."""
    try:
        with closing(sqlite3.connect(p.resolve().as_uri() + "?mode=ro", uri=True)) as c:
            tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"videos", "ideas"} <= tables:
                return None

            def rows(table: str, cols: str) -> list:
                return c.execute(f"SELECT {cols} FROM {table}").fetchall() if table in tables else []

            return {"videos": rows("videos", "key, data"), "ideas": rows("ideas", "video_key, data"),
                    "matches": rows("matches", "idea_key, data"), "unmatched": rows("unmatched", "idea_key, data"),
                    "rate": rows("rate_log", "kind, units, at"), "translations": rows("translations", "novel_key, data")}
    except (sqlite3.Error, OSError):
        return None


def import_db(h: History, p: Path, run: str) -> int | None:
    data = _read_db(p)
    if data is None:
        return None
    # Lúc quét = lần dùng quota YouTube đầu tiên trong DB (bản chép của DB vẫn giữ đúng mốc này).
    scanned = min((at for kind, _, at in data["rate"] if kind == "youtube_quota"), default=_iso_mtime(p))
    done = _iso_mtime(p)
    ideas: dict[str, list[dict]] = {}
    for video_key, d in data["ideas"]:
        ideas.setdefault(video_key, []).append(json.loads(d))
    matches = {k: json.loads(d) for k, d in data["matches"]}
    queue = {k: json.loads(d) for k, d in data["unmatched"]}
    for key, d in data["videos"]:
        rec = {**_video_record(json.loads(d)), "observed_at": scanned, "runs": [run]}
        if key in ideas:
            keys = {f"{key}#{i.get('idx', 0)}" for i in ideas[key]}
            rec |= {"ideas": sorted(ideas[key], key=lambda i: i.get("idx", 0)), "ideas_at": done,
                    "matches": {k: v for k, v in matches.items() if k in keys},
                    "queue": {k: v for k, v in queue.items() if k in keys}}
        h.merge_video(key, rec)
    for key, d in data["translations"]:
        h.merge_translation(key, json.loads(d))
    for kind, units, at in data["rate"]:
        if kind in ("youtube_quota", "llm_calls"):            # khóa theo (loại, lúc, số): DB chép không bị đếm hai lần
            h.put("usage", f"{kind}|{at}|{units}", {"kind": kind, "units": units, "at": at})
    return len(data["videos"])


# ---------------------------------------------------------------------- nhập file thử nghiệm và đề xuất
def _yt_record(video_id: str, **extra) -> dict:
    return {"platform": "youtube", "video_id": video_id, "url": f"https://www.youtube.com/watch?v={video_id}", **extra}


def _import_e1_names(h: History, data: dict) -> int:
    places = (("desc", "mô tả"), ("comment", "bình luận"), ("answers", "trả lời"))
    for vid, x in data["videos"].items():
        names = [{"name": n["name"], "where": label} for field, label in places for n in x.get(field, []) if n.get("name")]
        h.merge_video(f"youtube:{vid}", _yt_record(vid, title=x.get("title", ""), channel=x.get("channel", ""),
                                                   label=x.get("kind", ""), names=names, runs=["E1"]))
    return len(data["videos"])


def _import_e1_raw(h: History, data: dict, at: str) -> int:
    fetched = data.get("fetched_at", at)
    for vid, x in data["videos"].items():
        h.merge_video(f"youtube:{vid}", _yt_record(
            vid, title=x.get("title", ""), channel=x.get("channel", ""), published_at=x.get("published_at"),
            observed_at=fetched, description=str(x.get("description", ""))[:DESCRIPTION_MAX], runs=["E1"]))
    return len(data["videos"])


def _import_search_list(h: History, data, run: str, at: str) -> int | None:
    """Danh sách kết quả tìm kiếm thô: [{url, title, channel, views, vph, query, ...}]."""
    if not (isinstance(data, list) and data and isinstance(data[0], dict) and {"url", "views"} <= data[0].keys()):
        return None
    n = 0
    for x in data:
        url = str(x["url"])
        vid = url.split("v=", 1)[1].split("&")[0] if "v=" in url else url.rstrip("/").rsplit("/", 1)[-1]
        if not vid:
            continue
        h.merge_video(f"youtube:{vid}", {
            **_yt_record(vid), "url": url, "title": x.get("title", ""), "channel": x.get("channel", ""),
            "views": x.get("views", 0), "vph_reported": x.get("vph"), "query": x.get("query", ""),
            "description": str(x.get("description", ""))[:DESCRIPTION_MAX], "tags": x.get("tags", []),
            "observed_at": at, "runs": [run]})
        n += 1
    return n


def _import_experiment(h: History, data: dict, stem: str, run: str, at: str) -> int:
    h.put("experiment", run, {"name": stem, "run": run, "at": at, "data": data})
    if stem == "e3_sites":
        for r in data.get("rows", []):
            vid = r.get("video")
            if not vid:
                continue
            old = h.get("video", f"youtube:{vid}") or {}
            found = {t["name"]: t for t in old.get("translations", [])}
            found[r.get("name", "")] = {k: r.get(k, "") for k in ("name", "found", "site", "url", "title", "author")}
            h.merge_video(f"youtube:{vid}", _yt_record(vid, translations=list(found.values()), runs=["E3"]))
    if stem == "e5_compare":
        for r in data.get("rows", []):
            vid = r.get("video_id")
            if vid and r.get("gold"):
                h.merge_video(f"youtube:{vid}", _yt_record(vid, gold=r["gold"], gold_sure=r.get("sure", ""), runs=["E5"]))
    return len(data.get("rows", data.get("top30", [])))


def _import_json(h: History, p: Path, run: str) -> int | None:
    stem = p.stem
    # *_transcripts / *_state chứa lời của người khác: không nhập (và không nằm trong danh sách nhận).
    if not (stem in ("e1_names", "e1_raw", "videos", *EXPERIMENTS) or "_llm" in stem):
        return None
    data = json.loads(p.read_text(encoding="utf-8"))
    at = _iso_mtime(p)
    if stem == "e1_names":
        return _import_e1_names(h, data)
    if stem == "e1_raw":
        return _import_e1_raw(h, data, at)
    if stem == "videos":
        return _import_search_list(h, data, run, at)
    if "_llm" in stem:
        if not isinstance(data, dict) or "calls" not in data:
            return None
        h.put("cost", run, {"run": run, "at": at, "calls": data.get("calls", 0), "tokens_in": data.get("in", 0),
                            "tokens_out": data.get("out", 0), "usd": data.get("usd_peak", 0)})
        return 1
    return _import_experiment(h, data, stem, run, at)


def _import_proposals(h: History, p: Path, run: str) -> int:
    n = 0
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        url = r["source_url"]
        old = h.get("proposal", url) or {"runs": []}
        h.put("proposal", url, {**old, **{k: v for k, v in r.items() if v not in (None, "")},
                                "runs": sorted(set(old["runs"]) | {run})})
        n += 1
    return n


def _run_name(p: Path, root: Path) -> str:
    rel = p.relative_to(root) if root.is_dir() else Path(p.name)
    return rel.with_suffix("").as_posix()


def import_paths(h: History, paths: Iterable[Path], skip: Iterable[Path] = ()) -> list[tuple[str, int]]:
    """Nhập mọi thứ nhận ra được trong các file/thư mục. File cũ trước, file mới sau, nên bản mới thắng.
    `skip` là các DB đang chạy (không chép chính nó vào kho cũ). Trả [(tên đợt, số mục)]."""
    skipped = {Path(s).resolve() for s in skip}
    files: list[tuple[Path, Path]] = []
    for root in map(Path, paths):
        if not root.exists():
            raise FileNotFoundError(str(root))
        found = [root] if root.is_file() else [f for f in root.rglob("*") if f.suffix in (".db", ".json", ".jsonl")]
        files += [(f, root) for f in found if f.is_file() and f.resolve() not in skipped]
    done: list[tuple[str, int]] = []
    for f, root in sorted(files, key=lambda x: (x[0].stat().st_mtime, str(x[0]))):
        run = _run_name(f, root)
        try:
            if f.suffix == ".db":
                n = import_db(h, f, run)
            elif f.suffix == ".json":
                n = _import_json(h, f, run)
            else:
                n = _import_proposals(h, f, run) if "proposals" in f.name else None
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            h.db.rollback()
            continue                                             # file hỏng hay khác dạng: bỏ qua, không nhập nửa vời
        if n is not None:
            h.commit()
            done.append((run, n))
    return done
