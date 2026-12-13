"""Tra truyện gốc bằng Hán Việt NGƯỢC, không để LLM đoán tên Trung.

Ý tưởng: tên truyện Việt kiểu "convert" chính là cách đọc Hán Việt của tên Trung ("Phàm Nhân Tu Tiên Truyện" =
凡人修仙传). Thay vì đoán chữ Hán từ âm (một âm ứng nhiều chữ), ta đi chiều ngược lại, gần như xác định: đọc
từng chữ của mỗi tên Trung TRONG DANH MỤC thật sang Hán Việt rồi so với tên Việt. Kết quả luôn là truyện có thật
trong danh mục; nếu không có thì trả "không biết" thay vì bịa (truyện Hàn, truyện dịch nghĩa không khớp được).

Không cần mạng. Cần file Unihan_Readings.txt (cột kVietnamese) của Unicode; tùy chọn Unihan_Variants.txt để
mượn âm của chữ phồn thể cho chữ giản thể nếu bảng thiếu âm. Giới hạn: tên Việt dịch NGHĨA (không phải âm Hán
Việt) sẽ không khớp, đi tiếp sang bước xác nhận bằng LLM chọn trong danh sách hoặc để người duyệt."""
from __future__ import annotations
import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, NamedTuple
from ..models import NovelIdea, SourceMatch

_CJK = re.compile(r"[一-鿿㐀-䶿]")
_WORD = re.compile(r"[a-z0-9]+")


def fold(s: str) -> str:
    """Bỏ dấu tiếng Việt, đ -> d, chữ thường."""
    s = unicodedata.normalize("NFD", s.lower().replace("đ", "d"))
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def tokens(s: str) -> list[str]:
    return _WORD.findall(fold(s))


def title_key(title_vi: str) -> str:
    """Khóa bí danh: tên Việt bỏ dấu, chữ thường, một dấu cách (\"Phàm Nhân Tu Tiên\" == \"pham nhan tu tien!\")."""
    return " ".join(tokens(title_vi))


# Unihan thiếu kVietnamese cho nhiều chữ rất hay gặp trong tên truyện (đo trên 16.122 tên piaotia: 42% tên có
# ít nhất một chữ thiếu âm). Bảng này bù các chữ gặp nhiều nhất, mỗi mục là chữ rồi âm Hán Việt.
EXTRA_READINGS = (
    "游du 异dị 者giả 娱ngu 这giá 面diện 就tựu 梦mộng 韩hàn 临lâm 电điện 签thiêm 录lục 巫vu 巨cự 怪quái 掌chưởng "
    "做tố 卡tạp 卡ca 崛quật 祖tổ 爷gia 佬lão 直trực 诡quỷ 归quy 婚hôn 逍tiêu 秘bí 爸ba 吞thôn 聊liêu 食thực 爱ái "
    "北bắc 苍thương 秦tần 婿tế 以dĩ 问vấn 际tế 藏tàng 藏tạng 宅trạch 综tống 综tổng 盟minh 悠du 爆bạo 岁tuế 击kích "
    "锋phong 巅điên 鉴giám 很ngận 峰phong 启khải 枭kiêu 父phụ 儿nhi 斯tư 春xuân 劫kiếp 苟cẩu 纨hoàn 绔khố 捡kiểm "
    "换hoán 诀quyết 牧mục 乡hương 幸hạnh 办biện 靠kháo 茨tỳ 塔tháp 舰hạm 笑tiếu 耀diệu 柯kha 改cải 夏hạ 斋trai "
    "线tuyến 辰thần 贴thiếp 浪lãng 亚á 霄tiêu 量lượng 谁thùy 刚cương 幕mạc 她tha 狩thú 坞ổ 弃khí 静tĩnh 悟ngộ "
    "资tư 恒hằng 赘chuế 匠tượng 氪khắc 融dung 雕điêu 阀phiệt 偷thâu 假giả 辅phụ 环hoàn 维duy 兰lan 爹đa 跑bào "
    "遮già 闻văn 曝bộc 肉nhục 幽u 僵cương 腾đằng"
)


