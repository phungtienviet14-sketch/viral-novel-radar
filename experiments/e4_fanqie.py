"""E4: các truyện đứng đầu bảng Fanqie (fanqie_titles.jsonl) có bao nhiêu trên piaotia và trên trang dịch Việt của E3.

Chỉ đọc trang tìm kiếm (trang dịch Việt cách 3 giây; piaotia bắt cách ít nhất 20 giây); không mở trang chương. Danh sách tên được chép tay từ bảng của bên thứ ba vì
bản web của Fanqie không có 巅峰榜 (chỉ có trong app).

  python experiments/e4_fanqie.py --index index.piaotia.jsonl
"""
from __future__ import annotations
import argparse
import json
import re
import time
import unicodedata
from pathlib import Path
from urllib.parse import urlencode

import httpx

from common import now_iso, out_dir, read_json, setup, write_json

import e3_sites

TITLES = Path(__file__).with_name("fanqie_titles.jsonl")
SEARCH = "https://www.piaotia.com/modules/article/search.php"
THROTTLED = "两次搜索"      # piaotia trả trang lỗi này nếu hỏi lại trong vòng 20 giây
_PUNCT = re.compile(r"[\W_]+")
_BOOK = re.compile(r'<a[^>]+href="([^"]*?/(?:bookinfo|html)/\d+/\d+[^"]*)"[^>]*>(.*?)</a>', re.S)
_TITLE = re.compile(r"<title>(.*?)</title>", re.S)


def norm_zh(s: str) -> str:
    return _PUNCT.sub("", unicodedata.normalize("NFKC", s or ""))


def load_titles(path: Path = TITLES) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_index(path: Path) -> dict[str, str]:
    index: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            d = json.loads(line)
        except json.JSONDecodeError:      # việc khác có thể đang ghi dở dòng cuối
            continue
        index[norm_zh(d.get("title_zh", ""))] = d.get("url", "")
    return index


def keyword(title: str) -> str:
    """Đoạn dài nhất không có dấu câu: dấu câu trên piaotia có thể khác bản gốc."""
    return max(_PUNCT.split(title), key=len)


def match_search_page(html: str, final_url: str, title: str) -> str | None:
    """URL sách trùng khít tên: trang tìm kiếm liệt kê nó, hoặc piaotia chuyển thẳng tới trang sách."""
    want = norm_zh(title)
    for href, label in _BOOK.findall(html):
        if norm_zh(re.sub(r"<[^>]+>", "", label)) == want:
            return href
    head = _TITLE.search(html)
    if "/bookinfo/" in final_url and head and norm_zh(head.group(1)).startswith(want):
        return final_url
    return None


def search_piaotia(title: str, web: e3_sites.Polite) -> tuple[str | None, bool]:
    """(url, có được trả lời không). piaotia dùng GBK nên gửi POST riêng, vẫn giữ nhịp và trần số yêu cầu của Polite.

    Trang báo "hỏi quá nhanh" hoặc lỗi mạng là CHƯA BIẾT, không phải "không có truyện"."""
    if web.used >= web.cap:
        return None, False
    wait = web.gap - (time.monotonic() - web.last)
    if wait > 0:
        web.sleep(wait)
    web.used += 1
    body = urlencode({"searchtype": "articlename", "searchkey": keyword(title)}, encoding="gbk", errors="ignore")
    try:
        r = web.http.post(SEARCH, content=body, headers={"Content-Type": "application/x-www-form-urlencoded"})
    except httpx.HTTPError:
        return None, False
    finally:
        web.last = time.monotonic()
    page = r.content.decode("gbk", "replace")
    if r.status_code != 200 or THROTTLED in page:
        return None, False
    return match_search_page(page, str(r.url), title), True


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--index", required=True, help="chỉ mục tên piaotia (JSONL) do việc khác đã dựng")
    ap.add_argument("--env")
    ap.add_argument("--piaotia-cap", type=int, default=20)
    ap.add_argument("--site-cap", type=int, default=40)
    args = ap.parse_args()
    setup(args.env)
    out = out_dir()
    index = load_index(Path(args.index))
    piaotia = e3_sites.Polite(cap=args.piaotia_cap, gap=22.0)
    sites = e3_sites.Polite(cap=args.site_cap, gap=3.0)
    done = {r["title_zh"]: r for r in read_json(out / "e4_fanqie.json", {}).get("rows", [])}

    rows = []
    for t in load_titles():
        row = done.get(t["title_zh"]) or {**t, "piaotia": None, "piaotia_how": "",
                                          "vn": e3_sites.lookup(t["title_vi"], sites)}
        if not row["piaotia"] and row["piaotia_how"] != "không có":
            url, how = index.get(norm_zh(t["title_zh"])), "chỉ mục"
            if not url:
                url, answered = search_piaotia(t["title_zh"], piaotia)
                how = "tìm kiếm" if url else ("không có" if answered else "chưa hỏi được")
            row["piaotia"], row["piaotia_how"] = url, how
        rows.append(row)
        write_json(out / "e4_fanqie.json", {"at": now_iso(), "rows": rows, "index_size": len(index),
                                            "piaotia_requests": piaotia.used, "site_requests": sites.used})

    print(f"{len(rows)} tên | piaotia {sum(bool(r['piaotia']) for r in rows)} | "
          f"bản dịch Việt {sum(r['vn']['found'] for r in rows)} | chỉ mục {len(index)} | "
          f"yêu cầu piaotia {piaotia.used}, trang Việt {sites.used}")
    for r in rows:
        print("P" if r["piaotia"] else "-", "V" if r["vn"]["found"] else "-", r["title_zh"], "|",
              r["piaotia_how"], "|", r["vn"]["title"], "|", r["vn"]["author"], r["vn"]["score"] or "")


if __name__ == "__main__":
    main()
