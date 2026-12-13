"""Truyện đã có bản dịch tiếng Việt công khai chưa? Tra TRƯỚC khi đề xuất AI dịch.

CHỈ lưu link và siêu dữ liệu (tên, tác giả, số chương, tình trạng). Không tải chương, không chép nội dung hay giới
thiệu của người khác. Đi chậm (giãn cách theo từng trang), đọc robots.txt, không đăng nhập, không né chặn: trang
trả 403/429 hoặc bắt giải CAPTCHA thì bỏ trang đó cho cả lượt chạy; máy không vào được thì ghi là lỗi, không
tìm đường vòng.

Ô tìm kiếm của các trang này hay bỏ sót, nên mỗi trang thử cả địa chỉ theo tên truyện (slug) lẫn tìm kiếm.
"""
from __future__ import annotations
import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from html import unescape
from typing import Callable
from urllib.parse import quote_plus, urljoin, urlsplit

import httpx

from ..models import TranslationCheck, TranslationLink
from ..store import Store, utcnow
from .hanviet import title_key, tokens

UA = "vnradar/0.1 (translation availability check; links only)"
MAX_LINKS_PER_SITE = 2
_BLOCKED = (401, 403, 429, 503)


@dataclass(frozen=True)
class Target:
    title_vi: str
    title_zh: str = ""
    author_vi: str = ""
    alt_titles: tuple[str, ...] = ()      # cách dịch tên khác (mỗi trang đặt một kiểu)

    @property
    def names(self) -> list[str]:
        return list(dict.fromkeys(n.strip() for n in (self.title_vi, *self.alt_titles) if n and n.strip()))


@dataclass
class Listing:
    url: str
    title: str
    author: str = ""
    chapters: int | None = None
    state: str = "unknown"                # full | ongoing | unknown


# ---- đọc trang ----
def _text(s: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", s or "")).split())[:200]


def _int(s: str | None) -> int | None:
    digits = re.sub(r"\D", "", s or "")
    return int(digits) if digits else None


def _first(pattern: str, html: str) -> str:
    m = re.search(pattern, html, re.S)
    return m.group(1) if m else ""


def slugify(title: str) -> str:
    return "-".join(tokens(title))


@dataclass(frozen=True)
class Site:
    name: str
    base: str                             # https://host
    search: str                           # mẫu URL tìm kiếm, {q} là từ khóa
    parse_search: Callable[[str], list[Listing]]
    parse_book: Callable[[str], Listing | None] | None = None
    slug: str = ""                        # mẫu đường dẫn trang truyện theo tên ("/{slug}/"); trống = không đoán được

    @property
    def host(self) -> str:
        return urlsplit(self.base).netloc

    def own_url(self, url: str) -> str:
        """Link lấy từ trang của người khác: chỉ nhận HTTPS đúng máy chủ của trang đó."""
        full = urljoin(self.base + "/", unescape(url or "").strip())
        p = urlsplit(full)
        return full if p.scheme == "https" and p.netloc == self.host and not re.search(r"[\s\"'<>]", full) else ""


def parse_truyenfull_search(html: str) -> list[Listing]:
    """Giao diện dùng chung của truyenfull.live, truyenhoan.com, wetruyen.com."""
    out = []
    for row in re.split(r'<h3 class="truyen-title"', html)[1:]:
        row = row.split('itemtype="https://schema.org/Book"')[0]
        m = re.search(r'<a href="([^"]+)"[^>]*title="([^"]*)"', row)
        if not m:
            continue
        author = _first(r'glyphicon-pencil"></span>([^<]*)<', row)
        chapters = (_first(r'glyphicon-list"></span>\s*([\d.]+)\s*chương', row)
                    or _first(r'class="chapter-text">(?:<span>[^<]*</span>)?</span>\s*([\d.]+)', row))
        out.append(Listing(m.group(1), _text(m.group(2)), _text(author), _int(chapters),
                           "full" if "label-full" in row else "ongoing"))
    return out


def parse_truyenfull_book(html: str) -> Listing | None:
    """Trang truyện của truyenfull.live: có dữ liệu JSON-LD kiểu Book."""
    for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S):
        try:
            d = json.loads(block)
        except ValueError:
            continue
        if not isinstance(d, dict) or d.get("@type") != "Book" or not d.get("name"):
            continue
        authors = d.get("author") or []
        authors = authors if isinstance(authors, list) else [authors]
        extra = d.get("additionalProperty") or {}
        status = str(d.get("creativeWorkStatus") or "")
        return Listing(str(d.get("url") or ""), _text(str(d["name"])),
                       _text(str(authors[0].get("name", ""))) if authors and isinstance(authors[0], dict) else "",
                       _int(str(extra.get("value", ""))) if isinstance(extra, dict) else None,
                       "full" if "Hoàn" in status else "ongoing" if status else "unknown")
    return None


