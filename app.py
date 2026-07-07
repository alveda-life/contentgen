"""ContentGen — приложение для контент-генерации.

Пока реализован один раздел: «Персонажи» — интервью-конструктор персонажа.
Стек намеренно повторяет reels-проект: Flask + ванильный JS SPA.
"""
import json
import os
import re
import threading
import time
import urllib.request
import urllib.error
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

import assembly

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = BASE_DIR / "data"
CHARACTERS_FILE = DATA_DIR / "characters.json"
SCRIPTS_FILE = DATA_DIR / "scripts.json"
VIDEOS_FILE = DATA_DIR / "videos.json"
MUSIC_FILE = DATA_DIR / "music.json"
UPLOADS_DIR = DATA_DIR / "uploads"
VIDEO_DIR = DATA_DIR / "uploads" / "videos"
MUSIC_DIR = DATA_DIR / "music"
OUTPUT_DIR = DATA_DIR / "output"
ALLOWED_IMG = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
ALLOWED_VIDEO = {".mp4", ".mov", ".m4v", ".webm"}
ALLOWED_AUDIO = {".mp3", ".m4a", ".wav", ".aac", ".ogg"}

# Модель и ключ Claude берутся из окружения (без ключа компиляция работает по шаблону).
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-4-6")

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 500 * 1024 * 1024  # до 500 МБ (видео)


# ---------- Хранилище (простой JSON-файл) ----------

def _load():
    if CHARACTERS_FILE.exists():
        return json.loads(CHARACTERS_FILE.read_text("utf-8"))
    return []


def _save(items):
    DATA_DIR.mkdir(exist_ok=True)
    CHARACTERS_FILE.write_text(
        json.dumps(items, ensure_ascii=False, indent=2), "utf-8"
    )


def _next_id(items):
    return (max((c["id"] for c in items), default=0) + 1)


# ---------- Статика / SPA ----------

@app.route("/")
def index():
    return send_from_directory(STATIC_DIR, "index.html")


@app.route("/static/<path:path>")
def static_files(path):
    return send_from_directory(STATIC_DIR, path)


@app.route("/uploads/<path:path>")
def uploaded_files(path):
    return send_from_directory(UPLOADS_DIR, path)


@app.route("/output/<path:path>")
def output_files(path):
    return send_from_directory(OUTPUT_DIR, path)


# ---------- API: персонажи ----------

@app.get("/api/characters")
def list_characters():
    return jsonify(_load())


@app.get("/api/characters/<int:cid>")
def get_character(cid):
    for c in _load():
        if c["id"] == cid:
            return jsonify(c)
    return jsonify({"error": "не найдено"}), 404


@app.post("/api/characters")
def create_character():
    data = request.get_json(force=True)
    items = _load()
    obj = {
        "id": _next_id(items),
        "name": data.get("name") or "Без имени",
        "transcript": data.get("transcript", []),
        "bible": data.get("bible", {}),
        "photos": data.get("photos", []),
        "created_at": int(time.time()),
    }
    items.append(obj)
    _save(items)
    return jsonify(obj), 201


@app.put("/api/characters/<int:cid>")
def update_character(cid):
    data = request.get_json(force=True)
    items = _load()
    for c in items:
        if c["id"] == cid:
            c["name"] = data.get("name", c["name"])
            c["transcript"] = data.get("transcript", c.get("transcript", []))
            c["bible"] = data.get("bible", c.get("bible", {}))
            _save(items)
            return jsonify(c)
    return jsonify({"error": "не найдено"}), 404


@app.delete("/api/characters/<int:cid>")
def delete_character(cid):
    items = _load()
    items = [c for c in items if c["id"] != cid]
    _save(items)
    return jsonify({"ok": True})


# ---------- API: фото персонажа (референсы из Grok) ----------

