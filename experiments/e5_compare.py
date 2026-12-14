"""E5: trên bộ đáp án kiểm tay (gold_e5.jsonl), so ba cách tìm truyện gốc và chi phí mỗi cách.

(a) luồng hiện tại: phụ đề -> extract_ideas (DeepSeek) -> find_source_hv / find_source trên danh mục cộng chỉ mục
    (như `vnradar match`).
(b) tên E1 lấy từ bình luận/mô tả -> tra Hán Việt ngược, trên chỉ mục thật và trên chỉ mục "trần" (cài thêm đáp án vào).
(c) tên E1 -> tìm trên trang dịch Việt của E3.
Chỉ đọc: tải phụ đề (không tải video) và trang tìm kiếm; không đăng gì.

  python experiments/e5_compare.py --db data/a.db --e1 out/e1_names.json --e3 out/e3_sites.json \
      --catalog catalog.jsonl --unihan DIR [--extra-index index.piaotia.jsonl]
"""
from __future__ import annotations
import argparse
import json
import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

from common import DeepSeek, now_iso, out_dir, read_json, setup, videos_from_db, write_json

import e3_sites
from vnradar.extract.transcript import captions_extractor
from vnradar.ideas.extractor import extract_ideas
from vnradar.models import NovelIdea
from vnradar.source.finder import CatalogIndex, find_source
from vnradar.source.hanviet import HanVietIndex, Readings, Row, find_source_hv, load_rows

GOLD = Path(__file__).with_name("gold_e5.jsonl")
_PUNCT = re.compile(r"[\W_]+")


def norm_zh(title: str | None) -> str:
    """Bỏ dấu câu và dấu cách (kể cả bản toàn chiều) để so tên Trung."""
    return _PUNCT.sub("", unicodedata.normalize("NFKC", title or ""))


def load_gold(path: Path = GOLD) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def verdict(gold: dict, found: str | None) -> str:
    """đúng | sai | trượt cho đáp án dương; đúng từ chối | nhận nhầm cho đáp án âm (không phải truyện Trung)."""
    if gold["title_zh"] is None:
        return "nhận nhầm" if found else "đúng từ chối"
    if not found:
        return "trượt"
    accepted = {norm_zh(t) for t in [gold["title_zh"], *gold.get("aliases", [])]}
    return "đúng" if norm_zh(found) in accepted else "sai"


def tally(rows: list[dict], method: str) -> dict:
    out: dict[str, int] = {}
    for r in rows:
        v = r.get(method)
        if v:
            out[v] = out.get(v, 0) + 1
    return out


def e1_name_list(e1: dict, video_id: str) -> list[tuple[str, str]]:
    """(tên, nơi thấy), bình luận và câu trả lời trước, mô tả sau."""
    v = e1.get(video_id) or {}
    got = [(n["name"] if isinstance(n, dict) else n, where)
           for where in ("comment", "answers", "desc") for n in v.get(where) or []]
    return [(name, where) for name, where in got if name]


def yt_dlp_runner(cmd, **kw):
    """captions_extractor gọi "yt-dlp"; ở đây dùng module cài trong venv."""
    return subprocess.run([sys.executable, "-m", "yt_dlp", *cmd[1:]], **kw)


def transcripts_for(ids: list[str], videos: dict[str, dict], cache: Path) -> dict[str, str]:
    got = read_json(cache, {})
    for vid in ids:
        if vid in got and got[vid]:
            continue
        text = (videos.get(vid) or {}).get("transcript") or ""
        if not text:
            text = captions_extractor(f"https://www.youtube.com/watch?v={vid}", runner=yt_dlp_runner) or ""
            time.sleep(3)
        got[vid] = text
        write_json(cache, got)
    return got


def method_a(vid: str, title: str, text: str, llm, hv: HanVietIndex, catalog: CatalogIndex) -> dict:
    ideas = extract_ideas(f"youtube:{vid}", text, llm, max_chunks=4, title=title)
    matches = [m for i in ideas if (m := find_source_hv(i, hv, llm) or find_source(i, catalog))]
    return {"ideas": len(ideas), "match": matches[0].title_zh if matches else None,
            "guesses": [i.title_zh_guess for i in ideas if i.title_zh_guess],
            "title_vi": [i.title_vi for i in ideas if i.title_vi]}


