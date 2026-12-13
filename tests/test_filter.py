import httpx
import pytest

from vnradar.discover.filter import skip_reason
from vnradar.models import Stage, Video
from vnradar.pipeline import step_discover, step_match
from vnradar.source.hanviet import Row, dump_rows, load_source_rows
from vnradar.models import NovelIdea
from vnradar.source.finder import CatalogIndex, find_source
from vnradar.source.hanviet import Readings
from vnradar.source.piaotia import build_index, parse_listing
from vnradar.store import Store


def vid(title, channel="Kênh", description="", tags=(), i="a"):
    return Video(platform="youtube", video_id=i, url=f"https://www.youtube.com/watch?v={i}", title=title,
                 channel=channel, description=description, tags=list(tags), views=1_000_000)


@pytest.mark.parametrize("video,reason", [
    (vid("Review Phim Tiên Nghịch Tập 1-145"), "phim"),
    (vid("Lỡ một đêm với tổng tài", "Rạp Ngôn Tình"), "phim"),
    (vid("Ông Cụ Non 5 Tuổi", "Koi Vietsub"), "phim"),
    (vid("Tổng tài mặt lạnh", description="#PhimNgan phim ngắn tổng tài"), "phim"),
    (vid("Hắc kỵ sĩ solo cả dị giới | REVIEW TRUYỆN | MANHWA"), "truyện tranh"),
    (vid("Kiếm sĩ cấp SSS", "Truyện Tranh Hay"), "truyện tranh"),
    (vid("Review Toriko", "Zenko Review Anime"), "phim"),
    (vid("Scrapbooking in my copy of Sunrise on the Reaping"), "ngoại ngữ"),
    (vid("Top 5 #truyenhay #ngontinh", "abc"), None),
    # truyện chữ: giữ, kể cả khi mô tả nhồi từ khóa phim/truyện tranh của kênh
    (vid("Gả Thay Cho Tú Tài Điên", "Đọc Truyện Cho Bạn", "xem thêm phim ngắn"), None),
    (vid("Ta Kích Hoạt Hệ Thống", "Mỡ Mỡ Review", "bộ phim hoạt hình, truyện tranh hot", ["#reviewphim"]), None),
    (vid("TRUYỆN AUDIO | Tuyệt đối chiếm hữu", "Góc Review Truyện"), None),
    (vid("Cổ Chân Nhân chương 1-50", "Review Truyện"), None),
])
def test_skip_reason(video, reason):
    assert skip_reason(video) == reason


def test_discover_drops_films_and_reports_them():
    class D:
        platform = "youtube"

        def search(self, query, limit):
            return [vid("Phim hay", i="f"), vid("Đọc truyện chữ: Đấu Phá", i="t")]

    s, skipped = Store(), []
    assert step_discover(s, D(), "q", skipped=skipped) == 1
    assert [(r, v.video_id) for r, v in skipped] == [("phim", "f")]
    assert s.get("youtube:t") and not s.get("youtube:f")
    assert step_discover(s, D(), "q", skip=None) == 1          # --keep-all: nhận nốt video phim


def row_html(a, b, title, author):
    return (f'<tr><td class="odd"><a href="https://www.piaotia.com/bookinfo/{a}/{b}.html">{title}</a></td>\n'
            f'<td class="even"><a href="https://www.piaotia.com/html/{a}/{b}/1.html" target="_blank"> 第1章</a></td>\n'
            f'<td class="odd">{author}</td><td class="even">1K</td></tr>')


def page(rows, last):
    return (rows + f'<a href="x" class="last">{last}</a>').encode("gbk")


def test_parse_listing_builds_library_style_url():
    [r] = parse_listing(row_html(15, 15446, "不是吧君子也防", "阳小戎"))
    assert (r.title_zh, r.author, r.site, r.url) == (
        "不是吧君子也防", "阳小戎", "piaotia", "https://www.piaotia.com/html/15/15446/index.html")


