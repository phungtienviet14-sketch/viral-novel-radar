"""E1 bước 2: phân loại video, rút tên truyện từ mô tả và bình luận. Luật trước, DeepSeek chỉ khi luật không ra.

    python experiments/e1_names.py        (đọc e1_raw.json, ghi e1_names.json; trần DeepSeek 0,2 USD)"""
from __future__ import annotations
import argparse
from collections import Counter

from common import Budget, DeepSeek, read_json, setup, write_json
from names import answer_titles, author_in, labelled_titles, question_kind

KINDS = ("truyen", "hoathinh", "phim", "khac")
CLASSIFY = (
    "Phân loại từng video YouTube theo tiêu đề, kênh và mô tả. kind là một trong: "
    '"truyen" (đọc/kể/tóm tắt/review truyện chữ, tiểu thuyết, audio truyện, truyện tranh, hoặc video ảnh tĩnh kể truyện), '
    '"hoathinh" (hoạt hình: donghua, anime, hoạt hình 3D/AI chuyển động), '
    '"phim" (phim người đóng, kể cả phim ngắn và review phim), "khac". '
    'Trả JSON {{"items": [{{"i": số, "kind": ...}}]}} đủ {n} phần tử.\n\n{items}'
)
DESC = (
    "Dưới đây là mô tả của vài video. Với mỗi video, chỉ ghi name khi mô tả NÓI RÕ tên tác phẩm gốc (truyện/tiểu thuyết/"
    "phim) mà video kể lại, ví dụ 'tên truyện là ...'. Câu giật tít, tóm tắt cốt truyện, hashtag, tên kênh KHÔNG phải "
    'tên tác phẩm. Không chắc thì null. Trả JSON {{"items": [{{"i": số, "name": chuỗi hoặc null}}]}}.\n\n{items}'
)
REPLIES = (
    "Người xem hỏi xin tên truyện/phim dưới một video, sau đây là các câu trả lời. Với mỗi mục, name là TÊN TÁC PHẨM "
    "(truyện hoặc phim) được nêu trong câu trả lời, chép đúng chữ trong câu trả lời; tên diễn viên, tên nhân vật, tên "
    'kênh, lời hẹn, câu đùa thì name là null. Trả JSON {{"items": [{{"i": số, "name": chuỗi hoặc null}}]}}.\n\n{items}'
)


def batched(seq: list, n: int):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def ask(llm: DeepSeek, template: str, blocks: list[str], size: int) -> dict[int, dict]:
    """Gọi theo lô; trả {chỉ số trong blocks: phần tử trả lời}."""
    out: dict[int, dict] = {}
    for part in batched(list(enumerate(blocks)), size):
        items = "\n\n".join(f"[{i}] {b}" for i, b in part)
        got = llm.json(template.format(n=len(part), items=items), max_tokens=2000)
        for it in got.get("items", []):
            if isinstance(it, dict) and isinstance(it.get("i"), int) and 0 <= it["i"] < len(blocks):
                out[it["i"]] = it
    return out


def grounded(name, source: str) -> str:
    """Chỉ nhận tên LLM trả về khi nó thật sự có trong văn bản nguồn (chặn bịa)."""
    if not isinstance(name, str) or len(name.strip()) < 2:
        return ""
    flat = " ".join(source.lower().split())
    return name.strip() if " ".join(name.lower().split()) in flat else ""