def method_b(vid: str, names: list[tuple[str, str]], index: HanVietIndex, llm) -> str | None:
    for n, (name, _) in enumerate(names[:3]):
        idea = NovelIdea(video_key=f"youtube:{vid}", idx=n, title_vi=name, confidence=0.5)
        m = find_source_hv(idea, index, llm)
        if m:
            return m.title_zh
    return None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", action="append", required=True)
    ap.add_argument("--e1", required=True)
    ap.add_argument("--e3", required=True)
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--extra-index", action="append", default=[])
    ap.add_argument("--unihan", required=True, help="thư mục chứa Unihan_Readings.txt và Unihan_Variants.txt")
    ap.add_argument("--env")
    ap.add_argument("--cap-usd", type=float, default=0.06)
    ap.add_argument("--site-cap", type=int, default=19, help="số yêu cầu tối đa tới trang dịch Việt (E3 đã dùng 81/100)")
    args = ap.parse_args()
    setup(args.env)
    out = out_dir()

    gold = load_gold()
    videos: dict[str, dict] = {}
    for db in args.db:
        for v in videos_from_db(db):
            old = videos.get(v["video_id"]) or {}
            videos[v["video_id"]] = {**v, "transcript": v.get("transcript") or old.get("transcript", "")}
    e1 = json.loads(Path(args.e1).read_text(encoding="utf-8"))["videos"]
    e3 = json.loads(Path(args.e3).read_text(encoding="utf-8"))["rows"]

    uni = Path(args.unihan)
    readings = Readings.from_unihan(uni / "Unihan_Readings.txt", uni / "Unihan_Variants.txt")
    catalog_rows = load_rows(Path(args.catalog))
    real_rows = catalog_rows + [r for p in args.extra_index for r in load_rows(Path(p))]
    planted = [Row(g["title_zh"], "gold", f"gold:{g['video_id']}") for g in gold
               if g["title_zh"] and norm_zh(g["title_zh"]) not in {norm_zh(r.title_zh) for r in real_rows}]
    hv_real = HanVietIndex(real_rows, readings)
    hv_ceiling = HanVietIndex(real_rows + planted, readings)
    by_name = CatalogIndex([(r.title_zh, r.site, r.url) for r in real_rows])

    ids = [g["video_id"] for g in gold]
    texts = transcripts_for(ids, videos, out / "e5_transcripts.json")

    ds = {k: DeepSeek(args.cap_usd * share, str(out / f"e5_llm_{k}.json")) for k, share in (("a", 0.8), ("b", 0.2))}
    ask = {k: (lambda d: lambda p: json.dumps(d.json(p, 700), ensure_ascii=False))(d) for k, d in ds.items()}
    state = read_json(out / "e5_state.json", {})

    site = e3_sites.Polite(cap=args.site_cap, gap=3.0)
    site_hits = {r["video"]: r for r in e3 if r.get("found")}
    looked = {r["video"] for r in e3}

    rows = []
    for g in gold:
        vid = g["video_id"]
        title = (videos.get(vid) or {}).get("title") or (e1.get(vid) or {}).get("title", "")
        names = e1_name_list(e1, vid)
        row = {"video_id": vid, "gold": g["title_zh"], "sure": g["sure"], "names": [n for n, _ in names[:3]],
               "has_transcript": bool(texts.get(vid))}
        st = state.setdefault(vid, {})
        if texts.get(vid):
            if "a" not in st:
                st["a"] = method_a(vid, title, texts[vid], ask["a"], hv_real, by_name)
            a = st["a"]
            row["a"] = verdict(g, a["match"])
            if g["title_zh"]:
                right = any(verdict(g, q) == "đúng" for q in a["guesses"])
                row["a_guess"] = "đúng" if right else ("sai" if a["guesses"] else "không đoán")
        if "b" not in st:
            st["b"] = {"real": method_b(vid, names, hv_real, ask["b"]), "ceiling": method_b(vid, names, hv_ceiling, ask["b"])}
        row["b"], row["b_ceiling"] = verdict(g, st["b"]["real"]), verdict(g, st["b"]["ceiling"])
        if names and vid not in looked and "c" not in st:
            st["c"] = e3_sites.lookup(names[0][0], site)
        hit = site_hits.get(vid) or st.get("c") or {}
        row["c_page"] = {"title": hit.get("title"), "author": hit.get("author"), "url": hit.get("url")} if hit.get("found") else None
        rows.append(row)
        write_json(out / "e5_state.json", state)

    costs = {k: {**d.usage, "usd_peak": round(d.usd, 4)} for k, d in ds.items()}
    summary = {m: tally(rows, m) for m in ("a", "a_guess", "b", "b_ceiling")}
    write_json(out / "e5_compare.json", {"at": now_iso(), "rows": rows, "summary": summary, "costs": costs,
                                         "index_sizes": {"catalog": len(catalog_rows), "real": len(real_rows),
                                                         "planted": len(planted)}, "site_requests": site.used})
    print(json.dumps({"summary": summary, "costs": costs, "site_requests": site.used}, ensure_ascii=False, indent=1))
    for r in rows:
        print(r["video_id"], r["gold"], "| a", r.get("a"), r.get("a_guess", ""), "| b", r["b"], "/", r["b_ceiling"],
              "| c", (r["c_page"] or {}).get("title"), "| tên", r["names"][:1])


if __name__ == "__main__":
    main()
