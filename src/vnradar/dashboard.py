"""Gộp số liệu cho trang quản lý: `vnr.db` (đang chạy) + kho số liệu cũ (`history.py`) + thư mục đề xuất.
Chỉ ĐỌC và tính toán: không ghi gì, không gọi mạng."""
from __future__ import annotations
import json
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .discover.filter import skip_reason
from .discover.genre import NOVEL
from .history import History
from .models import SHORT_MAX_SECONDS, Stage, Video
from .source.hanviet import title_key
from .store import Store

KINDS = {"short": "Shorts", "long": "Video dài", "unknown": "Chưa rõ"}
E1_LABELS = {"phim": "phim", "hoathinh": "hoạt hình", "khac": "không phải truyện"}
STATUS = {"matched": "đã khớp truyện gốc", "waiting": "có ý tưởng, chưa khớp", "pending": "chưa rút ý tưởng",
          "excluded": "bị loại"}
LINK_STATUS = {"found": "Có link bản dịch", "owned": "Bạn đã có file", "not_found": "Chưa thấy bản dịch",
               "unchecked": "Không tra được", "none": "Chưa tra"}       # thứ tự này cũng là thứ tự xếp


@dataclass
class Idea:
    key: str
    title_vi: str
    title_zh_guess: str
    author_vi: str
    genre: str
    premise: str
    confidence: float
    match: dict | None
    queue: dict | None

    @property
    def name(self) -> str:
        return self.title_vi or self.title_zh_guess


@dataclass
class VideoRow:
    key: str
    platform: str
    kind: str                       # short | long | unknown
    url: str
    title: str
    channel: str
    views: int
    published_at: datetime | None
    observed_at: datetime | None
    vph: float
    stage: str
    live: bool                      # còn trong vnr.db (đang chạy) hay chỉ từ đợt cũ
    runs: list[str]
    ideas: list[Idea]
    excluded: str = ""
    excluded_by: str = ""
    names: list[dict] = field(default_factory=list)         # tên lộ trong mô tả/bình luận (E1)
    translations: list[dict] = field(default_factory=list)  # bản dịch Việt tìm được (E3)
    gold: str = ""                                          # tên Trung đã kiểm tay (E5)
    rank: int = 0                   # hạng view/giờ trong cùng loại (short/long/chưa rõ)
    vn: list[dict] = field(default_factory=list)            # bản dịch của truyện trong video: {name, url, site} | {name, owned}

    @property
    def status(self) -> str:
        if self.excluded:
            return "excluded"
        if any(i.match for i in self.ideas):
            return "matched"
        return "waiting" if self.ideas else "pending"


@dataclass
class Novel:
    title_vi: str = ""
    title_zh: str = ""
    author: str = ""
    genre: str = ""
    status: str = "unmatched"       # matched | candidates | unmatched | dismissed | name_only
    url: str = ""
    site: str = ""
    score: float = 0.0
    method: str = ""
    reason: str = ""
    candidates: list[dict] = field(default_factory=list)
    videos: list[VideoRow] = field(default_factory=list)
    translations: list[dict] = field(default_factory=list)
    verdict: str = ""               # đúng | sai (so với đáp án kiểm tay), "" nếu chưa kiểm
    vn_status: str = "none"         # khóa của LINK_STATUS
    vn_links: list[dict] = field(default_factory=list)

    @property
    def views(self) -> int:
        return sum(v.views for v in self.videos)

    @property
    def vph(self) -> float:
        return max((v.vph for v in self.videos), default=0.0)


@dataclass
class LinkEntry:
    """Một truyện trên màn hình "Link bản dịch": link đọc + video viral nhắc tới nó. Chỉ link, không nội dung."""
    title_vi: str = ""
    title_zh: str = ""
    author: str = ""
    status: str = "none"            # khóa của LINK_STATUS
    links: list[dict] = field(default_factory=list)   # {site, url, title, chapters, state, confidence}
    videos: list[VideoRow] = field(default_factory=list)
    checked_at: datetime | None = None
    failed: dict = field(default_factory=dict)         # trang -> vì sao không tra được

    @property
    def good(self) -> list[dict]:
        """Link đáng tin (high/medium). Link "low" là trùng tên nhưng khác tác giả."""
        return [x for x in self.links if x.get("confidence") != "low"]

    @property
    def views(self) -> int:
        return sum(v.views for v in self.videos)

    @property
    def vph(self) -> float:
        return max((v.vph for v in self.videos), default=0.0)


