"""`vnradar solve` và `vnradar export-solutions`: dòng JSON cho web tim-truyen (khuôn mục 12.3), không gọi mạng."""
import json
import subprocess
from datetime import datetime, timedelta, timezone

import pytest
from typer.testing import CliRunner

from vnradar import cli
from vnradar.ideas.extractor import description_hints
from vnradar.models import NovelIdea, SourceMatch, Stage, TranslationCheck, TranslationLink, Unmatched, Video
from vnradar.pipeline import dismiss
from vnradar.solutions import (BadURL, Catalog, export_rows, parse_video_url, rank_links, solve_url, video_row,
                               ytdlp_metadata)
from vnradar.source.finder import CatalogIndex
from vnradar.source.hanviet import HanVietIndex, Readings, Row
from vnradar.store import Store

NOW = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)
R = Readings({"斗": {"dau"}, "破": {"pha"}, "苍": {"thuong"}, "穹": {"khung"}, "天": {"thien"}, "蚕": {"tam"},
              "土": {"tho"}, "豆": {"dau"}, "萧": {"tieu"}, "炎": {"viem"}, "凡": {"pham"}, "人": {"nhan"}})
ROWS = [Row("斗破苍穹", "piaotia", "https://p/2", "天蚕土豆", "萧炎", total_chapters=1648),
        Row("凡人", "piaotia", "https://p/9", "")]
VID = "dQw4w9WgXcQ"


def cat(rows=ROWS):
    return Catalog(rows, HanVietIndex(rows, R))


def store_with(stage=Stage.SOURCE_MATCHED, ideas=1, **video):
    s = Store()
    v = Video(platform="youtube", video_id=VID, url=f"https://www.youtube.com/watch?v={VID}", title="Review truyện hay",
              channel="Kênh A", views=12000, published_at=NOW - timedelta(hours=10), **video)
    s.upsert(v)
    v.stage = stage
    s.save(v)
    s.replace_ideas(v.key, [NovelIdea(video_key=v.key, idx=i, title_vi="Đấu Phá Thương Khung", author_vi="Thiên Tằm Thổ Đậu",
                                      characters_vi=["Tiêu Viêm"]) for i in range(ideas)])
    return s, v


def match(s, v, idx=0, **kw):
    base = dict(idea_key=f"{v.key}#{idx}", title_zh="斗破苍穹", source_site="piaotia", source_url="https://p/2",
                score=1.0, method="hanviet", title_score=1.0, author_hit=True, char_hits=1)
    s.save_match(SourceMatch(**{**base, **kw}))


# ---------- link video ----------
@pytest.mark.parametrize("url,want", [
    (f"https://www.youtube.com/watch?v={VID}&t=3", ("youtube", VID, f"https://www.youtube.com/watch?v={VID}")),
    (f"http://youtu.be/{VID}?si=x", ("youtube", VID, f"https://www.youtube.com/watch?v={VID}")),
    (f"https://m.youtube.com/shorts/{VID}", ("youtube", VID, f"https://www.youtube.com/shorts/{VID}")),
    (f"https://youtube.com/live/{VID}", ("youtube", VID, f"https://www.youtube.com/watch?v={VID}")),
    ("https://www.tiktok.com/@kenh.a/video/7412345678901234567?lang=vi",
     ("tiktok", "7412345678901234567", "https://www.tiktok.com/@kenh.a/video/7412345678901234567")),
    ("https://vm.tiktok.com/ZMabc123/", ("tiktok", "", "https://vm.tiktok.com/ZMabc123/")),
])
def test_parse_video_url(url, want):
    assert parse_video_url(url) == want


@pytest.mark.parametrize("url", ["https://evil.com/watch?v=dQw4w9WgXcQ", "ftp://youtube.com/watch?v=dQw4w9WgXcQ",
                                 "https://www.youtube.com/watch?v=short", "https://127.0.0.1/x", "javascript:alert(1)",
                                 "https://www.youtube.com.evil.com/watch?v=dQw4w9WgXcQ", "https://www.tiktok.com/@a"])
def test_parse_video_url_rejects(url):
    with pytest.raises(BadURL):
        parse_video_url(url)


