"""Phép thử E1..E5 (experiments/): chỉ kiểm phần thuần và phần gọi mạng qua MockTransport."""
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))

import common  # noqa: E402
import e1_names  # noqa: E402
import e2_channels  # noqa: E402
import e3_sites  # noqa: E402
import e4_fanqie  # noqa: E402
import e5_compare  # noqa: E402
import names  # noqa: E402


@pytest.mark.parametrize("text,kind", [
    ("cho xin tên truyện với", "story"),
    ("phim gì vậy ad", "film"),
    ("tên diễn viên nam là gì", None),
    ("video hay quá", None),
])
def test_question_kind(text, kind):
    assert names.question_kind(text) == kind


def test_labelled_title_drops_hashtags():
    assert names.labelled_titles("Tên truyện: Tiên Nghịch #review") == ["Tiên Nghịch"]


def test_llm_name_must_appear_in_source():
    assert e1_names.grounded("Tiên Nghịch", "truyện tiên nghịch nha") == "Tiên Nghịch"
    assert e1_names.grounded("Phàm Nhân", "truyện tiên nghịch nha") == ""


def test_youtube_reader_stops_at_quota_cap():
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"items": []})))
    yt = common.YouTubeReader(1, client=client, api_key="k")
    assert yt.get("videos")[0] == 200
    with pytest.raises(common.QuotaStop):
        yt.get("videos")


def test_duration_parsing():
    assert e2_channels.seconds("PT1H2M3S") == 3723


def test_site_match_needs_close_title():
    found = [("/a", "Ngự Thú Sư Ta Có Thể Thấy Tiến Hóa Lộ Tuyến"), ("/b", "Tiên Nghịch")]
    assert e3_sites.best_match("Tiên Nghịch", found)[0] == "/b"
    assert e3_sites.best_match("Phàm Nhân Tu Tiên", found) is None


def test_piaotia_match_is_exact_title():
    page = '<a href="https://www.piaotia.com/bookinfo/1/2.html">天渊行</a>'
    assert e4_fanqie.match_search_page(page, "https://x/search.php", "天渊") is None
    head = "<title>天渊最新章节-飘天文学</title>"
    assert e4_fanqie.match_search_page(head, "https://www.piaotia.com/bookinfo/1/2.html", "天渊")


def test_piaotia_throttle_page_is_unknown_not_missing():
    body = "对不起，两次搜索的间隔时间不得少于 20 秒".encode("gbk")
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=body)))
    web = e3_sites.Polite(cap=5, gap=0, client=client)
    assert e4_fanqie.search_piaotia("天渊", web) == (None, False)


def test_search_keyword_is_longest_unpunctuated_part():
    assert e4_fanqie.keyword("穿越成炮灰？我在娘胎卷哭修仙界") == "我在娘胎卷哭修仙界"


def test_verdict_for_positive_and_negative_gold():
    pos, neg = {"title_zh": "高武进化：从觉醒怪兽之王开始"}, {"title_zh": None}
    assert e5_compare.verdict(pos, "高武进化:从觉醒怪兽之王开始") == "đúng"
    assert e5_compare.verdict(pos, "仙逆") == "sai"
    assert e5_compare.verdict(pos, None) == "trượt"
    assert e5_compare.verdict(neg, None) == "đúng từ chối"
    assert e5_compare.verdict(neg, "仙逆") == "nhận nhầm"


def test_gold_files_are_well_formed():
    gold = e5_compare.load_gold()
    assert len({g["video_id"] for g in gold}) == len(gold)
    assert all(g["sure"] and g["evidence"] for g in gold)
    assert all(t["title_zh"] and t["title_vi"] and t["lists"] for t in e4_fanqie.load_titles())