@dataclass
class Data:
    videos: list[VideoRow]
    novels: list[Novel]
    proposals: list[dict]
    usage: dict[str, Counter]       # ngày UTC -> {loại: đơn vị}
    costs: list[dict]
    experiments: dict[str, dict]
    runs: list[dict]
    links: list[LinkEntry]


def fold(s: str) -> str:
    """Bỏ dấu + chữ thường để tìm kiếm ("tien nghich" khớp "Tiên Nghịch")."""
    s = unicodedata.normalize("NFD", str(s or "").casefold()).replace("đ", "d")
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def _when(value) -> datetime | None:
    if not value:
        return None
    try:
        d = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _kind(d: dict) -> str:
    duration = d.get("duration")
    if duration:
        return "short" if duration <= SHORT_MAX_SECONDS else "long"
    return "short" if "/shorts/" in str(d.get("url", "")) else "unknown"


def _ideas(video_key: str, ideas: list[dict], matches: dict, queue: dict) -> list[Idea]:
    out = []
    for i in ideas:
        key = f"{video_key}#{i.get('idx', 0)}"
        out.append(Idea(key=key, title_vi=i.get("title_vi") or "", title_zh_guess=i.get("title_zh_guess") or "",
                        author_vi=i.get("author_vi") or "", genre=i.get("genre") or "", premise=i.get("premise") or "",
                        confidence=float(i.get("confidence") or 0), match=matches.get(key), queue=queue.get(key)))
    return out


def _excluded(d: dict, ideas: list[Idea]) -> tuple[str, str]:
    """(lý do, ai loại). ("", "") nếu video được giữ."""
    if d.get("skip_reason"):
        return d["skip_reason"], "bộ lọc lúc quét"
    if any(i.match for i in ideas):
        return "", ""
    if (genre := d.get("genre")) and genre != NOVEL:
        return genre, "phân loại thể loại"
    probe = Video(platform=d.get("platform", ""), video_id=d.get("video_id", ""), url=d.get("url", ""),
                  title=d.get("title", ""), channel=d.get("channel", ""), description=d.get("description", ""),
                  tags=d.get("tags", []))
    if not d.get("genre") and (reason := skip_reason(probe)):
        return reason, "bộ lọc hiện tại"
    if reason := E1_LABELS.get(d.get("label", "")):
        return reason, "gắn nhãn khi thử E1"
    if ideas and all(i.queue and i.queue.get("status") == "dismissed" for i in ideas):
        return "người duyệt loại", "hàng chờ duyệt"
    if d.get("stage") == Stage.REJECTED.value and not ideas:
        return "không rút được tên truyện", "bước rút ý tưởng"
    return "", ""


def _row(key: str, d: dict, ideas: list[Idea], live: bool, now: datetime) -> VideoRow:
    published = _when(d.get("published_at"))
    observed = now if live else _when(d.get("observed_at"))
    views = int(d.get("views") or 0)
    if published and observed:
        vph = views / max((observed - published).total_seconds() / 3600, 1.0)
    else:
        vph = float(d.get("vph_reported") or 0)
    excluded, by = _excluded(d, ideas)
    return VideoRow(key=key, platform=d.get("platform") or key.split(":", 1)[0], kind=_kind(d), url=d.get("url", ""),
                    title=d.get("title", ""), channel=d.get("channel", ""), views=views, published_at=published,
                    observed_at=observed, vph=vph, stage=d.get("stage", ""), live=live, runs=d.get("runs", []),
                    ideas=ideas, excluded=excluded, excluded_by=by, names=d.get("names", []),
                    translations=d.get("translations", []), gold=d.get("gold", ""))


