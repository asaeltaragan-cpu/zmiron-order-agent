"""Adapter ל-Priority. באב-טיפוס יש רק adapter מדומה שכותב קובץ, במבנה של הזמנת לקוח.

שמות השדות (CUSTNAME, PARTNAME, TQUANT) לפי מבנה ה-REST המקובל של Priority. לאמת מול ההתקנה של הלקוח.
"""
import json
from pathlib import Path
from typing import Protocol


class Priority(Protocol):
    def create_order(self, draft_id: int, customer_id: str, lines: list[dict], note: str) -> str:
        """מחזיר מספר הזמנה. אותו draft_id פעמיים מחזיר אותו מספר. זורק RateLimited / Rejected / Failed."""


class FakePriority:
    def __init__(self, folder: str):
        self.folder = Path(folder)

    def create_order(self, draft_id: int, customer_id: str, lines: list[dict], note: str) -> str:
        self.folder.mkdir(parents=True, exist_ok=True)
        number = f"SO-DEMO-{draft_id:05d}"
        path = self.folder / f"{number}.json"
        if not path.exists():
            body = {"CUSTNAME": customer_id, "BOOKNUM": f"WA-{draft_id}", "DETAILS": note[:100],
                    "ORDERITEMS_SUBFORM": [{"PARTNAME": l["sku"], "TQUANT": l["qty"]} for l in lines]}
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
            temp.rename(path)
        return number
