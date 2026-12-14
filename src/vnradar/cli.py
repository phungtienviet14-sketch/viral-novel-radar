from __future__ import annotations
from collections import Counter
from pathlib import Path
import os
import shutil
import sys
import typer
from .comment.moderation import DraftQueue
from .config import Settings, load_env
from .discover import tiktok
from .discover.base import views_per_hour
from .discover.genre import NOVEL, UNKNOWN, GenreClassifier, genre_skip
from .discover.manual import from_urls
from .discover.youtube import ChannelUploads, YouTube
from .extract.ocr import available as ocr_available, ocr_extractor
from .extract.transcript import asr_extractor, captions_extractor
from .history import History, history_path, import_paths
from .llm import deepseek_llm
from .publish.package import rebuild_video, write_package
from .publish.render import default_tts
from .publish.script import write_script
from .pipeline import (catalog_sig, dismiss, resolve_manual, step_discover, step_extract, match_states, step_handoff, step_ideas,
                       step_match, unmatched_stats)
from .quota import QuotaExceeded, QuotaGuard
from .source import piaotia
from .source.finder import CatalogIndex
from .source.library import Library
from .source.translations import Fetcher, Target, describe, load_targets, mark_owned, matched_targets, step_translations
from .handoff.translator import proposal_rows, write_proposals_jsonl
import json
from .models import SourceMatch, Stage
from .source.hanviet import HanVietIndex, Readings, dump_rows, evaluate, load_rows, load_source_rows, title_key, translate_titles
from .solutions import BadURL, Catalog, export_rows, linked_targets, solve_url, ytdlp_metadata
from .store import Store, utcnow
from datetime import datetime, timezone

# Windows: khi stdout bị chuyển vào file/pipe, Python dùng cp1252 và sập lúc in tiếng Việt/chữ Hán.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

app = typer.Typer(pretty_exceptions_show_locals=False, help="viral-novel-radar: mọi bình luận/đăng bài mặc định chạy thử và chờ duyệt.")


def _ctx() -> tuple[Settings, Store]:
    # Cầu nối của web gọi `vnradar solve` từ thư mục của web: VNR_HOME đưa về thư mục radar để .env và data/ đúng chỗ.
    if home := os.environ.get("VNR_HOME", "").strip():
        os.chdir(home)
    load_env()
    s = Settings.from_env()
    return s, Store(s.db)


QUERIES = ["truyện audio huyền huyễn tu tiên", "review truyện", "truyện ngôn tình", "truyện đam mỹ",
           "review truyện tiên hiệp", "truyện xuyên không hệ thống"]
KINDS = {"shorts": "short", "long": "long", "all": ""}