def videos(st: Store, hist: History, now: datetime) -> list[VideoRow]:
    """Mọi video đã biết, bản đang chạy đè lên bản cũ; xếp theo view/giờ, kèm hạng trong từng loại."""
    old = hist.section("video")
    rows: dict[str, VideoRow] = {}
    for stage in Stage:
        for v in st.by_stage(stage):
            past = old.get(v.key, {})
            now_data = v.model_dump(mode="json")
            d = {**past, **{k: x for k, x in now_data.items() if k != "transcript" and x not in (None, "", [])}}
            d.pop("skip_reason", None)          # video đang chạy đã qua bộ lọc (--keep-all hoặc bộ lọc đã đổi)
            live_ideas = st.ideas_of(v.key)
            if live_ideas:
                ideas = [x.model_dump() for x in live_ideas]
                matches = {i.key: m.model_dump() for i in live_ideas if (m := st.match_of(i.key))}
                queue = {i.key: u.model_dump() for i in live_ideas if (u := st.unmatched_of(i.key))}
            else:
                ideas, matches, queue = past.get("ideas", []), past.get("matches", {}), past.get("queue", {})
            d["runs"] = sorted(set(past.get("runs", [])) | {"đang chạy"})
            rows[v.key] = _row(v.key, d, _ideas(v.key, ideas, matches or {}, queue or {}), True, now)
    for key, d in old.items():
        if key not in rows:
            rows[key] = _row(key, d, _ideas(key, d.get("ideas", []), d.get("matches") or {}, d.get("queue") or {}), False, now)
    out = sorted(rows.values(), key=lambda r: (-r.vph, -r.views, r.key))
    seen: Counter = Counter()
    for r in out:
        seen[r.kind] += 1
        r.rank = seen[r.kind]
    return out


def proposals(hist: History, outbox: Path, rows: list[VideoRow]) -> list[dict]:
    """Đề xuất dịch radar đã ghi ra file (đợt cũ + thư mục outbox). Radar không biết web dịch đã nhận hay chưa."""
    out: dict[str, dict] = {}
    for url, p in hist.section("proposal").items():
        ev = p.get("evidence") or {}
        out[url] = {"source_url": url, "source_name": p.get("source_name", ""), "title_zh": p.get("title_zh", ""),
                    "title_vi": p.get("title_vi") or "", "author": p.get("author", ""), "score": ev.get("score"),
                    "method": ev.get("method", ""), "genre": ev.get("genre") or "", "videos": ev.get("videos", []),
                    "runs": p.get("runs", [])}
    if outbox.is_dir():
        for f in sorted(outbox.glob("*.json")):
            try:
                p = json.loads(f.read_text(encoding="utf-8"))
                url = p["source_url"]
            except (OSError, ValueError, KeyError, TypeError):
                continue
            idea = p.get("idea") or {}
            d = out.setdefault(url, {"source_url": url, "author": "", "videos": [], "runs": [], "title_vi": "", "genre": ""})
            video = p.get("idea_key", "").rsplit("#", 1)[0]
            d["videos"] = d["videos"] or [r.url for r in rows if r.key == video]
            d.update({"source_name": p.get("source_site", ""), "title_zh": p.get("title_zh", ""), "score": p.get("score"),
                      "method": p.get("method", ""), "title_vi": idea.get("title_vi") or d["title_vi"],
                      "genre": idea.get("genre") or d["genre"], "runs": sorted(set(d["runs"]) | {"outbox"})})
    gold = {r.url: r.gold for r in rows if r.gold}
    for d in out.values():
        checked = [gold[u] for u in d["videos"] if u in gold]
        d["verdict"] = ("đúng" if d["title_zh"] in checked else "sai") if checked else ""
    return sorted(out.values(), key=lambda d: d["title_zh"])


def _vi_key(title: str) -> str:
    return (title_key(title) or fold(title)) if title else ""


