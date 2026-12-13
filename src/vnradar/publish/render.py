"""Dựng video dọc 9:16 từ kịch bản: giọng đọc (TTS local) + chữ chạy trên nền chuyển màu bằng ffmpeg.
Không dùng hình/âm thanh của ai khác: nền do ffmpeg tự vẽ, chữ là kịch bản của mình. TTS cắm vào qua giao diện
`TTS` (VieNeu-TTS hoặc piper, đều chạy local và miễn phí; không dựa vào dịch vụ TTS không chính thức).
Giọng đọc được tổng hợp TỪNG CÂU rồi ghép, nên chữ trên hình khớp đúng lúc đọc."""
from __future__ import annotations
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path
from typing import Callable, Protocol


class TTS(Protocol):
    def synthesize(self, text: str, out_wav: Path) -> None: ...


class PiperTTS:
    """https://github.com/OHF-Voice/piper1-gpl, chạy như chương trình riêng, văn bản qua stdin. Giọng mặc định
    vi_VN-vais1000-medium (dữ liệu VAIS1000, CC BY 4.0: dùng được cho kênh kiếm tiền nếu ghi nguồn)."""

    REPO, FILE = "rhasspy/piper-voices", "vi/vi_VN/vais1000/medium/vi_VN-vais1000-medium.onnx"

    def __init__(self, model: str | None = None, runner: Callable = subprocess.run):
        self.model, self.runner = model, runner

    def _model(self) -> str:
        if not self.model:
            from huggingface_hub import hf_hub_download
            hf_hub_download(self.REPO, self.FILE + ".json")
            self.model = hf_hub_download(self.REPO, self.FILE)
        return self.model

    def synthesize(self, text: str, out_wav: Path) -> None:
        cmd = ["piper"] if shutil.which("piper") else [sys.executable, "-m", "piper"]
        # PYTHONUTF8: trên Windows stdin mặc định là cp1252, dấu tiếng Việt sẽ hỏng.
        self.runner(cmd + ["--model", self._model(), "--output_file", str(out_wav)], input=text.encode("utf-8"),
                    check=True, capture_output=True, timeout=300, env={**os.environ, "PYTHONUTF8": "1"})


class VieNeuTTS:
    """VieNeu-TTS v3 Turbo (Apache-2.0), 48 kHz, chạy CPU bằng ONNX. Giọng tự nhiên hơn piper, chậm hơn."""

    def __init__(self, voice: str | None = None):
        self.voice, self._engine = voice, None

    def synthesize(self, text: str, out_wav: Path) -> None:
        if self._engine is None:
            from vieneu import Vieneu          # phụ thuộc tùy chọn: pip install vnradar[tts]
            self._engine = Vieneu()
        kwargs = {"voice": self._engine.get_preset_voice(self.voice)} if self.voice else {}
        self._engine.save(self._engine.infer(text, **kwargs), str(out_wav))


def default_tts(engine: str = "auto", voice: str | None = None) -> TTS:
    if engine == "auto":
        engine = "vieneu" if importlib.util.find_spec("vieneu") else "piper"
    if engine == "vieneu":
        return VieNeuTTS(voice)
    if engine == "piper":
        return PiperTTS(voice)
    raise ValueError(f"giọng đọc không rõ: {engine} (auto, vieneu, piper)")


def clean_for_speech(script: str) -> str:
    """Bỏ thứ không đọc được: emoji, hashtag, ký hiệu markdown, ngoặc tên truyện."""
    script = re.sub(r"(?<!\w)#\w+", " ", script)
    script = re.sub(r"[*_`#>«»《》]", "", script)
    script = "".join(c for c in script if unicodedata.category(c) not in ("So", "Cs", "Cf", "Mn") or c == "\n")
    return "\n".join(line for line in (" ".join(x.split()) for x in script.splitlines()) if line)


def split_sentences(script: str) -> list[str]:
    parts = re.split(r"(?<=[.!?…])\s+|\n+", script.strip())
    return [p.strip() for p in parts if p.strip()]


