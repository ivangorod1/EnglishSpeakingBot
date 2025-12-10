# exam_full.py
from __future__ import annotations
from dataclasses import dataclass, field
from typing import List, Dict, Any
from pathlib import Path
from datetime import datetime

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.lib import colors

from analytics import det_score_0_160, toefl_speaking_0_30, PronunciationMetrics

@dataclass
class TaskResult:
    task: str
    transcript: str
    det_score: int | None = None
    toefl_score: int | None = None
    metrics: PronunciationMetrics | None = None

@dataclass
class FullExamSession:
    user_id: int
    exam: str  # "det" or "toefl"
    queue: List[str] = field(default_factory=list)
    results: List[TaskResult] = field(default_factory=list)
    started_at: datetime = field(default_factory=datetime.utcnow)

    def next_task(self) -> str | None:
        return self.queue.pop(0) if self.queue else None

SESSIONS: Dict[int, FullExamSession] = {}

def build_exam_queue(exam: str) -> List[str]:
    if exam == "det":
        # image skipped (needs photo) в полном режиме
        return ["det_question", "det_read", "det_listen", "det_interview"]
    else:
        return ["toefl_t1", "toefl_t2"]

def ensure_dirs():
    Path("results").mkdir(exist_ok=True)

def make_pdf_report(sess: FullExamSession) -> Path:
    ensure_dirs()
    fname = f"results/{sess.exam}_report_{sess.user_id}_{sess.started_at.strftime('%Y%m%d_%H%M%S')}.pdf"
    p = canvas.Canvas(fname, pagesize=A4)
    w, h = A4

    # header
    p.setFont("Helvetica-Bold", 16)
    p.drawString(40, h-50, f"{sess.exam.upper()} Speaking — Full Test Report")
    p.setFont("Helvetica", 10)
    p.drawString(40, h-66, f"User: {sess.user_id}   Started: {sess.started_at.isoformat()}   Tasks: {len(sess.results)}")

    y = h-100
    bar_w = 300.0

    for i, r in enumerate(sess.results, 1):
        p.setFont("Helvetica-Bold", 12)
        p.drawString(40, y, f"{i}. {r.task}")

        # show scores
        p.setFont("Helvetica", 10)
        if r.det_score is not None:
            p.drawString(40, y-15, f"DET score: {r.det_score} / 160")
            draw_bar(p, x=140, y=y-20, width=bar_w, value=r.det_score/160.0, color=colors.darkblue)
        if r.toefl_score is not None:
            p.drawString(40, y-35, f"TOEFL score: {r.toefl_score} / 30")
            draw_bar(p, x=140, y=y-40, width=bar_w, value=r.toefl_score/30.0, color=colors.darkgreen)

        if r.metrics:
            m = r.metrics
            y -= 60
            p.setFont("Helvetica", 9)
            p.drawString(40, y, f"WPM: {m.wpm:.1f} | pauses: {m.pauses_count} | silence: {m.silence_ratio:.2f} | fillers: {m.fillers} | clarity: {m.clarity_score:.2f}")
        else:
            y -= 50

        # transcript slice
        snippet = (r.transcript[:220] + "…") if len(r.transcript) > 220 else r.transcript
        p.setFont("Helvetica-Oblique", 9)
        p.drawString(40, y-14, f"Transcript: {snippet}")
        y -= 38
        if y < 120:
            p.showPage()
            y = h-80

    p.showPage()
    p.save()
    return Path(fname)

def draw_bar(p: canvas.Canvas, x: float, y: float, width: float, value: float, color=colors.darkblue):
    value = max(0.0, min(1.0, value))
    p.setStrokeColor(colors.black)
    p.rect(x, y, width, 10, stroke=1, fill=0)
    p.setFillColor(color)
    p.rect(x, y, width*value, 10, stroke=0, fill=1)
