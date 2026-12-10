"""
Vocabulary Trainer  -  English, Hindi, Telugu or any other language
-------------------------------------------------------------------
Web UI : FastHTML
Data   : SQLite (vocab.db, created automatically next to this file)
AI     : Gemini writes 2 example sentences + a memory tip per word
Audio  : gTTS pronunciation playback

Setup
    pip install python-fasthtml google-genai gTTS
    set GEMINI_API_KEY=your_key        (Windows CMD)
    $env:GEMINI_API_KEY="your_key"     (PowerShell)
    export GEMINI_API_KEY=your_key     (Mac / Linux)

Run
    python vocab_trainer.py
    -> open http://localhost:5001
"""

import os
import json
import sqlite3
import hashlib
from datetime import datetime, date, timedelta
from pathlib import Path
from urllib.parse import quote

from fasthtml.common import *

# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------
BASE = Path(__file__).parent
DB_PATH = BASE / "vocab.db"
AUDIO_DIR = BASE / "audio_cache"
AUDIO_DIR.mkdir(exist_ok=True)

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
DEFAULT_GOAL = 10

# Spaced repetition (Leitner boxes): correct answer -> next box, longer gap.
# Wrong answer -> back to box 1 and the word returns after RETRY_MINUTES.
INTERVAL_DAYS = {1: 1, 2: 3, 3: 7, 4: 14, 5: 30}
RETRY_MINUTES = 2
MASTERED_BOX = 4

# Language name -> gTTS language code. Any other gTTS code can also be typed in.
LANGS = {
    "english": "en", "hindi": "hi", "telugu": "te", "tamil": "ta",
    "kannada": "kn", "malayalam": "ml", "marathi": "mr", "bengali": "bn",
    "gujarati": "gu", "urdu": "ur", "spanish": "es", "french": "fr",
    "german": "de", "italian": "it", "portuguese": "pt", "russian": "ru",
    "japanese": "ja", "korean": "ko", "chinese": "zh-CN", "arabic": "ar",
}


def norm_lang(text):
    """Return (display name, gTTS code) for what the user typed."""
    t = (text or "English").strip() or "English"
    if t.lower() in LANGS:
        return t.title(), LANGS[t.lower()]
    for name, code in LANGS.items():
        if t.lower() == code.lower():
            return name.title(), code
    return t, t  # assume the user typed a gTTS language code


# --------------------------------------------------------------------------
# Database helpers (SQLite)
# --------------------------------------------------------------------------
def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def query(sql, args=()):
    con = db()
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def execute(sql, args=()):
    con = db()
    try:
        cur = con.execute(sql, args)
        con.commit()
        return cur.lastrowid
    finally:
        con.close()