@app.post("/api/characters/<int:cid>/photo")
def upload_photo(cid):
    items = _load()
    for c in items:
        if c["id"] == cid:
            file = request.files.get("photo")
            if not file or not file.filename:
                return jsonify({"error": "нет файла"}), 400
            ext = os.path.splitext(file.filename)[1].lower()
            if ext not in ALLOWED_IMG:
                return jsonify({"error": "только изображения (jpg/png/webp/gif)"}), 400
            dest = UPLOADS_DIR / str(cid)
            dest.mkdir(parents=True, exist_ok=True)
            fname = f"{int(time.time() * 1000)}{ext}"
            file.save(str(dest / fname))
            c.setdefault("photos", []).append(f"/uploads/{cid}/{fname}")
            _save(items)
            return jsonify(c)
    return jsonify({"error": "не найдено"}), 404


@app.delete("/api/characters/<int:cid>/photo")
def delete_photo(cid):
    path = (request.get_json(force=True) or {}).get("path", "")
    items = _load()
    for c in items:
        if c["id"] == cid:
            c["photos"] = [p for p in c.get("photos", []) if p != path]
            # удаляем сам файл (защита от выхода за пределы папки uploads)
            if path.startswith("/uploads/"):
                fp = (UPLOADS_DIR / path[len("/uploads/"):]).resolve()
                if str(fp).startswith(str(UPLOADS_DIR.resolve())) and fp.exists():
                    fp.unlink()
            _save(items)
            return jsonify(c)
    return jsonify({"error": "не найдено"}), 404


# ---------- API: компиляция карточки из ответов интервью ----------

@app.post("/api/characters/compile")
def compile_character():
    """Собирает «карточку персонажа» из ответов интервью.

    Если задан ANTHROPIC_API_KEY — компилирует через Claude,
    иначе возвращает структуру по шаблону из сырых ответов.
    """
    data = request.get_json(force=True)
    transcript = data.get("transcript", [])  # [{q, a}, ...]

    if ANTHROPIC_API_KEY:
        try:
            return jsonify(_compile_with_claude(transcript))
        except Exception as e:  # graceful fallback
            result = _compile_template(transcript)
            result["_warning"] = f"Claude недоступен ({e}); собрано по шаблону."
            return jsonify(result)
    return jsonify(_compile_template(transcript))


def _compile_template(transcript):
    """Резервная сборка без ИИ — просто структурируем ответы."""
    answers = {t["q"]: t["a"] for t in transcript if t.get("a")}
    joined = "\n".join(f"- {t['q']}: {t['a']}" for t in transcript if t.get("a"))
    name = next(
        (t["a"] for t in transcript if "имя" in t.get("q", "").lower() and t.get("a")),
        "Персонаж",
    )
    return {
        "name": name,
        "summary": "Карточка собрана по шаблону (без ИИ). Отредактируй вручную.",
        "identity": joined,
        "personality": "",
        "voice": "",
        "niche": "",
        "boundaries": "",
        "visual": "",
        "grok_visual_block": "",
        "scriptwriter_system": "",
        "raw_answers": answers,
    }


# ---------- Общие помощники для вызова Claude ----------

def _anthropic(system, user, max_tokens=3000, tools=None):
    """Один запрос к Claude Messages API. Возвращает распарсенный ответ."""
    payload = {
        "model": CLAUDE_MODEL,
        "max_tokens": max_tokens,
        "system": system,
        "messages": [{"role": "user", "content": user}],
    }
    if tools:
        payload["tools"] = tools
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "content-type": "application/json",
            "x-api-key": ANTHROPIC_API_KEY,
            "anthropic-version": "2023-06-01",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _text_of(body):
    return "".join(
        b.get("text", "") for b in body.get("content", []) if b.get("type") == "text"
    )


def _json_of(text, want_list=False):
    """Достаём JSON из текста, даже если он обёрнут в ```json``` или пояснения."""
    pattern = r"\[.*\]" if want_list else r"\{.*\}"
    m = re.search(pattern, text, re.DOTALL)
    return json.loads(m.group(0) if m else text)


