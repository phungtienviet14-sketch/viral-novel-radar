"""Các trang CHỈ XEM của trang quản lý: video, video bị loại, truyện tìm được, đề xuất dịch, chi phí, thử nghiệm.
Mỗi hàm nhận `Data` (xem dashboard.py) và tham số GET, trả phần thân HTML. Không ghi gì, không có biểu mẫu POST."""
from __future__ import annotations
from collections import Counter

from .dashboard import KINDS, LINK_STATUS, STATUS, Data, LinkEntry, Novel, VideoRow, fold
from .web_html import card, day, esc, filters, link, num, paginate, query, safe_url, select, table, tabs, tag, tile

REASONS = {
    "no_title": "Video không nói rõ tên truyện",
    "no_index": "Chưa có danh mục hoặc dữ liệu Hán Việt để tra",
    "not_in_catalog": "Không thấy trong danh mục (truyện Hàn/Nhật, chưa nạp, hoặc tên Việt đổi hẳn)",
    "ambiguous": "Có ứng viên gần giống nhưng chưa đủ chắc",
    "llm_declined": "Có ứng viên nhưng DeepSeek không dám chọn",
    "manual": "Do người nhập tay",
}
STAGES = {"discovered": "mới quét", "text_extracted": "đã có phụ đề", "idea_extracted": "đã rút ý tưởng",
          "source_matched": "đã khớp truyện gốc", "handed_off": "đã đề xuất dịch", "rejected": "đã loại"}
PLATFORMS = {"youtube": "YouTube", "tiktok": "TikTok"}
NOVEL_STATUS = {"matched": "Đã khớp truyện gốc", "candidates": "Có ứng viên, chờ duyệt", "unmatched": "Chưa khớp",
                "name_only": "Mới có tên Việt", "dismissed": "Đã loại"}
SORTS = {"vph": "Xem mỗi giờ", "views": "Lượt xem", "date": "Ngày đăng"}
VN_STATE = {"full": "đủ bộ", "ongoing": "đang ra"}
VN_FILTER = {"found": "Có link", "owned": "Bạn đã có file", "none": "Chưa có link"}


def _candidates(cands: list[dict]) -> str:
    items = ""
    for c in cands[:5]:
        hits = (["khớp tác giả"] if c.get("author_hit") else []) + ([f'{len(c["char_hits"])} nhân vật'] if c.get("char_hits") else [])
        items += (f'<li>{float(c.get("score", 0)):.2f} · {link(c.get("url", ""), c.get("title_zh", ""))} · {esc(c.get("author"))}'
                  f'{"".join(" · " + esc(h) for h in hits)}</li>')
    return items


def _idea_line(i) -> str:
    q = i.queue or {}
    if i.match:
        state = (f'khớp → {link(i.match.get("source_url", ""), i.match.get("title_zh", ""))} '
                 f'<span class="muted">({esc(i.match.get("method"))}, {float(i.match.get("score") or 0):.2f})</span>')
    elif q.get("status") == "dismissed":
        state = f'đã loại {esc(q.get("note"))}'
    elif q:
        state = f'chờ duyệt: {esc(REASONS.get(q.get("reason"), q.get("reason")))}'
        if q.get("candidates"):
            state += f'<ul>{_candidates(q["candidates"])}</ul>'
    else:
        state = "chưa tra"
    extra = [i.genre, f"tác giả {i.author_vi}" if i.author_vi else "",
             f"đoán tên Trung {i.title_zh_guess}" if i.title_zh_guess else ""]
    return (f'<li><b>{esc(i.name or "(không rõ tên)")}</b> · tin cậy {i.confidence:.2f}'
            f'{"".join(" · " + esc(x) for x in extra if x)}<br>{state}<br><span class="muted">{esc(i.premise)}</span></li>')


def _details(summary: str, items: str) -> str:
    return f"<details><summary>{esc(summary)}</summary><ul>{items}</ul></details>"


def _translation(t: dict) -> str:
    found = (f'{link(t.get("url", ""), t.get("title", ""))} <span class="muted">({esc(t.get("site"))})</span>'
             if t.get("found") else '<span class="muted">không thấy bản dịch</span>')
    return f'<li>{esc(t.get("name"))}: {found}</li>'


