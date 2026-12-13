import json
import subprocess
from pathlib import Path

import httpx
import pytest

from vnradar.extract.ocr import confident_lines, merge_lines, ocr_extractor
from vnradar.extract.transcript import asr_extractor, head_and_tail
from vnradar.llm import deepseek_llm
from vnradar.models import NovelIdea
from vnradar.publish.package import rebuild_video, write_package
from vnradar.publish.render import build_ass, caption_chunks, clean_for_speech, default_tts
from vnradar.publish.script import ScriptResult


def test_merge_lines_drops_repeats_and_noise():
    frames = ["Nam chính xuyên không\n|| ~ 12\nLOGO", "Nam chính xuyên không\nBị cả gia tộc coi thường",
              "Nam chính xuyén không\nBị cả gia tộc coi thường"]
    assert merge_lines(frames) == "Nam chính xuyên không Bị cả gia tộc coi thường"


def test_ocr_keeps_only_confident_words():
    head = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"
    rows = [f"5\t1\t1\t1\t{line}\t{i}\t0\t0\t1\t1\t{conf}\t{word}"
            for i, (line, conf, word) in enumerate([(1, 96, "Nam"), (1, 91, "chính"), (1, 12, "TIjÐ"), (2, 88, "trở"),
                                                    (2, 75, "về")])]
    assert confident_lines("\n".join([head, "4\t1\t1\t1\t1\t0\t0\t0\t1\t1\t-1\t", *rows])) == "Nam chính\ntrở về"


def test_ocr_reads_frames_and_needs_enough_words():
    def runner(cmd, **kw):
        if cmd[0] == "ffmpeg":
            out = Path(cmd[-1]).parent
            (out / "f00001.jpg").write_bytes(b"1")
            (out / "f00002.jpg").write_bytes(b"2")
        else:
            (Path(cmd[cmd.index("-o") + 1]).parent / "video.mp4").write_bytes(b"x")
        return subprocess.CompletedProcess(cmd, 0)
    pages = {"f00001.jpg": "Truyện này hay lắm mọi người ơi\nNam chính trở về sau một năm",
             "f00002.jpg": "Báo thù cả gia tộc từng coi thường mình"}
    text = ocr_extractor("https://www.tiktok.com/@a/video/1", runner, lambda p: pages[p.name])
    assert text.startswith("Truyện này hay") and "Báo thù" in text
    assert ocr_extractor("https://youtu.be/a", runner, lambda p: "ít chữ thôi") is None
    assert ocr_extractor("https://evil.example/a", runner, lambda p: "x") is None


def test_asr_long_video_downloads_only_first_minutes():
    ran = []

    def runner(cmd, **kw):
        ran.append(cmd)
        if "--download-sections" in cmd:
            (Path(cmd[cmd.index("-o") + 1]).parent / "audio.webm").write_bytes(b"x")
        return subprocess.CompletedProcess(cmd, 0)          # lần đầu: bị lọc vì quá dài, không có file
    assert asr_extractor("https://youtu.be/abc", runner, lambda p: "lời đọc", max_minutes=10) == "lời đọc"
    assert len(ran) == 2 and "*0-600" in ran[1]


def test_asr_skips_video_when_recognition_crashes():
    def runner(cmd, **kw):
        (Path(cmd[cmd.index("-o") + 1]).parent / "audio.webm").write_bytes(b"x")
        return subprocess.CompletedProcess(cmd, 0)

    def boom(p):
        raise RuntimeError("file hỏng")
    assert asr_extractor("https://youtu.be/abc", runner, boom) is None


def test_asr_listens_to_start_and_end_of_long_audio():
    one_minute = list(range(60))          # 1 "mẫu" mỗi giây
    assert head_and_tail(one_minute * 13, 10, rate=1) == [one_minute * 13]
    head, tail = head_and_tail(one_minute * 30, 10, rate=1)
    assert len(head) == 600 and len(tail) == 180


def test_captions_are_short_and_keep_every_word():
    s = "Một đại quản gia tưởng chừng bình thường, hóa ra lại là Ma Hoàng từng thống trị cả thiên hạ rộng lớn này."
    chunks = caption_chunks(s)
    assert all(len(c.split()) <= 8 for c in chunks) and " ".join(chunks).split() == s.split()
    ass = build_ass([s, "Ngắn."], 9.0, [8.0, 1.0], title="Tên {truyện}")
    assert ass.count(",Title,") == 1 and "Tên (truyện)" in ass and ass.rstrip().endswith("Ngắn.")
    assert "0:00:08.00,0:00:09.00,Main" in ass


def test_captions_do_not_split_a_proper_name():
    chunks = caption_chunks("Thứ nhất âm mưu giật dây khiến Bách Lý Kinh Vĩ và Thượng Quan gia lao vào tranh giành")
    assert any("Bách Lý Kinh Vĩ" in c for c in chunks) and all(len(c.split()) <= 9 for c in chunks)


def test_speech_text_has_no_symbols_emoji_or_hashtags():
    assert clean_for_speech("**Hot** 🔥 truyện «Ma Hoàng» #review\n\n> đọc ngay") == "Hot truyện Ma Hoàng\nđọc ngay"


def test_script_llm_turns_json_mode_off():
    seen = {}

    def handler(req):
        seen.update(json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "lời đọc"}}]})
    llm = deepseek_llm("k", httpx.Client(transport=httpx.MockTransport(handler)), json_mode=False)
    assert llm("viết") == "lời đọc" and "response_format" not in seen


def idea():
    return NovelIdea(video_key="youtube:v", title_vi="Ma Hoàng", premise="p")


def test_preview_package_has_no_link_and_is_not_approvable(tmp_path):
    script = ScriptResult("lời đọc riêng", 0.0, False)
    assert write_package(tmp_path, idea(), script, "", 0) is None
    d = write_package(tmp_path, idea(), script, "https://n/1", 0, preview=True)
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    assert meta["status"] == "preview" and meta["pinned_comment"] == "" and "đừng đăng" in meta["description"]


def test_rebuild_refuses_script_too_similar_to_source(tmp_path):
    d = write_package(tmp_path, idea(), ScriptResult("một hai ba bốn năm sáu bảy tám", 0.0, False), "https://n/1", 30)
    with pytest.raises(ValueError, match="độ giống"):
        rebuild_video(d, None, reference="một hai ba bốn năm sáu bảy tám")


def test_unknown_voice_engine_is_rejected():
    with pytest.raises(ValueError):
        default_tts("google")