def _compile_with_claude(transcript):
    transcript_text = "\n".join(
        f"Вопрос: {t.get('q','')}\nОтвет: {t.get('a','')}" for t in transcript
    )
    system = (
        "Ты — редактор бренд-персонажей для короткого видео-контента по аюрведе. "
        "На основе ответов интервью собери цельную, непротиворечивую «карточку персонажа». "
        "Если чего-то не хватает — разумно допридумай в духе уже сказанного, но не противоречь ответам. "
        "Особое внимание — визуальному образу: он должен быть настолько конкретным, чтобы персонаж "
        "выглядел одинаково в каждом видео (лицо, возраст, причёска, одежда, обстановка, палитра). "
        "Верни СТРОГО JSON без markdown, по схеме:\n"
        "{\n"
        '  "name": str,\n'
        '  "summary": str (2-3 предложения — кто это),\n'
        '  "identity": str (имя, роль/архетип, возраст, бэкстори, миссия),\n'
        '  "personality": str (характер, ценности),\n'
        '  "voice": str (тон, манера речи, коронные фразы, приветствие/прощание),\n'
        '  "niche": str (тема, аудитория, цель контента, площадки, язык),\n'
        '  "boundaries": str (что НЕ говорит/делает, мед. дисклеймеры),\n'
        '  "visual": str (детальный внешний образ для видео),\n'
        '  "grok_visual_block": str (готовый блок-промпт под копипаст в Grok, англ., фикс. описание внешности+обстановки для консистентности),\n'
        '  "scriptwriter_system": str (готовый системный промпт для агента-сценариста этого персонажа, рус.)\n'
        "}"
    )
    body = _anthropic(system, f"Ответы интервью:\n\n{transcript_text}")
    return _json_of(_text_of(body))


# ---------- Сценарии ----------

def _load_scripts():
    if SCRIPTS_FILE.exists():
        return json.loads(SCRIPTS_FILE.read_text("utf-8"))
    return []


def _save_scripts(items):
    DATA_DIR.mkdir(exist_ok=True)
    SCRIPTS_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), "utf-8")


def _character_by_id(cid):
    for c in _load():
        if c["id"] == cid:
            return c
    return None


def _character_system(char):
    """Собирает системный промпт сценариста из карточки персонажа."""
    b = char.get("bible", {}) if char else {}
    base = b.get("scriptwriter_system", "").strip()
    if not base:
        parts = [
            f"Ты пишешь от лица персонажа по имени {char.get('name','')}.",
            b.get("identity", ""), b.get("personality", ""),
            b.get("voice", ""), b.get("niche", ""),
        ]
        base = "\n".join(p for p in parts if p)
    limits = b.get("boundaries", "")
    if limits:
        base += f"\n\nГраницы и дисклеймеры (соблюдай строго): {limits}"
    visual = "\n".join(p for p in [b.get("visual", ""), b.get("grok_visual_block", "")] if p)
    if visual:
        base += f"\n\nВизуальный образ персонажа (используй для поля grok_prompt):\n{visual}"
    return base


@app.get("/api/scripts")
def list_scripts():
    cid = request.args.get("character_id", type=int)
    items = _load_scripts()
    if cid:
        items = [s for s in items if s.get("character_id") == cid]
    return jsonify(sorted(items, key=lambda s: s.get("created_at", 0), reverse=True))


@app.post("/api/scripts")
def create_script():
    data = request.get_json(force=True)
    items = _load_scripts()
    obj = {
        "id": (max((s["id"] for s in items), default=0) + 1),
        "character_id": data.get("character_id"),
        "topic": data.get("topic", ""),
        "title": data.get("title", ""),
        "hook": data.get("hook", ""),
        "body": data.get("body", ""),
        "cta": data.get("cta", ""),
        "visual_idea": data.get("visual_idea", ""),
        "grok_prompt": data.get("grok_prompt", ""),
        "caption": data.get("caption", ""),
        "hashtags": data.get("hashtags", []),
        "status": data.get("status", "draft"),
        "created_at": int(time.time()),
    }
    items.append(obj)
    _save_scripts(items)
    return jsonify(obj), 201