# ---------- mức kết quả ----------
def test_solved_needs_score_and_two_kinds_of_evidence_and_carries_links():
    s, v = store_with()
    match(s, v)
    s.save_translation(TranslationCheck(novel_key="斗破苍穹", title_vi="Đấu Phá Thương Khung", title_zh="斗破苍穹", status="found", links=[
        TranslationLink(site="b", url="https://b.vn/dau-pha", title="Đấu Phá Thương Khung", chapters=800, state="ongoing"),
        TranslationLink(site="a", url="https://a.vn/dpk", title="Đấu Phá Thương Khung", chapters=1648, state="full",
                        confidence="high"),
        TranslationLink(site="c", url="https://c.vn/x", title="Đấu Phá", author="người khác", confidence="low"),
        TranslationLink(site="d", url="http://d.vn/x", title="Đấu Phá Thương Khung", chapters=2000),
    ]))
    row = video_row(s, v, cat(), NOW)
    assert row["status"] == "solved" and row["confidence"] == 1.0 and row["viral_score"] == 1200.0
    assert row["url"] == f"https://www.youtube.com/watch?v={VID}" and row["title_seen"] == "Review truyện hay"
    assert row["evidence"]["kinds"] == ["tên truyện", "tác giả", "tên nhân vật"]
    [c] = row["candidates"]
    assert (c["title_zh"], c["author_zh"], c["chapters_origin"], c["origin"]) == ("斗破苍穹", "天蚕土豆", 1648, "piaotia")
    assert c["title_hv"] == "Đấu Phá Thương Khung" and c["author_hv"] == "Thiên Tằm Thổ Đậu"
    assert [x["url"] for x in c["links"]] == ["https://a.vn/dpk", "https://b.vn/dau-pha"]   # đủ chương trước; bỏ low và http
    assert c["links"][0] == {"url": "https://a.vn/dpk", "host": "a.vn", "chapters": 1648, "kind": "unknown",
                             "title_seen": "Đấu Phá Thương Khung", "state": "full"}
    assert {"kind": "character", "name": "Tiêu Viêm"} in c["names"]


def test_title_alone_is_only_a_candidate_never_solved():
    s, v = store_with()
    match(s, v, author_hit=False, char_hits=0, score=0.95)
    row = video_row(s, v, cat(), NOW)
    assert row["status"] == "candidates" and row["confidence"] <= 0.89 and row["candidates"][0]["score"] <= 0.89


def test_llm_guessed_chinese_name_never_solved():
    s, v = store_with()
    match(s, v, method="name", title_score=None, author_hit=None, char_hits=None)
    assert video_row(s, v, Catalog(ROWS), NOW)["status"] == "candidates"


def test_old_match_without_evidence_is_recomputed_from_catalog():
    s, v = store_with()
    match(s, v, title_score=None, author_hit=None, char_hits=None)
    assert video_row(s, v, cat(), NOW)["status"] == "solved"
    assert video_row(s, v, Catalog(ROWS), NOW)["status"] == "candidates"      # không có chỉ mục: thận trọng


def test_human_answer_is_solved():
    s, v = store_with()
    match(s, v, method="manual", score=1.0, title_score=None, author_hit=None, char_hits=None)
    row = video_row(s, v, Catalog(), NOW)
    assert row["status"] == "solved" and row["candidates"][0]["reason"] == "Người duyệt đã xác nhận"


def test_unmatched_queue_maps_to_candidates_not_found_and_not_novel():
    s, v = store_with()
    s.save_unmatched(Unmatched(idea_key=f"{v.key}#0", video_key=v.key, reason="ambiguous", candidates=[
        {"title_zh": "斗破苍穹", "author": "天蚕土豆", "site": "piaotia", "url": "https://p/2", "score": 0.95, "author_hit": True},
        {"title_zh": "凡人", "site": "piaotia", "url": "https://p/9", "score": 0.5}]))
    row = video_row(s, v, cat(), NOW)
    assert row["status"] == "candidates" and [c["title_zh"] for c in row["candidates"]] == ["斗破苍穹"]
    assert row["candidates"][0]["score"] == 0.89 and row["evidence"]["reason"] == "ambiguous"
    s.save_unmatched(Unmatched(idea_key=f"{v.key}#0", video_key=v.key, reason="not_in_catalog"))
    assert video_row(s, v, cat(), NOW)["status"] == "not_found"
    dismiss(s, f"{v.key}#0", "truyện tranh")
    assert video_row(s, v, cat(), NOW)["status"] == "not_novel"


def test_unprocessed_rejected_and_skipped_videos():
    s, v = store_with(stage=Stage.DISCOVERED, ideas=0)
    assert video_row(s, v, cat(), NOW) is None
    v.stage = Stage.REJECTED
    s.save(v)
    assert video_row(s, v, cat(), NOW)["status"] == "not_found"
    v.skip = "phim"
    assert video_row(s, v, cat(), NOW)["status"] == "not_novel"
    s2, v2 = store_with(stage=Stage.IDEA_EXTRACTED)
    assert video_row(s2, v2, cat(), NOW) is None                  # ý tưởng chưa tra: chưa xuất


