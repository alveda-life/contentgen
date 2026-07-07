"""Сборка видео: субтитры (Whisper) + «живая» обработка + музыка + склейка (ffmpeg).

Whisper опционален: если faster-whisper не установлен, субтитры пропускаются
(остальной конвейер работает). На Mvis: `pip install faster-whisper`.
"""
import os
import shutil
import subprocess
from pathlib import Path

WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "small")

# Пресеты «живой» обработки (чем сильнее — тем заметнее камера/несовершенства)
INTENSITY = {
    "light":  {"scale": 1.04, "amp": 5,  "contrast": 1.02, "sat": 1.03, "vig": "PI/6",   "noise": 6,  "shift": 0},
    "medium": {"scale": 1.06, "amp": 9,  "contrast": 1.04, "sat": 1.06, "vig": "PI/5",   "noise": 10, "shift": 0},
    "strong": {"scale": 1.08, "amp": 14, "contrast": 1.06, "sat": 1.10, "vig": "PI/4.5", "noise": 16, "shift": 1},
}

# Стиль подписей (модерн, с подсветкой слова). Цвета ASS = &HAABBGGRR.
CAPTION = {
    "font": os.environ.get("CAPTION_FONT", "Arial"),
    "size": 92,
    "primary": "&H0000D6FF",   # активное слово — жёлтый
    "secondary": "&H00FFFFFF", # ещё не произнесённое — белое
    "outline": "&H00000000",   # чёрная обводка
    "uppercase": True,
}

W, H = 1080, 1920


def has_ffmpeg():
    return shutil.which("ffmpeg") is not None


def has_whisper():
    try:
        import faster_whisper  # noqa: F401
        return True
    except Exception:
        return False


def _run(cmd, log):
    log(f"$ {' '.join(str(c) for c in cmd[:6])} …")
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        tail = (p.stderr or "").strip().splitlines()[-4:]
        raise RuntimeError("ffmpeg: " + " | ".join(tail))


# ---------- Субтитры ----------

def transcribe(path, log):
    """Возвращает список слов [{word,start,end}] через faster-whisper (EN)."""
    from faster_whisper import WhisperModel
    log(f"Распознаю речь (Whisper {WHISPER_MODEL})…")
    model = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
    segments, _ = model.transcribe(str(path), language="en", word_timestamps=True)
    words = []
    for seg in segments:
        for w in (seg.words or []):
            t = w.word.strip()
            if t:
                words.append({"word": t, "start": w.start, "end": w.end})
    return words


def _group(words, max_words=4, max_gap=0.7):
    lines, cur = [], []
    for w in words:
        if cur and (len(cur) >= max_words or w["start"] - cur[-1]["end"] > max_gap):
            lines.append(cur); cur = []
        cur.append(w)
    if cur:
        lines.append(cur)
    return lines


