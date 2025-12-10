# adaptive.py
from __future__ import annotations
import random
from typing import List, Dict, Any

def infer_level_by_text_length(text: str) -> str:
    n = len(text.split())
    if n < 12: return "easy"
    if n < 28: return "medium"
    return "hard"

def choose_by_level(pool: List[str], target_level: str) -> str:
    # if pool elements are strings (no explicit level)
    scored = [(p, infer_level_by_text_length(p)) for p in pool]
    same = [p for p, lvl in scored if lvl == target_level]
    if same:
        return random.choice(same)
    # fallback: nearest by “distance”
    order = ["easy", "medium", "hard"]
    idx = order.index(target_level)
    for off in [1, 2]:
        for pick in [idx - off, idx + off]:
            if 0 <= pick < len(order):
                near = [p for p, lvl in scored if lvl == order[pick]]
                if near:
                    return random.choice(near)
    return random.choice(pool)

def next_level_from_recent(recent_scores: List[float], exam: str) -> str:
    """Return 'easy'/'medium'/'hard' for next prompt."""
    if not recent_scores:
        return "medium"
    avg = sum(recent_scores[-5:]) / min(5, len(recent_scores))
    # scale: DET (0..160), TOEFL (0..30)
    if exam == "det":
        if avg >= 115: return "hard"
        if avg >= 70:  return "medium"
        return "easy"
    else:
        if avg >= 22: return "hard"
        if avg >= 14: return "medium"
        return "easy"
