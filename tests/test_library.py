"""Nối ngược từ web dịch: trạng thái bản dịch, link cho trả lời, và đề xuất chỉ cho truyện chưa có trong thư viện."""
import json

from typer.testing import CliRunner

from vnradar.cli import app
from vnradar.comment.moderation import DraftQueue
from vnradar.handoff.translator import proposal_rows, write_proposals_jsonl
from vnradar.models import NovelIdea, SourceMatch, Stage, Video
from vnradar.pipeline import match_states
from vnradar.reply.flow import Comment, plan_replies
from vnradar.source.hanviet import Row, load_rows
from vnradar.source.library import Library
from vnradar.store import Store

IN_LIB = Row("斗破苍穹", "piaotia", "https://p/1", "天蚕土豆", "简介", "Đấu Phá", 7, 900, 120, "https://web.test/truyen/dau-pha-7")
EMPTY = Row("凡人修仙传", "piaotia", "https://p/2", "忘语", "", "", 8, 50, 0, "https://web.test/truyen/pham-nhan-8")
NEW = [("https://p/3", "遮天", "辰东")]


def seeded():
    s = Store()
    for i, (url, zh, author) in enumerate([("https://p/1", "斗破苍穹", ""), ("https://p/2", "凡人修仙传", ""), NEW[0]]):
        v = Video(platform="youtube", video_id=f"v{i}", url=f"https://www.youtube.com/watch?v=v{i}")
        s.upsert(v)
        v = s.get(v.key)
        v.stage = Stage.SOURCE_MATCHED
        s.save(v)
        idea = NovelIdea(video_key=v.key, title_vi=f"Truyện {i}", genre="huyền huyễn", confidence=0.9)
        s.replace_ideas(v.key, [idea])
        s.save_match(SourceMatch(idea_key=idea.key, title_zh=zh, source_site="piaotia", source_url=url, score=0.9, method="hanviet"))
    return s


def test_library_states_and_reply_link():
    lib = Library([IN_LIB, EMPTY])
    done, empty, missing = lib.state("https://p/1"), lib.state("https://p/2"), lib.state("https://p/9")
    assert (done.state, empty.state, missing.state) == ("translated", "in_library", "not_in_library")
    assert done.link_for_reply() == ("https://web.test/truyen/dau-pha-7", 120)
    assert empty.link_for_reply() == (None, 0) and missing.link_for_reply() == (None, 0)
    assert done.link_for_reply(min_chapters=500) == (None, 120)      # chưa đủ chương thì không đưa link
    assert "https://p/1" in lib and "https://p/2" in lib and "https://p/9" not in lib


def test_reply_uses_the_real_translation_link_only_when_translated():
    s = seeded()
    lib = Library([IN_LIB, EMPTY])
    [(k, m, state)] = [t for t in match_states(s, lib) if t[1].source_url == "https://p/1"]
    v = s.get(k.split("#")[0])
    ideas = s.ideas_of(v.key)
    url, n = state.link_for_reply()
    ids = plan_replies(DraftQueue(s, 5, True), v, ideas, url, [Comment("c1", "truyện này tên gì vậy ad", 0)], n)
    assert len(ids) == 1 and "https://web.test/truyen/dau-pha-7" in s.get_draft(ids[0]).text

    [(k2, m2, st2)] = [t for t in match_states(s, lib) if t[1].source_url == "https://p/2"]
    v2 = s.get(k2.split("#")[0])
    url2, n2 = st2.link_for_reply()
    assert plan_replies(DraftQueue(s, 5, True), v2, s.ideas_of(v2.key), url2, [Comment("c2", "tên truyện gì vậy", 0)], n2) == []


def test_proposals_skip_library_and_carry_evidence(tmp_path):
    s = seeded()
    rows = [IN_LIB, EMPTY, Row("遮天", "piaotia", "https://p/3", "辰东", "x" * 1000)]
    [p] = proposal_rows(s, rows, Library(rows))
    assert p["source_url"] == "https://p/3" and p["author"] == "辰东" and len(p["blurb"]) == 300
    assert p["evidence"]["videos"] == ["https://www.youtube.com/watch?v=v2"] and p["evidence"]["method"] == "hanviet"
    out = tmp_path / "o" / "p.jsonl"
    assert write_proposals_jsonl([p], out) == 1
    assert json.loads(out.read_text(encoding="utf-8"))["title_zh"] == "遮天"


def test_load_rows_reads_library_columns_and_old_files(tmp_path):
    f = tmp_path / "c.jsonl"
    f.write_text(json.dumps({"title_zh": "甲", "site": "p", "url": "https://p/1", "novel_id": 5, "translated_chapters": 3,
                             "total_chapters": 9, "web_url": "https://w/1"}) + "\n"
                 + json.dumps({"title_zh": "乙", "site": "p", "url": "https://p/2"}) + "\n", encoding="utf-8")
    a, b = load_rows(f)
    assert (a.novel_id, a.translated_chapters, a.web_url) == (5, 3, "https://w/1") and (b.novel_id, b.web_url) == (0, "")


def test_cli_links_and_handoff_jsonl(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("VNR_DB", str(tmp_path / "v.db"))
    monkeypatch.setenv("VNR_OUTBOX", str(tmp_path / "out"))
    monkeypatch.setenv("VNR_CATALOG", str(tmp_path / "cat.jsonl"))
    (tmp_path / "cat.jsonl").write_text("".join(json.dumps(r._asdict(), ensure_ascii=False) + "\n" for r in [IN_LIB, EMPTY]), encoding="utf-8")
    s = seeded_file(tmp_path / "v.db")
    r = CliRunner().invoke(app, ["links"])
    assert r.exit_code == 0 and "translated 120 chương https://web.test/truyen/dau-pha-7" in r.output and "in_library" in r.output
    assert "not_in_library" in r.output
    r = CliRunner().invoke(app, ["handoff", "--jsonl", str(tmp_path / "p.jsonl"), "--no-check"])   # test không gọi mạng
    assert r.exit_code == 0, r.output
    [line] = (tmp_path / "p.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(line)["source_url"] == "https://p/3"
    del s


def seeded_file(path):
    s = Store(str(path))
    mem = seeded()
    for stage in (Stage.SOURCE_MATCHED,):
        for v in mem.by_stage(stage):
            s.upsert(v)
            s.save(v)
            s.replace_ideas(v.key, mem.ideas_of(v.key))
            for i in mem.ideas_of(v.key):
                s.save_match(mem.match_of(i.key))
    return s
