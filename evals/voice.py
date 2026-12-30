"""מתמלל את ההקלטות האמיתיות, מודד שגיאות וזמן, ומעביר את התמלול למודל עד הטיוטה.

python -m evals.voice                        (צריך requirements-voice.txt)
python -m evals.voice --extractor claude     (גם פענוח, צריך ANTHROPIC_API_KEY)
"""
import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path

import yaml

from app import db
from app.config import ROOT, Settings, load_env_file
from app.extractors import get_extractor
from app.schema import AdapterError
from app.transcribe import RECORDING, WhisperTranscriber
from evals.run import run_once

HERE = Path(__file__).resolve().parent


def words(text: str) -> list[str]:
    return re.sub(r"[^\w\s]", " ", re.sub(r"['\"׳״]", "", text)).split()


def word_errors(said: str, heard: str) -> tuple[int, int]:
    """מרחק עריכה במילים, וכמה מילים נאמרו. ספרה ומילה (5 / חמש) נספרות כשגיאה, כדי לא לייפות את הציון."""
    a, b = words(said), words(heard)
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (x != y))
    return row[-1], len(a)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--extractor", choices=["offline", "claude"])
    ap.add_argument("--out", type=Path, help="לשמור את תשובות המודל לקובץ jsonl")
    args = ap.parse_args()
    load_env_file()
    settings = Settings(extractor=args.extractor or "offline")
    items = yaml.safe_load((HERE / "voice.yaml").read_text(encoding="utf-8")) or []
    if not items:
        print("אין הקלטות ב-evals/voice.yaml.")
        return 2
    whisper = WhisperTranscriber(settings.whisper_model)
    whisper._loaded = whisper._load()  # הטעינה לא נספרת בזמן התמלול
    transcripts, cases, wrong, total = {}, [], 0, 0
    for item in items:
        path = ROOT / "data" / "audio" / item["file"]
        started = time.monotonic()
        heard = whisper.transcribe(path)
        seconds = round(time.monotonic() - started, 1)
        w, n = word_errors(item["said"], heard)
        wrong, total = wrong + w, total + n
        print(f"{item['file']}: {w} שגיאות מתוך {n} מילים, {seconds} שניות\n  נאמר:  {item['said']}\n  נשמע: {heard}")
        transcripts[hashlib.sha256(path.read_bytes()).hexdigest()] = {"file": item["file"], "model": settings.whisper_model, "text": heard}
        cases.append(dict(id=item["file"], tag="הקלטה אמיתית", input=heard, customer=item["customer"], expect=item["expect"]))
    print(f"word_error_rate: {round(100 * wrong / total, 1)}")
    RECORDING.write_text(json.dumps(transcripts, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    if args.extractor:
        conn = db.connect(":memory:")
        db.init(conn)
        rows = []
        results, _, cost = run_once(cases, get_extractor(settings), conn, db.load_catalog(conn), {},
                                    lambda text, x, u: rows.append({"run": 1, "text": text, "x": x.model_dump(), "u": u.model_dump()}))
        if args.out:
            args.out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        print(f"drafts_right: {sum(r['passed'] for r in results)} מתוך {len(results)}\nsilent_errors: {sum(r['silent'] for r in results)}\ncost_usd: {round(cost, 4)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
