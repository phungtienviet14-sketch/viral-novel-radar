"""Lượt đo cuối: chạy đúng đường ống của radar (rút ý tưởng bằng DeepSeek, khớp Hán Việt) trên BẢN SAO vnr.db,
với mọi video TikTok trong kho, rồi cho DeepSeek đoán tên gốc. Không đụng vào vnr.db thật. Chạy từ thư mục radar."""
import json
import re
import sqlite3
from pathlib import Path

import httpx

from vnradar.config import Settings, load_env
from vnradar.ideas.extractor import extract_ideas
from vnradar.llm import chat, deepseek_llm
from vnradar.models import NovelIdea, Stage
from vnradar.pipeline import catalog_sig, match_video
from vnradar.source.finder import CatalogIndex, find_source
from vnradar.source.hanviet import HanVietIndex, Readings, load_source_rows
from vnradar.store import Store

OUT = Path("data/experiments/do-cuoi")
# Câu Whisper hay tự bịa khi đoạn âm thanh chỉ có nhạc.
FAKE = re.compile(r"(Hãy )?(subscribe|đăng ký) (cho )?kênh Ghiền Mì Gõ[^.]*?(hấp dẫn|$)", re.I)
PROMPT = (
    "Dưới đây là mô tả và (nếu có) đoạn đầu lời đọc của một video truyện audio/review tiếng Việt. Nếu truyện là bản "
    "dịch của một truyện mạng Trung Quốc, hãy đoán tên gốc tiếng Trung (chữ Hán giản thể), tối đa 3 ứng viên, chắc "
    "nhất đứng trước. Không có cơ sở thì để mảng rỗng, đừng đoán bừa. origin: \"cn\" nếu có dấu hiệu rõ là truyện "
    "Trung, \"vn\" nếu là truyện Việt, \"unknown\" nếu không rõ. Trả JSON: {{\"origin\": ..., \"guesses\": "
    "[{{\"title_zh\": ..., \"confidence\": 0..1}}]}}.\n\nMô tả: {desc}\n\nLời đọc:\n{text}")


def main():
    load_env()
    s = Settings.from_env()
    OUT.mkdir(parents=True, exist_ok=True)
    copy = OUT / "do_cuoi.db"
    copy.unlink(missing_ok=True)
    src = sqlite3.connect(f"file:{Path(s.db).as_posix()}?mode=ro", uri=True)
    dst = sqlite3.connect(copy)
    src.backup(dst)
    src.close()
    dst.close()
    st = Store(str(copy))
    for table in ("matches", "unmatched"):
        st.db.execute(f"DELETE FROM {table} WHERE idea_key LIKE 'tiktok:%'")
    st.db.commit()

    # Gồm cả video đã bị bước rút ý tưởng (chỉ luật) của tác vụ hằng ngày đánh dấu loại.
    videos = [v for stage in Stage for v in st.by_stage(stage) if v.platform == "tiktok"]
    rows = load_source_rows(Path(s.catalog), Path(s.index), Path(s.characters))
    uni = Path(s.unihan)
    hv = HanVietIndex(rows, Readings.from_unihan(uni, uni.with_name("Unihan_Variants.txt")))
    index = CatalogIndex([(r.title_zh, r.site, r.url) for r in rows])
    sig = catalog_sig(index.rows)
    http = httpx.Client(timeout=90)
    llm = deepseek_llm(s.deepseek_key, client=http)

    out, tokens, faked = [], 0, 0
    for n, v in enumerate(sorted(videos, key=lambda v: v.key), 1):
        v.transcript, hits = FAKE.subn(" ", v.transcript or "")
        faked += bool(hits)
        ideas = extract_ideas(v.key, v.transcript, llm, 4, title=v.title, description=v.description)
        st.replace_ideas(v.key, ideas)
        v.stage = Stage.IDEA_EXTRACTED if ideas else Stage.REJECTED
        st.save(v)
        match_video(st, v, index, hv=hv, llm=llm, sig=sig)

        rec = {"key": v.key, "url": v.url, "desc": " ".join((v.description or "").split())[:220],
               "chars": len(v.transcript.strip()), "ideas": [], "guesses": [], "guess_hits": []}
        for idea in ideas:
            m, u = st.match_of(idea.key), st.unmatched_of(idea.key)
            rec["ideas"].append({
                "title_vi": idea.title_vi, "title_zh_guess": idea.title_zh_guess, "author": idea.author_vi,
                "characters": idea.characters_vi,
                "match": m and {"title_zh": m.title_zh, "url": m.source_url, "score": round(m.score, 2),
                                "method": m.method, "author_hit": m.author_hit, "char_hits": m.char_hits},
                "why": u.reason if u and not m else None,
                "cands": [(c["title_zh"], round(c["score"], 2)) for c in u.candidates][:3] if u and not m else []})
        try:
            body, usage = chat(s.deepseek_key, PROMPT.format(desc=(v.description or "")[:500],
                               text=v.transcript.strip()[:4000] or "(chưa có)"), http=http, max_tokens=300)
            tokens += usage.get("total_tokens", 0)
            rec["guesses"] = [g for g in json.loads(body).get("guesses") or []
                              if isinstance(g, dict) and isinstance(g.get("title_zh"), str)][:3]
        except (httpx.HTTPError, ValueError) as e:
            print("loi doan", v.key, type(e).__name__, flush=True)
        for g in rec["guesses"]:
            m = find_source(NovelIdea(video_key=v.key, title_zh_guess=g["title_zh"]), index)
            if m:
                rec["guess_hits"].append({"guess": g["title_zh"], "title_zh": m.title_zh, "score": round(m.score, 2),
                                          "url": m.source_url})
        out.append(rec)
        if n % 10 == 0:
            print(n, "/", len(videos), flush=True)

    (OUT / "do_cuoi.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    all_ideas = [i for r in out for i in r["ideas"]]
    print(f"video: {len(out)} | co loi doc: {sum(r['chars'] > 0 for r in out)} | loi doc dinh cau bia: {faked}")
    print(f"video co y tuong: {sum(bool(r['ideas']) for r in out)} | y tuong: {len(all_ideas)} | co ten: "
          f"{sum(bool(i['title_vi'] or i['title_zh_guess']) for i in all_ideas)}")
    print(f"khop tu dong: {sum(bool(i['match']) for i in all_ideas)} | co ung vien: "
          f"{sum(bool(i['cands']) for i in all_ideas)}")
    print(f"doan ten goc: {sum(bool(r['guesses']) for r in out)} video | trung danh muc: "
          f"{sum(bool(r['guess_hits']) for r in out)} video | token doan: {tokens}")


if __name__ == "__main__":
    main()
