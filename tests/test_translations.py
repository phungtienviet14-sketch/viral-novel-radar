"""Tra bản dịch có sẵn: chỉ dùng HTML giả và MockTransport, không gọi mạng. Tên truyện, link đều là mẫu."""
import json

import httpx
from typer.testing import CliRunner

from vnradar import cli
from vnradar.comment.moderation import DraftQueue
from vnradar.handoff.translator import proposal_rows
from vnradar.models import NovelIdea, SourceMatch, Stage, TranslationCheck, TranslationLink, Video
from vnradar.reply.flow import Comment, plan_replies
from vnradar.source import translations as tr
from vnradar.store import Store


def row(url, title, author="Tác Giả A", chapters=1200, full=True):
    label = '<span class="label-title label-full"></span>' if full else ""
    return (f'<h3 class="truyen-title" itemprop="name"><a href="{url}" title="{title}" itemprop="url">{title}</a></h3>{label}'
            f'<span class="author" itemprop="author"><span class="glyphicon glyphicon-pencil"></span> {author}</span>'
            f'<span class="author"><span class="glyphicon glyphicon-list"></span> {chapters} chương</span>')


BOOK_LIVE = ('<script type="application/ld+json">{"@type":"Book","name":"Núi Xanh","author":[{"name":"Tác Giả A"}],'
             '"creativeWorkStatus":"Hoàn thành","additionalProperty":{"name":"Số chương","value":1200}}</script>')
BOOK_METRU = ('<h1 itemprop="name">N&#250;i Xanh</h1><a itemprop="author">Tác Giả A</a><b>Số chương :</b> 300</li>'
              '<span class="label-status label-new">Đang ra</span>')


def web(pages: dict, seen: list | None = None):
    """pages: {"host/đường-dẫn": (mã, html)}; không có thì 404."""
    def handle(req: httpx.Request) -> httpx.Response:
        key = req.url.host + req.url.path
        if seen is not None:
            seen.append(str(req.url))
        code, html = pages.get(key, (404, ""))
        return httpx.Response(code, text=html)

    return tr.Fetcher(client=httpx.Client(transport=httpx.MockTransport(handle)), sleep=lambda _: None)


def site(name):
    return next(s for s in tr.SITES if s.name == name)


def test_title_score_accepts_reorder_and_prefix_rejects_sequels():
    assert tr.title_score(["Núi Xanh"], "Núi Xanh (Full)")[0] == 1.0
    assert tr.title_score(["Núi Xanh"], "Núi Xanh Chi Hậu")[0] == 0
    assert tr.title_score(["Núi Xanh"], "Núi Xanh: Một Truyện Khác Hẳn Ở Đây")[0] == 0     # phần trước ':' không tính
    name = "Ta Có Thể Thấy Lộ Tuyến Tiến Hóa"
    assert tr.title_score([name], "Toàn Cầu Thú: Ta Có Thể Thấy Lộ Tuyến Tiến Hoá")[0] >= 0.95
    assert 0.75 <= tr.title_score([name], "Ta Có Thể Trông Thấy Tiến Hóa Lộ Tuyến")[0] < 0.95
    for sequel in ("Đấu La Đại Lục II (Tuyệt Thế Đường Môn)", "Đấu La Đại Lục (Phần 2)", "Đấu La Đại Lục Ngoại Truyện"):
        assert tr.title_score(["Đấu La Đại Lục"], sequel)[0] == 0, sequel
    assert tr.title_score(["Đấu La Đại Lục II"], "Đấu La Đại Lục II")[0] == 1.0


def test_author_decides_confidence_and_sorting_puts_most_complete_first():
    target = tr.Target("Núi Xanh", author_vi="Tác Giả A")
    assert tr.judge(target, tr.Listing("u", "Núi Xanh", "Tác Giả A"))[0] == "high"
    assert tr.judge(target, tr.Listing("u", "Núi Xanh", "Người Khác"))[0] == "low"
    assert tr.judge(target, tr.Listing("u", "Núi Xanh", "Đang cập nhật"))[0] == "medium"   # chỗ trống, không phải tác giả khác
    assert tr.judge(tr.Target("Núi Xanh"), tr.Listing("u", "Núi Xanh"))[0] == "medium"       # tên ngắn, không rõ tác giả

    def link(chapters, confidence="high", state="full"):
        return TranslationLink(site="s", url=f"u{chapters}", title="t", chapters=chapters, confidence=confidence,
                               state=state, score=1)

    got = tr.sort_links([link(10), link(999, "low"), link(None), link(500)])
    assert [x.chapters for x in got] == [500, 10, None, 999]