def _near(x: dict) -> bool:
    """Tên trên trang kia chỉ gần giống (ví dụ phần II của truyện): người xem phải tự xem lại."""
    return float(x.get("score", 1.0)) < 0.95


def _best_name_first(links: list[dict]) -> list[dict]:
    """Trùng tên trước, gần giống sau, khác tác giả cuối; trong cùng nhóm giữ thứ tự đầy đủ nhất trước."""
    return sorted(links, key=lambda x: (x.get("confidence") == "low", _near(x)))


def vn_sites(links: list[dict], limit: int = 4) -> str:
    """Link ngắn (mỗi trang một link) tới các bản dịch đáng tin; dùng trong bảng video, truyện, tổng quan."""
    per_site: dict[str, dict] = {}
    for x in _best_name_first(links):
        if x.get("confidence", "medium") != "low" and x.get("url"):
            per_site.setdefault(x.get("site") or x["url"], x)
    good = list(per_site.values())
    out = " · ".join(link(x["url"], x.get("site") or "bản dịch") + (" (tên gần giống)" if _near(x) else "")
                     for x in good[:limit])
    return out + (f" · +{len(good) - limit} trang" if len(good) > limit else "")


def _video_vn(r: VideoRow) -> str:
    by_name: dict[str, list[dict]] = {}
    for x in r.vn:
        by_name.setdefault(x["name"], []).append(x)
    out = ""
    for name, refs in by_name.items():
        where = tag("bạn đã có file dịch", "good") if any(x.get("owned") for x in refs) else vn_sites(refs)
        out += f'<div>Bản dịch <b>{esc(name)}</b>: {where}</div>'
    return out


def _vn_has(r: VideoRow, want: str) -> bool:
    if want == "owned":
        return any(x.get("owned") for x in r.vn)
    if want == "found":
        return any(not x.get("owned") for x in r.vn)
    return want != "none" or not r.vn


def _video_details(r: VideoRow) -> str:
    out = ""
    if r.ideas:
        out += _details(f"{len(r.ideas)} ý tưởng", "".join(_idea_line(i) for i in r.ideas))
    if r.names:
        out += _details(f"{len(r.names)} tên lộ ra", "".join(
            f'<li>{esc(x.get("name"))} <span class="muted">({esc(x.get("where"))})</span></li>' for x in r.names))
    if r.translations:
        out += _details("Tra bản dịch Việt", "".join(_translation(t) for t in r.translations))
    if r.gold:
        out += f'<div class="muted">Đáp án kiểm tay: {esc(r.gold)}</div>'
    return out


def _video_row(r: VideoRow) -> str:
    meta = " · ".join(x for x in (esc(r.channel), day(r.published_at)) if x)
    runs = " ".join(tag(x) for x in r.runs)
    if r.excluded:
        state = f'{tag("bị loại", "bad")} {esc(r.excluded)}<br><span class="muted">{esc(r.excluded_by)}</span>'
    else:
        state = tag(STATUS[r.status], "good" if r.status == "matched" else "")
        if r.stage:
            state += f'<br><span class="muted">{esc(STAGES.get(r.stage, r.stage))}</span>'
    source = f"{tag(PLATFORMS.get(r.platform, r.platform))} {tag(KINDS[r.kind])}"
    place = f"#{r.rank}" if r.kind != "unknown" else "—"
    title = link(r.url, r.title or r.url) if safe_url(r.url) != "#" else esc(r.title or r.key)
    return (f'<tr><td>{title}<br><span class="muted">{meta}</span> {runs}{_video_vn(r)}{_video_details(r)}</td><td>{source}</td>'
            f'<td class="n">{place}</td><td class="n">{num(r.views)}</td><td class="n">{num(r.vph)}</td><td>{state}</td></tr>')


def video_table(rows: list[VideoRow], empty: str) -> str:
    return card(table(["Video", "Nguồn", "#Hạng cùng loại", "#Lượt xem", "#Xem/giờ", "Trạng thái"],
                      [_video_row(r) for r in rows], empty))


def _search(r: VideoRow) -> str:
    return fold(" ".join([r.title, r.channel, *(i.name for i in r.ideas), *(x.get("name", "") for x in r.names),
                          *((i.match or {}).get("title_zh", "") for i in r.ideas)]))


