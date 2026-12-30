"""התראת נטישה: דוח שבועי לכל סוכן שטח. קוד בלבד, בלי מודל, ולכן שום נתון לא יוצא החוצה והעלות אפס.

python -m app.churn --out reports       כותב הודעה אחת לכל סוכן
"""
import argparse
import datetime as dt
import re
import sys
from pathlib import Path

from . import db
from .config import Settings, load_env_file

RECENT_DAYS, BEFORE_DAYS = 30, 60  # R-11: 30 הימים האחרונים מול 60 הימים שלפניהם
DROP = 0.25  # R-11: 40% פספס בנתוני הדוגמה לקוח שירד ב-29%, ואצל לקוחות יציבים התנודה הייתה עד 13%
MIN_ORDERS = 4  # פחות מזה בתקופה הקודמת: אין קצב רגיל להשוות אליו
REGULAR = 0.60  # R-12: מוצר קבוע = הופיע ב-60% מההזמנות בתקופה הקודמת
MISSED = 3  # R-12: ונעדר משלוש ההזמנות האחרונות
MAX_ROWS = 10  # דוח שאפשר לטפל בו בשבוע


def customer_signals(orders: list[dict], catalog: dict, today: dt.date) -> dict | None:
    """orders: {date, lines: {מק"ט: כמות}}, מהישנה לחדשה. None = אין מה לדווח."""
    recent_from = (today - dt.timedelta(days=RECENT_DAYS)).isoformat()
    before_from = (today - dt.timedelta(days=RECENT_DAYS + BEFORE_DAYS)).isoformat()
    before = [o for o in orders if before_from <= o["date"] < recent_from]
    recent = [o for o in orders if recent_from <= o["date"] < today.isoformat()]
    if len(before) < MIN_ORDERS:
        return None

    def value(some: list[dict]) -> float:
        return sum(catalog[s]["price"] * q for o in some for s, q in o["lines"].items())

    usual = value(before) * RECENT_DAYS / BEFORE_DAYS
    now = value(recent)
    drop = 1 - now / usual
    reasons, lost = [], 0.0
    if round(drop, 4) >= DROP:
        reasons.append(dict(rule="R-11", text=(f"לא הזמין כלום ב-{RECENT_DAYS} הימים האחרונים. קודם קנה בכ-{usual:,.0f} ₪ בחודש." if not recent else
                                               f"קנה ב-{now:,.0f} ₪ ב-{RECENT_DAYS} הימים האחרונים, במקום כ-{usual:,.0f} ₪. ירידה של {drop:.0%}.")))
        lost = usual - now
    stopped = []
    if recent:  # מי שהפסיק הכול כבר מופיע ב-R-11
        last = [o for o in before + recent][-MISSED:]
        for s in sorted({s for o in before for s in o["lines"]}):
            times = sum(s in o["lines"] for o in before)
            if times / len(before) >= REGULAR and not any(s in o["lines"] for o in last):
                when = max(o["date"] for o in before + recent if s in o["lines"])
                monthly = sum(o["lines"].get(s, 0) for o in before) * catalog[s]["price"] * RECENT_DAYS / BEFORE_DAYS
                stopped.append(dict(name=catalog[s]["name"], when=when, monthly=monthly))
                reasons.append(dict(rule="R-12", text=f"הפסיק להזמין {catalog[s]['name']}. פעם אחרונה: {short(when)}. "
                                                      f"קודם הופיע ב-{times} מתוך {len(before)} הזמנות."))
    if not reasons:
        return None
    return dict(reasons=reasons, lost=round(max(lost, sum(p["monthly"] for p in stopped))), opener=opener(stopped, bool(recent), lost > 0))


def short(iso: str) -> str:
    d = dt.date.fromisoformat(iso)
    return f"{d.day}.{d.month}"


def plain(name: str) -> str:
    """שם המוצר כמו שאומרים אותו, בלי גודל האריזה."""
    return re.split(r"\s\d", name)[0]


