"""הודעה שמורה -> טיוטה לאישור. ה-webhook רק שומר, וכאן נעשית העבודה."""
import datetime as dt
import json
import logging
import time
from pathlib import Path
from zoneinfo import ZoneInfo

from . import db
from .config import Settings
from .rules import build_lines
from .schema import AdapterError, RateLimited, Usage
from .transcribe import media_path

log = logging.getLogger("zmiron")
ATTEMPTS = 3
KEEP_DAYS = 90  # R-13
DELETED = "נמחק אחרי 90 יום"


def now(settings: Settings) -> dt.datetime:
    return dt.datetime.now(ZoneInfo(settings.timezone)).replace(microsecond=0)


def spent_today(conn, settings: Settings) -> float:
    day = now(settings).date().isoformat()
    return conn.execute("SELECT COALESCE(SUM(cost_usd),0) FROM runs WHERE day=?", (day,)).fetchone()[0]


def save_message(conn, m: dict) -> bool:
    """R-03: אותה הודעה פעמיים נשמרת פעם אחת."""
    cur = conn.execute("INSERT OR IGNORE INTO messages(message_id, phone, type, text, media, sent_at) VALUES(?,?,?,?,?,?)",
                       (m["message_id"], m["phone"], m["type"], m["text"], m.get("media"), m["sent_at"]))
    return cur.rowcount == 1


def forget_old(conn, settings: Settings) -> int:
    """R-13: אחרי 90 יום נמחק מה שהלקוח כתב או אמר. ההזמנה שאושרה והיומן נשארים, וכך גם הודעה שעוד מחכה לטיפול."""
    oldest = (now(settings).date() - dt.timedelta(days=KEEP_DAYS)).isoformat()
    rows = conn.execute("SELECT m.message_id, m.media, d.id, d.lines FROM messages m JOIN drafts d USING(message_id)"
                        " WHERE m.sent_at < ? AND m.text <> ? AND d.status IN ('approved', 'closed')", (oldest, DELETED)).fetchall()
    for r in rows:
        if r["media"]:
            (Path(settings.media) / Path(r["media"]).name).unlink(missing_ok=True)
        lines = [{**line, "raw": "", "why": ""} for line in json.loads(r["lines"])]  # גם הציטוטים מתוך ההודעה
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("UPDATE messages SET text=?, media=NULL WHERE message_id=?", (DELETED, r["message_id"]))
        conn.execute("UPDATE drafts SET extraction=NULL, note='', lines=? WHERE id=?", (json.dumps(lines, ensure_ascii=False), r["id"]))
        conn.execute("COMMIT")
    return len(rows)


class Pipeline:
    def __init__(self, conn, settings: Settings, extractor, transcriber, sleep=time.sleep):
        self.conn, self.settings, self.extractor = conn, settings, extractor
        self.transcriber, self.sleep = transcriber, sleep
        self.catalog = db.load_catalog(conn)

    def process_pending(self) -> int:
        rows = self.conn.execute("SELECT * FROM messages WHERE state='received' ORDER BY sent_at").fetchall()
        for row in rows:
            try:
                self.process(dict(row))
            except Exception:  # הודעה אחת שנכשלה לא עוצרת את התור, והיא לא נעלמת
                log.exception("processing failed: %s", row["message_id"])
                self._save_draft(row["message_id"], self._customer(row["phone"]), "order", [], "", "תקלה בעיבוד. להקליד ידנית.")
        return len(rows)

    def _customer(self, phone: str) -> str | None:
        row = self.conn.execute("SELECT customer_id FROM customers WHERE phone=?", (phone,)).fetchone()
        return row["customer_id"] if row else None

    def process(self, message: dict) -> None:
        customer_id = self._customer(message["phone"])
        history = db.load_history(self.conn, customer_id)
        if spent_today(self.conn, self.settings) >= float(self.settings.daily_cap_usd):  # R-09
            self._save_draft(message["message_id"], customer_id, "order", [], "", "תקרת ההוצאה היומית מוצתה. להקליד ידנית.")
            return
        voice = message["type"] == "audio" and message["media"]
        if message["type"] not in ("text", "audio") or not (voice or message["text"].strip()):
            self._save_draft(message["message_id"], customer_id, "other", [], "", "התקבלה הודעה בלי טקסט (תמונה או קובץ). לפתוח ב-WhatsApp ולהקליד ידנית.")
            return
        try:
            text = self._transcribe(message) if voice else message["text"]
            x = self._extract(message["message_id"], text, history)
        except AdapterError as e:
            self._save_draft(message["message_id"], customer_id, "order", [], "", f"{e}. להקליד ידנית.")
            return
        self._save_draft(message["message_id"], customer_id, x.intent, build_lines(x, self.catalog, history), x.note, None, x)

    def _transcribe(self, message: dict) -> str:
        """התמלול נשמר לפני הפענוח, כדי שהמוקדנית תראה אותו גם אם המודל נכשל אחריו."""
        text = self.transcriber.transcribe(media_path(self.settings, message["media"]))[:4000]
        self.conn.execute("UPDATE messages SET text=? WHERE message_id=?", (text, message["message_id"]))
        return text

    def _extract(self, message_id: str, text: str, history):
        for attempt in range(1, ATTEMPTS + 1):
            started = time.monotonic()
            try:
                x, usage = self.extractor.extract(text, self.catalog, history)
                self._log_run(message_id, "ok", usage, started)
                return x
            except AdapterError as e:
                self._log_run(message_id, type(e).__name__, Usage(), started)
                if attempt == ATTEMPTS or not isinstance(e, RateLimited):
                    raise
                self.sleep(2**attempt)

    def _log_run(self, message_id, status, usage: Usage, started) -> None:
        at = now(self.settings)
        self.conn.execute(
            "INSERT INTO runs(message_id, at, day, extractor, status, tokens_in, tokens_cached, tokens_out, cost_usd, ms)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (message_id, at.isoformat(), at.date().isoformat(), self.extractor.name, status, usage.tokens_in,
             usage.tokens_cached, usage.tokens_out, usage.cost_usd, int((time.monotonic() - started) * 1000)))

    def _save_draft(self, message_id, customer_id, intent, lines, note, error, extraction=None) -> None:
        self.conn.execute("BEGIN IMMEDIATE")
        self.conn.execute(
            "INSERT OR IGNORE INTO drafts(message_id, customer_id, intent, status, note, lines, error, extraction, created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (message_id, customer_id, intent, "manual" if error else "waiting", note,
             json.dumps(lines, ensure_ascii=False), error,
             extraction.model_dump_json() if extraction else None, now(self.settings).isoformat()))
        self.conn.execute("UPDATE messages SET state='done' WHERE message_id=?", (message_id,))
        self.conn.execute("COMMIT")