def _sort_videos(rows: list[VideoRow], how: str) -> list[VideoRow]:
    if how == "views":
        return sorted(rows, key=lambda r: -r.views)
    if how == "date":
        return sorted(rows, key=lambda r: -(r.published_at.timestamp() if r.published_at else 0))
    return rows                                                   # đã xếp theo xem/giờ


def _summary(data: Data) -> str:
    ideas = [i for r in data.videos for i in r.ideas]
    matched = sum(bool(i.match) for i in ideas)
    dismissed = sum((i.queue or {}).get("status") == "dismissed" for i in ideas)
    rate = f"{matched / len(ideas):.0%}" if ideas else "—"
    return (f'<p>{num(len(data.videos))} video · {num(len(ideas))} ý tưởng · đã khớp truyện gốc {num(matched)} (<b>{rate}</b>) · '
            f'chờ duyệt {num(len(ideas) - matched - dismissed)} · đã loại {num(dismissed)}</p>')


def videos_page(data: Data, q: dict) -> str:
    text, source, status, run = fold(q.get("q", "")), q.get("source", ""), q.get("status", ""), q.get("run", "")
    vn = q.get("vn") if q.get("vn") in VN_FILTER else ""
    base = [r for r in data.videos
            if (not source or r.platform == source) and (not status or r.status == status)
            and (not run or run in r.runs) and (not text or text in _search(r)) and _vn_has(r, vn)]
    kind = q.get("kind") if q.get("kind") in KINDS else ""
    rows = _sort_videos([r for r in base if not kind or r.kind == kind], q.get("sort", ""))
    counts = Counter(r.kind for r in base)
    params = {**q, "kind": kind}
    platforms = sorted({r.platform for r in data.videos})
    bar = filters("/videos", q.get("q", ""), "".join([
        select("source", "Nguồn", [("", "Tất cả")] + [(p, PLATFORMS.get(p, p)) for p in platforms], source),
        select("kind", "Loại", [("", "Tất cả")] + list(KINDS.items()), kind),
        select("status", "Trạng thái", [("", "Tất cả")] + list(STATUS.items()), status),
        select("vn", "Bản dịch", [("", "Tất cả")] + list(VN_FILTER.items()), vn),
        select("run", "Đợt quét", [("", "Tất cả")] + [(x["run"], x["run"]) for x in data.runs], run),
        select("sort", "Xếp theo", list(SORTS.items()), q.get("sort", "vph")),
    ]))
    tabbar = tabs("/videos", params, "kind", [("", "Tất cả", len(base))] + [(k, label, counts[k]) for k, label in KINDS.items()])
    shown, pager = paginate(rows, params, "/videos")
    note = ('<p class="muted">Xem/giờ tính tại lúc quét (video đang chạy thì tính tới bây giờ). Hạng xếp riêng trong từng loại vì '
            'Shorts đếm lượt xem khác video dài. "Chưa rõ" là video quét khi radar chưa ghi độ dài.</p>')
    return card(_summary(data) + note) + bar + tabbar + video_table(shown, "Không có video nào khớp bộ lọc.") + pager


def excluded_page(data: Data, q: dict) -> str:
    out = [r for r in data.videos if r.excluded]
    reasons = Counter(r.excluded for r in out)
    reason = q.get("reason", "")
    text = fold(q.get("q", ""))
    rows = [r for r in out if (not reason or r.excluded == reason) and (not text or text in _search(r))]
    tiles = "".join(tile(num(n), name, "video", query("/excluded", {"reason": name})) for name, n in reasons.most_common())
    by = "".join(f" · {esc(k)}: {num(v)}" for k, v in Counter(r.excluded_by for r in out).most_common())
    note = card(f'<p><b>{num(len(out))}</b> trên {num(len(data.videos))} video bị loại{by}.</p>'
                '<p class="muted">"Bộ lọc hiện tại" là video của đợt cũ mà bộ lọc bây giờ sẽ bỏ. Từ nay video bị bỏ lúc quét '
                'cũng được ghi lại ở đây.</p>')
    bar = filters("/excluded", q.get("q", ""), select("reason", "Lý do", [("", "Tất cả")] + [(r, r) for r in reasons], reason))
    shown, pager = paginate(rows, q, "/excluded")
    return f'<div class="tiles">{tiles}</div>' + note + bar + video_table(shown, "Chưa có video nào bị loại.") + pager