def opener(stopped: list[dict], active: bool, dropped: bool) -> str:
    """שאלה פתוחה, בלי האשמה ובלי הנחה. הסוכן משנה למילים שלו."""
    if not active:
        return "היי, לא שמענו מכם החודש ורציתי לשאול מה שלומכם. קרה משהו אצלנו שכדאי שאדע?"
    if stopped and not dropped:
        p = max(stopped, key=lambda p: p["monthly"])
        return f"היי, שמתי לב שמאז {short(p['when'])} לא לקחתם {plain(p['name'])}. היה משהו לא בסדר איתו, או שיצא מהתפריט?"
    return "היי, ראיתי שהחודש הזמנתם פחות מהרגיל. זה עומס אצלכם, או משהו שאנחנו צריכים לתקן?"


def report(conn, today: dt.date, agent: str | None = None) -> list[dict]:
    """דוח לכל סוכן: רק הלקוחות שלו, הסכום הגבוה ביותר קודם."""
    catalog = db.load_catalog(conn)
    out: dict[str, list[dict]] = {}
    for c in conn.execute("SELECT customer_id, name, city, agent FROM customers ORDER BY agent, customer_id").fetchall():
        if agent and c["agent"] != agent:
            continue
        rows = out.setdefault(c["agent"], [])
        orders: dict[str, dict] = {}
        for r in conn.execute("SELECT order_id, date, sku, qty FROM orders WHERE customer_id=? ORDER BY date, order_id", (c["customer_id"],)):
            orders.setdefault(r["order_id"], dict(date=r["date"], lines={}))["lines"][r["sku"]] = r["qty"]
        found = customer_signals(list(orders.values()), catalog, today)
        if found:
            rows.append(dict(customer_id=c["customer_id"], name=c["name"], city=c["city"], **found))
    return [dict(agent=a, customers=sorted(rows, key=lambda r: -r["lost"])[:MAX_ROWS]) for a, rows in out.items()]


def report_day(conn, live_today: dt.date, demo: bool) -> dt.date:
    """נתוני הדוגמה נגמרים בתאריך קבוע, ולכן בהדגמה "היום" הוא היום שאחרי ההזמנה האחרונה."""
    last = conn.execute("SELECT MAX(date) FROM orders").fetchone()[0]
    return dt.date.fromisoformat(last) + dt.timedelta(days=1) if demo and last else live_today


def message(r: dict, today: dt.date) -> str:
    """מה שהסוכן מקבל ביום ראשון, כטקסט אחד."""
    if not r["customers"]:
        return f"{r['agent']}, {short(today.isoformat())}: אין השבוע לקוחות שמזמינים פחות מהרגיל.\n"
    parts = [f"{r['agent']}, {short(today.isoformat())}: {'לקוח אחד' if len(r['customers']) == 1 else str(len(r['customers'])) + ' לקוחות'} לשיחה השבוע"]
    for i, c in enumerate(r["customers"], 1):
        parts.append(f"\n{i}. {c['name']}, {c['city']} (כ-{c['lost']:,} ₪ בחודש)\n" + "\n".join(f"   למה: {x['text']}" for x in c["reasons"])
                     + f"\n   אפשר לפתוח כך: \"{c['opener']}\"")
    return "\n".join(parts) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    load_env_file()
    settings = Settings()
    conn = db.connect(settings.db_path)
    db.init(conn)
    today = report_day(conn, dt.date.today(), settings.app_env == "local")
    args.out.mkdir(parents=True, exist_ok=True)
    for i, r in enumerate(report(conn, today), 1):
        path = args.out / f"agent-{i}.txt"
        path.write_text(message(r, today), encoding="utf-8")
        print(f"{path}: {len(r['customers'])} לקוחות")
    return 0


if __name__ == "__main__":
    sys.exit(main())