@app.command()
def discover(query: list[str] = typer.Option(None, "--query", help="Từ khóa, lặp lại được; bỏ trống dùng bộ mặc định."),
             limit: int = typer.Option(50, help="Số video mỗi lượt tìm (tối đa 50, cùng một giá quota)."),
             kind: str = typer.Option("all", help="shorts (tối đa 3 phút), long, hoặc all."),
             days: int = typer.Option(30, help="Chỉ lấy video đăng trong N ngày (0 = mọi thời kỳ)."),
             min_vph: float = typer.Option(100, help="Ngưỡng viral của video dài: view mỗi giờ."),
             min_vph_short: float = typer.Option(100, help="Ngưỡng viral của Shorts: view mỗi giờ."),
             keep_all: bool = typer.Option(False, "--keep-all", help="Giữ cả phim, hoạt hình và truyện tranh."),
             ai: bool = typer.Option(True, help="Phân loại thể loại bằng DeepSeek (xem cả khung hình); --no-ai chỉ lọc bằng luật, 0 đồng, kém chính xác."),
             channels: int = typer.Option(40, help="Quét thêm video mới của tối đa N kênh đăng truyện chữ (0 để tắt)."),
             channel_videos: int = typer.Option(50, help="Số video mới nhất lấy ở mỗi kênh đó.")):
    """Quét YouTube (cần YOUTUBE_API_KEY) đủ mọi độ dài, từ Shorts tới video nhiều giờ. Mỗi từ khóa một lượt tìm cho
    mỗi nhóm độ dài (Google cho 100 lượt tìm/ngày), rồi lấy video mới của các kênh đã thấy đăng truyện chữ. Mỗi video
    được gán thể loại; chỉ giữ truyện chữ."""
    if kind not in KINDS:
        raise typer.BadParameter("--kind phải là shorts, long hoặc all")
    s, st = _ctx()
    if not s.youtube_key:
        raise typer.BadParameter("thiếu YOUTUBE_API_KEY")
    quota = QuotaGuard(st, "youtube_quota", s.youtube_daily_quota)
    skipped: list = []
    added: list = []
    seen: set = set()
    # Ba nhóm độ dài của API: dưới 4 phút, 4–20 phút, trên 20 phút.
    passes = {"shorts": ["short"], "long": ["medium", "long"], "all": ["short", "medium", "long"]}[kind]
    failed: list[str] = []
    classifier = None
    skip = {"skip": None} if keep_all else {}
    if ai and not keep_all:
        if s.deepseek_key:
            classifier = GenreClassifier(s.deepseek_key, guard=QuotaGuard(st, "genre_calls", s.genre_daily_calls))
            skip = {"skip": genre_skip(classifier, st.genre_of,
                                       lambda v: st.save_genre(v.key, v.genre, v.channel_id), failed)}
        else:
            typer.echo("thiếu DEEPSEEK_API_KEY: lọc bằng luật, kém chính xác (nhiều phim và hoạt hình lọt qua)")
    options = dict(min_views_per_hour=min_vph, min_views_per_hour_short=min_vph_short, skipped=skipped, added=added,
                   seen=seen, only_kind=KINDS[kind], **skip)
    try:
        for duration in passes:
            yt = YouTube(s.youtube_key, quota=quota, max_age_days=days, video_duration=duration)
            step_discover(st, yt, query or QUERIES, limit, **options)
        if classifier and channels > 0:
            yt = YouTube(s.youtube_key, quota=quota, max_age_days=days)
            novel = st.channels_of_genre(NOVEL, limit=channels)
            if novel:
                typer.echo(f"quét thêm video mới của {len(novel)} kênh truyện chữ")
                step_discover(st, ChannelUploads(yt), novel, channel_videos, **options)
    except QuotaExceeded as e:
        typer.echo(f"dừng giữa chừng: {e}. Video đã quét được giữ lại.")
    hist = History(history_path(s.db))
    hist.add_skipped(skipped)                  # để trang quản lý hiện video bị loại và lý do
    hist.close()
    typer.echo(f"video mới: {len(added)}; bỏ {len(skipped)} video không phải truyện chữ (--keep-all để giữ)")
    if skipped:
        typer.echo("bỏ theo thể loại: " + ", ".join(f"{g} {n}" for g, n in Counter(r for r, _ in skipped).most_common()))
    if failed:
        typer.echo(f"CHÚ Ý: {len(failed)} video chưa phân loại được (lỗi hoặc hết hạn mức DeepSeek), lần quét sau thử lại")
    if classifier:
        u = classifier.usage
        typer.echo(f"DeepSeek phân loại: {u['prompt_tokens']} token vào, {u['completion_tokens']} token ra")
    for reason, v in skipped:
        typer.echo(f"  [{reason}] {v.title[:70]} ({v.channel})")
    now = utcnow()
    for label, k in (("Shorts", "short"), ("Video dài", "long")):
        group = sorted((v for v in added if v.kind == k), key=lambda v: -views_per_hour(v, now))
        if group:
            typer.echo(f"{label} mới: {len(group)}, đứng đầu theo view/giờ:")
            for i, v in enumerate(group[:10], 1):
                typer.echo(f"  {i}. {views_per_hour(v, now):.0f}/giờ  {v.title[:70]}  {v.url}")


@app.command()
def genres(apply: bool = typer.Option(False, "--apply", help="Loại hẳn video không phải truyện chữ khỏi hàng xử lý.")):
    """Phân loại thể loại cho video đã nằm trong kho từ trước. Mặc định chỉ liệt kê, không đổi trạng thái video."""
    s, st = _ctx()
    if not s.deepseek_key:
        raise typer.BadParameter("thiếu DEEPSEEK_API_KEY")
    classify = GenreClassifier(s.deepseek_key, guard=QuotaGuard(st, "genre_calls", s.genre_daily_calls))
    failed: list[str] = []
    skip = genre_skip(classify, st.genre_of, lambda v: st.save_genre(v.key, v.genre, v.channel_id), failed)
    count: Counter = Counter()
    for stage in (x for x in Stage if x != Stage.REJECTED):
        for v in st.by_stage(stage):
            if v.platform != "youtube":
                continue
            reason = skip(v)
            count[reason or NOVEL] += 1
            if reason == UNKNOWN:
                continue
            if reason:
                typer.echo(f"  [{reason}] {v.title[:70]} ({v.channel})")
                if apply:
                    v.skip, v.stage = reason, Stage.REJECTED
            st.save(v)
    typer.echo(", ".join(f"{g}: {n}" for g, n in count.most_common()) or "không có video nào")
    typer.echo(f"DeepSeek: {classify.usage['prompt_tokens']} token vào, {classify.usage['completion_tokens']} token ra"
               + ("" if apply else ". Chưa loại video nào (thêm --apply để loại)."))


@app.command("import")
def import_cmd(paths: list[Path] = typer.Argument(..., help="File hoặc thư mục: vnr.db của lần chạy khác, proposals*.jsonl, data/experiments.")):
    """Nhập số liệu cũ vào history.db để trang quản lý hiện đủ. Chỉ đọc file nguồn, không gọi API, không đụng hàng xử lý."""
    s, _ = _ctx()
    hist = History(history_path(s.db))
    try:
        done = import_paths(hist, paths, skip=[Path(s.db), Path(history_path(s.db))])
    except FileNotFoundError as e:
        raise typer.BadParameter(f"không thấy {e}")
    finally:
        hist.close()
    for run, n in done:
        typer.echo(f"  {run}: {n}")
    typer.echo(f"đã nhập {len(done)} nguồn vào {history_path(s.db)}")