def _novel_state(n: Novel) -> str:
    cls = {"matched": "good", "candidates": "warn", "dismissed": "bad"}.get(n.status, "")
    state = tag(NOVEL_STATUS[n.status], cls)
    if n.status == "matched":
        state += f'<br><span class="muted">{esc(n.site)} · {esc(n.method)} · tin cậy {n.score:.2f}</span>'
    if n.verdict:
        state += " " + tag(f"kiểm tay: {n.verdict}", "good" if n.verdict == "đúng" else "bad")
    if n.reason:
        state += f'<br><span class="muted">{esc(REASONS.get(n.reason, n.reason))}</span>'
    if n.candidates:
        state += _details(f"{len(n.candidates)} ứng viên", _candidates(n.candidates))
    return state


def _novel_row(n: Novel) -> str:
    zh = link(n.url, n.title_zh) if n.title_zh else '<span class="muted">chưa biết</span>'
    videos = "".join(f'<li>{link(v.url, v.title or v.key)} <span class="muted">{num(v.views)} xem, {num(v.vph)}/giờ</span></li>'
                     for v in n.videos)
    vn = f'<br>{tag("bạn đã có file dịch", "good")}' if n.vn_status == "owned" else ""
    if sites := vn_sites(n.vn_links):
        vn = f"<br>Bản dịch: {sites}"
    return (f'<tr><td><b>{esc(n.title_vi or "—")}</b>{vn}</td><td>{zh}</td><td>{esc(n.author)}</td><td>{esc(n.genre)}</td>'
            f'<td>{_novel_state(n)}</td><td>{_details(f"{len(n.videos)} video", videos)}</td>'
            f'<td class="n">{num(n.views)}</td><td class="n">{num(n.vph)}</td></tr>')


def novels_page(data: Data, q: dict) -> str:
    text = fold(q.get("q", ""))
    base = [n for n in data.novels if not text or text in fold(" ".join([n.title_vi, n.title_zh, n.author, n.genre]))]
    status = q.get("status", "") if q.get("status") in NOVEL_STATUS else ""
    rows = [n for n in base if not status or n.status == status]
    if q.get("sort") == "views":
        rows = sorted(rows, key=lambda n: -n.views)
    counts = Counter(n.status for n in base)
    params = {**q, "status": status}
    bar = filters("/novels", q.get("q", ""), "".join([
        select("status", "Trạng thái", [("", "Tất cả")] + list(NOVEL_STATUS.items()), status),
        select("sort", "Xếp theo", [("vph", "Khớp trước, rồi xem/giờ"), ("views", "Tổng lượt xem")], q.get("sort", "vph"))]))
    tabbar = tabs("/novels", params, "status",
                  [("", "Tất cả", len(base))] + [(k, label, counts[k]) for k, label in NOVEL_STATUS.items()])
    shown, pager = paginate(rows, params, "/novels")
    note = card('<p class="muted">Gộp mọi đợt quét: đã khớp thì theo tên Trung, chưa khớp thì theo tên Việt. Video bị loại '
                'không tính. Khớp tự động vẫn có thể sai, chỉ dòng có nhãn "kiểm tay" là đã đối chiếu với đáp án.</p>')
    heads = ["Tên Việt", "Tên Trung", "Tác giả", "Thể loại", "Khớp truyện gốc", "Video nguồn", "#Tổng xem", "#Xem/giờ"]
    return note + bar + tabbar + card(table(heads, [_novel_row(n) for n in shown], "Không có truyện nào khớp bộ lọc.")) + pager


def _vn_list(links: list[dict]) -> str:
    items = ""
    for x in _best_name_first(links):
        bits = [x.get("site", ""), f'{num(x["chapters"])} chương' if x.get("chapters") else "", VN_STATE.get(x.get("state"), "")]
        warn = (" " + tag("trùng tên, khác tác giả", "warn") if x.get("confidence") == "low"
                else " " + tag("tên gần giống, có thể là phần khác", "warn") if _near(x) else "")
        items += (f'<li>{link(x.get("url", ""), x.get("title") or x.get("url", ""))} '
                  f'<span class="muted">{esc(" · ".join(b for b in bits if b))}</span>{warn}</li>')
    return f"<ul>{items}</ul>" if items else ""


