"""שירות אחד: webhook, תור עבודה, API למוקדנית והמסך עצמו."""
import datetime as dt
import hashlib
import hmac
import json
import logging
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field

from . import churn, db, rules
from .config import ROOT, Settings, load_env_file
from .extractors import get_extractor
from .pipeline import Pipeline, forget_old, now, save_message, spent_today
from .priority import FakePriority
from .schema import AdapterError, Extraction, Strict
from .transcribe import get_transcriber, media_path

log = logging.getLogger("zmiron")
COOKIE, SESSION_HOURS = "session", 12
MAX_BODY = 256 * 1024
MAX_AUDIO = 5 * 1024 * 1024
AUDIO_TYPES = {"audio/ogg": ".ogg", "audio/mpeg": ".mp3", "audio/mp4": ".m4a", "audio/x-m4a": ".m4a", "audio/aac": ".aac",
               "audio/wav": ".wav", "audio/x-wav": ".wav", "audio/webm": ".webm"}
LOGIN_TRIES, LOGIN_WINDOW = 8, 300
DEMO_IDLE = 30 * 60
HEADERS = {
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Strict-Transport-Security": "max-age=31536000", "Cache-Control": "no-store",
}


class Login(Strict):
    name: str = Field(min_length=2, max_length=40)
    password: str = Field(default="", max_length=200)


class LineIn(Strict):
    id: Optional[int] = None
    sku: Optional[str] = Field(default=None, max_length=20)
    qty: Optional[int] = Field(default=None, ge=1, le=9999)
    confirmed: bool = False


class DraftIn(Strict):
    version: int
    lines: list[LineIn] = Field(max_length=200)


class CustomerIn(Strict):
    version: int
    customer_id: str = Field(max_length=20)


class VersionIn(Strict):
    version: int


def sign(secret: str, text: str) -> str:
    return hmac.new(secret.encode(), text.encode(), hashlib.sha256).hexdigest()


def parse_webhook(body: dict, tz: ZoneInfo) -> list[dict]:
    """מבנה ה-webhook של WhatsApp Cloud API. הודעות שאינן טקסט או הקלטה נשמרות כדי שמוקדנית תראה אותן."""
    out = []
    for entry in body.get("entry", []):
        for change in entry.get("changes", []):
            for m in change.get("value", {}).get("messages", []):
                kind = m["type"]
                text = m["text"]["body"] if kind == "text" else m.get("audio", {}).get("demo_transcript", "")
                out.append(dict(message_id=str(m["id"]), phone=str(m["from"]), type=kind, text=text[:4000],
                                sent_at=dt.datetime.fromtimestamp(int(m["timestamp"]), tz).strftime("%Y-%m-%dT%H:%M")))
    return out


