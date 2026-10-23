"""Bounded, cancellable media tools. All subprocesses use argument arrays."""
import json
import os
import subprocess
import time
import wave
from pathlib import Path

import imageio_ffmpeg

HIDDEN = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


class Cancelled(Exception):
    pass


def run(args, cancel=None, cwd=None, env=None, timeout=3600):
    import tempfile
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen([str(arg) for arg in args], stdout=log, stderr=log, cwd=cwd, env=env, creationflags=HIDDEN)
        started = time.monotonic()
        try:
            while process.poll() is None:
                if cancel and cancel.is_set():
                    raise Cancelled("작업을 취소했습니다.")
                if time.monotonic() - started > timeout:
                    raise RuntimeError("작업 시간 제한을 초과했습니다.")
                time.sleep(.15)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        log.seek(0, 2)
        size = log.tell()
        log.seek(max(0, size - 6000))
        output = log.read().decode("utf-8", errors="replace")
        if process.returncode:
            if "out of memory" in output.lower():
                raise RuntimeError("GPU 메모리가 부족합니다. 다른 GPU 프로그램을 닫거나 CPU 실행을 선택하세요.")
            raise RuntimeError(output[-3000:] or f"프로세스 종료 코드: {process.returncode}")
        return output


def ffmpeg(args, cancel=None, cwd=None):
    return run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *args], cancel, cwd)


def duration(path):
    with wave.open(str(path), "rb") as audio:
        return audio.getnframes() / audio.getframerate()


def normalize(source, target, cancel=None, max_seconds=300, speed=1.0):
    filters = f"atempo={speed},aresample=24000"
    ffmpeg(["-protocol_whitelist", "file,pipe", "-i", source, "-t", str(max_seconds), "-vn", "-af", filters, "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", target], cancel)
    length = duration(target)
    if length < .1:
        raise ValueError("음성이 너무 짧습니다.")
    return length


def join_wavs(parts, output):
    """parts: (normalized mono 24kHz WAV or None, trailing silence seconds)."""
    with wave.open(str(output), "wb") as dest:
        dest.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        for path, silence in parts:
            if path:
                with wave.open(str(path), "rb") as source:
                    if (source.getnchannels(), source.getsampwidth(), source.getframerate()) != (1, 2, 24000):
                        raise ValueError("24kHz mono PCM 음성이 필요합니다.")
                    while chunk := source.readframes(24000):
                        dest.writeframes(chunk)
            dest.writeframes(b"\0\0" * round(silence * 24000))


def loop_music(source, seconds, output, cancel=None, start_seconds=0, continuous=False):
    """Bounded memory overlap-add; crossfades every loop seam."""
    import array
    with wave.open(str(source), "rb") as audio:
        samples = array.array("h", audio.readframes(audio.getnframes()))
    start = round(start_seconds * 24000)
    count = start + round(seconds * 24000)
    fade = min(12000, len(samples) // 4)
    if fade < 1:
        raise ValueError("배경음악이 너무 짧습니다.")
    result = array.array("h", samples)
    while len(result) < count:
        if cancel and cancel.is_set():
            raise Cancelled()
        offset = len(result) - fade
        for index in range(fade):
            weight = index / fade
            result[offset + index] = round(result[offset + index] * (1 - weight) + samples[index] * weight)
        result.extend(samples[fade:])
    result = result[start:count]
    edge = min(24000, len(result) // 4)
    for index in range(edge):
        if start == 0:
            result[index] = round(result[index] * index / edge)
        if not continuous:
            result[-index - 1] = round(result[-index - 1] * index / edge)
    with wave.open(str(output), "wb") as dest:
        dest.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        dest.writeframes(result.tobytes())


def stamp(seconds, ass=False):
    units = round(max(0, seconds) * (100 if ass else 1000))
    base = 100 if ass else 1000
    sec, fraction = divmod(units, base)
    minutes, sec = divmod(sec, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{sec:02}.{fraction:02}" if ass else f"{hours:02}:{minutes:02}:{sec:02},{fraction:03}"


def subtitles(entries, folder, style="cozy", font="Malgun Gothic", font_size=38, margin_v=90, width=1920, height=1080):
    srt = "\n\n".join(f"{i+1}\n{stamp(start)} --> {stamp(end)}\n{text}" for i, (start, end, text) in enumerate(entries))
    (folder / "subtitles.srt").write_text(srt, encoding="utf-8-sig")
    color = "&H0000D7FF" if style == "highlight" else "&H00FFFFFF"
    bold = 1 if style == "highlight" else 0
    outline = 3 if style == "highlight" else 2
    style_line = f"Style: Default,{font},{font_size},{color},{color},&H00202020,&H80000000,{bold},0,0,0,100,100,0,0,1,{outline},1,2,80,80,{margin_v},1"
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
{style_line}
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    for start, end, text in entries:
        clean = text.replace("\\", "＼").replace("{", "｛").replace("}", "｝").replace("\r", "").replace("\n", r"\N")
        header += f"Dialogue: 0,{stamp(start, True)},{stamp(end, True)},Default,,0,0,0,,{clean}\n"
    (folder / "subtitles.ass").write_text(header, encoding="utf-8-sig")


def hardware():
    return {"device": "로컬 CPU 추론", "ffmpeg": imageio_ffmpeg.get_ffmpeg_exe()}
