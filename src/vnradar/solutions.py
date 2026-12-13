"""Kết quả "video này là truyện nào" cho web tim-truyen (mục 12.3 của docs/TIM-TRUYEN-QUA-VIDEO.md bên web).

Một dòng JSON cho một video. `vnradar solve <url> --json` in một dòng cho video người đọc vừa dán (cầu nối trên PC
gọi lệnh này); `vnradar export-solutions` xuất mọi video đã giải trước thành JSONL để web nạp sẵn.

Ba mức (mục 5.4):
- solved: một truyện, điểm >= 0,9 và có ít nhất hai loại chứng cứ độc lập (tên truyện khớp, trùng tác giả, trùng tên
  nhân vật), hoặc người đã xác nhận (resolve / alias);
- candidates: 2 đến 5 truyện cho người đọc chọn (điểm 0,6 đến 0,9, hoặc video nhắc nhiều truyện);
- not_found / not_novel.
Tên Trung do LLM tự đoán (khớp kiểu "name") không bao giờ tự thành "solved".
"""
from __future__ import annotations
import hashlib
import json
import re
import subprocess
from datetime import datetime, timezone
from typing import Callable
from urllib.parse import parse_qs, urlparse

from .discover.base import views_per_hour
from .discover.filter import skip_reason
from .extract.transcript import Extractor, extract_text
from .extract.ytdlp import TIKTOK_HOSTS, base_cmd
from .ideas.extractor import description_hints, extract_ideas
from .models import NovelIdea, SourceMatch, Stage, TranslationCheck, Video
from .pipeline import match_video
from .source.finder import SourceIndex
from .source.hanviet import HanVietIndex, Row, title_key
from .store import Store, utcnow

SOLVED_MIN = 0.9
CANDIDATE_MIN = 0.6
CANDIDATE_CAP = 0.89          # "chưa chắc" không bao giờ báo độ tin như "chắc chắn"
MAX_CANDIDATES = 5
MAX_LINKS = 10
HUMAN_METHODS = {"manual": 1.0, "alias": 0.97}
_YT_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_TT_ID = re.compile(r"^\d{8,25}$")
_YT_HOSTS = {"www.youtube.com", "youtube.com", "m.youtube.com", "music.youtube.com"}


class BadURL(ValueError):
    pass


# ---------- link video ----------
def parse_video_url(url: str) -> tuple[str, str, str]:
    """(platform, video_id, link chuẩn). TikTok rút gọn (vm./vt.) trả id rỗng: phải mở mới biết id thật."""
    u = (url or "").strip()
    if u.startswith("http://"):
        u = "https://" + u[7:]
    p = urlparse(u)
    host = (p.hostname or "").lower()
    if p.scheme != "https" or not host:
        raise BadURL("chỉ nhận link https của YouTube hoặc TikTok")
    parts = [x for x in p.path.split("/") if x]
    if host == "youtu.be" and parts and _YT_ID.match(parts[0]):
        vid = parts[0]
    elif host in _YT_HOSTS:
        vid = (parse_qs(p.query).get("v") or [""])[0] if parts[:1] == ["watch"] else ""
        if not vid and len(parts) >= 2 and parts[0] in ("shorts", "live", "embed"):
            vid = parts[1]
        if not _YT_ID.match(vid or ""):
            raise BadURL("không thấy mã video YouTube trong link")
        if parts[:1] == ["shorts"]:
            return "youtube", vid, f"https://www.youtube.com/shorts/{vid}"
    elif host in TIKTOK_HOSTS:
        if host in ("vm.tiktok.com", "vt.tiktok.com"):
            return "tiktok", "", u
        if len(parts) >= 3 and parts[0].startswith("@") and parts[1] in ("video", "photo") and _TT_ID.match(parts[2]):
            return "tiktok", parts[2], f"https://www.tiktok.com/{parts[0]}/video/{parts[2]}"
        raise BadURL("không thấy mã video TikTok trong link")
    else:
        raise BadURL("chỉ nhận link YouTube hoặc TikTok")
    return "youtube", vid, f"https://www.youtube.com/watch?v={vid}"


def canonical_url(v: Video) -> str:
    try:
        platform, vid, url = parse_video_url(v.url)
    except BadURL:
        return v.url
    if platform == "youtube" and v.kind == "short":
        return f"https://www.youtube.com/shorts/{vid}"
    return url


