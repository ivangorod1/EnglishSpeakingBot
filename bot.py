# bot.py
APP_VERSION = "ExamFull + Adaptive + Pronunciation v1"

import asyncio
import json
import logging
import random
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional, List, Dict

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery
from aiogram.utils.keyboard import ReplyKeyboardBuilder, InlineKeyboardBuilder
from aiogram.types import KeyboardButton

from config import BOT_TOKEN

# ========================= Keyboards =========================
def main_menu_kb():
    kb = ReplyKeyboardBuilder()
    kb.add(KeyboardButton(text="🧪 Choose exam"))
    kb.add(KeyboardButton(text="🎙 Start practice"))
    kb.row(
        KeyboardButton(text="🧩 Topics"),
        KeyboardButton(text="📈 Profile"),
        KeyboardButton(text="❓ Help"),
    )
    return kb.as_markup(resize_keyboard=True)

def exam_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="TOEFL Speaking", callback_data="exam:toefl")
    kb.button(text="DET Speaking",   callback_data="exam:det")
    kb.button(text="Full TOEFL (2 tasks)", callback_data="examfull:toefl")
    kb.button(text="Full DET (4 tasks)",    callback_data="examfull:det")
    kb.adjust(2, 2)
    return kb.as_markup()

def toefl_tasks_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="Task 1 (Independent)", callback_data="task:toefl_t1")
    kb.button(text="Task 2 (Integrated)",  callback_data="task:toefl_t2")
    kb.adjust(1)
    return kb.as_markup()

def det_tasks_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="Describe an image",  callback_data="task:det_image")
    kb.button(text="Answer a question", callback_data="task:det_question")
    kb.button(text="Read then speak",   callback_data="task:det_read")
    kb.button(text="Listen then speak", callback_data="task:det_listen")
    kb.button(text="Interview",         callback_data="task:det_interview")
    kb.adjust(1)
    return kb.as_markup()

def topics_kb():
    topics = ["Education", "Technology", "Travel", "Hobbies", "Work", "Society"]
    kb = ReplyKeyboardBuilder()
    for t in topics:
        kb.add(KeyboardButton(text=t))
    kb.adjust(3, 3)
    return kb.as_markup(resize_keyboard=True)

# =================== Local speech utils (Whisper) ===================
from faster_whisper import WhisperModel
from pydub import AudioSegment, silence

_WHISPER = WhisperModel("base.en", device="cpu", compute_type="int8")