def test_robots_wildcards_and_agent_groups():
    robots = "User-agent: *\nDisallow: /*?*\nAllow: /tim-kiem/\n\nUser-agent: badbot\nDisallow: /\n"
    assert tr.robots_allows(robots, "/nui-xanh")
    assert not tr.robots_allows(robots, "/nui-xanh?x=1")
    assert tr.robots_allows(robots, "/tim-kiem/?tukhoa=a")          # luật dài hơn thắng
    assert tr.robots_allows("User-agent: *\nDisallow:\n", "/x")


def test_checks_many_sites_keeps_only_links_and_records_failures():
    seen: list[str] = []
    fetch = web({
        "truyenfull.live/nui-xanh/": (200, BOOK_LIVE),
        "truyenhoan.com/tim-kiem/": (200, row("https://truyenhoan.com/nui-xanh.9/", "Núi Xanh", chapters=1100)
                                     + row("https://truyenhoan.com/khac.1/", "Núi Xanh Chi Hậu")
                                     + row("https://evil.example/nui-xanh", "Núi Xanh")),
        "wetruyen.com/tim-kiem/": (403, ""),
        "metruyenchu.com.vn/nui-xanh": (200, BOOK_METRU),
    }, seen)
    check = tr.check_translations(tr.Target("Núi Xanh", "青山", "Tác Giả A"), fetch)
    assert check.status == "found"
    assert [(x.site, x.chapters, x.state) for x in check.links] == [
        ("truyenfull.live", 1200, "full"), ("truyenhoan.com", 1100, "full"), ("metruyenchu.com.vn", 300, "ongoing")]
    assert all("evil.example" not in x.url for x in check.links)
    assert list(check.sites_failed) == ["wetruyen.com"] and "403" in check.sites_failed["wetruyen.com"]
    assert not any("/chuong-" in u for u in seen)                    # không tải chương


def test_blocked_site_is_not_asked_again_and_robots_is_obeyed():
    seen: list[str] = []
    fetch = web({"wetruyen.com/tim-kiem/": (429, ""), "truyenhoan.com/robots.txt": (200, "User-agent: *\nDisallow: /\n")}, seen)
    sites = (site("wetruyen.com"), site("truyenhoan.com"))
    for name in ("Một", "Hai"):
        check = tr.check_translations(tr.Target(name), fetch, sites)
        assert check.status == "unchecked" and set(check.sites_failed) == {"wetruyen.com", "truyenhoan.com"}
    assert sum("wetruyen.com/tim-kiem" in u for u in seen) == 1
    assert not any("truyenhoan.com/tim-kiem" in u for u in seen)


def test_search_result_without_status_opens_the_book_page():
    item = ('<div class="item"><h3> <a href="/nui-xanh-moi" title="N&#250;i Xanh đọc online">Núi Xanh</a></h3>'
            '<span>Tác giả :</span> <a href="/t">Tác Giả A</a><span>Số chương :</span> 300</p>')
    fetch = web({"metruyenchu.com.vn/search": (200, item), "metruyenchu.com.vn/nui-xanh-moi": (200, BOOK_METRU)})
    [link] = tr.search_site(tr.Target("Núi Xanh", author_vi="Tác Giả A"), site("metruyenchu.com.vn"), fetch)
    assert (link.url, link.state, link.chapters) == ("https://metruyenchu.com.vn/nui-xanh-moi", "ongoing", 300)


def test_owned_novel_is_never_searched_and_results_are_cached():
    store, seen = Store(), []
    tr.mark_owned(store, "Núi Xanh", "青山")
    sites = (site("truyenhoan.com"),)
    [owned] = tr.step_translations(store, [tr.Target("Núi Xanh", "青山")], web({}, seen), sites, refresh=True)
    assert owned.status == "owned" and seen == []
    target = [tr.Target("Sông Dài", "长河")]
    tr.step_translations(store, target, web({}, seen), sites)
    n = len(seen)
    assert n > 0 and tr.step_translations(store, target, web({}, seen), sites)[0].status == "not_found"
    assert len(seen) == n                                            # vừa tra: không gọi lại
    assert store.translation_of("长河").title_vi == "Sông Dài"
    assert store.translation_of("", "SÔNG  dài").title_zh == "长河"      # chỉ biết tên Việt vẫn tìm ra
    assert store.translation_of("别的", "Sông Dài") is None                # khác tên Trung là truyện khác