def _source_videos(rows: list[VideoRow]) -> str:
    def item(v: VideoRow) -> str:
        return f'<li>{link(v.url, v.title or v.key)} <span class="muted">{num(v.views)} xem, {num(v.vph)}/giờ</span></li>'

    if not rows:
        return '<span class="muted">chưa gắn video nào</span>'
    more = _details(f"thêm {len(rows) - 2} video", "".join(item(v) for v in rows[2:])) if len(rows) > 2 else ""
    return f'<ul>{"".join(item(v) for v in rows[:2])}</ul>{more}'


def _link_row(e: LinkEntry) -> str:
    cls = {"found": "good", "owned": "good", "not_found": "warn", "unchecked": "warn"}.get(e.status, "")
    state = tag("bạn đã có file dịch" if e.status == "owned" else LINK_STATUS.get(e.status, e.status), cls)
    if e.checked_at:
        state += f' <span class="muted">tra ngày {day(e.checked_at)}</span>'
    if e.status == "none":
        state += '<br><span class="muted">chạy <code>vnradar translations</code> để tra</span>'
    if e.failed:
        state += _details(f"{len(e.failed)} trang không tra được",
                          "".join(f"<li>{esc(k)}: {esc(v)}</li>" for k, v in e.failed.items()))
    zh = f'<br>{esc(e.title_zh)}' if e.title_zh else ""
    author = f'<br><span class="muted">{esc(e.author)}</span>' if e.author else ""
    return (f'<tr><td><b>{esc(e.title_vi or "—")}</b>{zh}{author}</td><td>{state}{_vn_list(e.links)}</td>'
            f'<td>{_source_videos(e.videos)}</td><td class="n">{num(e.views)}</td><td class="n">{num(e.vph)}</td></tr>')


def links_page(data: Data, q: dict) -> str:
    text = fold(q.get("q", ""))
    base = [e for e in data.links
            if not text or text in fold(" ".join([e.title_vi, e.title_zh, e.author, *(v.title for v in e.videos)]))]
    status = q.get("status", "") if q.get("status") in LINK_STATUS else ""
    rows = [e for e in base if not status or e.status == status]
    if q.get("sort") == "vph":
        rows = sorted(rows, key=lambda e: (-e.vph, -e.views))
    counts = Counter(e.status for e in base)
    params = {**q, "status": status}
    bar = filters("/links", q.get("q", ""), "".join([
        select("status", "Bản dịch", [("", "Tất cả")] + list(LINK_STATUS.items()), status),
        select("sort", "Xếp theo", [("status", "Có link trước, rồi xem/giờ"), ("vph", "Chỉ theo xem/giờ")],
               q.get("sort", "status"))]))
    tabbar = tabs("/links", params, "status",
                  [("", "Tất cả", len(base))] + [(k, label, counts[k]) for k, label in LINK_STATUS.items()])
    shown, pager = paginate(rows, params, "/links")
    note = card(f'<p><b>{num(counts["found"])}</b> truyện có link bản dịch · {num(counts["owned"])} truyện bạn đã có file · '
                f'{num(counts["not_found"])} chưa thấy bản dịch.</p>'
                '<p class="muted">Radar chỉ giữ link tới trang khác để bạn mở đọc, không tải và không chép nội dung. Link ghi '
                '"trùng tên, khác tác giả" nhiều khả năng là truyện khác.</p>')
    heads = ["Truyện", "Bản dịch", "Video viral nguồn", "#Tổng xem", "#Xem/giờ"]
    return note + bar + tabbar + card(table(heads, [_link_row(e) for e in shown], "Không có truyện nào khớp bộ lọc.")) + pager


def _proposal_row(p: dict) -> str:
    videos = " ".join(link(u, f"video {i}") for i, u in enumerate(p["videos"], 1))
    verdict = (tag(f'kiểm tay: {p["verdict"]}', "good" if p["verdict"] == "đúng" else "bad") if p.get("verdict")
               else '<span class="muted">chưa kiểm</span>')
    score = f'{float(p["score"]):.2f}' if p.get("score") is not None else ""
    return (f'<tr><td>{esc(p["title_vi"] or "—")}</td><td>{link(p["source_url"], p["title_zh"])}</td><td>{esc(p["author"])}</td>'
            f'<td>{esc(p["genre"])}</td><td>{esc(p["source_name"])}<br><span class="muted">{esc(p["method"])} {score}</span></td>'
            f'<td>{videos}</td><td>{verdict}</td><td>{" ".join(tag(x) for x in p["runs"])}</td></tr>')


