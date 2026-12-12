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
        return cls(table)

    def of(self, ch: str) -> set[str]:
        return self.table.get(ch, set())


class Row(NamedTuple):
    title_zh: str
    site: str
    url: str
    author: str = ""
    blurb: str = ""


def load_rows(path: Path) -> list[Row]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            d = json.loads(line)
            rows.append(Row(d["title_zh"], d["site"], d["url"], d.get("author", ""), d.get("blurb", "")))
    return rows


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


@dataclass
class Candidate:
    row: Row
    score: float
    matched: int
    author_hit: bool = False


class HanVietIndex:
    def __init__(self, rows: list[Row], readings: Readings):
        self.rows, self.readings = rows, readings

    def candidates(self, title_vi: str, author_vi: str = "", top: int = 5, floor: float = 0.5) -> list[Candidate]:
        vt = tokens(title_vi)
        at = tokens(author_vi)
        out = []
        for r in self.rows:
            score, n = align_score(vt, r.title_zh, self.readings)
            hit = bool(at and r.author and align_score(at, r.author, self.readings)[0] >= 0.8)
            if hit:
                score += 0.2                 # tác giả trùng: đủ để tách hai bản cùng tên
            if score >= floor:
                out.append(Candidate(r, round(score, 3), n, hit))
        out.sort(key=lambda c: (-c.score, c.row.title_zh))
        return out[:top]


def decide(cands: list[Candidate], accept: float = 0.85, margin: float = 0.15, min_matched: int = 3) -> Candidate | None:
    """Tự chấp nhận chỉ khi áp đảo: điểm cao, hơn hẳn ứng viên thứ hai (hoặc là bản trùng khít duy nhất), và khớp đủ nhiều chữ (tên 2 chữ quá dễ trùng,
    trừ khi trùng cả tác giả). Còn lại để LLM chọn hoặc người duyệt."""
    if not cands:
        return None
    best = cands[0]
    second = cands[1].score if len(cands) > 1 else 0.0
    clear = best.score - second >= margin or (best.score >= 0.99 and second < 0.99)   # trùng khít duy nhất cũng đủ rõ
    if best.score >= accept and clear and (best.matched >= min_matched or best.author_hit):
        return best
    return None


PICK_PROMPT = (
    "Dưới đây là tên một truyện (tiếng Việt) kèm tóm tắt, và danh sách truyện Trung CÓ THẬT trong danh mục. "
    "Chọn truyện gốc nếu CHẮC CHẮN cùng một truyện; nếu không chắc hoặc không có, trả null. "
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
    cands = index.candidates(idea.title_vi, author_vi)
    best, method = decide(cands), "hanviet"
    if best is None and llm and cands:
        best, method = pick_with_llm(idea, cands, llm), "hanviet+llm"
    if best is None:
        return None
    return SourceMatch(idea_key=idea.key, title_zh=best.row.title_zh, source_site=best.row.site,
                       source_url=best.row.url, score=min(1.0, best.score), method=method)