def test_handoff_command_looks_up_translations_before_proposing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("VNR_DB", str(tmp_path / "v.db"))
    monkeypatch.setenv("VNR_OUTBOX", str(tmp_path / "out"))
    store = Store(str(tmp_path / "v.db"))
    video = Video(platform="youtube", video_id="v", url="https://youtu.be/v", stage=Stage.SOURCE_MATCHED)
    store.upsert(video)
    store.replace_ideas(video.key, [NovelIdea(video_key=video.key, title_vi="Núi Xanh")])
    store.save_match(SourceMatch(idea_key=f"{video.key}#0", title_zh="青山", source_site="s", source_url="https://s/1"))
    fetch = web({"truyenfull.live/nui-xanh/": (200, BOOK_LIVE)})
    monkeypatch.setattr(cli, "Fetcher", lambda: fetch)
    r = CliRunner().invoke(cli.app, ["handoff"])
    assert r.exit_code == 0, r.output
    assert "ĐÃ CÓ 1 link" in r.output
    [proposal] = (tmp_path / "out").glob("*.json")
    assert json.loads(proposal.read_text(encoding="utf-8"))["translations"]["links"][0]["chapters"] == 1200


def matched_store(check: TranslationCheck) -> tuple[Store, Video, list[NovelIdea]]:
    store = Store()
    video = Video(platform="youtube", video_id="v", url="https://youtu.be/v", stage=Stage.SOURCE_MATCHED)
    store.upsert(video)
    ideas = [NovelIdea(video_key=video.key, title_vi="Núi Xanh", genre="tiên hiệp", confidence=0.9)]
    store.replace_ideas(video.key, ideas)
    store.save_match(SourceMatch(idea_key=ideas[0].key, title_zh="青山", source_site="s", source_url="https://s/1"))
    store.save_translation(check)
    return store, video, ideas


def found(*links: TranslationLink, status="found") -> TranslationCheck:
    return TranslationCheck(novel_key="青山", title_vi="Núi Xanh", title_zh="青山", status=status, links=list(links),
                            sites_checked=["a", "b"])


def link(i, confidence="high"):
    return TranslationLink(site=f"site{i}", url=f"https://site{i}.example/nui-xanh", title="Núi Xanh", chapters=100 - i,
                           state="full", confidence=confidence, score=1)


def test_proposal_says_where_it_is_already_translated():
    store, _, _ = matched_store(found(link(1), link(2, "medium"), link(3, "low")))
    [p] = proposal_rows(store, [])
    assert p["blurb"].startswith("ĐÃ CÓ BẢN DỊCH: site1 (99 chương, full) https://site1.example/nui-xanh")
    assert p["evidence"]["kiem_ban_dich"] == "đã có bản dịch"
    assert [x["trang"] for x in p["evidence"]["ban_dich"]] == ["site1", "site2"]     # không đưa link đáng ngờ
    assert len(p["blurb"]) <= 400 and len(json.dumps(p["evidence"], ensure_ascii=False)) <= 1900

    store.save_translation(found(status="not_found"))
    assert proposal_rows(store, [])[0]["blurb"] == "Chưa thấy bản dịch trên 2 trang đã tra."
    tr.mark_owned(store, "Núi Xanh", "青山")
    assert proposal_rows(store, [])[0]["blurb"] == "BẠN ĐÃ CÓ FILE DỊCH truyện này."


def test_reply_draft_links_only_confident_translations_and_stays_pending():
    check = found(link(1), link(2), link(3), link(4, "medium"))
    store, video, ideas = matched_store(check)
    asked = [Comment("c1", "truyện tên gì vậy ad")]
    assert plan_replies(DraftQueue(store), video, ideas, None, asked, 0) == []          # không truyền thì như cũ
    [draft] = plan_replies(DraftQueue(store), video, ideas, None, asked, 0, existing=check)
    d = store.get_draft(draft)
    assert d.status == "pending" and "không phải của mình" in d.text
    assert "site1.example" in d.text and "site2.example" in d.text
    assert "site3.example" not in d.text and "site4.example" not in d.text

    other, v2, i2 = matched_store(found(link(4, "medium")))
    assert plan_replies(DraftQueue(other), v2, i2, None, asked, 0, existing=other.translation_of("青山")) == []