@app.command("add-urls")
def add_urls(file: Path):
    """TikTok: nạp danh sách URL dán tay (mỗi dòng một URL)."""
    _, st = _ctx()
    videos = from_urls(file.read_text(encoding='utf-8').splitlines(), fetch=ytdlp_metadata)
    typer.echo(f"video mới: {sum(st.upsert(v) for v in videos)}")


def _tiktok_profile(s: Settings) -> Path:
    return Path(s.db).parent / "tiktok-profile"           # chứa cookie đăng nhập: nằm trong data/ (gitignore)


@app.command("tiktok-login")
def tiktok_login():
    """Mở cửa sổ Edge riêng của radar để bạn tự đăng nhập TikTok (nên dùng tài khoản phụ), xong thì đóng cửa sổ."""
    s, _ = _ctx()
    try:
        tiktok.open_login(_tiktok_profile(s))
    except FileNotFoundError as e:
        raise typer.BadParameter(str(e))
    typer.echo("Đã mở Edge. Đăng nhập TikTok trong cửa sổ đó (quét mã QR là gọn nhất), rồi ĐÓNG cửa sổ trước khi quét.")


@app.command("tiktok-scan")
def tiktok_scan(min_vph: float = typer.Option(100, help="Ngưỡng viral của video tìm được: view mỗi giờ."),
                wait_captcha: bool = typer.Option(False, "--wait-captcha",
                                                  help="Bạn đang ngồi máy: gặp captcha thì đứng chờ bạn giải rồi quét tiếp.")):
    """Đọc trang tìm kiếm, hashtag và kênh TikTok bằng Edge trên máy này (chỉ đọc, chậm, dừng khi gặp captcha).
    Trái điều khoản của TikTok: tài khoản có thể bị hạn chế."""
    s, st = _ctx()
    skipped: list = []
    try:
        with tiktok.EdgeBrowser(_tiktok_profile(s)) as browser:
            r = tiktok.run_scan(st, browser, skipped=skipped, min_vph=min_vph, say=typer.echo,
                                wait_captcha=tiktok.WAIT_CAPTCHA if wait_captcha else 0)
    except ImportError:
        raise typer.BadParameter('thiếu Playwright: pip install -e ".[tiktok]"')
    except Exception as e:
        typer.echo(f"không mở được Edge (cửa sổ đăng nhập còn mở?): {str(e).splitlines()[0] if str(e) else type(e).__name__}")
        raise typer.Exit(1)
    hist = History(history_path(s.db))
    hist.add_skipped(skipped)
    hist.close()
    typer.echo(f"TikTok: mở {r['pages']} trang, đọc {r['read']} video, thêm {r['added']} video vào hàng đợi, "
               f"bỏ {r['skipped']} video không phải truyện chữ")
    if r["note"]:
        typer.echo(r["note"])
    if not r["ok"]:
        raise typer.Exit(1)


@app.command("tiktok-resume")
def tiktok_resume():
    """Cho quét TikTok lại sau khi đã dừng vì captcha/cảnh báo (tự mở TikTok kiểm tra trước)."""
    _, st = _ctx()
    st.set_flag(tiktok.PAUSED, "")
    typer.echo("đã bỏ tạm dừng quét TikTok")


@app.command("tiktok-channels")
def tiktok_channels(add: list[str] = typer.Argument(None, help="@tên hoặc link kênh để thêm; bỏ trống để xem danh sách.")):
    """Danh sách kênh TikTok review truyện được theo dõi (sửa/xóa ở trang quản lý, mục TikTok)."""
    _, st = _ctx()
    if add:
        good, bad = tiktok.parse_channels("\n".join([st.get_flag(tiktok.CHANNELS), *add]))
        st.set_flag(tiktok.CHANNELS, "\n".join(good))
        for line in bad:
            typer.echo(f"không đọc được: {line}")
    names = tiktok.channels(st)
    typer.echo(f"{len(names)} kênh: " + ", ".join(f"@{n}" for n in names))


@app.command()
def extract(ocr: bool = typer.Option(True, help="Video không phụ đề, không lời đọc thì đọc chữ trên hình (cần tesseract)."),
            kind: str = typer.Option("all", help="shorts, long hoặc all (Shorts luôn làm trước).")):
    """Lấy phụ đề (yt-dlp); không có thì ASR local (cài [asr]); không có lời đọc thì OCR."""
    if kind not in KINDS:
        raise typer.BadParameter("--kind phải là shorts, long hoặc all")
    s, st = _ctx()
    extractors = [captions_extractor, asr_extractor] + ([ocr_extractor] if ocr else [])
    typer.echo(f"đã lấy text: {step_extract(st, extractors, only_kind=KINDS[kind])}")
    if ocr and not ocr_available():
        typer.echo("(chưa có tesseract hoặc ffmpeg trên PATH: bỏ qua bước OCR)")


