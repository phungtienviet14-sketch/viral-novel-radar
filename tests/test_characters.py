import json
from datetime import datetime, timezone

import httpx
import pytest

from vnradar.llm import chat, deepseek_llm
from vnradar.models import NovelIdea, SourceMatch, Video
from vnradar.source import characters as ch
from vnradar.source.hanviet import HanVietIndex, Readings, Row, load_source_rows
from vnradar.store import Store

SAT = datetime(2026, 12, 12, 8, 0, tzinfo=timezone.utc)      # thứ Bảy: thấp điểm cả ngày
MON_PEAK = datetime(2026, 12, 14, 7, 0, tzinfo=timezone.utc)
MON_OFF = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
USAGE = {"prompt_tokens": 1000, "completion_tokens": 200,
         "prompt_tokens_details": {"prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 1000}}


def row(n, **kw):
    return Row(kw.pop("title", f"书{n}"), "piaotia", f"https://www.piaotia.com/html/1/{n}/index.html", **kw)


def test_peak_hours():
    assert ch.is_peak(MON_PEAK)
    assert ch.is_peak(datetime(2026, 12, 14, 2, 30, tzinfo=timezone.utc))
    assert not ch.is_peak(MON_OFF)
    assert not ch.is_peak(datetime(2026, 12, 14, 4, 0, tzinfo=timezone.utc))
    assert not ch.is_peak(SAT)


def test_cost_uses_real_usage_and_peak_doubles():
    p = ch.Prices()
    off = p.cost(USAGE, peak=False)
    assert off == pytest.approx((1000 * 0.15 + 200 * 0.6) / 1e6)
    assert p.cost(USAGE, peak=True) == pytest.approx(off * 2)
    hit = {"prompt_tokens": 1000, "completion_tokens": 0,
           "prompt_tokens_details": {"prompt_cache_hit_tokens": 1000, "prompt_cache_miss_tokens": 0}}
    assert p.cost(hit, False) == pytest.approx(1000 * 0.003 / 1e6)
    # khối usage kiểu cũ (trường ở cấp trên) vẫn đọc được; thiếu thì coi toàn bộ là không trúng cache
    assert p.cost({"prompt_tokens": 100, "completion_tokens": 0}, False) == pytest.approx(100 * 0.15 / 1e6)


def test_worst_case_is_an_upper_bound():
    p = ch.Prices()
    assert p.worst(1000, 200, False) >= p.cost(USAGE, False)


def test_ledger_stops_before_cap_and_persists(tmp_path):
    path = tmp_path / "cost.json"
    book = ch.Ledger.open(path, cap_usd=0.001)
    book.add(USAGE, 0.0009)
    with pytest.raises(ch.BudgetExceeded):
        book.check(0.0002)
    again = ch.Ledger.open(path, cap_usd=0.001)
    assert again.spent_usd == pytest.approx(0.0009) and again.calls == 1


def test_clean_names_filters_shape_duplicates_and_text():
    raw = [{"name": "林风", "role": "main"}, {"name": "林风"}, {"name": "Lin Feng"}, {"name": "师"},
           {"name": "苏小小", "role": "boss"}, "叶凡", {"name": "约翰·史密斯"}, 7]
    assert ch.clean_names(raw) == [("林风", "main"), ("苏小小", "other"), ("叶凡", "other"), ("约翰·史密斯", "other")]
    assert ch.clean_names(raw, text="林风看着叶凡") == [("林风", "main"), ("叶凡", "other")]
    assert ch.clean_names("x") == []


def fake_llm(answers, prompts=None):
    it = iter(answers)

    def call(prompt):
        if prompts is not None:
            prompts.append(prompt)
        return json.dumps(next(it), ensure_ascii=False), USAGE
    return call


def run(tmp_path, rows, answers, *, texts=None, cap=1.0, when=SAT, **kw):
    book = ch.Ledger.open(tmp_path / "cost.json", cap)
    rep = ch.run(rows, texts=texts or {}, llm_call=fake_llm(answers, kw.pop("prompts", None)), ledger=book,
                 out=tmp_path / "chars.jsonl", prices=ch.Prices(), max_tokens=600, now=lambda: when, **kw)
    return rep, book, ch.load_catalog(tmp_path / "chars.jsonl")


def test_text_mode_keeps_only_names_in_text(tmp_path):
    r = row(1)
    rep, book, cat = run(tmp_path, [r], [{"characters": [{"name": "林风", "role": "main"}, {"name": "萧炎"}]}],
                         texts={r.url: "第一章 林风醒来。"})
    assert [c["name"] for c in cat[r.url]] == ["林风"]
    assert cat[r.url][0]["basis"] == "text"
    assert rep.calls == 1 and book.calls == 1 and rep.spent_usd > 0


def test_knowledge_mode_keeps_names_both_votes_agree(tmp_path):
    a, b = row(1, blurb="少年萧炎……"), row(2)
    first = {"works": [{"n": 1, "characters": [{"name": "萧炎", "role": "main"}, {"name": "药老"}, {"name": "瞎编"}]},
                       {"n": 2, "characters": [{"name": "叶凡"}]}]}
    second = {"works": [{"n": 1, "characters": [{"name": "药老"}]}, {"n": 2, "characters": []}]}
    rep, _, cat = run(tmp_path, [a, b], [first, second])
    assert {c["name"]: c["basis"] for c in cat[a.url]} == {"萧炎": "blurb", "药老": "knowledge"}
    assert cat[b.url] == []
    assert rep.calls == 2 and rep.works == 2 and rep.with_names == 1


def test_bad_json_records_nothing_but_counts_cost(tmp_path):
    r = row(1)
    book = ch.Ledger.open(tmp_path / "c.json", 1.0)
    rep = ch.run([r], texts={r.url: "林风"}, llm_call=lambda p: ("không phải json", USAGE), ledger=book,
                 out=tmp_path / "o.jsonl", prices=ch.Prices(), max_tokens=600, now=lambda: SAT)
    assert rep.works == 1 and rep.with_names == 0 and book.spent_usd > 0


def test_stops_at_cap_before_calling(tmp_path):
    rows = [row(n) for n in range(1, 4)]
    calls = []
    # trần đủ cho lượt đầu (xấu nhất), nhưng sau khi trừ chi phí thật thì không đủ cho lượt xấu nhất thứ hai
    worst = ch.Prices().worst(len(ch.TEXT_PROMPT) + 200, 600, False)
    cap = ch.Prices().cost(USAGE, False) + worst * 0.5
    assert worst <= cap
    rep, book, cat = run(tmp_path, rows, [{"characters": []}] * 3, texts={r.url: "林风" * 100 for r in rows},
                         cap=cap, prompts=calls)
    assert rep.stopped == "budget"
    assert len(calls) == 1 and len(cat) == 1
    assert book.spent_usd <= cap


def test_stops_when_peak_and_resumes_later(tmp_path):
    rows = [row(1), row(2)]
    rep, book, cat = run(tmp_path, rows, [], when=MON_PEAK)
    assert rep.stopped == "peak" and rep.calls == 0 and cat == {}
    rep2, _, cat2 = run(tmp_path, rows, [{"works": []}, {"works": []}], when=MON_OFF, batch=10)
    assert rep2.works == 2 and len(cat2) == 2
    # chạy lại: truyện đã làm được bỏ qua, không tốn lượt nào
    rep3, _, _ = run(tmp_path, rows, [], when=MON_OFF)
    assert rep3.works == 0 and rep3.calls == 0
    assert [r["stopped"] for r in ch.Ledger.open(tmp_path / "cost.json", 1).runs] == ["peak", "", ""]


def test_allow_peak_runs_at_double_price(tmp_path):
    r = row(1)
    rep, _, _ = run(tmp_path, [r], [{"characters": []}], texts={r.url: "x"}, when=MON_PEAK, allow_peak=True)
    assert rep.spent_usd == pytest.approx(ch.Prices().cost(USAGE, True))


def test_limit_is_preview(tmp_path):
    rows = [row(n) for n in range(1, 6)]
    rep, _, cat = run(tmp_path, rows, [{"characters": []}] * 2, texts={r.url: "x" for r in rows}, limit=2)
    assert rep.works == 2 and rep.stopped == "limit" and list(cat) == [rows[0].url, rows[1].url]


def test_priority_viral_then_library():
    plain, lib, viral = row(1), row(2, novel_id=5, translated_chapters=10), row(3)
    order = ch.priority([plain, lib, viral], {viral.url: 1000})
    assert order == [viral, lib, plain]


def test_viral_views_from_store():
    st = Store()
    v = Video(platform="youtube", video_id="abc", url="https://youtu.be/abc", views=500)
    st.upsert(v)
    idea = NovelIdea(video_key=v.key, title_vi="X")
    st.replace_ideas(v.key, [idea])
    st.save_match(SourceMatch(idea_key=idea.key, title_zh="书", source_site="piaotia",
                              source_url="https://www.piaotia.com/html/1/1/index.html", score=1, method="t"))
    assert ch.viral_views(st) == {"https://www.piaotia.com/html/1/1/index.html": 500}


def test_attach_and_load_source_rows(tmp_path):
    cat = tmp_path / "catalog.jsonl"
    cat.write_text(json.dumps(row(1)._asdict(), ensure_ascii=False) + "\n", encoding="utf-8")
    chars = tmp_path / "chars.jsonl"
    ch.append_results(chars, [ch.WorkResult(row(1).url, "书1", "", [{"name": "林风"}, {"name": "苏雪"}], "text")], "m", SAT)
    rows = load_source_rows(cat, tmp_path / "missing.jsonl", chars)
    assert rows[0].characters == "林风 苏雪"
    assert load_source_rows(cat, tmp_path / "missing.jsonl")[0].characters == ""


def test_character_names_boost_matching():
    readings = Readings({"林": {"lam"}, "风": {"phong"}, "神": {"than"}, "帝": {"de"}, "苏": {"to"}, "雪": {"tuyet"}})
    plain = Row("神帝", "piaotia", "u1", author="")
    named = plain._replace(url="u2", characters="林风 苏雪")
    idx = HanVietIndex([plain, named], readings)
    cands = idx.candidates("Thần Đế", characters_vi=["Lâm Phong"])
    assert cands[0].row.url == "u2" and cands[0].char_hits == 1


def test_deepseek_calls_flash_with_thinking_off():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}], "usage": USAGE})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    content, usage = chat("k", "json please", http=http)
    assert seen["model"] == "deepseek-flash" and seen["thinking"] == {"type": "disabled"}
    assert seen["response_format"] == {"type": "json_object"} and usage == USAGE
    assert deepseek_llm("k", client=http)("json") == "{}"
    assert seen["model"] == "deepseek-flash" and seen["thinking"] == {"type": "disabled"}


