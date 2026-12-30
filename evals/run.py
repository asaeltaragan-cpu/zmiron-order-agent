"""מריץ את מקרי הבדיקה מול המנוע שנבחר, ומדפיס את מספרי ה-gate.

python -m evals.run --extractor offline
python -m evals.run --extractor recorded                 (התשובות של Claude מההרצה האחרונה, בלי עלות)
python -m evals.run --extractor claude --runs 3          (צריך ANTHROPIC_API_KEY, עולה כסף)
python -m evals.run --extractor claude --set holdout --runs 3

שני סטים: cases נכתב יחד עם המערכת. holdout נכתב על ידי אדם, ואסור לשפר לפיו פרומפט.
"""
import argparse
import csv
import datetime as dt
import json
import sys
from pathlib import Path

import yaml

from app import db
from app.config import Settings, load_env_file
from app.extractors import get_extractor
from app.rules import build_lines
from app.schema import AdapterError, ExtractedLine, Extraction

HERE = Path(__file__).resolve().parent


def expected_lines(e: dict, catalog, history) -> dict[str, int | None]:
    """התוצאה הנכונה עוברת באותם כללים עסקיים כמו התשובה של המודל."""
    x = Extraction(intent=e["intent"], uses_usual=e["uses_usual"], exclude=e["exclude"], note="", lines=[
        ExtractedLine(raw="", sku=l["sku"], qty=l["qty"], action=l.get("action", "set"), sure=True, why="", alternatives=[])
        for l in e["lines"]])
    return {l["sku"]: l["qty"] for l in build_lines(x, catalog, history)}


def grade(e: dict, intent: str, note: str, lines: list[dict], want: dict[str, int | None]) -> dict:
    got = {l["sku"]: l for l in lines if l["sku"]}
    flagged = {s for s, l in got.items() if l["check"]}
    problems, silent = [], 0
    if intent != e["intent"]:
        problems.append(f"כוונה {intent} במקום {e['intent']}")
    for s, qty in want.items():
        if s not in got:
            problems.append(f"חסר {s}")
            silent += not any(l["check"] for l in lines)
        elif got[s]["qty"] != qty and not (e.get("or_check") and s in flagged):
            problems.append(f"{s}: כמות {got[s]['qty']} במקום {qty}")
            silent += s not in flagged
    for s in got.keys() - want.keys():
        if e.get("or_check") and s in flagged:
            problems = [p for p in problems if not p.startswith("חסר")]
            continue
        problems.append(f"מיותר {s}")
        silent += s not in flagged
    for s in e.get("must_check", []):
        if s in got and s not in flagged:
            problems.append(f"{s} לא סומן לבדיקה")
            silent += 1
    if sum(not l["sku"] for l in lines) < e.get("unknown_lines", 0):
        problems.append("מוצר שלא בקטלוג לא הוצג")
        silent += 1
    if e.get("has_question") and not note:
        problems.append("השאלה בהודעה לא הועברה")
    right = sum(1 for s, q in want.items() if s in got and got[s]["qty"] == q)
    return dict(passed=not problems, problems=problems, silent=silent, right=right, total=len(want),
                flagged=sum(l["check"] for l in lines), shown=len(lines))


def run_once(cases: list[dict], extractor, conn, catalog: dict, customers: dict, keep) -> tuple[list[dict], int, float]:
    results, tokens, cost = [], 0, 0.0
    for case in cases:
        history = db.load_history(conn, case["customer"] if "customer" in case else customers.get(case["message_id"]))
        want = expected_lines(case["expect"], catalog, history)
        try:
            x, usage = extractor.extract(case["input"], catalog, history)
            tokens += usage.tokens_in + usage.tokens_out
            cost += usage.cost_usd
            keep(case["input"], x, usage)
            r = grade(case["expect"], x.intent, x.note, build_lines(x, catalog, history), want)
        except AdapterError as err:
            r = dict(passed=False, problems=[f"{type(err).__name__}: {err}"], silent=0, right=0, total=len(want), flagged=0, shown=0)
        results.append(r)
        print(f"{'V' if r['passed'] else 'X'} {case['id']} {case['tag']}" + (f": {'; '.join(r['problems'])}" if r["problems"] else ""))
    return results, tokens, cost


