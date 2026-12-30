"""משחזר את התשובות האמיתיות של Claude ל-40 הודעות הדוגמה, כדי שאפשר יהיה לראות אותן בלי מפתח ובלי עלות.

הודעה שלא הוקלטה עוברת להקלדה ידנית. אין כאן ניחוש ואין מעבר שקט למנוע אחר.
"""
import json
from pathlib import Path

from ..config import ROOT
from ..schema import Extraction, Rejected, Usage

RECORDING = ROOT / "data" / "claude_outputs.jsonl"


class RecordedExtractor:
    name = "recorded"

    def __init__(self, path: Path = RECORDING):
        rows = (json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
        self.answers = {r["text"]: Extraction.model_validate(r["x"]) for r in rows}

    def extract(self, text: str, catalog: dict, history: list[dict[str, int]]) -> tuple[Extraction, Usage]:
        if text not in self.answers:
            raise Rejected("אין תשובה מוקלטת להודעה הזו")
        return self.answers[text], Usage()
