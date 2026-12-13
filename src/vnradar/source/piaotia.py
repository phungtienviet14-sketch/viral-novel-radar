"""Chỉ mục TÊN truyện từ các trang liệt kê công khai của piaotia: tên, tác giả, link trang truyện.

Dùng để tra truyện gốc ngoài kho của web dịch. Không tải mục lục hay chương (việc đó là của truyen-dich-viet).
robots.txt của site (đọc 12/2026) cho mọi agent đọc trang liệt kê và khai `search=yes`; vẫn đi chậm, một luồng,
gặp 403/429 thì dừng hẳn chứ không né.
"""
from __future__ import annotations
import re
import time
from html import unescape
from pathlib import Path
from typing import Callable
import httpx
from .hanviet import Row, dump_rows, load_rows

SITE = "piaotia"
BASE = "https://www.piaotia.com"
UA = "vnradar/0.1 (title index; no chapter download)"
# Danh sách gộp `booksort/0` chỉ có 40 trang tĩnh (sau đó 404); đi theo từng thể loại thì đọc được đủ.
CATEGORIES = tuple(range(1, 10))

# Một hàng bảng: ô tên truyện (link /bookinfo/), ô chương mới nhất, ô tác giả.
_ROW = re.compile(r'<a href="(?:https?://www\.piaotia\.com)?/bookinfo/(\d+)/(\d+)\.html"[^>]*>([^<]+)</a>\s*</td>\s*'
                  r'<td[^>]*>.*?</td>\s*<td[^>]*>([^<]*)</td>', re.S)
_PAGES = re.compile(r'class="last"[^>]*>(\d+)<')


def parse_listing(html: str) -> list[Row]:
    # URL cùng dạng với truyen-dich-viet (html/x/y/index.html) để biết truyện nào đã nằm trong thư viện web dịch.
    return [Row(unescape(t).strip(), SITE, f"{BASE}/html/{a}/{b}/index.html", unescape(author).strip())
            for a, b, t, author in _ROW.findall(html)]


def _get(http: httpx.Client, url: str, sleep: Callable[[float], None], tries: int = 4) -> httpx.Response:
    """Mạng chập chờn (hết giờ, đứt kết nối) thì thử lại, chờ lâu dần. Mã trả về của site (403/429...) thì
    không thử lại: trả nguyên để người gọi dừng."""
    for i in range(1, tries):
        try:
            return http.get(url)
        except httpx.TransportError:
            sleep(15.0 * i)
    return http.get(url)


def build_index(out: Path, client: httpx.Client | None = None, categories: tuple[int, ...] = CATEGORIES,
                max_pages: int = 0, delay: float = 2.0, sleep: Callable[[float], None] = time.sleep,
                progress: Callable[[int, int, int, int], None] | None = None) -> int:
    """Đọc các trang liệt kê theo thể loại `booksort<k>/0/<n>.html`, gộp vào file `out` (ghi mỗi 20 trang để đứt
    giữa chừng vẫn giữ được; chạy lại thì gộp thêm). max_pages=0: đọc hết. Trả về tổng số truyện trong file."""
    http = client or httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": UA})
    rows = {r.url: r for r in load_rows(out)} if out.exists() else {}
    done = 0
    try:
        for k in categories:
            page, last = 1, 1
            while page <= last and (not max_pages or done < max_pages):
                if done:
                    sleep(delay)
                r = _get(http, f"{BASE}/booksort{k}/0/{page}.html", sleep)
                r.raise_for_status()
                html = r.content.decode("gbk", errors="replace")
                found = parse_listing(html)
                if not found:       # trang đổi cấu trúc hoặc bị chặn mềm: dừng, đừng đập tiếp
                    raise RuntimeError(f"thể loại {k}, trang {page}: không đọc được truyện nào")
                rows.update((x.url, x) for x in found)
                m = _PAGES.search(html)
                last = int(m.group(1)) if m else page
                done += 1
                if progress:
                    progress(k, page, last, len(rows))
                if done % 20 == 0:
                    dump_rows(list(rows.values()), out)
                page += 1
    finally:
        if rows:
            dump_rows(list(rows.values()), out)
    return len(rows)