@app.command()
def ideas(use_llm: bool = typer.Option(True, help="Tắt để chỉ dùng luật, 0 đồng."),
          max_chunks: int = typer.Option(4, help="Số đoạn transcript (3000 ký tự) gửi DeepSeek cho mỗi video.")):
    """Rút ý tưởng: luật trước, DeepSeek sau (cần DEEPSEEK_API_KEY)."""
    s, st = _ctx()
    llm = deepseek_llm(s.deepseek_key, guard=QuotaGuard(st, "llm_calls", s.llm_daily_calls)) if use_llm and s.deepseek_key else None
    try:
        typer.echo(f"ý tưởng: {step_ideas(st, llm, max_chunks)}")
    except QuotaExceeded as e:
        typer.echo(f"dừng: {e}. Video đã xử lý được giữ lại; chạy tiếp vào ngày mai hoặc tăng VNR_LLM_DAILY_CALLS.")
        raise typer.Exit(1)


@app.command()
def match(use_llm: bool = typer.Option(False, help="Cho DeepSeek CHỌN trong ≤5 ứng viên khi Hán Việt chưa đủ chắc (vài xu).")):
    """Tra truyện gốc trong danh mục JSONL (VNR_CATALOG) và chỉ mục rộng hơn (VNR_INDEX, nếu có);
    có file Unihan (VNR_UNIHAN) thì tra Hán Việt ngược trước."""
    s, st = _ctx()
    rows, hv = _rows(s), None
    uni = Path(s.unihan)
    if uni.exists():
        hv = HanVietIndex(rows, Readings.from_unihan(uni, uni.with_name("Unihan_Variants.txt")))
    llm = deepseek_llm(s.deepseek_key, guard=QuotaGuard(st, "llm_calls", s.llm_daily_calls)) if use_llm and s.deepseek_key else None
    idx = CatalogIndex([(r.title_zh, r.site, r.url) for r in rows])
    typer.echo(f"khớp: {step_match(st, idx, hv=hv, llm=llm, sig=catalog_sig(idx.rows))}  (chưa khớp: `vnradar review`)")


def _rows(s: Settings) -> list:
    try:
        return load_source_rows(Path(s.catalog), Path(s.index), Path(s.characters))
    except FileNotFoundError as e:
        raise typer.BadParameter(str(e))


def _hv(s: Settings) -> HanVietIndex:
    uni = Path(s.unihan)
    if not uni.exists():
        raise typer.BadParameter(f"thiếu {uni}: tải Unihan.zip từ unicode.org, giải nén Unihan_Readings.txt (và Unihan_Variants.txt)")
    return HanVietIndex(_rows(s), Readings.from_unihan(uni, uni.with_name("Unihan_Variants.txt")))


def _catalog(s: Settings) -> tuple:
    """(Catalog, CatalogIndex, sig) để giải và xuất kết quả; thiếu danh mục thì vẫn chạy, chỉ là không khớp được."""
    try:
        rows = load_source_rows(Path(s.catalog), Path(s.index), Path(s.characters))
    except FileNotFoundError as e:
        typer.echo(f"(không có danh mục: {e})", err=True)
        rows = []
    uni = Path(s.unihan)
    hv = HanVietIndex(rows, Readings.from_unihan(uni, uni.with_name("Unihan_Variants.txt"))) if rows and uni.exists() else None
    idx = CatalogIndex([(r.title_zh, r.site, r.url) for r in rows])
    return Catalog(rows, hv), idx, catalog_sig(idx.rows) if rows else ""


@app.command()
def solve(url: str = typer.Argument(..., help="Link video YouTube hoặc TikTok."),
          as_json: bool = typer.Option(False, "--json", help="In đúng một dòng JSON (khuôn mục 12.3 của web) ra stdout."),
          use_llm: bool = typer.Option(False, "--llm", help="Cho DeepSeek rút tên và chọn trong ứng viên (tốn tiền: cần chủ hệ thống đồng ý)."),
          links: bool = typer.Option(False, "--links", help="Tra link bản dịch trên các trang dịch (chậm, theo robots.txt)."),
          ocr: bool = typer.Option(True, help="Video không phụ đề, không lời đọc thì đọc chữ trên hình."),
          fresh: bool = typer.Option(False, help="Giải lại dù video đã giải trước (khớp do người nhập vẫn giữ).")):
    """Giải một video: video đã giải trước thì trả ngay; không thì đọc mô tả, chưa chắc mới lấy phụ đề / nghe / đọc chữ
    trên hình rồi tra danh mục. Cầu nối của web (LOOKUP_SOLVER_CMD="vnradar solve --json") gọi lệnh này."""
    s, st = _ctx()
    cat, idx, sig = _catalog(s)
    llm = deepseek_llm(s.deepseek_key, guard=QuotaGuard(st, "llm_calls", s.llm_daily_calls)) if use_llm and s.deepseek_key else None
    extractors = [captions_extractor, asr_extractor] + ([ocr_extractor] if ocr else [])

    def find_links(store, v) -> None:
        step_translations(store, linked_targets(store, v), Fetcher())

    try:
        row = solve_url(st, url, index=idx, cat=cat, extractors=extractors, fetch_meta=ytdlp_metadata, llm=llm, sig=sig, fresh=fresh,
                        find_links=find_links if links else None)
    except BadURL as e:
        typer.echo(f"link không dùng được: {e}", err=True)
        raise typer.Exit(2)
    except QuotaExceeded as e:
        typer.echo(f"dừng: {e}", err=True)
        raise typer.Exit(3)
    if as_json:
        typer.echo(json.dumps(row, ensure_ascii=False))
        return
    typer.echo(f"{row['status']} ({row.get('confidence')}): {row.get('title_seen') or row['url']}")
    for c in row["candidates"]:
        typer.echo(f"  {c['score']:.2f} {c['title_zh']} {c.get('title_vi', '')} - {c.get('reason', '')}")
        for x in c.get("links", [])[:3]:
            typer.echo(f"      {x.get('chapters') or '?'} chương  {x['url']}")