@app.put("/api/scripts/<int:sid>")
def update_script(sid):
    data = request.get_json(force=True)
    items = _load_scripts()
    for s in items:
        if s["id"] == sid:
            for k in ("title", "hook", "body", "cta", "visual_idea",
                      "grok_prompt", "caption", "hashtags", "status", "topic"):
                if k in data:
                    s[k] = data[k]
            _save_scripts(items)
            return jsonify(s)
    return jsonify({"error": "не найдено"}), 404


@app.delete("/api/scripts/<int:sid>")
def delete_script(sid):
    _save_scripts([s for s in _load_scripts() if s["id"] != sid])
    return jsonify({"ok": True})


@app.post("/api/scripts/trends")
def find_trends():
    data = request.get_json(force=True)
    char = _character_by_id(data.get("character_id"))
    niche = (char or {}).get("bible", {}).get("niche", "аюрведа, широкая аудитория")

    if not ANTHROPIC_API_KEY:
        return jsonify({
            "topics": [
                {"topic": t, "angle": ""} for t in [
                    "3 признака, что твоя доша вышла из баланса",
                    "Утренний ритуал по аюрведе за 5 минут",
                    "Почему нельзя пить холодную воду — взгляд аюрведы",
                    "Специи, которые лечат: куркума каждый день",
                    "Аюрведа против стресса: вечерняя рутина",
                    "Что аюрведа говорит о позднем ужине",
                ]
            ],
            "_warning": "Без ANTHROPIC_API_KEY — показаны вечнозелёные темы, без живого поиска трендов.",
        })

    system = (
        "Ты помогаешь блогеру по аюрведе находить цепляющие, актуальные темы для коротких "
        "вертикальных видео. Учитывай сезонность и текущие тренды wellness. "
        "Верни СТРОГО JSON-массив из 8 объектов {\"topic\": str, \"angle\": str}, без markdown. "
        "topic — короткая тема ролика, angle — цепляющий угол/хук в одну фразу."
    )
    user = f"Ниша и аудитория: {niche}. Предложи 8 актуальных трендовых тем для коротких видео."
    tools = [{"type": "web_search_20250305", "name": "web_search", "max_uses": 3}]
    try:
        body = _anthropic(system, user, max_tokens=1500, tools=tools)
        return jsonify({"topics": _json_of(_text_of(body), want_list=True)})
    except Exception as e:
        # запасной путь без веб-поиска
        try:
            body = _anthropic(system, user, max_tokens=1500)
            return jsonify({"topics": _json_of(_text_of(body), want_list=True),
                            "_warning": "Живой веб-поиск недоступен — темы из знаний модели."})
        except Exception as e2:
            return jsonify({"error": f"Не удалось получить темы: {e2}"}), 502


@app.post("/api/scripts/generate")
def generate_scripts():
    data = request.get_json(force=True)
    char = _character_by_id(data.get("character_id"))
    if not char:
        return jsonify({"error": "персонаж не найден — выбери персонажа"}), 400
    topic = (data.get("topic") or "").strip()
    if not topic:
        return jsonify({"error": "укажи тему"}), 400
    count = max(1, min(int(data.get("count", 3)), 6))
    length = data.get("length", "30-45 сек")
    fmt = data.get("format", "")

    if not ANTHROPIC_API_KEY:
        return jsonify({
            "scripts": [{
                "title": topic, "hook": "", "body": "",
                "cta": "", "visual_idea": "", "grok_prompt": "",
                "caption": "", "hashtags": [],
            }],
            "_warning": "Без ANTHROPIC_API_KEY сценарии не генерируются. Добавь ключ.",
        })

    system = _character_system(char) + (
        "\n\n---\nТы — сценарист коротких вертикальных видео (Reels/Shorts/TikTok). "
        "Пиши на русском. Формула: мощный хук в первые 2 секунды → польза/история → призыв. "
        "Строго соблюдай границы и дисклеймеры персонажа. "
        "Верни СТРОГО JSON-массив объектов, без markdown, по схеме:\n"
        '{\n'
        '  "title": str,\n'
        '  "hook": str (первая фраза-цеплялка, 1-2 сек),\n'
        '  "body": str (текст закадра/реплик персонажа целиком),\n'
        '  "cta": str (призыв в конце),\n'
        '  "visual_idea": str (что показываем в кадре),\n'
        '  "grok_prompt": str (англ. промпт для image-to-video в Grok: начни с образа персонажа, опиши действие),\n'
        '  "caption": str (текст поста),\n'
        '  "hashtags": [str] (5-8 штук)\n'
        '}'
    )
    user = (
        f"Тема ролика: {topic}\nДлина: {length}\n"
        + (f"Формат: {fmt}\n" if fmt else "")
        + f"Сгенерируй {count} разных сценариев по этой теме."
    )
    try:
        body = _anthropic(system, user, max_tokens=4000)
        return jsonify({"scripts": _json_of(_text_of(body), want_list=True)})
    except Exception as e:
        return jsonify({"error": f"Ошибка генерации: {e}"}), 502


