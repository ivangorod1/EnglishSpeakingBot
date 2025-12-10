# analytics.py
from __future__ import annotations
from dataclasses import dataclass
from typing import Dict
import re
from pydub import AudioSegment, silence

_FILLERS = re.compile(r"\b(um|uh|erm|like|you know|kind of|sort of|basically|actually)\b", re.I)
_SENT_END = re.compile(r"[.!?]+")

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
    clarity_score: float  # 0..1 heuristic

def analyze_pronunciation(mp3_path: str, transcript: str) -> PronunciationMetrics:
    audio = AudioSegment.from_file(mp3_path)
    duration_sec = max(0.001, len(audio) / 1000.0)

    # pauses with VAD-like heuristic
    sil_ranges = silence.detect_silence(audio, min_silence_len=350, silence_thresh=audio.dBFS - 16)
    pauses_count = len(sil_ranges)
    avg_pause_ms = (sum((b - a) for a, b in sil_ranges) / pauses_count) if pauses_count else 0.0
    silence_total = sum((b - a) for a, b in sil_ranges)
    silence_ratio = min(1.0, max(0.0, silence_total / len(audio)))  # 0..1

    # transcript stats
    words = len(transcript.split())
    wpm = 60.0 * words / duration_sec
    fillers = len(_FILLERS.findall(transcript))
    sentences = max(1, len(_SENT_END.findall(transcript)))
    avg_sent_len = words / sentences

    # simple clarity: fewer long pauses + fewer fillers + reasonable pace
    pace_ok = min(1.0, wpm / 140.0) if wpm > 0 else 0.0  # 140 wpm ~ native conversational ceiling
    pause_ok = 1.0 - min(0.9, silence_ratio)            # меньше тишины — лучше
    filler_ok = max(0.0, 1.0 - min(0.6, fillers / 6.0))
    clarity_score = max(0.0, min(1.0, 0.45 * pace_ok + 0.35 * pause_ok + 0.20 * filler_ok))

    return PronunciationMetrics(
        duration_sec=duration_sec,
        words=words,
        wpm=wpm,
        pauses_count=pauses_count,
        avg_pause_ms=avg_pause_ms,
        silence_ratio=silence_ratio,
        fillers=fillers,
        sentences=sentences,
        avg_sent_len=avg_sent_len,
        clarity_score=clarity_score,
    )

# ---- Heuristic scoring to DET 0..160 and TOEFL 0..30 ----

def det_score_0_160(metrics: PronunciationMetrics, transcript: str) -> int:
    # components (0..1)
    fluency = min(1.0, metrics.wpm / 120.0) * (1.0 - min(0.7, metrics.silence_ratio))
    vocabulary = min(1.0, len(set(w.lower() for w in transcript.split())) / max(1, metrics.words))
    grammar_proxy = min(1.0, metrics.sentences / max(1, metrics.words / 12.0))  # больше осмысленных предложений
    pronunciation = metrics.clarity_score

    composite = 0.30 * fluency + 0.25 * vocabulary + 0.25 * grammar_proxy + 0.20 * pronunciation
    return int(round(160 * composite))

def toefl_speaking_0_30(metrics: PronunciationMetrics, transcript: str) -> int:
    delivery = metrics.clarity_score
    language_use = min(1.0, len(set(w.lower() for w in transcript.split())) / max(1, metrics.words))
    topic_development = min(1.0, metrics.words / 120.0)  # чем содержательнее/длиннее, тем выше (эвристика)
    composite = 0.4 * delivery + 0.3 * language_use + 0.3 * topic_development
    return int(round(30 * composite))