class Readings:
    """Chữ Hán -> tập âm Hán Việt (đã bỏ dấu)."""

    def __init__(self, table: dict[str, set[str]] | None = None):
        self.table = table or {}

    @classmethod
    def from_unihan(cls, readings: Path, variants: Path | None = None) -> "Readings":
        table: dict[str, set[str]] = {}
        for line in readings.read_text(encoding="utf-8").splitlines():
            if line.startswith("U+"):
                cp, field, value = (line.split("\t") + ["", ""])[:3]
                if field == "kVietnamese":
                    table.setdefault(chr(int(cp[2:], 16)), set()).update(tokens(value))
        if variants and variants.exists():
            for line in variants.read_text(encoding="utf-8").splitlines():
                if line.startswith("U+"):
                    cp, field, value = (line.split("\t") + ["", ""])[:3]
                    if field == "kTraditionalVariant":
                        ch = chr(int(cp[2:], 16))
                        for v in value.split():
                            alt = table.get(chr(int(v.split("<")[0][2:], 16)))
                            if alt and ch not in table:
                                table[ch] = set(alt)
        for item in EXTRA_READINGS.split():
            table.setdefault(item[0], set()).update(tokens(item[1:]))
        return cls(table)

    def of(self, ch: str) -> set[str]:
        return self.table.get(ch, set())


class Row(NamedTuple):
    title_zh: str
    site: str
    url: str
    author: str = ""
    blurb: str = ""
    title_vi: str = ""      # tên dịch nghĩa, dịch MỘT LẦN ngoại tuyến từ tên Trung có thật (xem translate_titles)
    # Do `python -m scripts.export_catalog` của truyen-dich-viet ghi; có novel_id nghĩa là truyện đã nằm trong thư viện web dịch.
    novel_id: int = 0
    total_chapters: int = 0
    translated_chapters: int = 0
    web_url: str = ""
    # Tên nhân vật (chữ Hán, cách nhau bởi khoảng trắng) từ kho tên `vnradar characters`; khớp như tên trong giới thiệu.
    characters: str = ""


def load_rows(path: Path) -> list[Row]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            d = json.loads(line)
            rows.append(Row(d["title_zh"], d["site"], d["url"], d.get("author", ""), d.get("blurb", ""), d.get("title_vi", ""),
                            int(d.get("novel_id") or 0), int(d.get("total_chapters") or 0),
                            int(d.get("translated_chapters") or 0), d.get("web_url") or "", d.get("characters") or ""))
    return rows


def load_source_rows(catalog: Path, index: Path, characters: Path | None = None) -> list[Row]:
    """Kho web dịch cộng chỉ mục nguồn rộng hơn (nếu có). Trùng URL thì giữ dòng của kho (có novel_id, giới thiệu);
    truyện chỉ có ở chỉ mục thì chưa nằm trong thư viện nên sẽ thành đề xuất dịch. Có file kho tên nhân vật thì gắn vào."""
    rows = load_rows(catalog) if catalog.exists() else []
    if index.exists():
        seen = {r.url for r in rows}
        rows += [r for r in load_rows(index) if r.url not in seen]
    if not rows:
        raise FileNotFoundError(f"không có truyện nào để tra: thiếu {catalog} và {index}")
    if characters is not None and characters.exists():
        from .characters import attach
        rows = attach(rows, characters)
    return rows


