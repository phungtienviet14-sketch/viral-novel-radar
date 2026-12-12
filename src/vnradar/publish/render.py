"""Dựng video dọc 9:16 từ kịch bản: giọng đọc (TTS local) + chữ chạy trên nền màu bằng ffmpeg.
Không dùng hình/âm thanh của ai khác: nền là màu trơn, chữ là kịch bản của mình. TTS cắm vào qua giao diện
`TTS` (mặc định piper chạy local, miễn phí; không dựa vào dịch vụ TTS không chính thức)."""
from __future__ import annotations
import re
import subprocess
from pathlib import Path
from typing import Callable, Protocol


class TTS(Protocol):
    def synthesize(self, text: str, out_wav: Path) -> None: ...


class PiperTTS:
    """https://github.com/rhasspy/piper: `piper --model <vi_VN-...onnx> --output_file out.wav`, văn bản qua stdin."""

    def __init__(self, model: str, runner: Callable = subprocess.run):
        self.model, self.runner = model, runner

    def synthesize(self, text: str, out_wav: Path) -> None:
        self.runner(["piper", "--model", self.model, "--output_file", str(out_wav)],
                    input=text.encode("utf-8"), check=True, capture_output=True, timeout=300)


def split_sentences(script: str) -> list[str]:
    parts = re.split(r"(?<=[.!?…])\s+|\n+", script.strip())
    return [p.strip() for p in parts if p.strip()]


def _ts(sec: float) -> str:
    cs = int(round(sec * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def build_ass(sentences: list[str], duration: float) -> str:
    """Phụ đề ASS: mỗi câu hiện theo tỉ lệ độ dài chữ trên tổng thời lượng giọng đọc."""
    total = sum(len(s) for s in sentences) or 1
    t, events = 0.0, []
    for s in sentences:
        d = duration * len(s) / total
        text = s.replace("\\", "").replace("{", "(").replace("}", ")")
        events.append(f"Dialogue: 0,{_ts(t)},{_ts(t + d)},Main,,0,0,0,,{text}")
        t += d
    return ("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n\n[V4+ Styles]\n"
            "Format: Name,Fontname,Fontsize,PrimaryColour,OutlineColour,BorderStyle,Outline,Alignment,MarginL,MarginR,MarginV\n"
            "Style: Main,DejaVu Sans,64,&H00FFFFFF,&H00000000,1,3,5,90,90,0\n\n[Events]\n"
            "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n" + "\n".join(events) + "\n")


def audio_duration(wav: Path, runner: Callable = subprocess.run) -> float:
    r = runner(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(wav)],
               capture_output=True, text=True, check=True, timeout=60)
    return float(r.stdout.strip())


def render_video(script: str, tts: TTS, out_mp4: Path, runner: Callable = subprocess.run,
                 background: str = "0x101820") -> Path:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    wav = out_mp4.with_suffix(".wav")
    ass = out_mp4.with_suffix(".ass")
    tts.synthesize(script, wav)
    dur = audio_duration(wav, runner)
    ass.write_text(build_ass(split_sentences(script), dur), encoding="utf-8")
    # Đường dẫn trong bộ lọc ffmpeg qua hai tầng thoát: bọc trong nháy cho tầng filtergraph, thoát : cho tầng tùy chọn.
    ass_arg = str(ass).replace("\\", "/").replace(":", "\\:").replace("'", "'\\\\\\''")
    runner(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c={background}:s=1080x1920:d={dur:.2f}", "-i", str(wav),
            "-vf", f"ass='{ass_arg}'", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out_mp4)],
           check=True, capture_output=True, timeout=600)
    return out_mp4
