"""E3: tra tối đa 40 tên từ E1 trên trang truyện dịch Việt. Chỉ trang tìm kiếm và trang giới thiệu; KHÔNG tải chương.

    python experiments/e3_sites.py             (đọc e1_names.json, ghi e3_sites.json)

robots.txt và điều khoản đã đọc ngày 2026-12-13: wikidichvn.com và metruyenchu.com.vn cho phép mọi bot, điều khoản
không nhắc bot. Trần 100 yêu cầu, cách nhau 3 giây. Trang nào chặn hay đổi điều khoản thì bỏ khỏi SITES."""
from __future__ import annotations
import argparse
import html
import re
import time

import httpx

from common import now_iso, read_json, setup, write_json
from names import clean_title
from vnradar.source.hanviet import dice, tokens

UA = "novel-radar-experiment/0.1"
SITES = {
    "wikidichvn.com": ("https://wikidichvn.com/tim-kiem", "s"),
    "metruyenchu.com.vn": ("https://metruyenchu.com.vn/search", "q"),
}
_RESULT = re.compile(r'<h3[^>]*>\s*<a[^>]+href="(/[^"#?]+)"[^>]*>(.*?)</a>', re.S)
_AUTHOR = re.compile(r"Tác giả\s*:?\s*(.{2,60}?)\s*Thể loại")
_CJK = re.compile(r"[一-鿿]{2,}")


class Polite:
    """Một yêu cầu mỗi `gap` giây, dừng ở `cap` yêu cầu."""

    def __init__(self, cap: int = 100, gap: float = 3.0, client: httpx.Client | None = None, sleep=time.sleep):
        self.cap, self.gap, self.sleep, self.used, self.last = cap, gap, sleep, 0, 0.0
        self.http = client or httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": UA})

    def get(self, url: str, **params) -> str | None:
        if self.used >= self.cap:
            return None
        wait = self.gap - (time.monotonic() - self.last)
        if wait > 0:
            self.sleep(wait)
        self.used += 1
        try:
            r = self.http.get(url, params=params or None)
        except httpx.HTTPError:
            return None
        finally:
            self.last = time.monotonic()
        return r.text if r.status_code == 200 else None


def text_of(page: str) -> str:
    page = re.sub(r"<script.*?</script>|<style.*?</style>", " ", page, flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))


def core_title(name: str) -> str:
    """Bỏ phần phụ sau " - ", "|", "--" để còn tên chính."""
    return clean_title(re.split(r"\s+-\s+|\s*\|\s*|--", name)[0])


def query_for(name: str, words: int = 4) -> str:
    return " ".join(core_title(name).split(":")[0].split()[:words])


def results(page: str) -> list[tuple[str, str]]:
    return [(u, html.unescape(re.sub(r"<[^>]+>", "", t)).strip()) for u, t in _RESULT.findall(page)]


def similarity(a: str, b: str) -> float:
    ta, tb = tokens(core_title(a)), tokens(b)
    if not ta or not tb:
        return 0.0
    return 1.0 if ta == tb else dice(ta, tb)


def best_match(name: str, found: list[tuple[str, str]], floor: float = 0.75) -> tuple[str, str, float] | None:
    scored = sorted(((similarity(name, t), u, t) for u, t in found), reverse=True)
    return (scored[0][1], scored[0][2], round(scored[0][0], 2)) if scored and scored[0][0] >= floor else None


def pick_names(videos: dict, limit: int = 40) -> list[dict]:
    """Tên tiếng Việt từ E1, ưu tiên video truyện rồi hoạt hình rồi phim; bỏ trùng."""
    order = {"truyen": 0, "hoathinh": 1, "phim": 2, "khac": 3}
    out, seen = [], set()
    for vid, r in sorted(videos.items(), key=lambda kv: (order[kv[1]["kind"]], kv[0])):
        for where in ("answers", "comment", "desc"):
            for n in r[where]:
                name = n["name"]
                key = " ".join(tokens(core_title(name)))
                if _CJK.search(name) or len(key.split()) < 2 or key in seen:
                    continue
                seen.add(key)
                out.append({"video": vid, "kind": r["kind"], "where": where, "name": core_title(name)})
    return out[:limit]


def lookup(name: str, web: Polite) -> dict:
    row = {"found": False, "site": "", "url": "", "title": "", "score": 0.0, "author": "", "zh": "", "searched": []}
    for site, (url, param) in SITES.items():
        page = web.get(url, **{param: query_for(name)})
        if page is None:
            continue
        row["searched"].append(site)
        hit = best_match(name, results(page))
        if not hit:
            continue
        path, title, score = hit
        row.update(found=True, site=site, url=f"https://{site}{path}", title=title, score=score)
        story = web.get(row["url"])
        if story:
            body = text_of(story)
            info = body[max(body.find("THÔNG TIN TRUYỆN"), 0):][:400]
            m = _AUTHOR.search(info)
            row["author"] = m.group(1).strip() if m else ""
            zh = _CJK.findall(info)
            row["zh"] = zh[0] if zh else ""
        break
    return row


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=40)
    args = ap.parse_args()
    setup()
    web = Polite(cap=100)
    rows = []
    for item in pick_names(read_json("e1_names.json")["videos"], args.limit):
        rows.append({**item, **lookup(item["name"], web)})
    found = [r for r in rows if r["found"]]
    stats = {"names": len(rows), "found": len(found), "with_author": sum(bool(r["author"]) for r in found),
             "with_zh": sum(bool(r["zh"]) for r in found), "requests": web.used,
             "found_by_kind": {k: sum(r["kind"] == k for r in found) for k in ("truyen", "hoathinh", "phim")},
             "names_by_kind": {k: sum(r["kind"] == k for r in rows) for k in ("truyen", "hoathinh", "phim")}}
    write_json("e3_sites.json", {"rows": rows, "stats": stats, "searched_at": now_iso()})
    print(stats)
    for r in rows:
        print(("+" if r["found"] else "-"), r["kind"], "|", r["name"][:70], "=>", r["title"][:60], r["score"] or "",
              r["author"], r["zh"])


if __name__ == "__main__":
    main()