def novels(rows: list[VideoRow], authors: dict[str, str]) -> list[Novel]:
    """Gộp theo truyện: đã khớp thì theo tên Trung, chưa khớp thì theo tên Việt. Video bị loại không tính."""
    matched: dict[str, Novel] = {}
    by_vi: dict[str, str] = {}          # khóa tên Việt -> tên Trung đã khớp, để gộp lần chưa khớp vào cùng truyện
    kept = [r for r in rows if not r.excluded]
    for r in kept:
        for i in r.ideas:
            if i.match:
                zh = i.match.get("title_zh", "")
                matched.setdefault(zh, Novel(title_zh=zh, status="matched"))
                if i.title_vi:
                    by_vi[_vi_key(i.title_vi)] = zh
    rest: dict[str, Novel] = {}

    def add(n: Novel, r: VideoRow, title_vi: str, genre: str) -> None:
        n.title_vi = n.title_vi or title_vi
        n.genre = n.genre or genre
        if r not in n.videos:
            n.videos.append(r)
            n.translations += [t for t in r.translations if t.get("found") and t not in n.translations]

    for r in kept:
        for i in r.ideas:
            if not i.name:
                continue
            key = _vi_key(i.title_vi)
            zh = i.match.get("title_zh", "") if i.match else by_vi.get(key, "")
            if zh:
                n = matched[zh]
            else:
                n = rest.setdefault(key or i.name, Novel(title_zh="" if i.title_vi else i.title_zh_guess))
            add(n, r, i.title_vi, i.genre)
            if i.match:
                m = i.match
                n.url, n.site, n.method = m.get("source_url", ""), m.get("source_site", ""), m.get("method", "")
                n.score = float(m.get("score") or 0)
                n.author = n.author or authors.get(n.url, "") or i.author_vi
                if r.gold and n.verdict != "đúng":
                    n.verdict = "đúng" if m.get("title_zh") == r.gold else "sai"
            elif n.status != "matched":
                n.author = n.author or i.author_vi
                q = i.queue or {}
                if q.get("status") == "dismissed":
                    n.status, n.reason = "dismissed", q.get("note", "")
                elif q:
                    n.reason = q.get("reason", "")
                    if q.get("candidates"):
                        n.status, n.candidates = "candidates", q["candidates"][:5]
    named = {_vi_key(n.title_vi) for n in [*matched.values(), *rest.values()] if n.title_vi}
    for r in kept:                  # video chỉ có tên lộ trong mô tả/bình luận, chưa qua bước rút ý tưởng
        if r.ideas:
            continue
        for x in r.names:
            key = _vi_key(x["name"])
            if key in named and key not in rest:
                continue
            n = rest.setdefault(key, Novel(status="name_only", reason=f"tên lộ trong {x['where']}"))
            add(n, r, x["name"], "")
    return sorted([*matched.values(), *rest.values()], key=lambda n: (n.status != "matched", -n.vph, -n.views, n.title_vi))


def translation_checks(st: Store, hist: History) -> list[dict]:
    """Kết quả tra bản dịch đã lưu (đợt cũ + đang chạy, bản đang chạy đè lên trừ khi bản cũ là "bạn đã có file")."""
    out = dict(hist.section("translation"))
    for c in st.translations():
        if out.get(c.novel_key, {}).get("status") != "owned" or c.status == "owned":
            out[c.novel_key] = c.model_dump(mode="json")
    return list(out.values())


def _plain(title: str) -> str:
    return " ".join(str(title or "").casefold().split())


def _entry(c: dict) -> LinkEntry:
    return LinkEntry(title_vi=c.get("title_vi", ""), title_zh=c.get("title_zh", ""), author=c.get("author_vi", ""),
                     status=c.get("status", "unchecked"), links=[dict(x) for x in c.get("links", [])],
                     checked_at=_when(c.get("checked_at")), failed=c.get("sites_failed", {}))