# ---------- Сборка видео ----------

def _load_videos():
    return json.loads(VIDEOS_FILE.read_text("utf-8")) if VIDEOS_FILE.exists() else []


def _save_videos(items):
    DATA_DIR.mkdir(exist_ok=True)
    VIDEOS_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), "utf-8")


def _load_music():
    return json.loads(MUSIC_FILE.read_text("utf-8")) if MUSIC_FILE.exists() else []


def _save_music(items):
    DATA_DIR.mkdir(exist_ok=True)
    MUSIC_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), "utf-8")


@app.get("/api/videos")
def list_videos():
    return jsonify(sorted(_load_videos(), key=lambda v: v.get("created_at", 0), reverse=True))


@app.get("/api/videos/<int:vid>")
def get_video(vid):
    for v in _load_videos():
        if v["id"] == vid:
            return jsonify(v)
    return jsonify({"error": "не найдено"}), 404


@app.post("/api/videos")
def create_video():
    data = request.get_json(force=True)
    items = _load_videos()
    obj = {
        "id": (max((v["id"] for v in items), default=0) + 1),
        "name": data.get("name") or "Новая сборка",
        "clips": [], "music_id": None, "intensity": "medium",
        "subtitles": True, "status": "draft", "progress": "", "log": [],
        "output": None, "created_at": int(time.time()),
    }
    items.append(obj)
    _save_videos(items)
    return jsonify(obj), 201


@app.put("/api/videos/<int:vid>")
def update_video(vid):
    data = request.get_json(force=True)
    items = _load_videos()
    for v in items:
        if v["id"] == vid:
            for k in ("name", "music_id", "intensity", "subtitles"):
                if k in data:
                    v[k] = data[k]
            if "clip_order" in data:  # переупорядочивание клипов по id
                order = data["clip_order"]
                v["clips"].sort(key=lambda c: order.index(c["id"]) if c["id"] in order else 999)
            _save_videos(items)
            return jsonify(v)
    return jsonify({"error": "не найдено"}), 404


@app.delete("/api/videos/<int:vid>")
def delete_video(vid):
    _save_videos([v for v in _load_videos() if v["id"] != vid])
    return jsonify({"ok": True})


@app.post("/api/videos/<int:vid>/clips")
def upload_clip(vid):
    items = _load_videos()
    for v in items:
        if v["id"] == vid:
            file = request.files.get("clip")
            if not file or not file.filename:
                return jsonify({"error": "нет файла"}), 400
            ext = os.path.splitext(file.filename)[1].lower()
            if ext not in ALLOWED_VIDEO:
                return jsonify({"error": "только видео (mp4/mov/m4v/webm)"}), 400
            dest = VIDEO_DIR / str(vid)
            dest.mkdir(parents=True, exist_ok=True)
            fname = f"{int(time.time() * 1000)}{ext}"
            file.save(str(dest / fname))
            cid = (max((c["id"] for c in v["clips"]), default=0) + 1)
            v["clips"].append({"id": cid, "file": fname, "name": file.filename})
            _save_videos(items)
            return jsonify(v)
    return jsonify({"error": "не найдено"}), 404


