import json

from vnradar.models import NovelIdea, Stage, Video
from vnradar.pipeline import step_match
from vnradar.source.finder import CatalogIndex
from vnradar.source.hanviet import (HanVietIndex, Readings, Row, decide, evaluate, find_source_hv, fold, load_rows,
                                    name_in_text, translate_titles,
                                    pick_with_llm)
from vnradar.store import Store

# Bảng Hán Việt nhỏ cho test; bản thật đọc từ Unihan_Readings.txt (kVietnamese).
R = Readings({
    "凡": {"pham"}, "人": {"nhan"}, "修": {"tu"}, "仙": {"tien"}, "传": {"truyen", "truyen"}, "傳": {"truyen"},
    "斗": {"dau"}, "破": {"pha"}, "苍": {"thuong"}, "穹": {"khung"},
    "我": {"nga", "ngo"}, "在": {"tai"}, "神": {"than"}, "话": {"thoai"}, "世": {"the"}, "界": {"gioi"},
    "忘": {"vong"}, "语": {"ngu"},
})
ROWS = [
    Row("凡人修仙传", "piaotia", "https://p/1", "忘语", "韩立从山村走入修仙界"),
    Row("斗破苍穹", "piaotia", "https://p/2", "天蚕土豆"),
    Row("凡人修仙", "piaotia", "https://p/3"),
    Row("我在神话世界", "piaotia", "https://p/4"),
]
IDX = HanVietIndex(ROWS, R)


def idea(title, premise="", **kw):
    return NovelIdea(video_key="youtube:a", title_vi=title, premise=premise, **kw)


def test_fold_strips_vietnamese_marks():
    assert fold("Phàm Nhân Tu Tiên Truyện Đấu") == "pham nhan tu tien truyen dau"


def test_hanviet_title_matches_real_catalog_row_even_with_extra_word():
    m = find_source_hv(idea("Phàm Nhân Tu Tiên Truyện"), IDX)
    assert (m.title_zh, m.method) == ("凡人修仙传", "hanviet") and m.score == 1.0


def test_unique_exact_wins_over_longer_prefix_neighbour_but_close_scores_go_to_review():
    top = IDX.candidates("Phàm Nhân Tu Tiên")                      # 凡人修仙 trùng khít (1.0), 凡人修仙传 0.89
    assert [c.row.title_zh for c in top][:2] == ["凡人修仙", "凡人修仙传"]
    assert decide(top).row.title_zh == "凡人修仙"
    twin = HanVietIndex([Row("凡人修仙", "a", "u1"), Row("凡人修仙", "b", "u2")], R)
    assert decide(twin.candidates("Phàm Nhân Tu Tiên")) is None   # hai bản trùng khít, không có tác giả: để người duyệt


def test_translated_by_meaning_or_korean_title_returns_none_not_a_guess():
    assert find_source_hv(idea("Ta Ở Thế Giới Thần Thoại Làm Pháp Sư"), IDX) is None
    assert find_source_hv(idea("Kẻ Săn Hầm Ngục Cấp S"), IDX) is None


def test_short_two_char_title_needs_author_to_be_accepted():
    idx = HanVietIndex([Row("忘语", "piaotia", "https://p/9")], R)
    assert find_source_hv(idea("Vong Ngữ"), idx) is None            # chỉ 2 chữ khớp: quá dễ trùng
    idx2 = HanVietIndex([Row("斗破", "piaotia", "https://p/9", "忘语")], R)
    assert find_source_hv(idea("Đấu Phá"), idx2, author_vi="Vong Ngữ").title_zh == "斗破"


def test_author_breaks_tie_between_two_candidates():
    rows = [Row("凡人修仙", "a", "https://a/1", "天蚕土豆"), Row("凡人修仙", "b", "https://b/1", "忘语")]
    c = HanVietIndex(rows, R).candidates("Phàm Nhân Tu Tiên", author_vi="Vong Ngữ")
    assert c[0].row.site == "b" and c[0].author_hit


def test_llm_may_only_choose_from_candidates():
    cands = IDX.candidates("Phàm Nhân Tu Tiên")
    i = idea("Phàm Nhân Tu Tiên", "Người thường từ làng núi bước vào giới tu tiên")
    seen = {}

    def llm(prompt):
        seen["p"] = prompt
        return json.dumps({"choice": 2})
    assert pick_with_llm(i, cands, llm).row.title_zh == "凡人修仙传"
    assert "凡人修仙传" in seen["p"] and "KHÔNG tự nghĩ ra" in seen["p"]
    for bad in ['{"choice": 9}', '{"choice": null}', "không phải json", '{"choice": true}', '{"choice": "凡人修仙传"}']:
        assert pick_with_llm(i, cands, lambda p, bad=bad: bad) is None


def test_llm_not_called_when_hanviet_already_confident():
    def boom(p):
        raise AssertionError("không được gọi LLM khi đã chắc")
    assert find_source_hv(idea("Đấu Phá Thương Khung"), IDX, llm=boom).title_zh == "斗破苍穹"


def test_pipeline_prefers_hanviet_over_llm_guess_and_records_method():
    s = Store()
    s.upsert(Video(platform="youtube", video_id="a", url="https://www.youtube.com/watch?v=a"))
    v = s.by_stage(Stage.DISCOVERED)[0]
    v.stage = Stage.IDEA_EXTRACTED
    s.save(v)
    # DeepSeek đoán sai tên Trung (dịch ngược tên Việt); Hán Việt vẫn tìm đúng
    s.replace_ideas(v.key, [idea("Phàm Nhân Tu Tiên Truyện", title_zh_guess="平凡人修仙记")])
    cat = CatalogIndex([(r.title_zh, r.site, r.url) for r in ROWS])
    assert step_match(s, cat, hv=IDX) == 1
    m = s.match_of("youtube:a#0")
    assert (m.title_zh, m.method) == ("凡人修仙传", "hanviet")