def link_entries(found: list[Novel], checks: list[dict]) -> list[LinkEntry]:
    """Ghép truyện tìm được với kết quả tra bản dịch (theo tên Trung, không có thì tên Việt, như
    `Store.translation_of`), rồi ghi trạng thái link ngược lên truyện và video."""
    by_zh = {c["title_zh"]: c for c in checks if c.get("title_zh")}
    by_vi: dict[str, list[dict]] = {}
    for c in checks:
        by_vi.setdefault(_plain(c.get("title_vi")), []).append(c)

    def check_of(n: Novel) -> dict | None:
        if n.title_zh in by_zh:
            return by_zh[n.title_zh]
        if not n.title_vi:
            return None
        return next((c for c in by_vi.get(_plain(n.title_vi), []) if not n.title_zh or not c.get("title_zh")), None)

    entries: dict[str, LinkEntry] = {}
    used: list[tuple[Novel, str]] = []
    for i, n in enumerate(found):
        if n.status == "dismissed" or not (n.title_vi or n.title_zh):
            continue
        c = check_of(n)
        key = c["novel_key"] if c else f"novel:{i}"
        e = entries.get(key) or entries.setdefault(key, _entry(c) if c else LinkEntry())
        e.title_vi, e.title_zh, e.author = e.title_vi or n.title_vi, e.title_zh or n.title_zh, n.author or e.author
        e.videos += [v for v in n.videos if v not in e.videos]
        for t in n.translations:                      # link tìm được khi thử E3, chưa chấm độ tin cậy
            if t.get("url") not in {x.get("url") for x in e.links}:
                e.links.append({"site": t.get("site", ""), "url": t.get("url", ""), "title": t.get("title", ""),
                                "confidence": "medium"})
        used.append((n, key))
    for c in checks:
        entries.setdefault(c["novel_key"], _entry(c))
    for e in entries.values():
        if e.status == "owned":
            e.links = []                              # người dùng đọc file của mình, không gắn link người khác
        elif e.good:
            e.status = "found"
        elif e.status == "found":
            e.status = "not_found"
        e.videos.sort(key=lambda v: -v.vph)
    for n, key in used:
        n.vn_status, n.vn_links = entries[key].status, entries[key].links
    for e in entries.values():
        name = e.title_vi or e.title_zh
        refs = ([{"name": name, "owned": True}] if e.status == "owned"
                else [{"name": name, "url": x.get("url", ""), "site": x.get("site", ""), "score": x.get("score", 1.0)}
                      for x in e.good])
        for v in e.videos:
            v.vn += refs
    order = list(LINK_STATUS)
    return sorted(entries.values(), key=lambda e: (order.index(e.status) if e.status in order else len(order),
                                                   -e.vph, -e.views, e.title_vi))


def usage(st: Store, hist: History) -> dict[str, Counter]:
    """Đơn vị đã dùng theo ngày UTC; dòng trùng giữa DB đang chạy và kho cũ chỉ tính một lần."""
    seen = {(r["kind"], r["at"], r["units"]) for r in st.db.execute("SELECT kind, at, units FROM rate_log")}
    seen |= {(u["kind"], u["at"], u["units"]) for u in hist.section("usage").values()}
    out: dict[str, Counter] = {}
    for kind, at, units in seen:
        out.setdefault(at[:10], Counter())[kind] += units
    return out


def load(st: Store, hist: History, outbox: Path, now: datetime, authors: dict[str, str]) -> Data:
    rows = videos(st, hist, now)
    props = proposals(hist, outbox, rows)
    by_url = {**{p["source_url"]: p["author"] for p in props if p["author"]}, **authors}
    runs: dict[str, Counter] = {}
    for r in rows:
        for run in r.runs:
            c = runs.setdefault(run, Counter())
            c["videos"] += 1
            c["ideas"] += bool(r.ideas)
            c["matched"] += any(i.match for i in r.ideas)
    found = novels(rows, by_url)
    return Data(videos=rows, novels=found, links=link_entries(found, translation_checks(st, hist)),
                proposals=props, usage=usage(st, hist),
                costs=list(hist.section("cost").values()), experiments=hist.section("experiment"),
                runs=[{"run": k, **v} for k, v in sorted(runs.items())])