def test_cli_preview_then_peak_refusal(tmp_path, monkeypatch):
    from typer.testing import CliRunner
    from vnradar import cli, llm
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("VNR_DB", str(tmp_path / "v.db"))
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setenv("VNR_CATALOG", str(tmp_path / "catalog.jsonl"))
    monkeypatch.setenv("VNR_INDEX", str(tmp_path / "none.jsonl"))
    monkeypatch.setenv("VNR_CHARACTERS", str(tmp_path / "chars.jsonl"))
    (tmp_path / "catalog.jsonl").write_text("".join(json.dumps(row(n)._asdict(), ensure_ascii=False) + "\n"
                                                    for n in range(1, 4)), encoding="utf-8")
    (tmp_path / "text.jsonl").write_text(json.dumps({"url": row(1).url, "text": "林风醒来"}, ensure_ascii=False) + "\n",
                                         encoding="utf-8")
    sent = []
    monkeypatch.setattr(llm, "chat", lambda key, prompt, **kw: (sent.append(kw["model"]) or
                                                                json.dumps({"characters": [{"name": "林风"}]}), USAGE))
    monkeypatch.setattr(ch, "utc_now", lambda: SAT)
    r = CliRunner().invoke(cli.app, ["characters", "--max-cost-usd", "0.5", "--preview", "1", "--text", "text.jsonl"])
    assert r.exit_code == 0, r.output
    assert "书1:" in r.output and "ước" in r.output and "đủ số truyện" in r.output
    assert sent == ["deepseek-flash"]
    assert ch.load_catalog(tmp_path / "chars.jsonl")[row(1).url][0]["name"] == "林风"
    assert json.loads((tmp_path / "data" / "characters.cost.json").read_text())["calls"] == 1
    monkeypatch.setattr(ch, "utc_now", lambda: MON_PEAK)
    r = CliRunner().invoke(cli.app, ["characters", "--max-cost-usd", "0.5"])
    assert r.exit_code == 2 and "cao điểm" in r.output and sent == ["deepseek-flash"]
    r = CliRunner().invoke(cli.app, ["characters"])
    assert r.exit_code != 0       # thiếu trần chi tiêu thì không chạy