@app.command("export-solutions")
def export_solutions(out: Path = typer.Option(Path("data/solutions.jsonl"), help="File JSONL cho `python -m app.lookup.bridge import` của web."),
                     since: str = typer.Option("", help="Chỉ video lấy chữ (hoặc đăng) từ ngày này, YYYY-MM-DD."),
                     every: bool = typer.Option(False, "--all", help="Xuất cả video đã xuất mà kết quả không đổi.")):
    """Xuất video đã giải trước và link bản dịch thành JSONL để web nạp sẵn (người đọc dán link là có kết quả ngay).
    Mặc định chỉ xuất video có kết quả mới hoặc đổi so với lần xuất trước. Không gọi mạng, không tốn tiền."""
    s, st = _ctx()
    when = None
    if since:
        try:
            when = datetime.strptime(since, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            raise typer.BadParameter("--since phải là YYYY-MM-DD")
    cat, _, _ = _catalog(s)
    rows, sigs = export_rows(st, cat, since=when, changed_only=not every)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    tmp.replace(out)
    st.mark_exported(sigs)        # chỉ đánh dấu sau khi file đã ghi xong
    by: dict[str, int] = {}
    for r in rows:
        by[r["status"]] = by.get(r["status"], 0) + 1
    typer.echo(f"{len(rows)} video -> {out}  " + ", ".join(f"{k} {v}" for k, v in sorted(by.items())))


@app.command()
def review(top: int = 3):
    """Hàng chờ duyệt: ý tưởng chưa tìm được truyện gốc, kèm lý do và ứng viên gần nhất. Xử lý bằng `resolve`/`alias`/`dismiss`."""
    _, st = _ctx()
    st_ = unmatched_stats(st)
    typer.echo(f"ý tưởng {st_['ideas']}, đã khớp {st_['matched']}, chờ duyệt {st_['open']} (tỉ lệ {st_['unmatched_rate']}), "
               f"theo lý do {st_['by_reason']}, đã loại {st_['dismissed']}")
    for u in st.unmatched("open"):
        typer.echo(f"{u.idea_key}: {u.title or '?'} [{u.reason}, thử {u.attempts} lần]")
        for c in u.candidates[:top]:
            typer.echo(f"    {c['score']:.2f} {c['title_zh']} / {c['author']} {c['url']}")


@app.command()
def resolve(idea_key: str, title_zh: str, url: str, site: str = "manual"):
    """Nhập tay tên Trung + URL https cho ý tưởng chưa khớp (kể cả truyện chưa có trong danh mục)."""
    _, st = _ctx()
    try:
        m = resolve_manual(st, idea_key, title_zh, url, site)
    except (ValueError, KeyError) as e:
        raise typer.BadParameter(str(e))
    typer.echo(f"đã ghi: {idea_key} -> {m.title_zh} {m.source_url}")


@app.command("dismiss")
def dismiss_cmd(idea_key: str, note: str = ""):
    """Loại ý tưởng (truyện Hàn/Nhật, không phải truyện chữ): không thử lại, không trả lời."""
    _, st = _ctx()
    dismiss(st, idea_key, note)
    typer.echo("đã loại")


@app.command()
def alias(title_vi: str, url: str):
    """Xác nhận tay: tên Việt này là truyện có URL này trong danh mục. Lần sau tra thẳng, không tốn LLM."""
    s, st = _ctx()
    row = next((r for r in _rows(s) if r.url == url), None)
    if not row:
        raise typer.BadParameter("URL không có trong danh mục")
    st.save_alias(title_key(title_vi), SourceMatch(idea_key="", title_zh=row.title_zh, source_site=row.site,
                                                   source_url=row.url, score=1.0, method="alias"))
    typer.echo(f"đã ghi: {title_vi} -> {row.title_zh}")


@app.command("eval-match")
def eval_match(gold: Path):
    """Đo độ chính xác tra truyện gốc trên bộ đáp án JSONL (xem docs/gold-template.jsonl). 0 đồng."""
    s, _ = _ctx()
    typer.echo(json.dumps(evaluate([json.loads(x) for x in gold.read_text(encoding="utf-8").splitlines() if x.strip()], _hv(s)),
                          ensure_ascii=False, indent=2))


@app.command("index-source")
def index_source(out: Path = typer.Option(None, help="Mặc định VNR_INDEX (data/index.piaotia.jsonl)."),
                 max_pages: int = typer.Option(0, help="0 = đọc hết (~540 trang, 2 giây mỗi trang, khoảng 30 phút).")):
    """Dựng chỉ mục tên truyện (tên, tác giả, link) từ trang liệt kê của piaotia. Không tải chương, không tốn tiền."""
    s, _ = _ctx()
    n = piaotia.build_index(out or Path(s.index), max_pages=max_pages,
                            progress=lambda k, page, last, total: typer.echo(f"thể loại {k}, trang {page}/{last}: {total} truyện")
                            if page % 20 == 0 or page == last else None)
    typer.echo(f"chỉ mục có {n} truyện -> {out or s.index}")


@app.command("index-titles")
def index_titles(out: Path = typer.Option(Path("data/catalog.titles.jsonl")), batch: int = 40):
    """Dịch nghĩa tên Trung của cả danh mục MỘT LẦN (DeepSeek, ~vài xu/1000 truyện; chạy tay). Ghi ra file mới."""
    s, st = _ctx()
    if not s.deepseek_key:
        raise typer.BadParameter("cần DEEPSEEK_API_KEY")
    llm = deepseek_llm(s.deepseek_key, guard=QuotaGuard(st, "llm_calls", s.llm_daily_calls))
    rows = translate_titles(load_rows(Path(s.catalog)), llm, batch)
    dump_rows(rows, out)
    typer.echo(f"đã dịch {sum(bool(r.title_vi) for r in rows)}/{len(rows)} tên -> {out} (đặt VNR_CATALOG trỏ vào file này nếu muốn dùng)")


@app.command()
def characters(max_cost_usd: float = typer.Option(..., help="Trần chi tiêu, USD, cộng dồn mọi lần chạy (sổ chi --ledger). Bắt buộc."),
               preview: int = typer.Option(0, help="Chỉ làm N truyện ưu tiên nhất rồi in chi phí thật và ước tính phần còn lại."),
               limit: int = typer.Option(0, help="Làm tối đa N truyện lần này (0 = tới khi hết danh mục hoặc chạm trần)."),
               text: Path = typer.Option(None, help="JSONL {url, text}: phần đầu truyện xuất từ web dịch. Có đoạn văn thì tên được kiểm trong đoạn đó."),
               out: Path = typer.Option(None, help="Mặc định VNR_CHARACTERS (data/characters.jsonl). Chạy lại thì làm tiếp."),
               ledger: Path = typer.Option(Path("data/characters.cost.json"), help="Sổ chi: tổng tiền đã dùng cho bước này."),
               allow_peak: bool = typer.Option(False, "--allow-peak", help="Cho chạy giờ cao điểm (giá gấp đôi)."),
               model: str = typer.Option("deepseek-flash"),
               batch: int = typer.Option(10, help="Số truyện không có đoạn văn hỏi chung một lượt."),
               votes: int = typer.Option(2, help="Số lần hỏi độc lập cho truyện không có đoạn văn; chỉ giữ tên mọi lần đều nêu."),
               excerpt_chars: int = typer.Option(4000, help="Số ký tự đầu truyện gửi đi."),
               max_tokens: int = typer.Option(600),
               price_in: float = typer.Option(0.15, help="USD / 1 triệu token input không trúng cache, giờ thấp điểm."),
               price_in_hit: float = typer.Option(0.003, help="USD / 1 triệu token input trúng cache, giờ thấp điểm."),
               price_out: float = typer.Option(0.6, help="USD / 1 triệu token output, giờ thấp điểm."),
               peak_multiplier: float = typer.Option(2.0, help="Giờ cao điểm đắt gấp mấy lần.")):
    """Lập kho tên nhân vật bằng DeepSeek (TỐN TIỀN, chạy tay). Có trần chi cứng, mặc định chỉ chạy giờ thấp điểm,
    truyện viral nhất làm trước. Kết quả gắn vào danh mục khi khớp (`vnradar match`)."""
    import httpx
    from .llm import chat
    from .source import characters as chars
    s, st = _ctx()
    if not s.deepseek_key:
        raise typer.BadParameter("cần DEEPSEEK_API_KEY")
    if max_cost_usd <= 0:
        raise typer.BadParameter("--max-cost-usd phải lớn hơn 0")
    now = chars.utc_now
    if chars.is_peak(now()) and not allow_peak:
        typer.echo("đang giờ cao điểm DeepSeek (giá gấp đôi): thứ Hai-thứ Sáu 01:00-04:00 và 06:00-10:00 UTC. "
                   "Chạy lại sau, hoặc thêm --allow-peak.")
        raise typer.Exit(2)
    out = out or Path(s.characters)
    book = chars.Ledger.open(ledger, max_cost_usd)
    rows = chars.priority(_rows(s), chars.viral_views(st))
    texts = chars.load_texts(text)
    prices = chars.Prices(price_in, price_in_hit, price_out, peak_multiplier)
    http = httpx.Client(timeout=120)
    left_before = len([r for r in rows if r.url not in chars.done_urls(out)])
    typer.echo(f"danh mục {len(rows)} truyện, còn {left_before} chưa làm, {len(texts)} truyện có đoạn văn; "
               f"đã chi {book.spent_usd:.4f}/{max_cost_usd:.2f} USD")
    rep = chars.run(rows, texts=texts, ledger=book, out=out, prices=prices, max_tokens=max_tokens, now=now,
                    allow_peak=allow_peak, limit=preview or limit, batch=batch, votes=votes,
                    excerpt_chars=excerpt_chars, model=model,
                    llm_call=lambda p: chat(s.deepseek_key, p, http=http, model=model, max_tokens=max_tokens),
                    progress=lambda r: typer.echo(f"  {r.works} truyện ({r.with_names} có tên), {r.calls} lượt gọi, "
                                                  f"{r.spent_usd:.4f} USD") if r.works % 50 < 10 else None)
    typer.echo(f"xong lần này: {rep.works} truyện, {rep.with_names} có tên, {rep.calls} lượt gọi, {rep.spent_usd:.4f} USD. "
               f"Tổng sổ chi: {book.spent_usd:.4f}/{max_cost_usd:.2f} USD -> {ledger}")
    if preview:
        for title, cost in rep.per_work:
            typer.echo(f"  {title}: {cost:.5f} USD")
        if rep.works:
            left = left_before - rep.works
            avg = rep.spent_usd / rep.works
            typer.echo(f"trung bình {avg:.5f} USD/truyện; {left} truyện còn lại ước {avg * left:.2f} USD "
                       "(truyện có đoạn văn đắt hơn truyện chỉ có tên)")
    reasons = {"budget": "chạm trần chi tiêu", "peak": "sang giờ cao điểm", "limit": "đủ số truyện yêu cầu"}
    if rep.stopped in reasons:
        typer.echo(f"dừng: {reasons[rep.stopped]}. Chạy lại cùng lệnh để làm tiếp (truyện đã làm được bỏ qua).")


@app.command()
def handoff(jsonl: Path = typer.Option(None, help="Ghi thêm một file JSONL cho `python -m scripts.import_proposals` của truyen-dich-viet."),
            check: bool = typer.Option(True, "--check/--no-check", help="Tra bản dịch có sẵn trên trang khác trước khi đề xuất.")):
    """Ghi đề xuất vào outbox (và --jsonl cho hàng chờ duyệt của web dịch). Không dịch.
    Trước đó tra xem truyện đã có bản dịch công khai chưa và ghi kết quả vào đề xuất."""
    s, st = _ctx()
    if check:
        step_translations(st, matched_targets(st), Fetcher(), progress=_show_check)
    typer.echo(f"đề xuất: {step_handoff(st, Path(s.outbox))}")
    if jsonl:
        cat, idx = Path(s.catalog), Path(s.index)
        rows = load_source_rows(cat, idx) if cat.exists() or idx.exists() else []
        n = write_proposals_jsonl(proposal_rows(st, rows, Library(rows)), jsonl)
        typer.echo(f"{n} truyện chưa có trong thư viện web dịch -> {jsonl}")


def _show_check(c) -> None:
    head = f"{c.title_vi} {c.title_zh}".strip()
    if c.status == "owned":
        typer.echo(f"{head}: {c.note}")
        return
    usable = [x for x in c.links if x.confidence != "low"]
    label = {"found": f"ĐÃ CÓ {len(usable)} link", "not_found": f"chưa thấy trên {len(c.sites_checked)} trang",
             "unchecked": "không trang nào đọc được"}.get(c.status, c.status)
    typer.echo(f"{head}: {label}")
    for x in c.links:
        typer.echo(f"    [{x.confidence}] {describe(x)} {x.url}")
    for site, why in c.sites_failed.items():
        typer.echo(f"    (bỏ qua {site}: {why})")


@app.command()
def translations(file: Path = typer.Option(None, "--file", help='JSONL: {"title_vi","title_zh","author_vi","alt_titles"}.'),
                 title: str = typer.Option("", help="Tra một truyện theo tên Việt."),
                 zh: str = typer.Option("", help="Tên Trung đi cùng --title."),
                 author: str = typer.Option("", help="Tác giả (Hán Việt) đi cùng --title."),
                 refresh: bool = typer.Option(False, help="Tra lại cả truyện vừa tra trong 14 ngày."),
                 show: bool = typer.Option(False, help="Chỉ in kết quả đã lưu, không gọi mạng.")):
    """Truyện đã có bản dịch tiếng Việt công khai chưa? Mặc định tra mọi truyện đã khớp tên Trung.
    Chỉ lưu link và số chương, không tải nội dung; đi chậm, theo robots.txt. Không tốn tiền."""
    _, st = _ctx()
    if show:
        for c in st.translations():
            _show_check(c)
        return
    if title:
        targets = [Target(title, zh, author)]
    elif file:
        targets = load_targets(file.read_text(encoding="utf-8").splitlines())
    else:
        targets = matched_targets(st)
    if not targets:
        typer.echo("chưa có truyện nào đã khớp tên Trung (dùng --title hoặc --file)")
        return
    step_translations(st, targets, Fetcher(), refresh=refresh, progress=_show_check)


@app.command("own-translation")
def own_translation(title_vi: str, zh: str = typer.Option("", help="Tên Trung."), note: str = ""):
    """Đánh dấu "tôi đã có file dịch truyện này": không tra, không gắn link của người khác."""
    _, st = _ctx()
    _show_check(mark_owned(st, title_vi, zh, note))


@app.command()
def links(min_chapters: int = 20):
    """Truyện đã khớp nằm ở đâu trong web dịch: đã dịch (kèm link), đã nạp chưa dịch, hay chưa có (sẽ đề xuất)."""
    s, st = _ctx()
    lib = Library.from_jsonl(Path(s.catalog))
    for k, m, state in match_states(st, lib):
        link, n = state.link_for_reply(min_chapters)
        note = f"{state.state} {n} chương {link or state.web_url}".strip()
        typer.echo(f"{k}: {m.title_zh} -> {note}")


@app.command()
def video(idea_key: str = typer.Argument("", help="Mã ý tưởng; bỏ trống để xem danh sách."),
          url: str = typer.Option("", help="Link truyện trên web của bạn (ghim bình luận)."),
          chapters: int = typer.Option(0, help="Số chương đã dịch; cần đủ 20 mới làm gói đăng."),
          preview: bool = typer.Option(False, help="Dựng bản xem thử dù truyện chưa đủ chương."),
          engine: str = typer.Option("auto", help="Giọng đọc: auto, vieneu, piper."),
          rebuild: str = typer.Option("", help="Dựng lại video của gói đã có (mã thư mục trong data/publish).")):
    """Viết kịch bản riêng (DeepSeek), kiểm độ giống, dựng video dọc 9:16 vào data/publish. KHÔNG đăng gì."""
    s, st = _ctx()
    root = Path(os.environ.get("VNR_PUBLISH_DIR", "data/publish"))
    missing = [x for x in ("ffmpeg", "ffprobe") if not shutil.which(x)]
    if missing:
        raise typer.BadParameter(f"không thấy {', '.join(missing)} trên PATH")
    tts = default_tts(engine)
    if rebuild:
        d = root / Path(rebuild).name
        if not (d / "meta.json").exists():
            raise typer.BadParameter(f"không có gói {d}")
        v = st.get(json.loads((d / "meta.json").read_text(encoding="utf-8"))["idea_key"].rsplit("#", 1)[0])
        try:
            typer.echo(str(rebuild_video(d, tts, v.transcript if v else "")))
        except ValueError as e:
            raise typer.BadParameter(str(e))
        return
    if not idea_key:
        for r in st.db.execute("SELECT DISTINCT video_key FROM ideas"):
            for i in st.ideas_of(r["video_key"]):
                typer.echo(f"{i.key}  {i.title_vi or i.title_zh_guess}")
        return
    video_key = idea_key.rsplit("#", 1)[0]
    idea = next((i for i in st.ideas_of(video_key) if i.key == idea_key), None)
    if idea is None:
        raise typer.BadParameter("không có ý tưởng này (chạy `vnradar video` để xem danh sách)")
    if not preview and (chapters < 20 or not url.startswith("https://")):
        raise typer.BadParameter("gói đăng cần --url https và --chapters từ 20 trở lên; muốn xem trước thì thêm --preview")
    if not s.deepseek_key:
        raise typer.BadParameter("cần DEEPSEEK_API_KEY để viết kịch bản")
    llm = deepseek_llm(s.deepseek_key, guard=QuotaGuard(st, "llm_calls", s.llm_daily_calls), json_mode=False)
    v = st.get(video_key)
    script = write_script(idea, llm, reference=v.transcript if v else "")
    d = write_package(root, idea, script, url, chapters, tts=tts, preview=preview)
    typer.echo(f"độ giống {script.overlap:.3f} -> {d}" + ("  (vượt ngưỡng: chưa dựng video, xem trên `vnradar web`)" if script.needs_review else f"  video: {d / 'video.mp4'}"))


@app.command()
def queue():
    """Liệt kê bản nháp chờ duyệt."""
    _, st = _ctx()
    for d in st.drafts("pending"):
        typer.echo(f"#{d.id} [{d.kind}] {d.video_key}: {d.text}")


@app.command()
def approve(draft_id: int):
    s, st = _ctx()
    typer.echo("đã duyệt" if DraftQueue(st, s.comment_daily_limit, s.comment_dry_run).approve(draft_id) else "không duyệt được")


@app.command()
def stop(reason: str = "thủ công"):
    """Công tắc dừng khẩn cấp."""
    _, st = _ctx()
    st.stop(reason)


@app.command()
def resume():
    _, st = _ctx()
    st.resume()


@app.command()
def web(port: int = typer.Option(8765, help="Cổng; chỉ nghe trên 127.0.0.1."),
        host: str = typer.Option("127.0.0.1", help="Chỉ nhận loopback (trang chưa có đăng nhập).")):
    """Trang quản lý cục bộ (tiếng Việt): duyệt ý tưởng, nháp, hạn mức, dừng khẩn cấp. Không đăng gì, không gọi API."""
    from .web import serve
    s, _ = _ctx()
    try:
        serve(s, host, port)
    except ValueError as e:
        raise typer.BadParameter(str(e))


if __name__ == "__main__":
    app()