def proposals_page(data: Data) -> str:
    note = card('<p>Đề xuất dịch mà radar đã ghi ra file. <b>Radar chỉ ghi file, không tự gửi và không biết web dịch đã nhận hay chưa.</b></p>'
                '<p class="muted">Gửi sang web dịch: <code>vnradar handoff --jsonl proposals.jsonl</code>, rồi ở repo truyen-dich-viet '
                '<code>python -m scripts.import_proposals proposals.jsonl</code> và duyệt ở <code>/admin/proposals</code>.</p>')
    heads = ["Tên Việt", "Tên Trung", "Tác giả", "Thể loại", "Nguồn gốc", "Bằng chứng", "Đúng/sai", "Đợt"]
    return note + card(table(heads, [_proposal_row(p) for p in data.proposals], "Chưa ghi đề xuất nào."))


def _usage_row(label: str, u: Counter, cost: float, bold: bool = False) -> str:
    cells = [num(u["youtube_quota"]), num(u["llm_calls"]), f'~{u["llm_calls"] * cost:.4f}', num(u["comment"] + u["reply"])]
    wrap = (lambda s: f"<b>{s}</b>") if bold else (lambda s: s)
    return f'<tr><td>{wrap(esc(label))}</td>' + "".join(f'<td class="n">{wrap(c)}</td>' for c in cells) + "</tr>"


def costs_page(data: Data, cost_per_call: float) -> str:
    total: Counter = Counter()
    rows = []
    for d, u in sorted(data.usage.items(), reverse=True):
        total.update(u)
        rows.append(_usage_row(d, u, cost_per_call))
    if rows:
        rows.append(_usage_row("Tổng", total, cost_per_call, bold=True))
    radar = card(table(["Ngày (UTC)", "#Quota YouTube", "#Lượt DeepSeek", "#USD ước tính", "#Đã đăng"], rows, "Chưa có dữ liệu.")
                 + f'<p class="muted">USD ước tính theo {cost_per_call} USD mỗi lượt (đổi bằng VNR_LLM_COST_PER_CALL); '
                 'radar chưa ghi số token.</p>', "Các lượt chạy của radar (đang chạy và đợt cũ đã nhập)")
    measured = [f'<tr><td>{esc(c["run"])}</td><td class="n">{num(c["calls"])}</td><td class="n">{num(c["tokens_in"])}</td>'
                f'<td class="n">{num(c["tokens_out"])}</td><td class="n">{float(c["usd"]):.4f}</td></tr>' for c in data.costs]
    if measured:
        usd = sum(float(c["usd"]) for c in data.costs)
        measured.append(f'<tr><td><b>Tổng</b></td><td class="n"><b>{num(sum(int(c["calls"]) for c in data.costs))}</b></td>'
                        f'<td></td><td></td><td class="n"><b>{usd:.4f}</b></td></tr>')
    experiments = card(table(["Phép thử", "#Lượt", "#Token vào", "#Token ra", "#USD (giá cao điểm)"], measured,
                             "Chưa nhập thử nghiệm nào."), "Thử nghiệm: đo theo token DeepSeek trả về")
    jev = card("<p>Radar chưa gọi Jev lần nào nên không có chi phí Jev. YouTube Data API và yt-dlp miễn phí.</p>",
               "Jev và các dịch vụ khác")
    return radar + experiments + jev


def _e1(data: Data) -> str:
    rows = [r for r in data.videos if "E1" in r.runs]
    if not rows:
        return ""
    have = sum(bool(r.names) for r in rows)
    where = Counter(w for r in rows for w in {x["where"] for x in r.names})
    kept = [r for r in rows if not r.excluded]
    body = (f"<p><b>{num(have)}/{num(len(rows))}</b> video lộ tên tác phẩm"
            + "".join(f" · trong {esc(k)}: {num(v)}" for k, v in where.most_common()) + ".</p>"
            f'<p class="muted">Trong {num(len(kept))} video không bị loại, {num(sum(bool(r.names) for r in kept))} video lộ tên.</p>'
            f'<a href="{esc(query("/videos", {"run": "E1"}))}">Xem từng video</a>')
    return card(body, "E1: tên truyện lộ trong mô tả, bình luận")


