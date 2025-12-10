# test_whisper.py — local Whisper test (no OpenAI API)
import os
from pathlib import Path
from dotenv import load_dotenv
from pydub import AudioSegment
from faster_whisper import WhisperModel

load_dotenv()

# You can keep your file under Data/… (match your tree)
input_path = Path("Data/test_audio.ogg")   # if your file is elsewhere, adjust the path
if not input_path.exists() or input_path.stat().st_size < 1024:
    raise FileNotFoundError("Put a real audio file into Data/test_audio.ogg")

# Normalize and convert to mp3 for stability
ext = input_path.suffix.lstrip(".").lower()
mp3_path = input_path.with_suffix(".mp3")
audio = AudioSegment.from_file(input_path, format=ext if ext != "oga" else "ogg")
audio = audio.set_channels(1).set_frame_rate(44100)
audio.export(mp3_path, format="mp3")

# Local model (first run downloads ~150–500MB to cache)
model = WhisperModel("base.en", device="cpu", compute_type="int8")

segments, info = model.transcribe(str(mp3_path), language="en")  # force English, faster
text = " ".join(seg.text for seg in segments).strip()

print("🎧 Transcript (local):")
print(text if text else "[empty]")