def create_app(settings: Settings | None = None, extractor=None, priority=None, start_worker: bool = True) -> FastAPI:
    load_env_file()
    settings = settings or Settings()
    if settings.problems():
        raise RuntimeError("הגדרות חסרות ב-.env: " + ", ".join(settings.problems()))
    extractor = extractor or get_extractor(settings)
    priority = priority or FakePriority(settings.outbox)
    transcriber = get_transcriber(settings)
    boot = db.connect(settings.db_path)
    db.init(boot)
    boot.execute("UPDATE drafts SET status='waiting' WHERE status='sending'")  # נפילה באמצע שליחה: בטוח לנסות שוב
    catalog = db.load_catalog(boot)
    boot.close()
    wake, stop = threading.Event(), threading.Event()
    beat = {"at": time.monotonic()}
    tries: dict[str, list[float]] = {}
    is_demo = settings.app_env == "demo"
    demo_seen = {"at": None}

    def work() -> None:
        conn = db.connect(settings.db_path)
        pipeline = Pipeline(conn, settings, extractor, transcriber)
        cleaned = None
        while not stop.is_set():
            beat["at"] = time.monotonic()
            try:
                pipeline.process_pending()
                if cleaned != now(settings).date():  # פעם ביום, ובכל הפעלה
                    log.info("deleted the content of %s old messages", forget_old(conn, settings))
                    cleaned = now(settings).date()
            except Exception:
                log.exception("worker loop failed")
            wake.wait(2)
            wake.clear()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        thread = threading.Thread(target=work, daemon=True)
        if start_worker:
            thread.start()
        yield
        stop.set()
        wake.set()
        if start_worker:
            thread.join(5)

    app = FastAPI(title="Zmiron order agent", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if int(request.headers.get("content-length") or 0) > (MAX_AUDIO if request.url.path == "/api/demo/audio" else MAX_BODY):
            return JSONResponse({"detail": "הבקשה גדולה מדי"}, 413)
        response = await call_next(request)
        response.headers.update(HEADERS)
        return response

    @app.exception_handler(Exception)
    async def oops(_: Request, exc: Exception):
        log.error("unhandled", exc_info=exc)
        return JSONResponse({"detail": "משהו השתבש אצלנו. נסו שוב בעוד רגע."}, 500)

    def conn():
        c = db.connect(settings.db_path)
        try:
            yield c
        finally:
            c.close()

    def user(request: Request) -> str:
        """Deny by default: כל נתיב תחת /api חוץ מהתחברות דורש את זה."""
        try:
            name_hex, expires, mark = request.cookies.get(COOKIE, "").split(".")
            if hmac.compare_digest(mark, sign(settings.app_secret, f"{name_hex}.{expires}")) and int(expires) > time.time():
                demo_seen["at"] = time.monotonic()
                return bytes.fromhex(name_hex).decode()
        except ValueError:
            pass
        raise HTTPException(401, "צריך להתחבר מחדש")

    def audit(c, who: str, action: str, draft_id: int | None = None, detail: str = "") -> None:
        c.execute("INSERT INTO audit(at, who, action, draft_id, detail) VALUES(?,?,?,?,?)",
                  (now(settings).isoformat(), who, action, draft_id, detail))

    def view(c, row) -> dict:
        d = dict(row)
        d.pop("extraction", None)
        d["lines"] = json.loads(d["lines"])
        for l in d["lines"]:
            p = catalog.get(l["sku"])
            l.update(name=p["name"], unit=p["unit"], price=p["price"]) if p else None
            l["alternatives"] = [{"sku": s, "name": catalog[s]["name"], "unit": catalog[s]["unit"]} for s in l["alternatives"]]
        d["blockers"] = rules.blockers(d["customer_id"], d["intent"], d["lines"])
        d["total"] = round(sum(l["price"] * l["qty"] for l in d["lines"] if l["sku"] and l["qty"]), 2)
        return d

    SELECT = ("SELECT d.*, m.text, m.type, m.media, m.phone, m.sent_at, c.name AS customer, c.city FROM drafts d"
              " JOIN messages m USING(message_id) LEFT JOIN customers c ON c.customer_id=d.customer_id")

    def get_draft(c, draft_id: int):
        row = c.execute(f"{SELECT} WHERE d.id=?", (draft_id,)).fetchone()
        if not row:
            raise HTTPException(404, "ההזמנה לא נמצאה")
        return row

    def change(c, draft_id: int, version: int, **fields) -> None:
        """עדכון רק אם אף אחת אחרת לא שינתה בינתיים."""
        sets = ", ".join(f"{k}=?" for k in fields)
        cur = c.execute(f"UPDATE drafts SET {sets}, version=version+1 WHERE id=? AND version=? AND status IN ('waiting','manual')",
                        (*fields.values(), draft_id, version))
        if cur.rowcount != 1:
            raise HTTPException(409, "ההזמנה השתנתה או נסגרה על ידי מישהי אחרת. פתחו אותה שוב.")

    @app.get("/health")
    def health(c=Depends(conn)):
        c.execute("SELECT 1 FROM products LIMIT 1").fetchone()
        alive = not start_worker or time.monotonic() - beat["at"] < 300
        return JSONResponse({"ok": alive, "worker": alive}, 200 if alive else 503)

    @app.post("/webhook")
    async def webhook(request: Request):
        raw = await request.body()
        if len(raw) > MAX_BODY:
            raise HTTPException(413)
        expected = "sha256=" + hmac.new(settings.whatsapp_app_secret.encode(), raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(request.headers.get("x-hub-signature-256", "").encode(), expected.encode()):
            raise HTTPException(401)
        try:
            messages = parse_webhook(json.loads(raw), ZoneInfo(settings.timezone))
        except (KeyError, TypeError, AttributeError, ValueError):
            raise HTTPException(400)
        c = db.connect(settings.db_path)
        try:
            saved = sum(save_message(c, m) for m in messages)
        finally:
            c.close()
        wake.set()
        return {"saved": saved}

    def feed(c, count: int) -> int:
        """מכניס את הודעות הדוגמה הבאות לתור ומחזיר כמה נשארו."""
        seen = {r[0] for r in c.execute("SELECT message_id FROM messages")}
        fresh = [m for m in json.loads((ROOT / "data/messages.json").read_text(encoding="utf-8")) if m["message_id"] not in seen]
        for m in fresh[:count]:
            save_message(c, m)
        wake.set()
        return max(0, len(fresh) - count)

    def reset_demo(c) -> None:
        for table in ("drafts", "messages", "audit", "runs"):
            c.execute(f"DELETE FROM {table}")
        for path in Path(settings.outbox).glob("SO-DEMO-*.json"):
            path.unlink()
        feed(c, 10)

    @app.get("/mode")
    def mode():
        return {"demo": is_demo}

    @app.post("/api/login")
    def login(body: Login, request: Request, response: Response, c=Depends(conn)):
        who, t = request.client.host if request.client else "?", time.time()
        recent = [x for x in tries.get(who, []) if t - x < LOGIN_WINDOW]
        if len(recent) >= LOGIN_TRIES:
            raise HTTPException(429, "יותר מדי ניסיונות. נסו שוב בעוד חמש דקות.")
        if not is_demo and not hmac.compare_digest(body.password.encode(), settings.app_password.encode()):
            tries[who] = [*recent, t]
            raise HTTPException(401, "הסיסמה לא נכונה")
        tries.pop(who, None)
        if is_demo and (demo_seen["at"] is None or time.monotonic() - demo_seen["at"] > DEMO_IDLE):
            reset_demo(c)
        demo_seen["at"] = time.monotonic()
        value = f"{body.name.strip().encode().hex()}.{int(t) + SESSION_HOURS * 3600}"
        response.set_cookie(COOKIE, f"{value}.{sign(settings.app_secret, value)}", max_age=SESSION_HOURS * 3600,
                            httponly=True, samesite="strict", secure=settings.app_env != "local")
        audit(c, body.name, "login")
        return {"name": body.name.strip()}

    @app.post("/api/logout")
    def logout(response: Response, _: str = Depends(user)):
        response.delete_cookie(COOKIE)
        return {}

    @app.get("/api/start")
    def start(name: str = Depends(user), c=Depends(conn)):
        return {"name": name, "demo": settings.sample_data, "upload": settings.app_env == "local", "reset": is_demo, "extractor": extractor.name,
                "transcriber": transcriber.name,
                "catalog": [{k: p[k] for k in ("sku", "name", "unit", "price", "aliases")} for p in catalog.values()],
                "customers": [dict(r) for r in c.execute("SELECT customer_id, name, city FROM customers ORDER BY name")]}

    @app.get("/api/drafts")
    def drafts(_: str = Depends(user), c=Depends(conn)):
        rows = c.execute(f"{SELECT} ORDER BY d.status IN ('waiting','manual') DESC, m.sent_at, d.id LIMIT 300")
        pending = c.execute("SELECT COUNT(*) FROM messages WHERE state='received'").fetchone()[0]
        return {"drafts": [view(c, r) for r in rows], "processing": pending}

    @app.get("/api/drafts/{draft_id}/audio")
    def audio(draft_id: int, _: str = Depends(user), c=Depends(conn)):
        """ההקלטה המקורית. המוקדנית משווה אותה לתמלול לפני שהיא מאשרת."""
        name = get_draft(c, draft_id)["media"]
        if not name or not media_path(settings, name).exists():
            raise HTTPException(404, "ההקלטה לא נמצאה")
        return FileResponse(media_path(settings, name))

    @app.get("/api/churn")
    def churn_report(_: str = Depends(user), c=Depends(conn)):
        """המסך של סמנכ"לית התפעול. סוכן מקבל רק את הדוח שלו, כהודעה (python -m app.churn)."""
        today = churn.report_day(c, now(settings).date(), settings.sample_data)
        return {"today": today.isoformat(), "agents": churn.report(c, today)}

    @app.get("/api/stats")
    def stats(_: str = Depends(user), c=Depends(conn)):
        by = dict(c.execute("SELECT status, COUNT(*) FROM drafts GROUP BY status").fetchall())
        return {"by_status": by, "spent_usd": round(spent_today(c, settings), 4), "cap_usd": float(settings.daily_cap_usd),
                "audit": [dict(r) for r in c.execute("SELECT * FROM audit ORDER BY id DESC LIMIT 50")]}

    @app.put("/api/drafts/{draft_id}")
    def edit(draft_id: int, body: DraftIn, who: str = Depends(user), c=Depends(conn)):
        row = get_draft(c, draft_id)
        lines = rules.edit_lines(json.loads(row["lines"]), [l.model_dump() for l in body.lines], catalog,
                                 db.load_history(c, row["customer_id"]))
        change(c, draft_id, body.version, lines=json.dumps(lines, ensure_ascii=False))
        audit(c, who, "edit", draft_id)
        return view(c, get_draft(c, draft_id))

    @app.put("/api/drafts/{draft_id}/customer")
    def set_customer(draft_id: int, body: CustomerIn, who: str = Depends(user), c=Depends(conn)):
        """R-06: אחרי בחירת לקוח השורות נבנות מחדש לפי ההיסטוריה שלו, בלי קריאה נוספת למודל."""
        row = get_draft(c, draft_id)
        if not c.execute("SELECT 1 FROM customers WHERE customer_id=?", (body.customer_id,)).fetchone():
            raise HTTPException(422, "הלקוח לא נמצא")
        lines = row["lines"]
        if row["extraction"]:
            x = Extraction.model_validate_json(row["extraction"])
            lines = json.dumps(rules.build_lines(x, catalog, db.load_history(c, body.customer_id)), ensure_ascii=False)
        change(c, draft_id, body.version, customer_id=body.customer_id, lines=lines)
        audit(c, who, "customer", draft_id, body.customer_id)
        return view(c, get_draft(c, draft_id))

    @app.post("/api/drafts/{draft_id}/approve")
    def approve(draft_id: int, body: VersionIn, who: str = Depends(user), c=Depends(conn)):
        row = get_draft(c, draft_id)
        if row["status"] == "approved":  # R-04
            return view(c, row)
        d = view(c, row)
        if d["blockers"]:  # R-02
            raise HTTPException(422, "עוד לא אפשר לאשר: " + ", ".join(d["blockers"]))
        change(c, draft_id, body.version, status="sending")
        try:
            number = priority.create_order(draft_id, row["customer_id"], d["lines"], row["note"])
        except AdapterError as e:
            c.execute("UPDATE drafts SET status='waiting' WHERE id=?", (draft_id,))
            audit(c, who, "send_failed", draft_id, type(e).__name__)
            raise HTTPException(502, "Priority לא קיבל את ההזמנה. היא נשארה כאן, אפשר לנסות שוב.")
        except Exception:
            c.execute("UPDATE drafts SET status='waiting' WHERE id=?", (draft_id,))
            raise
        c.execute("UPDATE drafts SET status='approved', approved_by=?, approved_at=?, priority_order=? WHERE id=?",
                  (who, now(settings).isoformat(), number, draft_id))
        audit(c, who, "approve", draft_id, number)
        return view(c, get_draft(c, draft_id))

    @app.post("/api/drafts/{draft_id}/close")
    def close(draft_id: int, body: VersionIn, who: str = Depends(user), c=Depends(conn)):
        """לא הזמנה חדשה: שאלה, ביטול או שינוי. עובר לטיפול ידני ולא נכתב ל-Priority."""
        get_draft(c, draft_id)
        change(c, draft_id, body.version, status="closed")
        audit(c, who, "close", draft_id)
        return view(c, get_draft(c, draft_id))

    @app.post("/api/demo/messages")
    def demo(count: int = 1, _: str = Depends(user), c=Depends(conn)):
        """רק עם נתוני דוגמה: מכניס את ההודעות הבאות לתור."""
        if not settings.sample_data:
            raise HTTPException(404)
        return {"left": feed(c, max(1, min(count, 40)))}

    @app.post("/api/demo/reset")
    def demo_reset(_: str = Depends(user), c=Depends(conn)):
        """רק בהדגמה הציבורית: מתחילים מחדש עם 10 הודעות."""
        if not is_demo:
            raise HTTPException(404)
        reset_demo(c)
        return {}

    @app.post("/api/demo/audio")
    async def demo_audio(request: Request, customer_id: str = "", _: str = Depends(user)):
        """רק בסביבה מקומית: הקלטה מהמחשב נכנסת לתור כאילו לקוח שלח אותה ב-WhatsApp."""
        if settings.app_env != "local":
            raise HTTPException(404)
        suffix = AUDIO_TYPES.get(request.headers.get("content-type", "").split(";")[0].strip())
        if not suffix:
            raise HTTPException(415, "אפשר להעלות רק קובץ קול.")
        raw = bytearray()
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > MAX_AUDIO:
                raise HTTPException(413, "ההקלטה גדולה מדי. עד 5MB.")
        if not raw:
            raise HTTPException(422, "הקובץ ריק.")
        c = db.connect(settings.db_path)
        try:
            row = c.execute("SELECT phone FROM customers WHERE customer_id=?", (customer_id,)).fetchone()
            name = uuid.uuid4().hex + suffix
            Path(settings.media).mkdir(parents=True, exist_ok=True)
            (Path(settings.media) / name).write_bytes(raw)
            save_message(c, dict(message_id=f"upload.{name}", phone=row["phone"] if row else "972550000999", type="audio", text="",
                                 media=name, sent_at=now(settings).strftime("%Y-%m-%dT%H:%M")))
        finally:
            c.close()
        wake.set()
        return {"saved": 1}

    @app.get("/")
    def home():
        return FileResponse(ROOT / "app/static/index.html")

    @app.get("/churn")
    def churn_page():
        return FileResponse(ROOT / "app/static/churn.html")

    app.mount("/static", StaticFiles(directory=ROOT / "app/static"), name="static")
    return app