def parse_metruyenchu_search(html: str) -> list[Listing]:
    out = []
    for row in re.split(r'<div class="item">', html)[1:]:
        m = re.search(r'<h3>\s*<a href="([^"]+)" title="([^"]*)"', row)
        if not m:
            continue
        title = re.sub(r"\s*đọc online$", "", _text(m.group(2)))
        out.append(Listing(m.group(1), title, _text(_first(r'Tác giả :</span>\s*<a[^>]*>([^<]*)<', row)),
                           _int(_first(r'Số chương :</span>\s*([\d.]+)', row))))
    return out


def parse_metruyenchu_book(html: str) -> Listing | None:
    title = _text(_first(r'<h1 itemprop="name">(.*?)</h1>', html))
    if not title:
        return None
    status = _text(_first(r'class="label-status[^"]*">(.*?)</span>', html)).lower()
    return Listing("", title, _text(_first(r'itemprop="author">([^<]*)<', html)),
                   _int(_first(r'Số chương :</b>\s*([\d.]+)', html)),
                   "full" if "full" in status or "hoàn" in status else "ongoing" if status else "unknown")


def _truyenfull_site(name: str, **kw) -> Site:
    return Site(name, f"https://{name}", f"https://{name}/tim-kiem/?tukhoa={{q}}", parse_truyenfull_search, **kw)


# Đã đọc robots.txt 12/2026: các đường dẫn dùng ở đây đều được phép. Trang chặn bot (123truyen, truyenclub) và trang
# máy người dùng không vào được (truyenfull.vision, wikicv, tangthuvien...) không nằm trong danh sách.
SITES: tuple[Site, ...] = (
    _truyenfull_site("truyenfull.live", parse_book=parse_truyenfull_book, slug="/{slug}/"),
    _truyenfull_site("truyenhoan.com"),
    _truyenfull_site("wetruyen.com"),
    Site("metruyenchu.com.vn", "https://metruyenchu.com.vn", "https://metruyenchu.com.vn/search?q={q}",
         parse_metruyenchu_search, parse_metruyenchu_book, slug="/{slug}"),
)


# ---- so tên ----
def _clean(title: str) -> str:
    return re.sub(r"[\(\[][^\)\]]*[\)\]]", " ", title)       # bỏ (Full), [Dịch]...


def _forms(title: str) -> list[list[str]]:
    """Tên đầy đủ, và phần sau dấu ':' nếu đủ dài ("Toàn Cầu Ngự Thú: ..."). Không lấy phần TRƯỚC dấu ':' vì
    "Tiên Nghịch: Sát Thần Trở Về" là truyện khác."""
    t = _clean(title)
    forms = [tokens(t)]
    if ":" in t or "：" in t:
        tail = tokens(re.split("[:：]", t, maxsplit=1)[1])
        if len(tail) >= 4:
            forms.append(tail)
    return [f for f in forms if f]


# Dấu hiệu phần tiếp theo hoặc ngoại truyện. Không có "v", "vi", "x" vì trùng âm tiết tiếng Việt khi bỏ dấu.
_SEQUEL = frozenset({"ii", "iii", "iv", "vii", "viii", "ix", "2", "3", "4", "5", "6", "7", "8", "9", "ngoai"})


def title_score(names: list[str], candidate: str) -> tuple[float, int]:
    """(độ giống 0..1, số âm tiết của tên khớp). 1.0 trùng hẳn, 0.95 cùng chữ khác thứ tự; dưới 0.75 coi là khác."""
    best = (0.0, 0)
    for name in names:
        if (set(tokens(name)) ^ set(tokens(candidate))) & _SEQUEL:   # xét cả phần trong ngoặc: "... (Phần 2)"
            continue
        for a in _forms(name):
            for b in _forms(candidate):
                if a == b:
                    score = 1.0
                elif len(a) >= 4 and sorted(a) == sorted(b):
                    score = 0.95
                elif len(a) >= 4 and len(b) >= 4:
                    score = round(len(set(a) & set(b)) / len(set(a) | set(b)), 3)
                else:
                    score = 0.0
                best = max(best, (score, len(a)))
    return best if best[0] >= 0.75 else (0.0, 0)


def judge(target: Target, hit: Listing) -> tuple[str, float] | None:
    """(độ tin cậy, điểm) hoặc None nếu không phải truyện này."""
    score, size = title_score(target.names, hit.title)
    if not score:
        return None
    author_known = title_key(hit.author) not in ("", "dang cap nhat", "khong ro")
    if target.author_vi and author_known:
        if title_key(target.author_vi) != title_key(hit.author):
            return "low", score          # trùng tên nhưng khác tác giả: để người xem, không đưa vào trả lời
        return "high", score
    return ("high" if score >= 0.95 and size >= 4 else "medium"), score