def init_db():
    con = db()
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS words(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            word TEXT NOT NULL,
            meaning TEXT NOT NULL,
            language TEXT NOT NULL DEFAULT 'English',
            lang TEXT NOT NULL DEFAULT 'en',
            category TEXT NOT NULL DEFAULT 'General',
            example1 TEXT DEFAULT '',
            example2 TEXT DEFAULT '',
            tip TEXT DEFAULT '',
            box INTEGER NOT NULL DEFAULT 0,
            due TEXT NOT NULL,
            n_right INTEGER NOT NULL DEFAULT 0,
            n_wrong INTEGER NOT NULL DEFAULT 0,
            created TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS reviews(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            word_id INTEGER NOT NULL,
            ok INTEGER NOT NULL,
            day TEXT NOT NULL,
            ts TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS settings(
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
    )
    con.commit()
    con.close()


init_db()


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


def get_goal():
    rows = query("SELECT value FROM settings WHERE key='goal'")
    try:
        return max(1, int(rows[0]["value"])) if rows else DEFAULT_GOAL
    except ValueError:
        return DEFAULT_GOAL


def today_count():
    rows = query("SELECT COUNT(*) n FROM reviews WHERE day=?", (date.today().isoformat(),))
    return rows[0]["n"]


def streak(goal):
    """Consecutive days (ending today, or yesterday if today isn't done yet)
    on which the daily goal was reached."""
    counts = {r["day"]: r["n"] for r in query("SELECT day, COUNT(*) n FROM reviews GROUP BY day")}
    d = date.today()
    if counts.get(d.isoformat(), 0) < goal:
        d -= timedelta(days=1)
    s = 0
    while counts.get(d.isoformat(), 0) >= goal:
        s += 1
        d -= timedelta(days=1)
    return s


# --------------------------------------------------------------------------
# Gemini: two example sentences + memory tip
# --------------------------------------------------------------------------
def gen_ai(word, meaning, language):
    """Returns (data_dict, error_message). One of them is None."""
    key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not key:
        return None, "GEMINI_API_KEY is not set."
    try:
        from google import genai

        client = genai.Client(api_key=key)
        prompt = f"""You are a friendly language tutor.
Word: "{word}"  (language: {language})
Meaning: "{meaning}"

Return ONLY a JSON object with exactly these keys:
"example1", "example2", "tip".
- example1 and example2: two natural, simple sentences that use the word,
  written in {language}. If {language} is not English, add a short English
  translation in brackets after each sentence.
- tip: one short, vivid memory trick (mnemonic, sound-alike or mental image),
  in English, maximum 25 words."""
        resp = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
            config={"response_mime_type": "application/json"},
        )
        text = (resp.text or "").strip()
        text = text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        data = json.loads(text)
        if isinstance(data, list) and data:
            data = data[0]
        return {
            "example1": str(data.get("example1", "")),
            "example2": str(data.get("example2", "")),
            "tip": str(data.get("tip", "")),
        }, None
    except Exception as e:  # network, quota, bad JSON ...
        return None, f"Gemini error: {e}"


def save_ai(wid, data):
    execute(
        "UPDATE words SET example1=?, example2=?, tip=? WHERE id=?",
        (data["example1"], data["example2"], data["tip"], wid),
    )


# --------------------------------------------------------------------------
# Spaced repetition
# --------------------------------------------------------------------------
def record_answer(w, ok):
    now = datetime.now()
    if ok:
        box = min((w["box"] or 0) + 1, 5)
        due = now + timedelta(days=INTERVAL_DAYS[box])
        execute(
            "UPDATE words SET box=?, due=?, n_right=n_right+1 WHERE id=?",
            (box, due.isoformat(timespec="seconds"), w["id"]),
        )
    else:
        due = now + timedelta(minutes=RETRY_MINUTES)  # wrong words come back soon
        execute(
            "UPDATE words SET box=1, due=?, n_wrong=n_wrong+1 WHERE id=?",
            (due.isoformat(timespec="seconds"), w["id"]),
        )
    execute(
        "INSERT INTO reviews(word_id, ok, day, ts) VALUES(?,?,?,?)",
        (w["id"], 1 if ok else 0, date.today().isoformat(), now_iso()),
    )


# --------------------------------------------------------------------------
# UI helpers
# --------------------------------------------------------------------------
CSS = Style(
    """
.big{font-size:2.6rem;margin:0 0 .2rem 0}
.muted{opacity:.7}
.row{display:flex;gap:.5rem;flex-wrap:wrap;align-items:center}
.row form{margin:0}
.sm{padding:.25rem .8rem;font-size:.85rem;width:auto !important;margin:0}
.chip{display:inline-block;padding:.1rem .6rem;border-radius:999px;font-size:.78rem;
      background:var(--pico-muted-border-color);margin-right:.3rem;text-decoration:none}
.stat h3{margin:0}
.stat p{margin:0;opacity:.7}
.quiz{text-align:center;padding:2rem 1rem}
.quiz .row{justify-content:center}
.note{padding:.6rem 1rem;border-radius:8px;background:var(--pico-muted-border-color);margin-bottom:1rem}
"""
)

app, rt = fast_app(hdrs=(CSS,))


def page(title, *content):
    nav = Nav(
        Ul(Li(Strong("📚 Vocab Trainer"))),
        Ul(
            Li(A("Dashboard", href="/")),
            Li(A("Words", href="/words")),
            Li(A("Quiz", href="/quiz")),
        ),
    )
    return Title(f"{title} · Vocab Trainer"), Main(nav, *content, cls="container")


def play_btn(wid):
    return Button(
        "🔊", type="button", cls="sm outline", title="Pronounce",
        onclick=f"new Audio('/audio/{wid}').play()",
    )


def chart_svg(goal, days=14):
    rows = query(
        "SELECT day, SUM(ok) good, COUNT(*) n FROM reviews GROUP BY day"
    )
    counts = {r["day"]: (r["good"] or 0, r["n"]) for r in rows}
    W, H, pad = 640, 240, 32
    series = []
    for i in range(days):
        d = date.today() - timedelta(days=days - 1 - i)
        good, n = counts.get(d.isoformat(), (0, 0))
        series.append((d, good, n - good))
    maxv = max([goal] + [g + b for _, g, b in series] + [1])
    plot_h = H - 2 * pad
    base = H - pad
    bw = (W - 2 * pad) / days
    parts = []
    for i, (d, good, bad) in enumerate(series):
        x = pad + i * bw + 5
        w = bw - 10
        hg = plot_h * good / maxv
        hb = plot_h * bad / maxv
        parts.append(f'<rect x="{x:.1f}" y="{base - hg:.1f}" width="{w:.1f}" height="{hg:.1f}" rx="3" fill="#3aa76d"/>')
        parts.append(f'<rect x="{x:.1f}" y="{base - hg - hb:.1f}" width="{w:.1f}" height="{hb:.1f}" rx="3" fill="#e0584f"/>')
        parts.append(
            f'<text x="{x + w / 2:.1f}" y="{H - 12}" font-size="11" text-anchor="middle" fill="currentColor" opacity=".7">{d.day}</text>'
        )
    gy = base - plot_h * goal / maxv
    parts.append(f'<line x1="{pad}" y1="{gy:.1f}" x2="{W - pad}" y2="{gy:.1f}" stroke="currentColor" stroke-dasharray="5 4" opacity=".5"/>')
    parts.append(f'<text x="{W - pad}" y="{gy - 5:.1f}" font-size="11" text-anchor="end" fill="currentColor" opacity=".7">goal {goal}</text>')
    parts.append(f'<line x1="{pad}" y1="{base}" x2="{W - pad}" y2="{base}" stroke="currentColor" opacity=".3"/>')
    parts.append(f'<text x="{pad - 6}" y="{pad + 4}" font-size="11" text-anchor="end" fill="currentColor" opacity=".7">{maxv}</text>')
    parts.append(f'<text x="{pad - 6}" y="{base + 4}" font-size="11" text-anchor="end" fill="currentColor" opacity=".7">0</text>')
    svg = f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="Reviews in the last {days} days">{"".join(parts)}</svg>'
    return NotStr(svg)


# --------------------------------------------------------------------------
# Dashboard
# --------------------------------------------------------------------------
@rt("/", methods=["get"])
def home():
    goal = get_goal()
    today = today_count()
    st = streak(goal)
    now = now_iso()
    total = query("SELECT COUNT(*) n FROM words")[0]["n"]
    due = query("SELECT COUNT(*) n FROM words WHERE due<=?", (now,))[0]["n"]
    mastered = query("SELECT COUNT(*) n FROM words WHERE box>=?", (MASTERED_BOX,))[0]["n"]
    tot = query("SELECT COALESCE(SUM(n_right),0) r, COALESCE(SUM(n_wrong),0) w FROM words")[0]
    attempts = tot["r"] + tot["w"]
    acc = f"{round(100 * tot['r'] / attempts)}%" if attempts else "–"

    def stat(value, label):
        return Article(H3(value), P(label), cls="stat")

    return page(
        "Dashboard",
        H2("Today"),
        Article(
            Progress(value=str(min(today, goal)), max=str(goal)),
            P(
                f"{today} / {goal} reviews done",
                " · goal reached 🎉" if today >= goal else "",
            ),
            Div(
                A("Start quiz →", href="/quiz", role="button", cls="sm"),
                cls="row",
            ),
        ),
        Div(
            stat(f"{st} 🔥", "day streak"),
            stat(str(total), "words"),
            stat(str(due), "due now"),
            stat(str(mastered), "mastered"),
            stat(acc, "accuracy"),
            cls="grid",
        ),
        H2("Last 14 days"),
        Article(
            chart_svg(goal),
            Small("Green = correct, red = missed. Dashed line = your daily goal."),
        ),
        H2("Daily goal"),
        Form(
            Div(
                Input(type="number", name="goal", value=str(goal), min="1", max="500"),
                Button("Save goal"),
                role="group",
            ),
            method="post",
            action="/goal",
        ),
    )


@rt("/goal", methods=["post"])
def set_goal(goal: int = DEFAULT_GOAL):
    goal = max(1, min(500, goal))
    execute(
        "INSERT INTO settings(key, value) VALUES('goal', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (str(goal),),
    )
    return RedirectResponse("/", status_code=303)


# --------------------------------------------------------------------------
# Words: add / list / generate / delete
# --------------------------------------------------------------------------
@rt("/words", methods=["get"])
def words_page(cat: str = "", msg: str = ""):
    cats = [r["category"] for r in query("SELECT DISTINCT category FROM words ORDER BY category")]
    if cat:
        rows = query("SELECT * FROM words WHERE category=? ORDER BY id DESC", (cat,))
    else:
        rows = query("SELECT * FROM words ORDER BY id DESC")

    has_key = bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))

    add_form = Form(
        Div(
            Label("Word", Input(name="word", placeholder="e.g. నమస్తే / कृतज्ञ / serendipity", required=True)),
            Label("Meaning", Input(name="meaning", placeholder="Meaning in any language you like", required=True)),
            cls="grid",
        ),
        Div(
            Label(
                "Language",
                Input(name="language", value="English", list="langs"),
                Datalist(*[Option(value=n.title()) for n in LANGS], id="langs"),
            ),
            Label(
                "Category",
                Input(name="category", value=cat or "General", list="cats"),
                Datalist(*[Option(value=c) for c in cats], id="cats"),
            ),
            cls="grid",
        ),
        Label(
            Input(type="checkbox", name="ai", checked=has_key, disabled=not has_key),
            "Generate 2 example sentences + memory tip with Gemini",
        ),
        Button("Add word"),
        method="post",
        action="/words/add",
    )

    def word_card(w):
        wid = w["id"]
        details = []
        if w["example1"] or w["example2"]:
            details.append(Ul(*[Li(e) for e in (w["example1"], w["example2"]) if e]))
        if w["tip"]:
            details.append(P("💡 ", w["tip"]))
        gen_label = "Regenerate" if w["tip"] else "Generate with Gemini"
        return Article(
            Div(Strong(w["word"], style="font-size:1.4rem"), " ", play_btn(wid), cls="row"),
            P(w["meaning"]),
            Div(
                Span(w["language"], cls="chip"),
                Span(w["category"], cls="chip"),
                Span(f"box {w['box']}", cls="chip"),
            ),
            *details,
            Div(
                Form(Button(gen_label, cls="sm outline"), method="post", action=f"/words/{wid}/generate"),
                Form(Button("Delete", cls="sm outline secondary"), method="post", action=f"/words/{wid}/delete"),
                cls="row",
            ),
        )

    return page(
        "Words",
        Div(msg, cls="note") if msg else "",
        Div(
            "Set GEMINI_API_KEY to enable AI example sentences and memory tips.",
            cls="note",
        ) if not has_key else "",
        H2("Add a word"),
        add_form,
        H2(f"Your words ({len(rows)})"),
        Div(
            A("All", href="/words", cls="chip"),
            *[A(c, href=f"/words?cat={quote(c)}", cls="chip") for c in cats],
            cls="row",
        ),
        *([word_card(w) for w in rows] or [P("No words yet - add your first one above.")]),
    )


