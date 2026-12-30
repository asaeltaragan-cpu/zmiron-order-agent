"""מריץ את מודל התמלול האמיתי על קובץ אחד ומודד שרת: זיכרון, זמן טעינה וזמן תמלול.

python -m evals.voice_smoke file.wav
קול מסונתז בודק שהמודל עובד וכמה הוא צורך. הוא לא אומר כלום על דיוק: את זה מודד evals/voice.py.
"""
import resource
import sys
import time
import wave
from pathlib import Path

from app.config import Settings
from app.transcribe import WhisperTranscriber


def main() -> int:
    path = Path(sys.argv[1])
    with wave.open(str(path)) as w:
        length = w.getnframes() / w.getframerate()
    whisper = WhisperTranscriber(Settings().whisper_model)
    t = time.monotonic()
    whisper._loaded = whisper._load()
    loaded = time.monotonic()
    text = whisper.transcribe(path)
    done = time.monotonic()
    print(f"heard: {text}\naudio_seconds: {length:.1f}\nload_seconds: {loaded - t:.1f}\ntranscribe_seconds: {done - loaded:.1f}")
    print(f"peak_memory_gb: {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024 / 1024:.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