def test_unihan_loader_reads_kvietnamese_and_borrows_from_traditional_variant(tmp_path):
    r = tmp_path / "Unihan_Readings.txt"
    r.write_text("# c\nU+4F20\tkMandarin\tchuán\nU+5C0B\tkVietnamese\ttầm\nU+50B3\tkVietnamese\ttruyền truyện\n", encoding="utf-8")
    v = tmp_path / "Unihan_Variants.txt"
    v.write_text("U+4F20\tkTraditionalVariant\tU+50B3\n", encoding="utf-8")
    t = Readings.from_unihan(r, v)
    assert t.of("尋") == {"tam"} and t.of("傳") == {"truyen"} and t.of("传") == {"truyen"}
    assert Readings.from_unihan(r).of("传") == set()                # thiếu bảng biến thể: chữ giản thể không có âm


def test_load_rows_accepts_old_and_new_jsonl(tmp_path):
    p = tmp_path / "c.jsonl"
    p.write_text('{"title_zh":"斗破苍穹","site":"piaotia","url":"u"}\n{"title_zh":"x","site":"s","url":"v","author":"a","blurb":"b"}\n', encoding="utf-8")
    assert [r.author for r in load_rows(p)] == ["", "a"]


# ---------- bằng chứng độc lập, dịch nghĩa, đánh giá ----------
R2 = Readings({**R.table, "韩": {"han"}, "立": {"lap"}, "叶": {"diep"}, "春": {"xuan"}, "秋": {"thu"}, "光": {"quang"}, "脑": {"nao"}})


def test_character_and_author_rescue_a_renamed_novel():
    # tên Việt bị đổi hẳn, nhưng tác giả + nhân vật phiên âm Hán Việt vẫn khớp; tên truyện chỉ khớp vừa
    rows = [Row("凡人修仙传", "p", "https://p/1", "忘语", "韩立从山村走入修仙界"), Row("斗破苍穹", "p", "https://p/2", "天蚕土豆", "")]
    idx = HanVietIndex(rows, R2)
    c = idx.candidates("Tu Tiên Truyện", author_vi="Vong Ngữ", characters_vi=["Hàn Lập"])
    assert c[0].row.url == "https://p/1" and c[0].author_hit and c[0].char_hits == 1
    assert decide(c).row.url == "https://p/1"
    # thiếu tên nhân vật thì không đủ bằng chứng độc lập để tự chấp nhận
    assert decide(idx.candidates("Tu Tiên Truyện", author_vi="Vong Ngữ")) is None


def test_character_name_needs_two_syllables_and_exact_order():
    assert not name_in_text(["han"], "韩立", R2)
    assert not name_in_text(["lap", "han"], "韩立", R2)
    assert name_in_text(["han", "lap"], "他叫韩立。", R2)


def test_meaning_translated_title_matches_via_offline_translation():
    rows = [Row("我有一本生死簿", "p", "https://p/5", title_vi="Ta Có Một Quyển Sổ Sinh Tử")]
    idx = HanVietIndex(rows, R2)
    c = idx.candidates("Ta có một cuốn sổ sinh tử")
    assert c and c[0].row.url == "https://p/5" and 0.5 <= c[0].title_score <= 0.9


def test_translate_titles_skips_bad_batches_and_never_overwrites():
    rows = [Row("甲", "s", "u1"), Row("乙", "s", "u2"), Row("丙", "s", "u3", title_vi="Đã có")]
    ok = translate_titles(rows, lambda p: json.dumps({"titles": ["A", "B"]}))
    assert [r.title_vi for r in ok] == ["A", "B", "Đã có"]
    assert [r.title_vi for r in translate_titles(rows, lambda p: json.dumps({"titles": ["chỉ một"]}))] == ["", "", "Đã có"]
    assert [r.title_vi for r in translate_titles(rows, lambda p: "rác")] == ["", "", "Đã có"]


def test_translate_titles_rejects_echoed_chinese_and_retries_it_later():
    rows = [Row("甲", "s", "u1"), Row("乙", "s", "u2", title_vi="乙")]     # "乙": bản dịch hỏng từ lần trước
    echoed = translate_titles(rows, lambda p: json.dumps({"titles": ["甲", "B"]}))
    assert [r.title_vi for r in echoed] == ["", "B"]


def test_evaluate_counts_right_wrong_review_and_absent():
    idx = HanVietIndex(ROWS, R)
    gold = [
        {"title_vi": "Đấu Phá Thương Khung", "expected_url": "https://p/2"},          # đúng, tự chấp nhận
        {"title_vi": "Đấu Phá Thương Khung", "expected_url": "https://p/1"},          # sai đáp án
        {"title_vi": "Kẻ Săn Hầm Ngục", "expected_url": None},                         # vắng: phải từ chối
        {"title_vi": "Phàm Nhân Tu Tiên Truyện Mới", "expected_url": "https://p/1"},   # có đáp án nhưng chưa tự chấp nhận
    ]
    r = evaluate(gold, idx)
    assert (r["accepted_right"], r["accepted_wrong"], r["rejected_right"]) == (1, 1, 1)
    assert r["precision"] == 0.5 and r["n"] == 4