def _e2(d: dict, run: str) -> str:
    s, cadence = d.get("summary", {}), d.get("cadence", {})
    rows = []
    for c in d.get("top30", []):
        more = cadence.get(c.get("channel_id"), {})
        url = "https://www.youtube.com/channel/" + str(c.get("channel_id", ""))
        rows.append(f'<tr><td>{link(url, c.get("channel", ""))}</td><td class="n">{num(c.get("total"))}</td>'
                    f'<td class="n">{num(c.get("kinds", {}).get("truyen"))}</td><td class="n">{num(more.get("subscribers"))}</td>'
                    f'<td class="n">{esc(more.get("per_week_4w", ""))}</td></tr>')
    return card(f'<p>{num(s.get("channels"))} kênh, {num(s.get("with_story_video"))} kênh có video truyện chữ.</p>'
                + table(["Kênh", "#Video viral", "#Video truyện", "#Người đăng ký", "#Video/tuần"], rows, "Trống."),
                "E2: kênh đáng theo dõi")


def _e3(d: dict, run: str) -> str:
    s = d.get("stats", {})
    rows = []
    for r in d.get("rows", []):
        found = link(r.get("url", ""), r.get("title", "")) if r.get("found") else '<span class="muted">không thấy</span>'
        rows.append(f'<tr><td>{esc(r.get("name"))}</td><td>{found}</td><td>{esc(r.get("site"))}</td><td>{esc(r.get("author"))}</td>'
                    f'<td>{esc(r.get("zh") or "không ghi")}</td></tr>')
    return card(f'<p><b>{num(s.get("found"))}/{num(s.get("names"))}</b> tên tìm thấy trên trang dịch Việt, '
                f'{num(s.get("with_zh"))} có tên Trung.</p>'
                + table(["Tên tra", "Kết quả", "Trang", "Tác giả", "Tên Trung"], rows, "Trống."), f"E3: tra trang dịch Việt ({run})")


def _e4(d: dict, run: str) -> str:
    rows = []
    for r in d.get("rows", []):
        vn = r.get("vn") or {}
        zh_site = link(r["piaotia"], "có") if r.get("piaotia") else "không"
        vn_site = link(vn.get("url", ""), vn.get("site", "")) if vn.get("found") else "không"
        rows.append(f'<tr><td>{esc(r.get("title_zh"))}</td><td>{esc(r.get("title_vi"))}</td><td>{zh_site}</td><td>{vn_site}</td></tr>')
    return card(table(["Tên Trung", "Tên Việt", "Trên piaotia", "Bản dịch Việt"], rows, "Trống."),
                f"E4: bảng xếp hạng Fanqie ({run})")


def _e5(d: dict, run: str) -> str:
    rows = []
    for r in d.get("rows", []):
        url = "https://www.youtube.com/watch?v=" + str(r.get("video_id", ""))
        rows.append(f'<tr><td>{link(url, r.get("video_id", ""))}</td><td>{esc(r.get("gold") or "không có truyện gốc")}</td>'
                    f'<td>{esc(", ".join(r.get("names", [])))}</td><td>{esc(r.get("a"))}</td><td>{esc(r.get("b"))}</td></tr>')
    summary = " · ".join(f'cách {esc(k.upper())}: ' + ", ".join(f"{esc(x)} {num(y)}" for x, y in v.items())
                         for k, v in d.get("summary", {}).items() if k in ("a", "b"))
    return card(f"<p>{summary}</p>" + table(["Video", "Đáp án", "Tên lộ", "A: luồng radar", "B: tra tên lộ"], rows, "Trống."),
                f"E5: đo trên video có đáp án ({run})")


def experiments_page(data: Data) -> str:
    render = {"e2_channels": _e2, "e3_sites": _e3, "e4_fanqie": _e4, "e5_compare": _e5}
    body = _e1(data) + "".join(render[e["name"]](e["data"], run) for run, e in data.experiments.items() if e["name"] in render)
    return body or card('<p>Chưa nhập thử nghiệm nào. Chạy <code>vnradar import data/experiments</code>.</p>')