async def download_voice_to_mp3(bot: Bot, file_id: str, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    ogg = out_dir / f"{file_id}.ogg"
    mp3 = out_dir / f"{file_id}.mp3"
    tg_file = await bot.get_file(file_id)
    await bot.download_file(tg_file.file_path, destination=ogg)
    audio = AudioSegment.from_file(ogg, format="ogg").set_channels(1).set_frame_rate(44100)
    audio.export(mp3, format="mp3")
    return mp3

def transcribe_local(mp3_path: Path, lang: str = "en") -> str:
    segments, _ = _WHISPER.transcribe(str(mp3_path), language=lang)
    return " ".join(s.text for s in segments).strip()

# =================== Text normalization / similarity ===================
_WORD_RE = re.compile(r"[A-Za-z']+")

def normalize_text(s: str) -> str:
    tokens = _WORD_RE.findall(s.lower())
    return " ".join(tokens)

def similarity(a: str, b: str) -> float:
    a_norm = normalize_text(a); b_norm = normalize_text(b)
    if not a_norm or not b_norm:
        return 0.0
    import difflib
    return difflib.SequenceMatcher(None, a_norm, b_norm).ratio()

# =================== Load data ===================
def load_json_rel(candidates: list[str]) -> dict:
    for p in candidates:
        fp = Path(p)
        if fp.exists():
            return json.loads(fp.read_text(encoding="utf-8"))
    raise FileNotFoundError(f"JSON not found in any of: {candidates}")

DATA_GENERAL = load_json_rel([
    "Data/questions.json",
    "Data/Data/questions.json",
])

TOEFL = load_json_rel([
    "Data/TOEFL_tasks.json",
    "Data/Data/TOEFL_tasks.json",
])

DET = load_json_rel([
    "Data/DET_speaking.json",        # preferred
    "Data/DET_tasks.json",           # fallback
    "Data/Data/DET_speaking.json",
    "Data/Data/DET_tasks.json"
])

# ===== DET images library =====
from pathlib import Path
IMAGE_DIR = Path("assets/images")

def det_random_image():
    files = [p for p in IMAGE_DIR.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png")]
    if not files:
        return None
    return random.choice(files)


# =================== States ===================
class PracticeSG(StatesGroup):
    waiting_voice = State()

class ExamSG(StatesGroup):
    chosen_exam = State()
    chosen_task = State()
    waiting_voice = State()
    waiting_image = State()
    expected_text = State()

# =================== Prompt pickers ===================
def get_general_question(topic: Optional[str]):
    if topic and topic in DATA_GENERAL:
        return random.choice(DATA_GENERAL[topic]), topic
    return random.choice(DATA_GENERAL["general"]), "general"

def pick_toefl_t1(): return random.choice(TOEFL["task1"])

def pick_toefl_t2():
    item = random.choice(TOEFL["task2"])
    return item["reading"], item["listening"], item["question"]

def det_pick_image():     return random.choice(DET["image_prompts"])
def det_pick_question():  return random.choice(DET["speaking_questions"])
def det_pick_read():      return random.choice(DET["read_then_speak"])
def det_pick_listen():    return random.choice(DET["listen_then_speak"])
def det_pick_interview(): return random.choice(DET["interview_prompts"])

# =================== Adaptive difficulty ===================
def infer_level_by_length(text: str) -> str:
    n = len(text.split())
    if n < 12: return "easy"
    if n < 28: return "medium"
    return "hard"

def choose_by_level(pool: List[str], target_level: str) -> str:
    scored = [(p, infer_level_by_length(p)) for p in pool]
    same = [p for p, lvl in scored if lvl == target_level]
    if same: return random.choice(same)
    order = ["easy", "medium", "hard"]
    idx = order.index(target_level)
    for off in [1, 2]:
        for pick in [idx - off, idx + off]:
            if 0 <= pick < len(order):
                near = [p for p, lvl in scored if lvl == order[pick]]
                if near: return random.choice(near)
    return random.choice(pool)

def next_level_from_recent(recent_scores: List[float], exam: str) -> str:
    if not recent_scores: return "medium"
    avg = sum(recent_scores[-5:]) / min(5, len(recent_scores))
    if exam == "det":
        if avg >= 115: return "hard"
        if avg >= 70:  return "medium"
        return "easy"
    else:
        if avg >= 22: return "hard"
        if avg >= 14: return "medium"
        return "easy"

# =================== Cooldown (anti-rush 20s) ===================
COOLDOWN_SECONDS = 20

async def start_cooldown(state: FSMContext, seconds: int = COOLDOWN_SECONDS):
    await state.update_data(not_before=time.time() + seconds)

async def check_cooldown(msg: Message, state: FSMContext) -> bool:
    data = await state.get_data()
    not_before = data.get("not_before")
    if not_before and time.time() < not_before:
        remain = int(round(not_before - time.time()))
        await msg.answer(f"⏳ Please wait {remain}s before sending your voice. "
                         f"Early/very short audio may be ignored.")
        return True
    return False

# =================== Pronunciation analytics + scoring ===================
@dataclass
class PronunciationMetrics:
    duration_sec: float
    words: int
    wpm: float
    pauses_count: int
    avg_pause_ms: float
    silence_ratio: float
    fillers: int
    sentences: int
    avg_sent_len: float
    clarity_score: float  # 0..1

_FILLERS_RE = re.compile(r"\b(um|uh|erm|like|you know|kind of|sort of|basically|actually)\b", re.I)
_SENT_END_RE = re.compile(r"[.!?]+")

def analyze_pronunciation(mp3_path: str, transcript: str) -> PronunciationMetrics:
    audio = AudioSegment.from_file(mp3_path)
    duration_sec = max(0.001, len(audio) / 1000.0)
    sil_ranges = silence.detect_silence(audio, min_silence_len=350, silence_thresh=audio.dBFS - 16)
    pauses_count = len(sil_ranges)
    avg_pause_ms = (sum((b - a) for a, b in sil_ranges) / pauses_count) if pauses_count else 0.0
    silence_total = sum((b - a) for a, b in sil_ranges)
    silence_ratio = min(1.0, max(0.0, silence_total / len(audio)))
    words = len(transcript.split())
    wpm = 60.0 * words / duration_sec
    fillers = len(_FILLERS_RE.findall(transcript))
    sentences = max(1, len(_SENT_END_RE.findall(transcript)))
    avg_sent_len = words / sentences
    pace_ok = min(1.0, wpm / 140.0) if wpm > 0 else 0.0
    pause_ok = 1.0 - min(0.9, silence_ratio)
    filler_ok = max(0.0, 1.0 - min(0.6, fillers / 6.0))
    clarity_score = max(0.0, min(1.0, 0.45 * pace_ok + 0.35 * pause_ok + 0.20 * filler_ok))
    return PronunciationMetrics(duration_sec, words, wpm, pauses_count, avg_pause_ms,
                                silence_ratio, fillers, sentences, avg_sent_len, clarity_score)

def det_score_from_metrics(m: PronunciationMetrics, transcript: str, read_sim: Optional[float] = None) -> int:
    fluency = min(1.0, m.wpm / 120.0) * (1.0 - min(0.7, m.silence_ratio))
    vocab = min(1.0, len(set(w.lower() for w in transcript.split())) / max(1, m.words))
    grammar_proxy = min(1.0, m.sentences / max(1, m.words / 12.0))
    pronunciation = m.clarity_score
    # read_sim можно добавить как task компонент, если нужно
    composite = 0.30 * fluency + 0.25 * vocab + 0.25 * grammar_proxy + 0.20 * pronunciation
    return int(round(160 * composite))

def toefl_speaking_from_metrics(m: PronunciationMetrics, transcript: str) -> int:
    delivery = m.clarity_score
    language_use = min(1.0, len(set(w.lower() for w in transcript.split())) / max(1, m.words))
    topic_dev = min(1.0, m.words / 120.0)
    composite = 0.4 * delivery + 0.3 * language_use + 0.3 * topic_dev
    return int(round(30 * composite))

# =================== Results logging ===================
def save_attempt(user_id: int, mode: str, task: str, prompt: Optional[str],
                 transcript: str, metrics: PronunciationMetrics,
                 extra: Optional[dict] = None):
    out_dir = Path("results"); out_dir.mkdir(parents=True, exist_ok=True)
    rec = {
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "user_id": user_id,
        "mode": mode,
        "task": task,
        "prompt": prompt,
        "transcript": transcript,
        "words": metrics.words,
        "sentences": metrics.sentences,
        "avg_len": metrics.avg_sent_len,
        "wpm": round(metrics.wpm, 2),
        "pauses": metrics.pauses_count,
        "silence_ratio": round(metrics.silence_ratio, 3),
        "fillers": metrics.fillers,
        "clarity": round(metrics.clarity_score, 3),
    }
    if extra: rec["extra"] = extra
    with (out_dir / "attempts.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")

# =================== Full exam session + PDF ===================
@dataclass
class TaskResult:
    task: str
    transcript: str
    det_score: Optional[int] = None
    toefl_score: Optional[int] = None
    metrics: Optional[PronunciationMetrics] = None

@dataclass
class FullExamSession:
    user_id: int
    exam: str  # "det" or "toefl"
    queue: List[str] = field(default_factory=list)
    results: List[TaskResult] = field(default_factory=list)
    started_at: datetime = field(default_factory=datetime.utcnow)

    def next_task(self) -> Optional[str]:
        return self.queue.pop(0) if self.queue else None

SESSIONS: Dict[int, FullExamSession] = {}

def build_exam_queue(exam: str) -> List[str]:
    if exam == "det":
        return ["det_question", "det_read", "det_listen", "det_interview"]  # image опущен (нужно фото)
    else:
        return ["toefl_t1", "toefl_t2"]

# --- PDF with reportlab
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.lib import colors

def draw_bar(p: canvas.Canvas, x: float, y: float, width: float, value: float, color=colors.darkblue):
    value = max(0.0, min(1.0, value))
    p.setStrokeColor(colors.black)
    p.rect(x, y, width, 10, stroke=1, fill=0)
    p.setFillColor(color)
    p.rect(x, y, width*value, 10, stroke=0, fill=1)

def make_pdf_report(sess: FullExamSession) -> Path:
    Path("results").mkdir(exist_ok=True)
    fname = f"results/{sess.exam}_report_{sess.user_id}_{sess.started_at.strftime('%Y%m%d_%H%M%S')}.pdf"
    p = canvas.Canvas(fname, pagesize=A4)
    w, h = A4
    p.setFont("Helvetica-Bold", 16)
    p.drawString(40, h-50, f"{sess.exam.upper()} Speaking — Full Test Report")
    p.setFont("Helvetica", 10)
    p.drawString(40, h-66, f"User: {sess.user_id}   Started: {sess.started_at.isoformat()}   Tasks: {len(sess.results)}")
    y = h-100
    bar_w = 300.0
    for i, r in enumerate(sess.results, 1):
        p.setFont("Helvetica-Bold", 12)
        p.drawString(40, y, f"{i}. {r.task}")
        p.setFont("Helvetica", 10)
        if r.det_score is not None:
            p.drawString(40, y-15, f"DET score: {r.det_score} / 160")
            draw_bar(p, 140, y-20, bar_w, (r.det_score/160.0), colors.darkblue)
        if r.toefl_score is not None:
            p.drawString(40, y-35, f"TOEFL score: {r.toefl_score} / 30")
            draw_bar(p, 140, y-40, bar_w, (r.toefl_score/30.0), colors.darkgreen)
        if r.metrics:
            m = r.metrics; y -= 60; p.setFont("Helvetica", 9)
            p.drawString(40, y, f"WPM: {m.wpm:.1f} | pauses: {m.pauses_count} | silence: {m.silence_ratio:.2f} | fillers: {m.fillers} | clarity: {m.clarity_score:.2f}")
        else:
            y -= 50
        snippet = (r.transcript[:220] + "…") if len(r.transcript) > 220 else r.transcript
        p.setFont("Helvetica-Oblique", 9)
        p.drawString(40, y-14, f"Transcript: {snippet}")
        y -= 38
        if y < 120:
            p.showPage(); y = h-80
    p.showPage(); p.save()
    return Path(fname)

# =================== Runtime and profile ===================
logging.basicConfig(level=logging.INFO)
USER_STATS = {}  # per-user: {"answers": int, "last_topic": str, "recent_det": [int], "recent_toefl":[int]}

# =================== Commands ===================
async def cmd_start(msg: Message, state: FSMContext):
    USER_STATS.setdefault(msg.from_user.id, {"answers": 0, "last_topic": "general"})
    await state.clear()
    await msg.answer(
        f"👋 Welcome to EnglishSpeakingPractise!\n_version: {APP_VERSION}_\n\n"
        "• 🧪 Choose exam — TOEFL or DET (also full test)\n"
        "• 🎙 Start practice — general prompt\n\n"
        "Commands: /exam /practice /topics /profile /help",
        reply_markup=main_menu_kb(),
        parse_mode="Markdown",
    )

async def cmd_help(msg: Message):
    await msg.answer(
        "Exam mode (TOEFL/DET) with realistic timing, adaptive difficulty, and pronunciation analytics.\n"
        "Practice: 20s think + up to 90s voice.\n\n"
        "Commands: /exam /practice /topics /profile /help"
    )

async def cmd_profile(msg: Message):
    s = USER_STATS.get(msg.from_user.id, {"answers": 0, "last_topic": "general"})
    await msg.answer(f"📈 Profile\nAnswers: {s['answers']}\nLast topic: {s['last_topic']}")

async def cmd_topics(msg: Message):
    await msg.answer("Choose a topic:", reply_markup=topics_kb())

# =================== Exam selection ===================
async def cmd_exam(msg: Message, state: FSMContext):
    await state.set_state(ExamSG.chosen_exam)
    await msg.answer("Select an exam or full simulation:", reply_markup=exam_kb())

async def on_exam(cb: CallbackQuery, state: FSMContext):
    exam = cb.data.split(":", 1)[1]
    await state.update_data(exam=exam)
    if exam == "toefl":
        await cb.message.answer("TOEFL Speaking: choose a task:", reply_markup=toefl_tasks_kb())
    else:
        await cb.message.answer("DET Speaking: choose a task:", reply_markup=det_tasks_kb())
    await state.set_state(ExamSG.chosen_task)
    await cb.answer()

# ============== Full exam flow (buttons examfull:toefl / examfull:det) ==============
async def on_examfull(cb: CallbackQuery, state: FSMContext):
    exam = cb.data.split(":", 1)[1]  # "det" | "toefl"
    sess = FullExamSession(user_id=cb.from_user.id, exam=exam, queue=build_exam_queue(exam))
    SESSIONS[cb.from_user.id] = sess
    await cb.message.answer(f"🧪 Starting full {exam.upper()} speaking simulation.")
    await cb.answer()
    await run_next_full_task(cb.message, state, sess)

async def run_next_full_task(msg: Message, state: FSMContext, sess: FullExamSession):
    task = sess.next_task()
    if not task:
        pdf = make_pdf_report(sess)
        await msg.answer_document(document=pdf.open("rb"), caption="📄 Full test report")
        del SESSIONS[sess.user_id]
        await state.clear()
        await msg.answer("Done! You can /exam to try again.")
        return

    await state.update_data(full_task=task, full_exam=sess.exam, in_full=True)
    if task == "toefl_t1":
        q = pick_toefl_t1()
        await msg.answer("📝 TOEFL Task 1:\n" + q + "\n\n⏳ 15 seconds to prepare…")
        await asyncio.sleep(15)
        await msg.answer("🎙 Speak now. (≤ 45 sec)")
        await start_cooldown(state)
        await msg.answer("⏳ Please wait 20 seconds before sending your voice. Early/short audio may be ignored.")
        await state.set_state(ExamSG.waiting_voice)
        await state.update_data(prep=15, speak=45, prompt=q)
    elif task == "toefl_t2":
        r, l, q = pick_toefl_t2()
        await msg.answer(f"📖 Reading:\n{r}\n\n🎧 Listening (summary):\n{l}\n\n📝 Question: {q}\n\n⏳ 30 seconds to prepare…")
        await asyncio.sleep(30)
        await msg.answer("🎙 Speak now. (≤ 60 sec)")
        await start_cooldown(state)
        await msg.answer("⏳ Please wait 20 seconds before sending your voice. Early/short audio may be ignored.")
        await state.set_state(ExamSG.waiting_voice)
        await state.update_data(prep=30, speak=60, prompt=q)
    elif task == "det_question":
        # adaptive
        rec = USER_STATS.setdefault(msg.from_user.id, {"answers": 0, "last_topic": "general"})
        level = next_level_from_recent(rec.get("recent_det", []), "det")
        q = choose_by_level(DET["speaking_questions"], level)
        await msg.answer(f"🗣 DET Question (level: {level}):\n{q}\n\n⏳ 20 seconds to think…")
        await asyncio.sleep(20)
        await msg.answer("🎙 Speak now. (≤ 90 sec)")
        await start_cooldown(state)
        await msg.answer("⏳ Please wait 20 seconds before sending your voice. Early/short audio may be ignored.")
        await state.set_state(ExamSG.waiting_voice)
        await state.update_data(prep=20, speak=90, prompt=q)
    elif task == "det_read":
        psg = det_pick_read()
        await msg.answer(f"📖 DET Read then speak:\n“{psg}”\n\n⏳ 20 seconds to prepare…")
        await asyncio.sleep(20)
        await msg.answer("🎙 Read aloud now. (≤ 90 sec)")
        await start_cooldown(state)
        await msg.answer("⏳ Please wait 20 seconds before sending your voice. Early/short audio may be ignored.")
        await state.set_state(ExamSG.waiting_voice)
        await state.update_data(prep=20, speak=90, expected=psg)
    elif task == "det_listen":
        prm = det_pick_listen()
        await msg.answer(f"🎧 DET Listen then speak (simulated):\n“{prm}”\n\n⏳ 20 seconds to think…")
        await asyncio.sleep(20)
        await msg.answer("🎙 Speak now. (≤ 90 sec)")
        await start_cooldown(state)
        await msg.answer("⏳ Please wait 20 seconds before sending your voice. Early/short audio may be ignored.")
        await state.set_state(ExamSG.waiting_voice)
        await state.update_data(prep=20, speak=90, prompt=prm)
    elif task == "det_interview":
        prm = det_pick_interview()
        await msg.answer(f"🧑‍💼 DET Interview:\n{prm}\n\n⏳ 30 seconds to think…")
        await asyncio.sleep(30)
        await msg.answer("🎙 Speak now. (≤ 120 sec)")
        await start_cooldown(state)
        await msg.answer("⏳ Please wait 20 seconds before sending your voice. Early/short audio may be ignored.")
        await state.set_state(ExamSG.waiting_voice)
        await state.update_data(prep=30, speak=120, prompt=prm)

# =================== Single-task TOEFL / DET flows ===================
async def on_toefl_t1(cb: CallbackQuery, state: FSMContext):
    prompt = pick_toefl_t1()
    await state.update_data(task="toefl_t1", prompt=prompt, prep=15, speak=45, exam="toefl")
    await cb.message.answer("📝 TOEFL Task 1 (Independent)\n"
                            f"{prompt}\n\n⏳ 15 seconds to prepare…")
    await cb.answer()
    await asyncio.sleep(15)
    await cb.message.answer("🎙 Speak now. You have up to 45 seconds.")
    await start_cooldown(state)
    await cb.message.answer("⏳ Please wait 20 seconds before sending your voice. Early/short audio may be ignored.")
    await state.set_state(ExamSG.waiting_voice)

async def on_toefl_t2(cb: CallbackQuery, state: FSMContext):
    reading, listening, question = pick_toefl_t2()
    await state.update_data(task="toefl_t2", reading=reading, listening=listening, question=question,
                            prep=30, speak=60, exam="toefl")
    await cb.message.answer("📖 Reading:\n"
                            f"{reading}\n\n🎧 Listening (summary):\n{listening}\n\n"
                            f"📝 Question: {question}\n\n⏳ 30 seconds to prepare…")
    await cb.answer()
    await asyncio.sleep(30)
    await cb.message.answer("🎙 Speak now. You have up to 60 seconds.")
    await start_cooldown(state)
    await cb.message.answer("⏳ Please wait 20 seconds before sending your voice. Early/short audio may be ignored.")
    await state.set_state(ExamSG.waiting_voice)

async def on_det_image(cb: CallbackQuery, state: FSMContext):
    img = det_random_image()
    prompt = det_pick_image()

    await state.update_data(task="det_image", prompt=prompt, prep=20, speak=90, exam="det")

    if img:
        await cb.message.answer_photo(
            photo=img.open("rb"),
            caption=(
                "🖼 DET: Describe this image.\n"
                "⏳ You have 20 seconds to think…"
            )
        )
    else:
        await cb.message.answer(
            "🖼 DET: Describe an image.\n"
            "⚠️ No images found in assets/images/"
        )

    await cb.answer()
    await asyncio.sleep(20)
    await cb.message.answer("🎙 Speak now. You have up to 90 seconds.")
    await start_cooldown(state)
    await cb.message.answer("⏳ Please wait 20 seconds before sending your voice.")
    await state.set_state(ExamSG.waiting_voice)


async def on_det_question(cb: CallbackQuery, state: FSMContext):
    rec = USER_STATS.setdefault(cb.from_user.id, {"answers": 0, "last_topic": "general"})
    level = next_level_from_recent(rec.get("recent_det", []), "det")
    q = choose_by_level(DET["speaking_questions"], level)
    await state.update_data(task="det_question", prompt=q, prep=20, speak=90, exam="det", level=level)
    await cb.message.answer(f"🗣 DET: Answer the question (level: {level}).\n"
                            f"Question: {q}\n\n⏳ 20 seconds to think…")
    await cb.answer()
    await asyncio.sleep(20)
    await cb.message.answer("🎙 Speak now. You have up to 90 seconds.")
    await start_cooldown(state)
    await cb.message.answer("⏳ Please wait 20 seconds before sending your voice. Early/short audio may be ignored.")
    await state.set_state(ExamSG.waiting_voice)

async def on_det_read(cb: CallbackQuery, state: FSMContext):
    passage = det_pick_read()
    await state.update_data(task="det_read", expected=passage, prep=20, speak=90, exam="det")
    await cb.message.answer("📖 DET: Read then speak (read this passage aloud):\n\n"
                            f"“{passage}”\n\n⏳ 20 seconds to prepare…")
    await cb.answer()
    await asyncio.sleep(20)
    await cb.message.answer("🎙 Read it aloud now (up to 90 seconds).")
    await start_cooldown(state)
    await cb.message.answer("⏳ Please wait 20 seconds before sending your voice. Early/short audio may be ignored.")
    await state.set_state(ExamSG.waiting_voice)

async def on_det_listen(cb: CallbackQuery, state: FSMContext):
    prompt = det_pick_listen()
    await state.update_data(task="det_listen", prompt=prompt, prep=20, speak=90, exam="det")
    await cb.message.answer("🎧 DET: Listen then speak (simulated). Imagine you heard:\n\n"
                            f"“{prompt}”\n\n⏳ 20 seconds to think…")
    await cb.answer()
    await asyncio.sleep(20)
    await cb.message.answer("🎙 Speak now. You have up to 90 seconds.")
    await start_cooldown(state)
    await cb.message.answer("⏳ Please wait 20 seconds before sending your voice. Early/short audio may be ignored.")
    await state.set_state(ExamSG.waiting_voice)

async def on_det_interview(cb: CallbackQuery, state: FSMContext):
    q = det_pick_interview()
    await state.update_data(task="det_interview", prompt=q, prep=30, speak=120, exam="det")
    await cb.message.answer("🧑‍💼 DET: Interview prompt:\n"
                            f"{q}\n\n⏳ 30 seconds to think…")
    await cb.answer()
    await asyncio.sleep(30)
    await cb.message.answer("🎙 Speak now. You have up to 120 seconds.")
    await start_cooldown(state)
    await cb.message.answer("⏳ Please wait 20 seconds before sending your voice. Early/short audio may be ignored.")
    await state.set_state(ExamSG.waiting_voice)

# image for det_image
async def on_image(msg: Message, state: FSMContext):
    data = await state.get_data()
    if data.get("task") != "det_image":
        return
    prompt = data.get("prompt")
    await msg.answer(f"📝 Describe this image. Focus on key objects, relations and context.\n"
                     f"Hint: {prompt}\n\n⏳ 20 seconds to think…")
    await asyncio.sleep(20)
    await msg.answer("🎙 Speak now. You have up to 90 seconds.")
    await start_cooldown(state)
    await msg.answer("⏳ Please wait 20 seconds before sending your voice. Early/short audio may be ignored.")
    await state.set_state(ExamSG.waiting_voice)

# =================== Voice handlers ===================
async def exam_voice(msg: Message, state: FSMContext):
    data = await state.get_data()
    exam = data.get("exam")
    # If exam is not set, treat general practice as DET
    if exam is None:
        exam = "det"

    if await check_cooldown(msg, state):
        return
    data = await state.get_data()
    if not data.get("task") and not data.get("full_task"):
        return
    if not msg.voice:
        await msg.answer("This is not a voice message. Please send a voice message.")
        return

    speak_limit = int(data.get("speak", 90)) + 5
    if msg.voice.duration and msg.voice.duration > speak_limit:
        await msg.answer("⏱ Your message is too long for this task. Please try again.")
        return

    wait = await msg.answer("🔎 Transcribing and analyzing locally…")
    try:
        mp3 = await download_voice_to_mp3(msg.bot, msg.voice.file_id, Path("tmp_audio"))
        transcript = transcribe_local(mp3)

        # pronunciation analytics
        metrics = analyze_pronunciation(str(mp3), transcript)

        task = data.get("task") or data.get("full_task")
        exam = data.get("exam") or data.get("full_exam")

        det_sim = None
        if task == "det_read":
            expected = data.get("expected") or data.get("expected_text")
            if expected:
                det_sim = similarity(transcript, expected)

        # scores
        det_score_val = None
        toefl_score_val = None
        if exam == "det":
            det_score_val = det_score_from_metrics(metrics, transcript, det_sim)
        elif exam == "toefl":
            toefl_score_val = toefl_speaking_from_metrics(metrics, transcript)

        lines = [
            f"✅ Transcript:\n{transcript[:1500]}",
            "",
            "Pronunciation & delivery:",
            f"• WPM: {metrics.wpm:.1f}",
            f"• Pauses: {metrics.pauses_count} (avg {metrics.avg_pause_ms:.0f} ms)",
            f"• Silence ratio: {metrics.silence_ratio:.2f}",
            f"• Fillers: {metrics.fillers}",
            f"• Clarity: {metrics.clarity_score:.2f}",
        ]
        if det_sim is not None:
            lines.append(f"• Read-aloud similarity: {det_sim:.2f} (0–1)")
        if det_score_val is not None:
            lines.append(f"• DET (heuristic): {det_score_val}/160")
        if toefl_score_val is not None:
            lines.append(f"• TOEFL Speaking (heuristic): {toefl_score_val}/30")
        lines.append("Tip: keep a steady pace (~120 wpm), reduce long silences, add linking phrases.")

        await wait.edit_text("\n".join(lines))

        # update adaptive memory
        rec = USER_STATS.setdefault(msg.from_user.id, {"answers": 0, "last_topic": "general"})
        rec["answers"] += 1
        if det_score_val is not None:
            rec.setdefault("recent_det", []).append(det_score_val)
            rec["recent_det"] = rec["recent_det"][-8:]
        if toefl_score_val is not None:
            rec.setdefault("recent_toefl", []).append(toefl_score_val)
            rec["recent_toefl"] = rec["recent_toefl"][-8:]

        # log attempt
        extra_payload = {}
        if det_score_val is not None: extra_payload["det_est"] = det_score_val
        if toefl_score_val is not None: extra_payload["toefl_est"] = toefl_score_val
        if det_sim is not None: extra_payload["read_sim"] = float(f"{det_sim:.3f}")
        save_attempt(
            user_id=msg.from_user.id,
            mode="exam" if data.get("exam") or data.get("full_exam") else "practice",
            task=task or "unknown",
            prompt=data.get("prompt") or data.get("reading") or data.get("question"),
            transcript=transcript,
            metrics=metrics,
            extra=extra_payload or None
        )

        # full-exam chaining
        sess = SESSIONS.get(msg.from_user.id)
        if sess:
            sess.results.append(TaskResult(
                task=task or "unknown",
                transcript=transcript,
                det_score=det_score_val,
                toefl_score=toefl_score_val,
                metrics=metrics,
            ))
            await state.clear()
            await run_next_full_task(msg, state, sess)
            return

    except Exception:
        await wait.edit_text("❌ Transcription failed. Please try again.")
    finally:
        await state.clear()
        await msg.answer("Choose /exam to try another task or tap “🧪 Choose exam”.")

# =================== Practice mode ===================
async def start_practice(msg: Message, state: FSMContext):
    data = await state.get_data()
    topic = data.get("topic")
    question, real_topic = get_general_question(topic)
    await state.update_data(current_topic=real_topic, current_question=question)
    await msg.answer(f"📝 Question ({real_topic}): {question}")
    await asyncio.sleep(3)
    await msg.answer("⏳ Think about your answer. 20 seconds remaining…")
    await asyncio.sleep(20)
    await msg.answer("🎙 Send a voice message (up to 90 seconds).")
    await start_cooldown(state)
    await msg.answer("⏳ Please wait 20 seconds before sending your voice. Early/short audio may be ignored.")
    await state.set_state(PracticeSG.waiting_voice)

async def general_voice(msg: Message, state: FSMContext):
    if await check_cooldown(msg, state): return
    if not msg.voice:
        await msg.answer("This is not a voice message. Please send a voice message."); return
    if msg.voice.duration and msg.voice.duration > 95:
        await msg.answer("⏱ Your message is too long. Try again (≤ 90 seconds)."); return

    wait = await msg.answer("🔎 Transcribing and analyzing locally…")
    try:
        mp3 = await download_voice_to_mp3(msg.bot, msg.voice.file_id, Path("tmp_audio"))
        transcript = transcribe_local(mp3)
        metrics = analyze_pronunciation(str(mp3), transcript)

        await wait.edit_text(
            "✅ Transcript:\n"
            f"{transcript[:1500]}\n\n"
            "Pronunciation & delivery:\n"
            f"• WPM: {metrics.wpm:.1f}\n"
            f"• Pauses: {metrics.pauses_count} (avg {metrics.avg_pause_ms:.0f} ms)\n"
            f"• Silence ratio: {metrics.silence_ratio:.2f}\n"
            f"• Fillers: {metrics.fillers}\n"
            f"• Clarity: {metrics.clarity_score:.2f}\n"
            "Tip: add linking phrases (however, moreover) and keep ~120 wpm."
        )

        sd = await state.get_data()
        save_attempt(
            user_id=msg.from_user.id, mode="practice", task="general",
            prompt=sd.get("current_question"), transcript=transcript, metrics=metrics
        )
    except Exception:
        await wait.edit_text("❌ Transcription failed. Please try again.")
    finally:
        await state.clear()
        await msg.answer("Want another one? Tap “🎙 Start practice” or use /practice.")

# =================== Routes ===================
def setup_routes(dp: Dispatcher):
    dp.message.register(cmd_start,   CommandStart())
    dp.message.register(cmd_help,    Command("help"))
    dp.message.register(cmd_profile, Command("profile"))
    dp.message.register(cmd_topics,  Command("topics"))
    dp.message.register(cmd_exam,    Command("exam"))

    dp.message.register(cmd_exam,      F.text.in_({"🧪 Choose exam", "🧪 Экзамены"}))
    dp.message.register(start_practice, F.text == "🎙 Start practice")
    dp.message.register(cmd_topics,     F.text == "🧩 Topics")
    dp.message.register(cmd_profile,    F.text == "📈 Profile")
    dp.message.register(cmd_help,       F.text == "❓ Help")

    dp.callback_query.register(on_exam,        F.data.startswith("exam:"))
    dp.callback_query.register(on_examfull,    F.data.startswith("examfull:"))
    dp.callback_query.register(on_toefl_t1,    F.data == "task:toefl_t1")
    dp.callback_query.register(on_toefl_t2,    F.data == "task:toefl_t2")
    dp.callback_query.register(on_det_image,   F.data == "task:det_image")
    dp.callback_query.register(on_det_question,F.data == "task:det_question")
    dp.callback_query.register(on_det_read,    F.data == "task:det_read")
    dp.callback_query.register(on_det_listen,  F.data == "task:det_listen")
    dp.callback_query.register(on_det_interview,F.data == "task:det_interview")

    dp.message.register(on_image,      ExamSG.waiting_image, F.photo)
    dp.message.register(exam_voice,    ExamSG.waiting_voice)
    dp.message.register(start_practice, Command("practice"))
    dp.message.register(general_voice, PracticeSG.waiting_voice)

# =================== Entrypoint ===================
async def main():
    bot = Bot(token=BOT_TOKEN)
    me = await bot.get_me()
    print(f"[START] {APP_VERSION} | bot @{me.username}")
    dp = Dispatcher()
    setup_routes(dp)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