@rt("/words/add", methods=["post"])
def add_word(word: str, meaning: str, language: str = "English", category: str = "General", ai: str = ""):
    word, meaning = word.strip(), meaning.strip()
    if not word or not meaning:
        return RedirectResponse("/words?msg=" + quote("Word and meaning are required."), status_code=303)
    lang_name, code = norm_lang(language)
    wid = execute(
        "INSERT INTO words(word, meaning, language, lang, category, due, created) VALUES(?,?,?,?,?,?,?)",
        (word, meaning, lang_name, code, category.strip() or "General", now_iso(), now_iso()),
    )
    msg = f"Added “{word}”."
    if ai:
        data, err = gen_ai(word, meaning, lang_name)
        if data:
            save_ai(wid, data)
            msg += " Examples and tip generated."
        else:
            msg += f" ({err})"
    return RedirectResponse(f"/words?msg={quote(msg)}", status_code=303)


@rt("/words/{wid}/generate", methods=["post"])
def generate(wid: int):
    rows = query("SELECT * FROM words WHERE id=?", (wid,))
    if not rows:
        return RedirectResponse("/words", status_code=303)
    w = rows[0]
    data, err = gen_ai(w["word"], w["meaning"], w["language"])
    if data:
        save_ai(wid, data)
        msg = f"Updated “{w['word']}”."
    else:
        msg = err
    return RedirectResponse(f"/words?msg={quote(msg)}", status_code=303)