def test_video_naming_two_stories_offers_both():
    s, v = store_with(ideas=2)
    match(s, v, 0)
    match(s, v, 1, title_zh="凡人", source_url="https://p/9")
    row = video_row(s, v, cat(), NOW)
    assert row["status"] == "candidates" and {c["title_zh"] for c in row["candidates"]} == {"斗破苍穹", "凡人"}
    assert row["evidence"]["note"] == "video nhắc 2 truyện"


def test_rank_links_uses_origin_chapters():
    check = TranslationCheck(novel_key="x", status="found", links=[
        TranslationLink(site="a", url="https://a.vn/1", title="t", chapters=100),
        TranslationLink(site="b", url="https://b.vn/1", title="t", chapters=80, state="full")])
    assert [x["host"] for x in rank_links(check, 100)] == ["a.vn", "b.vn"]
    assert rank_links(None) == []


# ---------- xuất ----------
def test_export_only_changed_rows_until_marked():
    s, v = store_with()
    match(s, v)
    rows, sigs = export_rows(s, cat(), now=NOW)
    assert len(rows) == 1 and list(sigs) == [v.key]
    s.mark_exported(sigs)
    assert export_rows(s, cat(), now=NOW + timedelta(hours=5))[0] == []       # lượt xem đổi không tính là đổi
    assert len(export_rows(s, cat(), changed_only=False, now=NOW)[0]) == 1
    s.save_translation(TranslationCheck(novel_key="斗破苍穹", title_zh="斗破苍穹", status="found",
                                        links=[TranslationLink(site="a", url="https://a.vn/1", title="t", chapters=5)]))
    assert len(export_rows(s, cat(), now=NOW)[0]) == 1                       # có link mới: xuất lại


def test_export_since_filters_by_processing_time():
    s, v = store_with(transcript_at=NOW - timedelta(days=3))
    match(s, v)
    assert export_rows(s, cat(), since=NOW - timedelta(days=1))[0] == []
    assert len(export_rows(s, cat(), since=NOW - timedelta(days=5))[0]) == 1


def test_export_cli_writes_jsonl_and_marks(tmp_path, monkeypatch):
    db = tmp_path / "vnr.db"
    s = Store(str(db))
    v = Video(platform="youtube", video_id=VID, url=f"https://www.youtube.com/watch?v={VID}", stage=Stage.REJECTED)
    s.upsert(v)
    for k, val in {"VNR_DB": str(db), "VNR_CATALOG": str(tmp_path / "none.jsonl"), "VNR_INDEX": str(tmp_path / "n2.jsonl")}.items():
        monkeypatch.setenv(k, val)
    out = tmp_path / "out" / "sol.jsonl"
    r = CliRunner().invoke(cli.app, ["export-solutions", "--out", str(out)])
    assert r.exit_code == 0, r.output
    assert json.loads(out.read_text(encoding="utf-8"))["status"] == "not_found"
    CliRunner().invoke(cli.app, ["export-solutions", "--out", str(out)])
    assert out.read_text(encoding="utf-8") == ""                              # lần hai: không có gì mới


# ---------- giải một video ----------
def never(*a, **k):
    raise AssertionError("không được gọi")


def meta(description="", title="Review truyện hay"):
    return lambda url: Video(platform="youtube", video_id=VID, url=f"https://www.youtube.com/watch?v={VID}", title=title,
                             channel="Kênh A", description=description, views=500, published_at=NOW - timedelta(hours=5))


def test_description_alone_solves_without_reading_the_video():
    s = Store()
    row = solve_url(s, f"https://youtu.be/{VID}", index=CatalogIndex([]), cat=cat(), extractors=[never],
                    fetch_meta=meta("Hay lắm\nTên truyện: Đấu Phá Thương Khung\nTác giả: Thiên Tằm Thổ Đậu\n#review"), now=NOW)
    assert row["status"] == "solved" and row["candidates"][0]["title_zh"] == "斗破苍穹"
    assert row["evidence"]["description"] and s.get(f"youtube:{VID}").stage == Stage.SOURCE_MATCHED
    again = solve_url(s, f"https://www.youtube.com/watch?v={VID}", index=CatalogIndex([]), cat=cat(), extractors=[never],
                      fetch_meta=never, now=NOW)
    assert again == row                                                        # đã giải trước: trả ngay


def test_transcript_path_when_description_is_silent():
    s = Store()
    seen = []
    row = solve_url(s, f"https://youtu.be/{VID}", index=CatalogIndex([(r.title_zh, r.site, r.url) for r in ROWS]),
                    cat=cat(), extractors=[lambda u: seen.append(u) or "hôm nay kể truyện 《斗破苍穹》 rất hay"],
                    fetch_meta=meta(), now=NOW)
    assert seen and row["status"] == "candidates" and row["candidates"][0]["title_zh"] == "斗破苍穹"