def test_build_index_walks_categories_and_merges(tmp_path):
    pages = {"/booksort1/0/1.html": page(row_html(1, 1, "斗破苍穹", "土豆"), 2),
             "/booksort1/0/2.html": page(row_html(1, 2, "凡人修仙传", "忘语"), 2),
             "/booksort2/0/1.html": page(row_html(1, 1, "斗破苍穹", "土豆"), 1)}
    seen, waits = [], []

    def handler(req):
        seen.append(req.url.path)
        return httpx.Response(200, content=pages[req.url.path]) if req.url.path in pages else httpx.Response(429)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    out = tmp_path / "index.jsonl"
    assert build_index(out, client, categories=(1, 2), sleep=waits.append) == 2
    assert seen == list(pages) and len(waits) == 2             # giãn giữa mọi yêu cầu, kể cả khi đổi thể loại
    with pytest.raises(httpx.HTTPStatusError):                 # bị chặn thì dừng, giữ những gì đã có
        build_index(out, client, categories=(1, 3), sleep=waits.append)
    assert len(out.read_text(encoding="utf-8").splitlines()) == 2


def test_source_rows_prefer_the_web_catalog(tmp_path):
    cat, idx = tmp_path / "catalog.jsonl", tmp_path / "index.jsonl"
    dump_rows([Row("斗破苍穹", "piaotia", "https://x/1", novel_id=7)], cat)
    dump_rows([Row("斗破苍穹", "piaotia", "https://x/1"), Row("凡人修仙传", "piaotia", "https://x/2")], idx)
    rows = load_source_rows(cat, idx)
    assert [(r.url, r.novel_id) for r in rows] == [("https://x/1", 7), ("https://x/2", 0)]
    assert len(load_source_rows(cat, tmp_path / "none.jsonl")) == 1
    with pytest.raises(FileNotFoundError):
        load_source_rows(tmp_path / "a", tmp_path / "b")


def test_build_index_retries_a_flaky_network(tmp_path):
    calls, waits = [], []

    def handler(req):
        calls.append(1)
        if len(calls) < 3:
            raise httpx.ReadTimeout("chậm", request=req)
        return httpx.Response(200, content=page(row_html(1, 1, "斗破苍穹", "土豆"), 1))

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert build_index(tmp_path / "i.jsonl", client, categories=(1,), sleep=waits.append) == 1
    assert len(calls) == 3 and waits == [15.0, 30.0]


def test_fuzzy_chinese_guess_does_not_match_a_different_title():
    idx = CatalogIndex([("九天剑魔", "piaotia", "https://x/1")])
    assert find_source(NovelIdea(video_key="k", title_zh_guess="九天剑法"), idx) is None
    assert find_source(NovelIdea(video_key="k", title_zh_guess="九天剑魔"), idx)
    st = Store()                                        # cả bước khớp (mặc định của nó) cũng không nhận bừa
    v = Video(platform="youtube", video_id="v", url="https://y/v", title="t", stage=Stage.IDEA_EXTRACTED)
    st.upsert(v)
    st.replace_ideas(v.key, [NovelIdea(video_key=v.key, title_zh_guess="九天剑法")])
    assert step_match(st, idx) == 0


def test_extra_readings_fill_unihan_gaps(tmp_path):
    f = tmp_path / "r.txt"
    f.write_text("U+5929\tkVietnamese\tthiên\n", encoding="utf-8")
    rd = Readings.from_unihan(f)
    assert rd.of("遮") == {"gia"} and rd.of("诡") == {"quy"} and rd.of("天") == {"thien"}


def test_vietnamese_night_stories_are_skipped_but_chinese_genres_kept():
    def v(title, channel="x"):
        return Video(platform="youtube", video_id="a", url="https://y/a", title=title, channel=channel)

    assert skip_reason(v("THỬ LÒNG VỢ SẮP CƯỚI - Đọc truyện đêm khuya")) == "truyện Việt"
    assert skip_reason(v("Đọc Truyện Đêm Khuya: tiên hiệp hay nhất")) is None
