"""SQLite. טבלה אחת לכל עובדה: הודעה גולמית, טיוטה, קריאה למודל, יומן פעולות."""
import csv
import sqlite3
from pathlib import Path

from .config import ROOT

SCHEMA = """
CREATE TABLE IF NOT EXISTS products(sku TEXT PRIMARY KEY, name TEXT NOT NULL, unit TEXT NOT NULL,
  price REAL NOT NULL, category TEXT NOT NULL, aliases TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS customers(customer_id TEXT PRIMARY KEY, name TEXT NOT NULL, city TEXT NOT NULL,
  phone TEXT NOT NULL UNIQUE, agent TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS orders(order_id TEXT NOT NULL, customer_id TEXT NOT NULL REFERENCES customers,
  date TEXT NOT NULL, sku TEXT NOT NULL REFERENCES products, qty INTEGER NOT NULL, PRIMARY KEY(order_id, sku));
CREATE INDEX IF NOT EXISTS orders_by_customer ON orders(customer_id, date);
CREATE TABLE IF NOT EXISTS messages(message_id TEXT PRIMARY KEY, phone TEXT NOT NULL, type TEXT NOT NULL,
  text TEXT NOT NULL, media TEXT, sent_at TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'received');
CREATE TABLE IF NOT EXISTS drafts(id INTEGER PRIMARY KEY, message_id TEXT NOT NULL UNIQUE REFERENCES messages,
  customer_id TEXT REFERENCES customers, intent TEXT NOT NULL, status TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
  lines TEXT NOT NULL, extraction TEXT, created_at TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1, approved_by TEXT, approved_at TEXT,
  priority_order TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY, message_id TEXT, at TEXT NOT NULL, day TEXT NOT NULL,
  extractor TEXT NOT NULL, status TEXT NOT NULL, tokens_in INTEGER, tokens_cached INTEGER, tokens_out INTEGER,
  cost_usd REAL NOT NULL DEFAULT 0, ms INTEGER);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, at TEXT NOT NULL, who TEXT NOT NULL, action TEXT NOT NULL,
  draft_id INTEGER, detail TEXT NOT NULL DEFAULT '');
"""


def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    if path != ":memory:":
        conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init(conn: sqlite3.Connection, data: Path = ROOT / "data") -> None:
    conn.executescript(SCHEMA)
    if "agent" not in {r["name"] for r in conn.execute("PRAGMA table_info(customers)")}:
        raise RuntimeError("קובץ ה-DB מגרסה קודמת של ההדגמה. למחוק את local.db ולהפעיל שוב.")
    if conn.execute("SELECT 1 FROM products LIMIT 1").fetchone():
        return
    conn.execute("BEGIN")
    for table in ("products", "customers", "orders"):
        source = "catalog" if table == "products" else table
        with open(data / f"{source}.csv", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        cols = list(rows[0])
        conn.executemany(f"INSERT INTO {table}({','.join(cols)}) VALUES({','.join(':' + c for c in cols)})", rows)
    conn.execute("COMMIT")


def load_catalog(conn: sqlite3.Connection) -> dict[str, dict]:
    return {r["sku"]: {**dict(r), "aliases": r["aliases"].split(",")} for r in conn.execute("SELECT * FROM products")}


def load_history(conn: sqlite3.Connection, customer_id: str | None) -> list[dict[str, int]]:
    """הזמנות הלקוח, מהחדשה לישנה. כל הזמנה היא {מק"ט: כמות}."""
    if not customer_id:
        return []
    out: dict[str, dict[str, int]] = {}
    for r in conn.execute("SELECT order_id, sku, qty FROM orders WHERE customer_id=? ORDER BY date DESC, order_id DESC",
                          (customer_id,)):
        out.setdefault(r["order_id"], {})[r["sku"]] = r["qty"]
    return list(out.values())
