"""Adapter לתמלול הקלטות. קובץ קול נכנס, טקסט יוצא.

התמלול רץ על השרת שלנו (Whisper שאומן לעברית על ידי ivrit.ai), ולכן ההקלטה לא נשלחת לאף ספק.
"""
import hashlib
import json
from pathlib import Path
from typing import Protocol

from .config import ROOT, Settings
from .schema import Failed, Rejected

RECORDING = ROOT / "data" / "transcripts.json"


class Transcriber(Protocol):
    name: str

    def transcribe(self, path: Path) -> str:
        """מחזיר טקסט. זורק RateLimited / Rejected / Failed."""


class RecordedTranscriber:
    """משחזר תמלולים אמיתיים של הקלטות הדוגמה, כדי להריץ את ההדגמה בלי להוריד מודל של 1.6GB."""

    name = "recorded"

    def __init__(self, source: Path = RECORDING):
        self.known = json.loads(source.read_text(encoding="utf-8")) if source.exists() else {}

    def transcribe(self, path: Path) -> str:
        try:
            key = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError as e:
            raise Failed("קובץ ההקלטה לא נמצא") from e
        if key not in self.known:
            raise Rejected("אין תמלול מוקלט להקלטה הזו")
        return self.known[key]["text"]


class WhisperTranscriber:
    name = "whisper"

    def __init__(self, model: str, loader=None):
        self.model, self._loader, self._loaded = model, loader, None

    def _load(self):
        if self._loader:
            return self._loader(self.model)
        from faster_whisper import WhisperModel  # requirements-voice.txt

        return WhisperModel(self.model, device="cpu", compute_type="int8")

    def transcribe(self, path: Path) -> str:
        try:
            self._loaded = self._loaded or self._load()
            segments, _ = self._loaded.transcribe(str(path), language="he", vad_filter=True)
            text = " ".join(s.text.strip() for s in segments).strip()  # התמלול עצמו קורה כאן, תוך כדי המעבר
        except Exception as e:  # ספרייה חיצונית: כל תקלה שלה היא Failed, וההודעה עוברת להקלדה ידנית
            raise Failed("התמלול נכשל") from e
        if not text:
            raise Rejected("לא נשמע דיבור בהקלטה")
        return text


def get_transcriber(settings: Settings) -> Transcriber:
    if settings.transcriber == "whisper":
        return WhisperTranscriber(settings.whisper_model)
    if settings.transcriber == "recorded":
        return RecordedTranscriber()
    raise ValueError(f"TRANSCRIBER לא מוכר: {settings.transcriber}")


def media_path(settings: Settings, name: str) -> Path:
    """שם הקובץ נקבע תמיד אצלנו. הקלטות הדוגמה בתוך הריפו, וכל השאר בתיקיית המדיה."""
    name = Path(name).name
    sample = ROOT / "data" / "audio" / name
    return sample if sample.exists() else Path(settings.media) / name