def test_film_is_not_novel_and_nothing_found_is_not_found():
    s = Store()
    row = solve_url(s, f"https://youtu.be/{VID}", index=CatalogIndex([]), cat=cat(), extractors=[never],
                    fetch_meta=meta(title="Review phim hay nhất"), now=NOW)
    assert row["status"] == "not_novel" and row["evidence"] == {"skip": "phim"}
    s2 = Store()
    row = solve_url(s2, f"https://youtu.be/{VID}", index=CatalogIndex([]), cat=cat(), extractors=[lambda u: None],
                    fetch_meta=lambda u: None, now=NOW)
    assert row["status"] == "not_found" and row["candidates"] == []


def test_fresh_keeps_human_answer():
    s, v = store_with()
    match(s, v, method="manual", title_score=None, author_hit=None, char_hits=None)
    row = solve_url(s, v.url, index=CatalogIndex([]), cat=cat(), extractors=[lambda u: None], fetch_meta=lambda u: None,
                    fresh=True, now=NOW)
    assert s.match_of(f"{v.key}#0").method == "manual" and row["status"] in ("solved", "not_found")


def test_find_links_is_called_after_match():
    s = Store()
    calls = []
    solve_url(s, f"https://youtu.be/{VID}", index=CatalogIndex([]), cat=cat(), extractors=[never],
              fetch_meta=meta("Tên truyện: Đấu Phá Thương Khung\nTác giả: Thiên Tằm Thổ Đậu"),
              find_links=lambda st, v: calls.append(v.key), now=NOW)
    assert calls == [f"youtube:{VID}"]


def test_description_hints():
    assert description_hints("Tên truyện: Tiên Nghịch (仙逆)\nTác giả: Nhĩ Căn") == {
        "title_zh_guess": "仙逆", "title_vi": "Tiên Nghịch", "author_vi": "Nhĩ Căn"}
    assert description_hints("Đăng ký kênh nhé, truyện hay lắm") == {}
    assert description_hints("Tác giả: ai đó") == {}                           # chỉ tác giả, không có tên: bỏ


def test_ytdlp_metadata_reads_json_and_failure_is_none():
    out = {"id": VID, "title": "T", "channel": "K", "description": "D", "view_count": 9, "duration": 50,
           "upload_date": "20261201", "webpage_url": f"https://www.youtube.com/watch?v={VID}"}
    ok = lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, json.dumps(out), "")  # noqa: E731
    v = ytdlp_metadata(f"https://youtu.be/{VID}", runner=ok)
    assert (v.title, v.channel, v.views, v.kind, v.url) == ("T", "K", 9, "short", f"https://www.youtube.com/shorts/{VID}")
    assert v.published_at == datetime(2026, 12, 1, tzinfo=timezone.utc)
    bad = lambda cmd, **k: subprocess.CompletedProcess(cmd, 1, "", "ERROR")  # noqa: E731
    assert ytdlp_metadata(f"https://youtu.be/{VID}", runner=bad) is None


def test_solve_cli_prints_one_json_line_and_rejects_bad_links(tmp_path, monkeypatch):
    for k, val in {"VNR_DB": str(tmp_path / "vnr.db"), "VNR_CATALOG": str(tmp_path / "none.jsonl"),
                   "VNR_INDEX": str(tmp_path / "n2.jsonl")}.items():
        monkeypatch.setenv(k, val)
    monkeypatch.setattr(cli, "ytdlp_metadata", meta("Tên truyện: Kiếm Lai"))
    for name in ("captions_extractor", "asr_extractor", "ocr_extractor"):
        monkeypatch.setattr(cli, name, lambda u: None)
    r = CliRunner().invoke(cli.app, ["solve", "--json", f"https://youtu.be/{VID}"])
    assert r.exit_code == 0, r.output
    lines = [x for x in r.stdout.splitlines() if x.strip()]
    assert len(lines) == 1 and json.loads(lines[0])["status"] == "not_found"
    bad = CliRunner().invoke(cli.app, ["solve", "--json", "https://evil.com/x"])
    assert bad.exit_code == 2 and bad.stdout.strip() == ""


def test_vnr_home_moves_to_the_radar_folder(tmp_path, monkeypatch):
    home = tmp_path / "radar"
    home.mkdir()
    (home / ".env").write_text("VNR_DB=data/home.db\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("VNR_DB", raising=False)
    monkeypatch.setenv("VNR_HOME", str(home))
    s, _ = cli._ctx()
    assert s.db == "data/home.db" and (home / "data" / "home.db").exists()