def sort_links(links: list[TranslationLink]) -> list[TranslationLink]:
    """Đầy đủ nhất đứng đầu; link đáng ngờ (độ tin cậy thấp) luôn xuống cuối."""
    rank = {"high": 0, "medium": 1, "low": 2}
    return sorted(links, key=lambda x: (x.confidence == "low", -(x.chapters or 0), x.state != "full",
                                        rank.get(x.confidence, 3), x.site))


# ---- tải trang ----
def robots_allows(robots: str, path: str, agent: str = "vnradar") -> bool:
    """robots.txt có ký tự đại diện `*` và `$` (urllib.robotparser không hiểu). Luật dài nhất thắng."""
    groups: dict[str, list[tuple[bool, str]]] = {}
    names: list[str] = []
    in_rules = False
    for line in robots.splitlines():
        key, _, value = line.split("#", 1)[0].partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            if in_rules:
                names, in_rules = [], False
            names.append(value.lower())
        elif key in ("allow", "disallow"):
            in_rules = True
            for n in names:
                groups.setdefault(n, []).append((key == "allow", value))
    rules = next((r for n, r in groups.items() if n != "*" and n in agent), groups.get("*", []))
    best = (-1, True)
    for allow, pattern in rules:
        if not pattern:
            continue
        regex = re.escape(pattern).replace(r"\*", ".*")
        regex = regex[:-2] + "$" if regex.endswith(r"\$") else regex
        if re.match(regex, path):
            best = max(best, (len(pattern), allow))
    return best[1]


class SiteUnavailable(Exception):
    pass


def _client() -> httpx.Client:
    # Đi IPv4: trên máy chạy radar, bắt tay TLS của Python qua IPv6 tới các trang này bị ngắt giữa chừng
    # (WinError 10054) trong khi IPv4 vào bình thường.
    return httpx.Client(timeout=25, headers={"User-Agent": UA}, transport=httpx.HTTPTransport(local_address="0.0.0.0"))


@dataclass
class Fetcher:
    client: httpx.Client = field(default_factory=_client)
    delay: float = 3.0
    sleep: Callable[[float], None] = time.sleep
    _robots: dict[str, str] = field(default_factory=dict)
    _dead: dict[str, str] = field(default_factory=dict)
    _seen_hosts: set[str] = field(default_factory=set)

    def _request(self, site: Site, url: str) -> httpx.Response:
        if site.host in self._seen_hosts:
            self.sleep(self.delay)
        self._seen_hosts.add(site.host)
        try:
            r = self.client.get(url, follow_redirects=False)
        except httpx.HTTPError as e:
            raise self._kill(site, f"không kết nối được ({type(e).__name__})")
        if r.status_code in _BLOCKED or "<title>Just a moment" in r.text[:2000]:
            raise self._kill(site, f"trang chặn truy cập tự động (mã {r.status_code})")
        return r

    def _kill(self, site: Site, reason: str) -> SiteUnavailable:
        self._dead[site.name] = reason
        return SiteUnavailable(reason)

    def get(self, site: Site, url: str) -> str | None:
        """HTML, hoặc None nếu không có trang này (404, hoặc bị đẩy sang trang khác)."""
        if site.name in self._dead:
            raise SiteUnavailable(self._dead[site.name])
        if site.name not in self._robots:
            r = self._request(site, site.base + "/robots.txt")
            if r.status_code >= 500:
                raise self._kill(site, f"không đọc được robots.txt (mã {r.status_code})")
            self._robots[site.name] = r.text if r.status_code == 200 else ""
        parts = urlsplit(url)
        if not robots_allows(self._robots[site.name], parts.path + (f"?{parts.query}" if parts.query else "")):
            raise SiteUnavailable("robots.txt không cho đọc đường dẫn này")
        r = self._request(site, url)
        if r.status_code >= 500:
            raise self._kill(site, f"trang lỗi (mã {r.status_code})")
        return r.text if r.status_code == 200 else None


# ---- tra một truyện ----
def _queries(target: Target) -> list[str]:
    out = list(target.names[:3])
    words = _clean(target.title_vi).split()
    if len(words) > 4:                      # tên dài: thử đuôi tên, bắt được bản dịch đảo chữ hoặc thêm tiền tố
        out.append(" ".join(words[-4:]))
    return list(dict.fromkeys(out))