def regex_pass(vid: str, v: dict) -> dict:
    rec = {"title": v["title"], "channel": v["channel"], "channel_id": v["channel_id"],
           "comments_status": v["comments_status"], "kind": "", "questions": {}, "desc": [], "comment": [],
           "answers": [], "author": author_in(v["description"]), "replied_questions": 0, "pending": []}
    rec["desc"] = [{"name": n, "method": "regex"} for n in labelled_titles(v["description"])]
    questions: Counter = Counter()
    for t in v["threads"] or []:
        kind = question_kind(t["text"])
        for c in [t] + t["replies"]:
            for n in labelled_titles(c["text"]):
                rec["comment"].append({"name": n, "method": "regex", "owner": c["owner"]})
        if not kind:
            continue
        questions[kind] += 1
        if not t["replies"]:
            continue
        rec["replied_questions"] += 1
        hit = [(n, r) for r in t["replies"] for n in answer_titles(r["text"])]
        if hit:
            rec["answers"] += [{"name": n, "method": "regex", "owner": r["owner"], "qkind": kind} for n, r in hit]
        else:
            rec["pending"].append({"qkind": kind, "question": t["text"],
                                   "replies": [r["text"] for r in t["replies"][:8]],
                                   "owners": [r["owner"] for r in t["replies"][:8]]})
    rec["questions"] = dict(questions)
    return rec


def llm_pass(raw: dict, recs: dict, llm: DeepSeek) -> None:
    vids = sorted(recs)
    kinds = ask(llm, CLASSIFY, [f"{raw[v]['title']} | kênh {raw[v]['channel']}\n{raw[v]['description'][:200]}" for v in vids], 20)
    for i, v in enumerate(vids):
        k = kinds.get(i, {}).get("kind")
        recs[v]["kind"] = k if k in KINDS else "khac"

    need = [v for v in vids if not recs[v]["desc"] and len(raw[v]["description"].strip()) >= 80]
    got = ask(llm, DESC, [f"Tiêu đề: {raw[v]['title']}\nMô tả: {raw[v]['description'][:900]}" for v in need], 8)
    for i, v in enumerate(need):
        name = grounded(got.get(i, {}).get("name"), raw[v]["description"])
        if name:
            recs[v]["desc"].append({"name": name, "method": "llm"})

    pend = [(v, p) for v in vids for p in recs[v]["pending"]]
    got = ask(llm, REPLIES, [f"Hỏi: {p['question'][:150]}\nTrả lời: " + " || ".join(r[:200] for r in p["replies"])
                             for _, p in pend], 10)
    for i, (v, p) in enumerate(pend):
        name = grounded(got.get(i, {}).get("name"), " ".join(p["replies"]))
        if name:
            owner = next((o for r, o in zip(p["replies"], p["owners"]) if name.lower() in r.lower()), False)
            recs[v]["answers"].append({"name": name, "method": "llm", "owner": owner, "qkind": p["qkind"]})


def stats(recs: dict) -> dict:
    def count(rows):
        asked = [r for r in rows if r["questions"]]
        return {
            "videos": len(rows),
            "name_in_description": sum(bool(r["desc"]) for r in rows),
            "asked": len(asked),
            "asked_story": sum(bool(r["questions"].get("story")) for r in rows),
            "asked_and_replied": sum(bool(r["replied_questions"]) for r in rows),
            "answered_with_name": sum(bool(r["answers"]) for r in rows),
            "name_stated_in_comments": sum(bool(r["comment"]) for r in rows),
            "any_name": sum(bool(r["desc"] or r["comment"] or r["answers"]) for r in rows),
        }
    out = {"all": count(list(recs.values()))}
    for kind in KINDS:
        out[kind] = count([r for r in recs.values() if r["kind"] == kind])
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", default=None)
    ap.add_argument("--cap-usd", type=float, default=0.2)
    args = ap.parse_args()
    setup(args.env)
    raw = read_json("e1_raw.json")["videos"]
    recs = {vid: regex_pass(vid, v) for vid, v in raw.items()}
    llm = DeepSeek(args.cap_usd, "e1_llm_usage.json")
    try:
        llm_pass(raw, recs, llm)
    except Budget as e:
        print(e)
    write_json("e1_names.json", {"videos": recs, "stats": stats(recs)})
    for kind, s in stats(recs).items():
        print(kind, s)
    by = Counter((where, n["method"]) for r in recs.values() for where in ("desc", "comment", "answers") for n in r[where])
    print("tên theo (nơi, cách rút):", dict(by))
    print("DeepSeek:", llm.usage)


if __name__ == "__main__":
    main()