def summarize(runs: list[tuple[list[dict], int, float]]) -> dict:
    """הציון הוא של ההרצה הנמוכה. טעות שקטה באחת ההרצות נספרת, גם אם באחרות היא לא קרתה."""
    n = len(runs[0][0])
    rates = [round(100 * sum(r["passed"] for r in results) / n, 1) for results, _, _ in runs]
    every = [r for results, _, _ in runs for r in results]
    return dict(cases=n, runs=len(runs), pass_low=min(rates), pass_high=max(rates),
                line_accuracy=round(100 * sum(r["right"] for r in every) / max(1, sum(r["total"] for r in every)), 1),
                silent_errors=sum(r["silent"] for r in every),
                flag_rate=round(100 * sum(r["flagged"] for r in every) / max(1, sum(r["shown"] for r in every)), 1),
                tokens_per_run=round(sum(t for _, t, _ in runs) / len(every)),
                cost_per_message_usd=round(sum(c for _, _, c in runs) / len(every), 5))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--extractor", choices=["offline", "recorded", "claude"], default="offline")
    ap.add_argument("--set", choices=["cases", "holdout"], default="cases")
    ap.add_argument("--runs", type=int, default=1, help="כמה פעמים להריץ. הציון שנבדק הוא הנמוך")
    ap.add_argument("--min-pass", type=float, default=0.0, help="אחוז מינימום, מתחתיו היציאה היא 1")
    ap.add_argument("--save", action="store_true", help="להוסיף שורה ל-evals/history.csv")
    ap.add_argument("--out", type=Path, help="לשמור את תשובות המודל לקובץ jsonl, שורה לכל תשובה")
    args = ap.parse_args()
    load_env_file()
    settings = Settings(extractor=args.extractor)
    cases = yaml.safe_load((HERE / f"{args.set}.yaml").read_text(encoding="utf-8")) or []
    if not cases or args.runs < 1:
        print(f"אין מה להריץ: הסט {args.set} ריק או שמספר ההרצות קטן מ-1.")
        return 2
    extractor = get_extractor(settings)
    conn = db.connect(":memory:")
    db.init(conn)
    catalog = db.load_catalog(conn)
    phones = {r["phone"]: r["customer_id"] for r in conn.execute("SELECT phone, customer_id FROM customers")}
    messages = json.loads((HERE.parent / "data/messages.json").read_text(encoding="utf-8"))
    customers = {m["message_id"]: phones.get(m["phone"]) for m in messages}
    out = args.out.open("w", encoding="utf-8") if args.out else None
    runs = []
    for i in range(1, args.runs + 1):
        if args.runs > 1:
            print(f"--- הרצה {i} מתוך {args.runs} ---")

        def keep(text, x, usage, run=i):
            if out:
                out.write(json.dumps({"run": run, "text": text, "x": x.model_dump(), "u": usage.model_dump()}, ensure_ascii=False) + "\n")

        runs.append(run_once(cases, extractor, conn, catalog, customers, keep))
    if out:
        out.close()
    summary = dict(date=dt.date.today().isoformat(), extractor=args.extractor,
                   model=settings.model if args.extractor == "claude" else "-", set=args.set, **summarize(runs))
    print("\n" + "\n".join(f"{k}: {v}" for k, v in summary.items()))
    if args.save:
        with open(HERE / "history.csv", "a", encoding="utf-8", newline="") as f:
            csv.DictWriter(f, fieldnames=list(summary), lineterminator="\n").writerow(summary)
    return 0 if summary["pass_low"] >= args.min_pass else 1


if __name__ == "__main__":
    sys.exit(main())