@app.delete("/api/videos/<int:vid>/clips/<int:cid>")
def delete_clip(vid, cid):
    items = _load_videos()
    for v in items:
        if v["id"] == vid:
            gone = [c for c in v["clips"] if c["id"] == cid]
            v["clips"] = [c for c in v["clips"] if c["id"] != cid]
            for c in gone:
                fp = VIDEO_DIR / str(vid) / c["file"]
                if fp.exists():
                    fp.unlink()
            _save_videos(items)
            return jsonify(v)
    return jsonify({"error": "не найдено"}), 404


# ---------- Музыка ----------

@app.get("/api/music")
def list_music():
    return jsonify(_load_music())


@app.post("/api/music")
def upload_music():
    file = request.files.get("track")
    if not file or not file.filename:
        return jsonify({"error": "нет файла"}), 400
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in ALLOWED_AUDIO:
        return jsonify({"error": "только аудио (mp3/m4a/wav/aac/ogg)"}), 400
    MUSIC_DIR.mkdir(parents=True, exist_ok=True)
    fname = f"{int(time.time() * 1000)}{ext}"
    file.save(str(MUSIC_DIR / fname))
    items = _load_music()
    obj = {"id": (max((m["id"] for m in items), default=0) + 1),
           "file": fname, "name": file.filename}
    items.append(obj)
    _save_music(items)
    return jsonify(obj), 201


@app.delete("/api/music/<int:mid>")
def delete_music(mid):
    items = _load_music()
    for m in items:
        if m["id"] == mid:
            fp = MUSIC_DIR / m["file"]
            if fp.exists():
                fp.unlink()
    _save_music([m for m in items if m["id"] != mid])
    return jsonify({"ok": True})


# ---------- Запуск сборки (в фоне) ----------

def _set_video(vid, **fields):
    items = _load_videos()
    for v in items:
        if v["id"] == vid:
            v.update(fields)
            _save_videos(items)
            return


def _append_log(vid, msg):
    items = _load_videos()
    for v in items:
        if v["id"] == vid:
            v.setdefault("log", []).append(msg)
            v["progress"] = msg
            _save_videos(items)
            return


def _run_assembly(vid):
    try:
        build = next((v for v in _load_videos() if v["id"] == vid), None)
        if not build or not build["clips"]:
            _set_video(vid, status="error", progress="нет клипов")
            return
        clips = [str(VIDEO_DIR / str(vid) / c["file"]) for c in build["clips"]]
        music = None
        if build.get("music_id"):
            m = next((x for x in _load_music() if x["id"] == build["music_id"]), None)
            if m:
                music = str(MUSIC_DIR / m["file"])
        outdir = OUTPUT_DIR / str(vid)
        outdir.mkdir(parents=True, exist_ok=True)
        out = outdir / "final.mp4"
        assembly.assemble(
            clips, music, build.get("intensity", "medium"),
            build.get("subtitles", True), str(outdir / "work"), str(out),
            lambda msg: _append_log(vid, msg),
        )
        _set_video(vid, status="done", output=f"/output/{vid}/final.mp4")
    except Exception as e:
        _append_log(vid, f"Ошибка: {e}")
        _set_video(vid, status="error")


@app.post("/api/videos/<int:vid>/assemble")
def assemble_video(vid):
    build = next((v for v in _load_videos() if v["id"] == vid), None)
    if not build:
        return jsonify({"error": "не найдено"}), 404
    if not build["clips"]:
        return jsonify({"error": "добавь хотя бы один клип"}), 400
    if build.get("status") == "processing":
        return jsonify({"error": "уже собирается"}), 409
    _set_video(vid, status="processing", progress="старт…", log=[], output=None)
    threading.Thread(target=_run_assembly, args=(vid,), daemon=True).start()
    return jsonify({"ok": True}), 202


@app.get("/api/settings/status")
def settings_status():
    return jsonify({
        "claude": bool(ANTHROPIC_API_KEY), "model": CLAUDE_MODEL,
        "ffmpeg": assembly.has_ffmpeg(), "whisper": assembly.has_whisper(),
    })


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5001))
    app.run(host="127.0.0.1", port=port, debug=True)