def caption_chunks(sentence: str, max_words: int = 8) -> list[str]:
    """Cắt câu dài thành cụm ngắn để đọc kịp trên màn hình: ưu tiên ngắt ở dấu phẩy."""
    out: list[str] = []
    for clause in re.split(r"(?<=[,;:—–])\s+", sentence):
        words = clause.split()
        if out and len(out[-1].split()) + len(words) <= max_words:
            out[-1] += " " + " ".join(words)
            continue
        size = -(-len(words) // max(1, -(-len(words) // max_words)))
        i = 0
        while i < len(words):
            j = min(i + size, len(words))
            while j < len(words) and j > i + 2 and words[j - 1][:1].isupper() and words[j][:1].isupper():
                j -= 1          # đừng cắt ngang tên riêng ("Bách Lý | Kinh Vĩ")
            out.append(" ".join(words[i:j]))
            i = j
    return out


def _ts(sec: float) -> str:
    cs = int(round(sec * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _ass_text(s: str) -> str:
    return s.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def build_ass(sentences: list[str], duration: float, durations: list[float] | None = None, title: str = "") -> str:
    """Phụ đề ASS. Có `durations` (thời lượng thật từng câu) thì dùng; không thì chia theo độ dài chữ."""
    total = sum(len(s) for s in sentences) or 1
    durations = durations or [duration * len(s) / total for s in sentences]
    t, events = 0.0, []
    if title:
        events.append(f"Dialogue: 0,{_ts(0)},{_ts(duration)},Title,,0,0,0,,{_ass_text(title)}")
    for s, d in zip(sentences, durations):
        chunks = caption_chunks(s)
        size = sum(len(c) for c in chunks) or 1
        for c in chunks:
            step = d * len(c) / size
            events.append(f"Dialogue: 0,{_ts(t)},{_ts(t + step)},Main,,0,0,0,,{_ass_text(c)}")
            t += step
    return ("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n\n[V4+ Styles]\n"
            "Format: Name,Fontname,Fontsize,PrimaryColour,OutlineColour,BackColour,Bold,BorderStyle,Outline,Shadow,"
            "Alignment,MarginL,MarginR,MarginV\n"
            "Style: Main,Arial,84,&H00FFFFFF,&H00000000,&H80000000,-1,1,5,2,5,90,90,0\n"
            "Style: Title,Arial,58,&H0000D7FF,&H00000000,&H80000000,-1,1,4,2,8,80,80,230\n\n[Events]\n"
            "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n" + "\n".join(events) + "\n")


def audio_duration(wav: Path, runner: Callable = subprocess.run) -> float:
    r = runner(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(wav)],
               capture_output=True, text=True, check=True, timeout=60)
    return float(r.stdout.strip())


def _speak(sentences: list[str], tts: TTS, out_wav: Path, runner: Callable, pause: float = 0.25) -> list[float]:
    """Đọc từng câu, chèn nghỉ ngắn, ghép thành một file. Trả thời lượng thật của từng câu."""
    with tempfile.TemporaryDirectory() as tmp:
        d, parts, durations = Path(tmp), [], []
        for i, sentence in enumerate(sentences):
            raw, part = d / f"{i:03d}.raw.wav", d / f"{i:03d}.wav"
            tts.synthesize(sentence, raw)
            runner(["ffmpeg", "-y", "-i", str(raw), "-af", f"apad=pad_dur={pause}", "-ar", "48000", "-ac", "1",
                    str(part)], check=True, capture_output=True, timeout=120)
            durations.append(audio_duration(part, runner))
            parts.append(part)
        listing = d / "parts.txt"
        listing.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
        runner(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(out_wav)],
               check=True, capture_output=True, timeout=300)
    return durations


def render_video(script: str, tts: TTS, out_mp4: Path, runner: Callable = subprocess.run,
                 background: str = "0x101820", title: str = "", accent: str = "0x3A1C5A") -> Path:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    wav = out_mp4.with_suffix(".wav")
    ass = out_mp4.with_suffix(".ass")
    sentences = split_sentences(clean_for_speech(script))
    if not sentences:
        raise ValueError("kịch bản rỗng")
    durations = _speak(sentences, tts, wav, runner)
    dur = sum(durations)
    ass.write_text(build_ass(sentences, dur, durations, title), encoding="utf-8")
    # Đường dẫn trong bộ lọc ffmpeg qua hai tầng thoát: bọc trong nháy cho tầng filtergraph, thoát : cho tầng tùy chọn.
    ass_arg = str(ass).replace("\\", "/").replace(":", "\\:").replace("'", "'\\\\\\''")
    bg = f"gradients=s=1080x1920:r=30:c0={background}:c1={accent}:x0=0:y0=0:x1=1080:y1=1920:speed=0.004:d={dur:.2f}"
    runner(["ffmpeg", "-y", "-f", "lavfi", "-i", bg, "-i", str(wav), "-vf", f"ass='{ass_arg}'",
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "48000", "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
            "-shortest", str(out_mp4)], check=True, capture_output=True, timeout=900)
    return out_mp4