def _t(sec):
    sec = max(0, sec)
    h = int(sec // 3600); m = int((sec % 3600) // 60); s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def build_ass(words, out_path):
    c = CAPTION
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{c['font']},{c['size']},{c['primary']},{c['secondary']},{c['outline']},&H64000000,1,0,0,0,100,100,0,0,1,5,2,2,90,90,320,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    for grp in _group(words):
        start, end = grp[0]["start"], grp[-1]["end"] + 0.15
        text = ""
        for i, w in enumerate(grp):
            nxt = grp[i + 1]["start"] if i + 1 < len(grp) else grp[-1]["end"]
            k = max(1, round((nxt - w["start"]) * 100))
            word = w["word"].upper() if c["uppercase"] else w["word"]
            word = word.replace("{", "(").replace("}", ")")
            text += "{\\k%d}%s " % (k, word)
        lines.append(f"Dialogue: 0,{_t(start)},{_t(end)},Default,,0,0,0,,{text.strip()}")
    Path(out_path).write_text(header + "\n".join(lines) + "\n", "utf-8")
    return out_path


def _esc(path):
    # экранирование пути для фильтра subtitles
    return str(path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


# ---------- Обработка клипа ----------

def _vfilter(intensity, ass_path=None):
    p = INTENSITY.get(intensity, INTENSITY["medium"])
    sw = int(round(W * p["scale"] / 2) * 2)
    sh = int(round(H * p["scale"] / 2) * 2)
    a = p["amp"]
    parts = [
        f"scale={sw}:{sh}:force_original_aspect_ratio=increase",
        (f"crop={W}:{H}:x='(in_w-{W})/2+{a}*sin(2*PI*t/3)'"
         f":y='(in_h-{H})/2+{a}*sin(2*PI*t/4+1)'"),
        f"eq=contrast={p['contrast']}:saturation={p['sat']}:brightness=0.01",
        "curves=r='0/0.02 1/0.98':b='0/0 1/0.96'",  # лёгкий тёплый грейд
        f"vignette={p['vig']}",
        f"noise=alls={p['noise']}:allf=t",
    ]
    if p["shift"]:
        parts.append("rgbashift=rh=1:bh=-1")
    if ass_path:
        parts.append(f"subtitles='{_esc(ass_path)}'")
    return ",".join(parts)


def process_clip(src, dst, intensity, ass_path, log):
    vf = _vfilter(intensity, ass_path)
    cmd = [
        "ffmpeg", "-y", "-i", str(src),
        "-vf", vf, "-r", "30",
        "-c:v", "libx264", "-crf", "20", "-preset", "medium", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000",
        "-movflags", "+faststart", str(dst),
    ]
    _run(cmd, log)


def concat(clips, dst, workdir, log):
    if len(clips) == 1:
        shutil.copy(clips[0], dst)
        return
    lst = Path(workdir) / "concat.txt"
    lst.write_text("".join(f"file '{c}'\n" for c in clips), "utf-8")
    _run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
          "-c", "copy", "-movflags", "+faststart", str(dst)], log)


def add_music(video, music, dst, log, vol=0.18):
    _run([
        "ffmpeg", "-y", "-i", str(video), "-stream_loop", "-1", "-i", str(music),
        "-filter_complex",
        f"[1:a]volume={vol}[m];[0:a][m]amix=inputs=2:duration=first:dropout_transition=2[a]",
        "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
        "-shortest", "-movflags", "+faststart", str(dst),
    ], log)


# ---------- Оркестратор ----------

def assemble(clip_paths, music_path, intensity, subtitles, workdir, out_path, log):
    """Полный конвейер. clip_paths — по порядку; music_path/None; log(msg)."""
    if not has_ffmpeg():
        raise RuntimeError("ffmpeg не найден. Установи: brew install ffmpeg")
    work = Path(workdir); work.mkdir(parents=True, exist_ok=True)
    processed = []
    whisper_ok = subtitles and has_whisper()
    if subtitles and not whisper_ok:
        log("⚠ Whisper не установлен — субтитры пропущены (pip install faster-whisper).")

    for i, clip in enumerate(clip_paths, 1):
        log(f"Клип {i}/{len(clip_paths)}: обработка…")
        ass = None
        if whisper_ok:
            try:
                words = transcribe(clip, log)
                if words:
                    ass = build_ass(words, work / f"sub_{i}.ass")
                    log(f"Клип {i}: {len(words)} слов → субтитры")
                else:
                    log(f"Клип {i}: речь не распознана")
            except Exception as e:
                log(f"Клип {i}: субтитры пропущены ({e})")
        out_i = work / f"clip_{i}.mp4"
        process_clip(clip, out_i, intensity, ass, log)
        processed.append(str(out_i))

    combined = work / "combined.mp4"
    log("Склейка клипов…" if len(processed) > 1 else "Готовлю дорожку…")
    concat(processed, combined, work, log)

    if music_path:
        log("Наложение музыки…")
        add_music(combined, music_path, out_path, log)
    else:
        shutil.copy(combined, out_path)
    log("✅ Готово")
    return out_path