@rt("/words/{wid}/delete", methods=["post"])
def delete_word(wid: int):
    execute("DELETE FROM words WHERE id=?", (wid,))
    return RedirectResponse("/words?msg=" + quote("Word deleted."), status_code=303)


# --------------------------------------------------------------------------
# Pronunciation (gTTS)
# --------------------------------------------------------------------------
@rt("/audio/{wid}", methods=["get"])
def audio(wid: int):
    rows = query("SELECT word, lang FROM words WHERE id=?", (wid,))
    if not rows:
        return Response("Not found", status_code=404)
    w = rows[0]
    key = hashlib.md5(f"{w['lang']}|{w['word']}".encode("utf-8")).hexdigest()
    path = AUDIO_DIR / f"{key}.mp3"
    if not path.exists():
        try:
            from gtts import gTTS

            gTTS(text=w["word"], lang=w["lang"]).save(str(path))
        except Exception as e:
            return Response(f"Text-to-speech failed: {e}", status_code=500)
    return FileResponse(path, media_type="audio/mpeg")


# --------------------------------------------------------------------------
# Quiz (spaced repetition)
# --------------------------------------------------------------------------
def progress_line():
    goal = get_goal()
    n = today_count()
    return Div(
        Progress(value=str(min(n, goal)), max=str(goal)),
        Small(f"Today {n}/{goal} · streak {streak(goal)} 🔥"),
    )


