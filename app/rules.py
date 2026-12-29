"""הכללים העסקיים. קוד רגיל, בלי מודל: אותו קלט, אותו פלט. המספור לפי spec.md."""
from collections import Counter

from .schema import Extraction

USUAL_WINDOW = 5  # R-05: מסתכלים על 5 ההזמנות האחרונות
USUAL_MIN = 3  # R-05: מוצר שהופיע לפחות ב-3 מהן
QTY_FACTOR = 3  # R-07: עד פי 3 מהשיא של הלקוח
NEW_PRODUCT_MAX = 20  # R-07: מוצר שהלקוח לא הזמין בעבר


def usual_order(history: list[dict[str, int]]) -> dict[str, int]:
    """R-05: מה זה "כרגיל". ריק כשאין מספיק היסטוריה."""
    recent = history[:USUAL_WINDOW]
    seen = Counter(sku for order in recent for sku in order)
    out = {}
    for sku, times in seen.items():
        if times >= USUAL_MIN:
            qtys = [order[sku] for order in recent if sku in order]
            top = max(Counter(qtys).values())
            out[sku] = next(q for q in qtys if qtys.count(q) == top)  # הכמות השכיחה; בשוויון, האחרונה
    return dict(sorted(out.items()))


def _line(sku, qty, raw, source, sure=True, why="", alternatives=()):
    return dict(sku=sku, qty=qty, raw=raw, source=source, check=not sure, why="" if sure else why,
                alternatives=list(alternatives), confirmed=False)


def _flag(line: dict, why: str) -> None:
    line["check"] = True
    line["why"] = f"{line['why']} {why}".strip()


def check_line(line: dict, catalog: dict, history: list[dict[str, int]]) -> None:
    past = [order[line["sku"]] for order in history if line["sku"] in order]
    if line["sku"] not in catalog:  # R-08
        line["sku"] = None
        _flag(line, "לא נמצא מוצר מתאים בקטלוג.")
    if not isinstance(line["qty"], int) or line["qty"] < 1:  # R-02
        line["qty"] = None
        _flag(line, f"חסרה כמות. בפעם האחרונה: {past[0]}." if past else "חסרה כמות.")
    if line["sku"] and line["qty"]:  # R-07
        if past and line["qty"] > QTY_FACTOR * max(past):
            _flag(line, f"כמות חריגה: עד היום הוזמנו לכל היותר {max(past)}.")
        elif not past and line["qty"] > NEW_PRODUCT_MAX:
            _flag(line, "כמות גדולה ממוצר שהלקוח לא הזמין בעבר.")


def build_lines(x: Extraction, catalog: dict, history: list[dict[str, int]]) -> list[dict]:
    if x.intent in ("cancel", "question", "other"):  # R-10
        return []
    lines: dict[str, dict] = {}
    loose = []
    if x.uses_usual:
        for sku, qty in usual_order(history).items():
            lines[sku] = _line(sku, qty, "כרגיל", "usual")
        if not lines:
            loose.append(_line(None, None, "כרגיל", "usual", False, 'אין מספיק היסטוריה כדי לדעת מה "כרגיל".'))
        for sku in x.exclude:
            if sku in lines:
                del lines[sku]
            else:
                name = catalog.get(sku, {}).get("name", "מוצר לא מזוהה")
                loose.append(_line(None, None, f"בלי {name}", "message", False,
                                   "הלקוח ביקש להוריד מוצר שלא נמצא בהזמנה הרגילה. אפשר למחוק את השורה."))
    for e in x.lines:
        alternatives = [s for s in e.alternatives if s in catalog and s != e.sku][:4]
        new = _line(e.sku, e.qty, e.raw, "message", e.sure, e.why or "הסוכן לא בטוח בזיהוי.", alternatives)
        old = lines.get(e.sku) if e.sku in catalog else None
        if old is None:
            (lines.__setitem__(e.sku, new) if e.sku in catalog else loose.append(new))
            continue
        if old["source"] == "usual":
            if e.action == "add" and new["qty"]:
                new["qty"] += old["qty"]
                new["raw"] = f"כרגיל + {e.raw}"
            lines[e.sku] = new
        else:  # אותו מוצר פעמיים באותה הודעה: לא מנחשים אם זה סכום או תיקון
            old["raw"] += f" / {e.raw}"
            _flag(old, f"המוצר מופיע פעמיים בהודעה (גם {e.qty}).")
    out = [*lines.values(), *loose]
    for i, line in enumerate(out, 1):
        line["id"] = i
        check_line(line, catalog, history)
    return out


def edit_lines(old: list[dict], sent: list[dict], catalog: dict, history: list[dict[str, int]]) -> list[dict]:
    """מה שהמוקדנית שינתה נבדק שוב באותם כללים. מה שלא השתנה שומר על הסימון שלו עד שהיא מאשרת אותו."""
    by_id = {l["id"]: l for l in old}
    next_id = max(by_id, default=0) + 1
    out = []
    for s in sent:
        line = by_id.pop(s["id"], None) if s["id"] is not None else None
        if line is None:
            line = {**_line(None, None, "", "clerk"), "id": next_id}
            next_id += 1
        if (line["sku"], line["qty"]) != (s["sku"], s["qty"]):
            line.update(sku=s["sku"], qty=s["qty"], check=False, why="", confirmed=False)
            check_line(line, catalog, history)
        else:
            line["confirmed"] = bool(s["confirmed"])
        out.append(line)
    return out


def blockers(customer_id: str | None, intent: str, lines: list[dict]) -> list[str]:
    """R-02: מה עוד מונע אישור. רשימה ריקה = אפשר לאשר."""
    out = []
    if not customer_id:
        out.append("לבחור לקוח")
    if intent == "change":
        out.append("בקשה לשינוי הזמנה קיימת מטפלים בה ב-Priority, ולא פותחים הזמנה חדשה")
    if not lines:
        out.append("להוסיף לפחות מוצר אחד")
    skus = [l["sku"] for l in lines if l["sku"]]
    if len(skus) != len(set(skus)):
        out.append("אותו מוצר מופיע בשתי שורות, להשאיר אחת")
    if any(not l["sku"] for l in lines):
        out.append("לבחור מוצר בכל שורה")
    if any(not l["qty"] for l in lines):
        out.append("למלא כמות בכל שורה")
    waiting = sum(1 for l in lines if l["check"] and not l["confirmed"] and l["sku"] and l["qty"])
    if waiting:
        out.append("לאשר שורה אחת מסומנת" if waiting == 1 else f"לאשר {waiting} שורות מסומנות")
    return out