def search_site(target: Target, site: Site, fetch: Fetcher) -> list[TranslationLink]:
    found: dict[str, TranslationLink] = {}

    def add(hit: Listing) -> None:
        url = site.own_url(hit.url)
        verdict = judge(target, hit)
        if url and verdict and url not in found:
            found[url] = TranslationLink(site=site.name, url=url, title=hit.title, author=hit.author,
                                         chapters=hit.chapters, state=hit.state,
                                         confidence=verdict[0], score=verdict[1])

    def solid() -> bool:
        return any(x.confidence != "low" and x.score >= 0.95 for x in found.values())

    if site.slug and site.parse_book:
        for name in target.names[:3]:
            if not slugify(name):
                continue
            url = site.base + site.slug.format(slug=slugify(name))
            html = fetch.get(site, url)
            hit = site.parse_book(html) if html else None
            if hit:
                hit.url = url
                add(hit)
            if solid():
                break
    if not solid():
        for q in _queries(target):
            html = fetch.get(site, site.search.format(q=quote_plus(q.lower())))
            for hit in site.parse_search(html or ""):
                add(hit)
            if solid():
                break
    links = sort_links(list(found.values()))[:MAX_LINKS_PER_SITE]
    for x in links:                         # kết quả tìm kiếm thiếu tình trạng: mở trang truyện để biết full hay đang ra
        if x.state == "unknown" and x.confidence != "low" and site.parse_book:
            html = fetch.get(site, x.url)
            book = site.parse_book(html) if html else None
            if book:
                x.state, x.chapters = book.state, book.chapters or x.chapters
    return links


def novel_key(title_vi: str, title_zh: str = "") -> str:
    return title_zh.strip() or f"vi:{title_key(title_vi)}"


def check_translations(target: Target, fetch: Fetcher, sites: tuple[Site, ...] = SITES,
                       now: datetime | None = None) -> TranslationCheck:
    links: list[TranslationLink] = []
    checked: list[str] = []
    failed: dict[str, str] = {}
    for site in sites:
        try:
            links += search_site(target, site, fetch)
            checked.append(site.name)
        except SiteUnavailable as e:
            failed[site.name] = str(e)
    usable = any(x.confidence != "low" for x in links)
    return TranslationCheck(novel_key=novel_key(target.title_vi, target.title_zh), title_vi=target.title_vi,
                            title_zh=target.title_zh, author_vi=target.author_vi,
                            status="found" if usable else "not_found" if checked else "unchecked",
                            links=sort_links(links), sites_checked=checked, sites_failed=failed,
                            checked_at=now or utcnow())


def matched_targets(store: Store) -> list[Target]:
    """Mọi truyện đã khớp tên Trung trong cơ sở dữ liệu, mỗi truyện một lần."""
    out: dict[str, Target] = {}
    for row in store.db.execute("SELECT DISTINCT video_key FROM ideas ORDER BY video_key"):
        for idea in store.ideas_of(row["video_key"]):
            m = store.match_of(idea.key)
            if m and idea.title_vi:
                out.setdefault(m.title_zh, Target(idea.title_vi, m.title_zh, idea.author_vi or ""))
    return list(out.values())


def load_targets(lines: list[str]) -> list[Target]:
    """JSONL: {"title_vi", "title_zh"?, "author_vi"?, "alt_titles"?: [...]}."""
    out = []
    for line in lines:
        if line.strip():
            d = json.loads(line)
            out.append(Target(d["title_vi"], d.get("title_zh", ""), d.get("author_vi", ""),
                              tuple(d.get("alt_titles") or ())))
    return out


def step_translations(store: Store, targets: list[Target], fetch: Fetcher, sites: tuple[Site, ...] = SITES,
                      max_age_days: int = 14, refresh: bool = False,
                      progress: Callable[[TranslationCheck], None] | None = None) -> list[TranslationCheck]:
    """Tra và lưu. Bỏ qua truyện người dùng đã có file dịch, và truyện vừa tra trong `max_age_days` ngày."""
    out = []
    for target in targets:
        old = store.translation_of(target.title_zh, target.title_vi)
        fresh = (old is not None and not refresh and old.status != "unchecked" and old.checked_at is not None
                 and (utcnow() - old.checked_at).days < max_age_days)
        if old is not None and (old.status == "owned" or fresh):
            check = old
        else:
            check = check_translations(target, fetch, sites)
            store.save_translation(check)
        out.append(check)
        if progress:
            progress(check)
    return out


def mark_owned(store: Store, title_vi: str, title_zh: str = "", note: str = "") -> TranslationCheck:
    """Người dùng đã có file dịch của chính họ: không tra, không gắn link của người khác."""
    check = TranslationCheck(novel_key=novel_key(title_vi, title_zh), title_vi=title_vi, title_zh=title_zh,
                             status="owned", note=note or "người dùng đã có file dịch", checked_at=utcnow())
    store.save_translation(check)
    return check


_STATE_VI = {"full": "full", "ongoing": "đang ra", "unknown": "chưa rõ"}


def describe(x: TranslationLink) -> str:
    chapters = f"{x.chapters} chương, " if x.chapters else ""
    return f"{x.site} ({chapters}{_STATE_VI.get(x.state, x.state)})"