def quiz_card(w, revealed=False):
    wid = w["id"]
    front = Div(
        H2(w["word"], cls="big"),
        Div(play_btn(wid), cls="row"),
        Small(f"{w['language']} · {w['category']} · box {w['box']}", cls="muted"),
    )
    if not revealed:
        body = Div(
            Button("Show answer", hx_get=f"/quiz/reveal/{wid}", hx_target="#card"),
        )
    else:
        extras = []
        exs = [e for e in (w["example1"], w["example2"]) if e]
        if exs:
            extras.append(Ul(*[Li(e) for e in exs], style="text-align:left"))
        if w["tip"]:
            extras.append(P("💡 ", w["tip"]))
        body = Div(
            Hr(),
            H3(w["meaning"]),
            *extras,
            Div(
                Button("❌ Missed it", cls="sm secondary", hx_post=f"/quiz/answer/{wid}/0", hx_target="#card"),
                Button("✅ I knew it", cls="sm", hx_post=f"/quiz/answer/{wid}/1", hx_target="#card"),
                cls="row",
            ),
        )
    return Div(progress_line(), Article(front, body, cls="quiz"))


def next_card(force=False):
    now = now_iso()
    rows = query("SELECT * FROM words WHERE due<=? ORDER BY due LIMIT 1", (now,))
    if not rows and force:
        rows = query("SELECT * FROM words ORDER BY RANDOM() LIMIT 1")
    if rows:
        return quiz_card(rows[0])

    total = query("SELECT COUNT(*) n FROM words")[0]["n"]
    if total == 0:
        msg = Div(P("You have no words yet."), A("Add your first words", href="/words", role="button"))
    else:
        nxt = query("SELECT MIN(due) d FROM words")[0]["d"]
        when = datetime.fromisoformat(nxt).strftime("%d %b, %H:%M") if nxt else "later"
        msg = Div(
            H3("All caught up! 🎉"),
            P(f"Next word is due {when}."),
            Button("Practice anyway", cls="sm outline", hx_get="/quiz/next?force=1", hx_target="#card"),
        )
    return Div(progress_line(), Article(msg, cls="quiz"))


@rt("/quiz", methods=["get"])
def quiz():
    return page("Quiz", H2("Quiz"), Div(next_card(), id="card"))


@rt("/quiz/next", methods=["get"])
def quiz_next(force: int = 0):
    return next_card(bool(force))


@rt("/quiz/reveal/{wid}", methods=["get"])
def quiz_reveal(wid: int):
    rows = query("SELECT * FROM words WHERE id=?", (wid,))
    return quiz_card(rows[0], revealed=True) if rows else next_card()


@rt("/quiz/answer/{wid}/{ok}", methods=["post"])
def quiz_answer(wid: int, ok: int):
    rows = query("SELECT * FROM words WHERE id=?", (wid,))
    if rows:
        record_answer(rows[0], bool(ok))
    return next_card()


serve()