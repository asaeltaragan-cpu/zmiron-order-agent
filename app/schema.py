"""החוזה בין מי שמבין את ההודעה (מודל או מנוע כללים) לבין הקוד שבונה את הטיוטה."""
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExtractedLine(Strict):
    raw: str  # המילים המדויקות מההודעה
    sku: Optional[str]
    qty: Optional[int]  # ביחידות המכירה של הקטלוג
    action: Literal["set", "add"]
    sure: bool
    why: str  # למה לא בטוח, בעברית. ריק כשבטוח
    alternatives: list[str]


class Extraction(Strict):
    intent: Literal["order", "change", "cancel", "question", "other"]
    uses_usual: bool
    exclude: list[str]  # מק"טים שהלקוח ביקש להוריד מהרגיל
    lines: list[ExtractedLine]
    note: str  # בקשת אספקה או שאלה נוספת שהמוקדנית צריכה לראות


class Usage(BaseModel):
    tokens_in: int = 0
    tokens_cached: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0


# שלוש השגיאות של כל adapter
class AdapterError(Exception):
    pass


class RateLimited(AdapterError):
    pass


class Rejected(AdapterError):
    pass


class Failed(AdapterError):
    pass