def dump_rows(rows: list[Row], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(r._asdict(), ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    tmp.replace(path)


def align_score(vi_tokens: list[str], zh: str, readings: Readings) -> tuple[float, int]:
    """LCS giữa các âm tiết Việt và các chữ Hán: một âm khớp một chữ khi nằm trong tập âm của chữ đó.
    Trả về (điểm 0..1 = 2*LCS/(n_âm+n_chữ), số cặp khớp). Chịu được từ thừa như "truyện", "chi"."""
    chars = [c for c in zh if _CJK.match(c)]
    if not vi_tokens or not chars:
        return 0.0, 0
    prev = [0] * (len(chars) + 1)
    for t in vi_tokens:
        cur = [0]
        for j, c in enumerate(chars, 1):
            cur.append(prev[j - 1] + 1 if t in readings.of(c) else max(prev[j], cur[j - 1]))
        prev = cur
    lcs = prev[-1]
    return 2 * lcs / (len(vi_tokens) + len(chars)), lcs


def name_in_text(name_tokens: list[str], text: str, readings: Readings) -> bool:
    """Tên nhân vật (phiên âm Hán Việt, >=2 âm tiết) có xuất hiện trong văn bản Trung không: tìm đoạn chữ Hán liên
    tiếp cùng độ dài mà MỖI chữ có âm đúng thứ tự. Tên nhân vật luôn được phiên âm kể cả khi tên truyện bị đổi."""
    n = len(name_tokens)
    if n < 2:
        return False
    for run in re.findall(r"[一-鿿㐀-䶿]+", text):
        for i in range(len(run) - n + 1):
            if all(t in readings.of(run[i + k]) for k, t in enumerate(name_tokens)):
                return True
    return False


def dice(a: list[str], b: list[str]) -> float:
    sa, sb = set(a), set(b)
    return 2 * len(sa & sb) / (len(sa) + len(sb)) if sa and sb else 0.0


# Điểm cộng chưa hiệu chỉnh (cần bộ đáp án, xem evaluate): tác giả trùng, mỗi tên nhân vật trùng (tối đa 2)
W_AUTHOR, W_CHAR = 0.2, 0.15
MT_CAP = 0.9        # tên dịch nghĩa kém tin hơn phiên âm trùng khít


@dataclass
class Candidate:
    row: Row
    score: float                 # tổng điểm dùng để xếp hạng (có thể > 1)
    matched: int
    author_hit: bool = False
    title_score: float = 0.0     # riêng phần tên truyện
    char_hits: int = 0


class HanVietIndex:
    def __init__(self, rows: list[Row], readings: Readings):
        self.rows, self.readings = rows, readings

    def candidates(self, title_vi: str, author_vi: str = "", characters_vi: tuple[str, ...] | list[str] = (),
                   top: int = 5, floor: float = 0.5) -> list[Candidate]:
        vt, at = tokens(title_vi), tokens(author_vi)
        names = [t for t in (tokens(c) for c in characters_vi) if len(t) >= 2]
        out = []
        for r in self.rows:
            ts, n = align_score(vt, r.title_zh, self.readings)
            if r.title_vi:
                mt = MT_CAP * dice(vt, tokens(r.title_vi))
                if mt > ts:
                    ts, n = mt, len(set(vt) & set(tokens(r.title_vi)))
            hit = bool(at and r.author and align_score(at, r.author, self.readings)[0] >= 0.8)
            known = f"{r.blurb} {r.characters}" if r.characters else r.blurb
            ch = sum(name_in_text(nm, known, self.readings) for nm in names[:4]) if known else 0
            if ts < floor and not (hit and ch):
                continue
            score = ts + (W_AUTHOR if hit else 0.0) + W_CHAR * min(ch, 2)
            out.append(Candidate(r, round(score, 3), n, hit, round(ts, 3), ch))
        out.sort(key=lambda c: (-c.score, c.row.title_zh))
        return out[:top]


def decide(cands: list[Candidate], accept: float = 0.85, margin: float = 0.15, min_matched: int = 3) -> Candidate | None:
    """Tự chấp nhận chỉ khi áp đảo: điểm cao, hơn hẳn ứng viên thứ hai (hoặc là bản trùng khít duy nhất), và khớp đủ
    nhiều chữ (tên 2 chữ quá dễ trùng, trừ khi trùng cả tác giả). Hoặc có BẰNG CHỨNG ĐỘC LẬP: tên truyện khớp vừa phải
    cộng trùng tác giả cộng trùng tên nhân vật. Còn lại để LLM chọn hoặc người duyệt."""
    if not cands:
        return None
    best = cands[0]
    second = cands[1] if len(cands) > 1 else None
    gap = best.score - (second.score if second else 0.0)
    exact_unique = best.title_score >= 0.99 and (second is None or second.title_score < 0.99)
    # điểm cộng của tác giả/nhân vật không được tự nâng một tên truyện yếu lên ngưỡng: tên phải khớp >= 0,8 riêng
    if (best.score >= accept and best.title_score >= 0.8 and (gap >= margin or exact_unique)
            and (best.matched >= min_matched or best.author_hit)):
        return best
    if best.author_hit and best.char_hits >= 1 and best.title_score >= 0.5 and gap >= 0.1:
        return best
    return None


PICK_PROMPT = (
    "Dưới đây là tên một truyện (tiếng Việt) kèm tóm tắt, và danh sách truyện Trung CÓ THẬT trong danh mục. "
    "Chọn truyện gốc nếu CHẮC CHẮN cùng một truyện; nếu không chắc hoặc không có, trả null. "
    'Truyện đồng nhân / ngoại truyện / hậu truyện ăn theo (tên trong danh sách có thêm phần đuôi hay đầu mà tên Việt '
    'không có, ví dụ tên gốc cộng "之...") KHÔNG phải truyện gốc: trả null. '
    'KHÔNG tự nghĩ ra tên khác. Trả JSON {{"choice": <số thứ tự hoặc null>}}.\n\n'
    "Tên Việt: {title}\nTóm tắt: {premise}\n\nDanh sách:\n{items}"
)


def pick_with_llm(idea: NovelIdea, cands: list[Candidate], llm: Callable[[str], str]) -> Candidate | None:
    """LLM chỉ được CHỌN trong danh sách (không sinh tên): chặn kiểu dịch ngược tên Việt ra tên Trung bịa."""
    if not cands:
        return None
    items = "\n".join(f"{i}. {c.row.title_zh} — {c.row.author} — {c.row.blurb[:120]}" for i, c in enumerate(cands, 1))
    try:
        choice = json.loads(llm(PICK_PROMPT.format(title=idea.title_vi, premise=idea.premise, items=items))).get("choice")
    except (json.JSONDecodeError, AttributeError, TypeError):
        return None
    if isinstance(choice, int) and not isinstance(choice, bool) and 1 <= choice <= len(cands):
        return cands[choice - 1]
    return None


def find_source_hv(idea: NovelIdea, index: HanVietIndex, llm: Callable[[str], str] | None = None,
                   author_vi: str = "") -> SourceMatch | None:
    if not idea.title_vi:
        return None
    cands = index.candidates(idea.title_vi, author_vi or idea.author_vi or "", idea.characters_vi)
    best, method = decide(cands), "hanviet"
    if best is None and llm and cands:
        best, method = pick_with_llm(idea, cands, llm), "hanviet+llm"
    if best is None:
        return None
    return SourceMatch(idea_key=idea.key, title_zh=best.row.title_zh, source_site=best.row.site,
                       source_url=best.row.url, score=min(1.0, best.score), method=method,
                       title_score=best.title_score, author_hit=best.author_hit, char_hits=best.char_hits)


TITLE_PROMPT = (
    "Dịch SÁT NGHĨA từng tên truyện tiếng Trung sau sang tiếng Việt (không phiên âm Hán Việt, không thêm bớt, "
    'không giải thích). Mỗi phần tử PHẢI viết bằng chữ tiếng Việt, tuyệt đối không chép lại chữ Hán. '
    'Trả JSON {{"titles": [...]}} đúng thứ tự, đúng {n} phần tử.\n\n{items}'
)


def translate_titles(rows: list[Row], llm: Callable[[str], str], batch: int = 40) -> list[Row]:
    """Dịch nghĩa tên truyện MỘT LẦN cho cả danh mục (ngoại tuyến, thủ công, tốn vài xu). Đây là dịch một chuỗi có thật,
    không phải đoán tên nên ít bịa. Lô nào trả sai số phần tử thì bỏ qua lô đó (không ghi nhầm hàng)."""
    out = list(rows)
    for i in range(0, len(rows), batch):
        part = [r for r in rows[i:i + batch] if not r.title_vi or _CJK.search(r.title_vi)]
        if not part:
            continue
        try:
            got = json.loads(llm(TITLE_PROMPT.format(n=len(part), items="\n".join(f"{k}. {r.title_zh}" for k, r in enumerate(part, 1)))))["titles"]
        except (json.JSONDecodeError, KeyError, TypeError):
            continue
        if not isinstance(got, list) or len(got) != len(part) or not all(isinstance(t, str) for t in got):
            continue
        # model đôi khi chép lại nguyên tên Trung (đã gặp cả một lô 40 tên): coi như chưa dịch để lần sau thử lại
        by_url = {r.url: "" if _CJK.search(t) else t.strip() for r, t in zip(part, got)}
        out[i:i + batch] = [r._replace(title_vi=by_url.get(r.url, r.title_vi)) for r in out[i:i + batch]]
    return out


def evaluate(gold: list[dict], index: HanVietIndex) -> dict:
    """Đo chất lượng trên bộ đáp án tự gán nhãn. Mỗi dòng: {"title_vi", "author_vi"?, "characters_vi"?, "expected_url"|null}.
    expected_url null = truyện KHÔNG có trong danh mục (truyện Hàn, chưa nạp...): hệ thống phải từ chối."""
    r = dict(n=len(gold), accepted_right=0, accepted_wrong=0, review_has_answer=0, missed=0, rejected_right=0,
             accepted_but_absent=0)
    for g in gold:
        cands = index.candidates(g["title_vi"], g.get("author_vi", ""), g.get("characters_vi", ()))
        pick, want = decide(cands), g.get("expected_url")
        if want is None:
            r["accepted_but_absent" if pick else "rejected_right"] += 1
        elif pick:
            r["accepted_right" if pick.row.url == want else "accepted_wrong"] += 1
        elif any(c.row.url == want for c in cands):
            r["review_has_answer"] += 1
        else:
            r["missed"] += 1
    acc = r["accepted_right"] + r["accepted_wrong"] + r["accepted_but_absent"]
    present = r["n"] - r["rejected_right"] - r["accepted_but_absent"]
    r["precision"] = round(r["accepted_right"] / acc, 3) if acc else None
    r["recall_auto"] = round(r["accepted_right"] / present, 3) if present else None
    return r