def ytdlp_metadata(url: str, runner: Callable = subprocess.run, timeout: int = 90) -> Video | None:
    """Tiêu đề, mô tả, kênh, lượt xem của một video qua yt-dlp (không tải video, không tốn quota YouTube).
    URL đã qua parse_video_url (https, host YouTube/TikTok) nên được phép đưa vào subprocess."""
    platform, _, clean = parse_video_url(url)
    try:
        r = runner([*base_cmd(), "--dump-single-json", "--skip-download", "--no-playlist", "--no-warnings", clean],
                   capture_output=True, text=True, encoding="utf-8", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0 or not r.stdout.strip():
        return None
    try:
        d = json.loads(r.stdout)
    except json.JSONDecodeError:
        return None
    vid = str(d.get("id") or "")
    if not vid:
        return None
    page = str(d.get("webpage_url") or clean)
    if platform == "tiktok" and "/video/" not in page:
        page = f"https://www.tiktok.com/@{d.get('uploader') or 'x'}/video/{vid}"
    published = None
    if ts := d.get("timestamp"):
        published = datetime.fromtimestamp(int(ts), tz=timezone.utc)
    elif (day := str(d.get("upload_date") or "")) and len(day) == 8 and day.isdigit():
        published = datetime(int(day[:4]), int(day[4:6]), int(day[6:]), tzinfo=timezone.utc)
    v = Video(platform=platform, video_id=vid, url=page if page.startswith("https://") else clean,
              title=str(d.get("title") or ""), channel=str(d.get("channel") or d.get("uploader") or ""),
              description=str(d.get("description") or "")[:5000], tags=[str(t) for t in (d.get("tags") or [])][:30],
              views=int(d.get("view_count") or 0), likes=int(d.get("like_count") or 0),
              duration=int(d["duration"]) if isinstance(d.get("duration"), (int, float)) else None,
              published_at=published)
    if platform == "youtube" and v.kind == "short":
        v.url = f"https://www.youtube.com/shorts/{vid}"
    return v


# ---------- link bản dịch (mục 6.4) ----------
def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower()


def rank_links(check: TranslationCheck | None, chapters_origin: int | None = None) -> list[dict]:
    """Link bản dịch đã tra, xếp theo mục 6.4 với những gì radar biết: độ đủ chương, đủ bộ, độ tin.
    Link "low" (trùng tên khác tác giả) và link không phải https bị bỏ. Cờ bản quyền và kiểm sống do web làm."""
    if check is None:
        return []
    links = [x for x in check.links if x.confidence != "low" and x.url.startswith("https://") and _host(x.url)]
    top = chapters_origin or max((x.chapters or 0 for x in links), default=0)

    def score(x) -> float:
        full = min((x.chapters or 0) / top, 1.0) if top else 0.0
        return 30 * full + (5 if x.state == "full" else 0) + (3 if x.confidence == "high" else 0)

    out = []
    for x in sorted(links, key=lambda x: (-score(x), x.site, x.url))[:MAX_LINKS]:
        d = {"url": x.url, "host": _host(x.url), "chapters": x.chapters, "kind": "unknown",
             "title_seen": x.title, "author_seen": x.author or None}
        if x.state in ("full", "ongoing"):
            d["state"] = x.state
        out.append({k: v for k, v in d.items() if v is not None})
    return out


# ---------- một video -> một dòng ----------
def _clip(x: float) -> float:
    return round(max(0.0, min(1.0, x)), 3)


def _kinds(m: SourceMatch) -> list[str]:
    kinds = []
    if (m.title_score or 0) >= 0.8:
        kinds.append("tên truyện")
    if m.author_hit:
        kinds.append("tác giả")
    if (m.char_hits or 0) >= 1:
        kinds.append("tên nhân vật")
    return kinds


def _fill_evidence(m: SourceMatch, idea: NovelIdea, hv: HanVietIndex | None) -> SourceMatch:
    """Khớp cũ chưa ghi chứng cứ: tính lại từ danh mục nếu có (không tốn tiền), không thì để trống (tính thận trọng)."""
    if m.title_score is not None or hv is None or not idea.title_vi:
        return m
    for c in hv.candidates(idea.title_vi, idea.author_vi or "", idea.characters_vi):
        if c.row.url == m.source_url:
            return m.model_copy(update={"title_score": c.title_score, "author_hit": c.author_hit,
                                        "char_hits": c.char_hits})
    return m


def _reason(method: str, kinds: list[str]) -> str:
    if method in HUMAN_METHODS:
        return "Người duyệt đã xác nhận"
    head = {"hanviet": "Khớp tên Hán Việt với danh mục", "hanviet+llm": "Khớp tên Hán Việt, máy chọn trong danh sách",
            "name": "Khớp tên Trung"}.get(method, "Khớp danh mục")
    rest = [k for k in kinds if k != "tên truyện"]
    return head + (", trùng " + " và ".join(rest) if rest else "")


class Catalog:
    """Tra nhanh dòng danh mục theo URL (tác giả, số chương gốc) và chỉ mục Hán Việt nếu có."""

    def __init__(self, rows: list[Row] | None = None, hv: HanVietIndex | None = None):
        rows = rows if rows is not None else (hv.rows if hv else [])
        self.by_url = {r.url: r for r in rows}
        self.hv = hv

    def row(self, url: str) -> Row | None:
        return self.by_url.get(url)


def _candidate(store: Store, cat: Catalog, idea: NovelIdea, title_zh: str, url: str, site: str, score: float,
               reason: str, author: str = "", phonetic: bool = False, author_hit: bool = False) -> dict:
    row = cat.row(url)
    author_zh = (row.author if row else "") or author or ""
    origin = (row.total_chapters if row else 0) or None
    check = store.translation_of(title_zh, idea.title_vi)
    links = rank_links(check, origin)
    names: list[dict] = []

    def name(kind: str, value: str | None) -> None:
        value = (value or "").strip()
        if value and {"kind": kind, "name": value} not in names:
            names.append({"kind": kind, "name": value})

    name("vi_title", idea.title_vi)
    for x in links:
        name("vi_title", x.get("title_seen"))
    for c in idea.characters_vi:
        name("character", c)
    if author_hit:
        name("author", idea.author_vi)
    title_vi = (check.title_vi if check and check.status == "found" and check.title_vi else "") or idea.title_vi
    d = {"title_zh": title_zh, "author_zh": author_zh or None, "title_hv": idea.title_vi if phonetic else None,
         "author_hv": idea.author_vi if author_hit else None, "title_vi": title_vi or None, "origin": site or None,
         "chapters_origin": origin, "score": _clip(score), "reason": reason[:500], "names": names[:40], "links": links}
    return {k: v for k, v in d.items() if v is not None}


def _idea_result(store: Store, cat: Catalog, idea: NovelIdea) -> tuple[str, float, list[dict], dict] | None:
    """(status, confidence, ứng viên, chứng cứ) cho một ý tưởng; None khi ý tưởng chưa được tra."""
    m = store.match_of(idea.key)
    if m is not None:
        if m.method in HUMAN_METHODS:
            conf = HUMAN_METHODS[m.method]
            return "solved", conf, [_candidate(store, cat, idea, m.title_zh, m.source_url, m.source_site, conf,
                                               _reason(m.method, []))], {"method": m.method}
        m = _fill_evidence(m, idea, cat.hv)
        kinds = _kinds(m)
        score = min(m.score, 1.0)
        evidence = {"method": m.method, "kinds": kinds}
        first = _candidate(store, cat, idea, m.title_zh, m.source_url, m.source_site, score, _reason(m.method, kinds),
                           phonetic=(m.title_score or 0) >= 0.99, author_hit=bool(m.author_hit))
        if score >= SOLVED_MIN and len(kinds) >= 2 and m.method != "name":
            return "solved", _clip(score), [first], evidence
        if score < CANDIDATE_MIN:
            return "not_found", _clip(score), [], evidence
        first["score"] = min(first["score"], CANDIDATE_CAP)
        cands = [first]
        if cat.hv and idea.title_vi:        # cho người đọc thêm lựa chọn gần nhất, nếu có
            for c in cat.hv.candidates(idea.title_vi, idea.author_vi or "", idea.characters_vi):
                if c.row.url != m.source_url and min(c.score, 1.0) >= CANDIDATE_MIN and len(cands) < 3:
                    cands.append(_candidate(store, cat, idea, c.row.title_zh, c.row.url, c.row.site,
                                            min(c.score, CANDIDATE_CAP), "Tên gần giống", author_hit=c.author_hit))
        return "candidates", min(_clip(score), CANDIDATE_CAP), cands, evidence
    u = store.unmatched_of(idea.key)
    if u is None:
        return None
    if u.status == "dismissed":
        return "not_novel", 0.0, [], {"reason": "người duyệt loại"}
    cands = []
    for c in u.candidates:
        score = min(float(c.get("score") or 0), CANDIDATE_CAP)
        if score >= CANDIDATE_MIN and c.get("title_zh") and c.get("url"):
            kinds = (["tác giả"] if c.get("author_hit") else []) + (["tên nhân vật"] if c.get("char_hits") else [])
            cands.append(_candidate(store, cat, idea, c["title_zh"], c["url"], c.get("site") or "", score,
                                    "Tên gần giống" + (", trùng " + " và ".join(kinds) if kinds else ""),
                                    author=c.get("author") or "", author_hit=bool(c.get("author_hit"))))
    if u.status == "open" and cands:
        return "candidates", max(c["score"] for c in cands), cands[:3], {"reason": u.reason}
    return "not_found", 0.0, [], {"reason": u.reason}


def _dedupe(cands: list[dict]) -> list[dict]:
    out, seen = [], set()
    for c in sorted(cands, key=lambda c: -c["score"]):
        key = (c["title_zh"], c.get("author_zh") or "")
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out[:MAX_CANDIDATES]


def video_row(store: Store, v: Video, cat: Catalog | None = None, now: datetime | None = None) -> dict | None:
    """Dòng JSON cho một video, hoặc None khi video chưa xử lý xong (chưa lấy chữ, ý tưởng chưa tra)."""
    cat = cat or Catalog()
    base = {"platform": v.platform, "video_id": v.video_id, "url": canonical_url(v),
            "channel_name": v.channel or None, "title_seen": v.title or None,
            "viral_score": round(views_per_hour(v, now), 1)}
    if v.skip:
        return {**base, "status": "not_novel", "confidence": 1.0, "evidence": {"skip": v.skip}, "candidates": []}
    if v.stage in (Stage.DISCOVERED, Stage.TEXT_EXTRACTED):
        return None
    ideas = store.ideas_of(v.key)
    if not ideas:
        if v.stage != Stage.REJECTED:
            return None
        return {**base, "status": "not_found", "confidence": 0.0,
                "evidence": {"reason": "video không nói tên truyện"}, "candidates": []}
    results = []
    for idea in ideas:
        r = _idea_result(store, cat, idea)
        if r is None:
            return None
        results.append((idea, r))
    evidence: dict = {"ideas": len(ideas)}
    first = ideas[0]
    if first.title_vi:
        evidence["title_vi"] = first.title_vi
    if first.author_vi:
        evidence["author"] = first.author_vi
    if first.characters_vi:
        evidence["characters"] = first.characters_vi[:10]
    if description_hints(v.description, v.platform):
        evidence["description"] = "chủ kênh ghi tên truyện trong mô tả"
    solved = _dedupe([c for _, (st, _, cs, _) in results if st == "solved" for c in cs])
    maybe = [c for _, (st, _, cs, _) in results if st == "candidates" for c in cs]
    for _, (st, _, _, ev) in results:
        if st in ("solved", "candidates"):
            evidence.update({k: ev[k] for k in ("method", "kinds", "reason") if k in ev})
            break
    if len(solved) == 1 and not maybe:
        conf = max(c for _, (st, c, _, _) in results if st == "solved")
        return {**base, "status": "solved", "confidence": conf, "evidence": evidence, "candidates": solved}
    cands = _dedupe(solved + maybe)
    if cands:
        if len(solved) > 1:
            evidence["note"] = f"video nhắc {len(solved)} truyện"
        return {**base, "status": "candidates", "confidence": min(max(c["score"] for c in cands), CANDIDATE_CAP),
                "evidence": evidence, "candidates": cands}
    if all(st == "not_novel" for _, (st, _, _, _) in results):
        return {**base, "status": "not_novel", "confidence": 1.0, "evidence": evidence, "candidates": []}
    evidence.update({k: v for _, (_, _, _, ev) in results for k, v in ev.items() if k == "reason"})
    return {**base, "status": "not_found", "confidence": 0.0, "evidence": evidence, "candidates": []}


def row_sig(row: dict) -> str:
    return hashlib.sha256(json.dumps(row, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def export_rows(store: Store, cat: Catalog | None = None, since: datetime | None = None, changed_only: bool = True,
                now: datetime | None = None) -> tuple[list[dict], dict[str, str]]:
    """Mọi video đã xử lý xong -> dòng JSON. Mặc định chỉ video có kết quả khác lần xuất trước (dấu vân lưu trong
    bảng `exported`); `since` lọc theo lúc video được lấy chữ (hoặc ngày đăng). Trả (dòng, dấu vân) để người gọi
    đánh dấu đã xuất SAU KHI ghi file thành công."""
    out, sigs = [], {}
    for r in store.db.execute("SELECT data FROM videos ORDER BY key"):
        v = Video(**json.loads(r["data"]))
        if since is not None:
            at = v.transcript_at or v.published_at
            if at is None or at < since:
                continue
        row = video_row(store, v, cat, now)
        if row is None:
            continue
        sig = row_sig({k: x for k, x in row.items() if k != "viral_score"})   # lượt xem đổi hằng giờ: không tính
        if changed_only and store.exported_sig(v.key) == sig:
            continue
        out.append(row)
        sigs[v.key] = sig
    return out, sigs


# ---------- giải một video (cầu nối PC gọi) ----------
def _processed(store: Store, v: Video) -> bool:
    return v.stage not in (Stage.DISCOVERED, Stage.TEXT_EXTRACTED)


def solve_url(store: Store, url: str, *, index: SourceIndex, cat: Catalog, extractors: list[Extractor],
              fetch_meta: Callable[[str], Video | None] = ytdlp_metadata, llm: Callable[[str], str] | None = None,
              sig: str = "", fresh: bool = False, find_links: Callable[[Store, Video], None] | None = None,
              now: datetime | None = None) -> dict:
    """Giải một video theo mục 5.3–5.4: mô tả trước (rẻ nhất), chưa chắc mới lấy chữ (phụ đề, nghe, đọc chữ trên hình).
    Video đã giải trước thì trả ngay từ kho. BadURL khi link không phải video YouTube/TikTok."""
    platform, vid, clean = parse_video_url(url)
    v = store.get(f"{platform}:{vid}") if vid else None
    if v is not None and not fresh and _processed(store, v) and (row := video_row(store, v, cat, now)) is not None:
        return row
    meta = fetch_meta(clean)
    if meta is not None and (vid == "" or meta.video_id == vid or platform == "tiktok"):
        known = store.get(meta.key)
        if known is not None and not fresh and _processed(store, known):
            if (row := video_row(store, known, cat, now)) is not None:
                return row
        v = known or meta
        if known is not None:       # cập nhật mô tả, lượt xem; giữ tiến độ
            for f in ("title", "channel", "description", "tags", "views", "likes", "duration", "published_at"):
                setattr(v, f, getattr(meta, f) or getattr(v, f))
    if v is None:
        if not vid:
            raise BadURL("không mở được link TikTok rút gọn")
        v = Video(platform=platform, video_id=vid, url=clean)
    store.upsert(v)
    if reason := skip_reason(v):
        v.skip, v.stage = reason, Stage.REJECTED
        store.save(v)
        return video_row(store, v, cat, now)
    v.skip = ""
    store.clear_auto_results(v.key)

    def match(ideas: list[NovelIdea]) -> dict | None:
        store.clear_auto_results(v.key)
        store.replace_ideas(v.key, ideas)
        v.stage = Stage.IDEA_EXTRACTED if ideas else Stage.REJECTED
        store.save(v)
        if ideas:
            match_video(store, v, index, hv=cat.hv, llm=llm, sig=sig)
        if find_links is not None:
            find_links(store, v)
        return video_row(store, store.get(v.key) or v, cat, now)

    if description_hints(v.description, v.platform):          # 5.3 bước 1: chủ kênh ghi tên trong mô tả
        row = match(extract_ideas(v.key, "", None, title=v.title, description=v.description))
        if row is not None and row["status"] == "solved":
            return row
    text = extract_text(v.url, extractors)
    if text:
        v.transcript, v.transcript_at = text, now or utcnow()
    ideas = extract_ideas(v.key, text, llm, title=v.title, description=v.description) if text or v.description else []
    row = match(ideas)
    if row is None:      # không có danh mục để tra: ý tưởng còn treo, báo chưa tìm ra
        row = {"platform": v.platform, "video_id": v.video_id, "url": canonical_url(v), "channel_name": v.channel or None,
               "title_seen": v.title or None, "viral_score": round(views_per_hour(v, now), 1), "status": "not_found",
               "confidence": 0.0, "evidence": {"reason": "chưa tra được danh mục"}, "candidates": []}
    return row


def linked_targets(store: Store, v: Video) -> list:
    """Truyện đã khớp của một video, để tra link bản dịch (dùng cho `solve --links`)."""
    from .source.translations import Target
    out = {}
    for idea in store.ideas_of(v.key):
        m = store.match_of(idea.key)
        if m and idea.title_vi and title_key(idea.title_vi):
            out.setdefault(m.title_zh, Target(idea.title_vi, m.title_zh, idea.author_vi or ""))
    return list(out.values())
