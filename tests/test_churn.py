import datetime as dt

import pytest

from app import db
from app.churn import customer_signals, message, report

TODAY = dt.date(2026, 12, 28)
CATALOG = {"A": {"name": "חלב", "price": 10}, "B": {"name": "טונה", "price": 1}}


def orders(before, recent, gap=7):
    """before: 8 הזמנות בתקופה הקודמת, recent: בחודש האחרון. כל הזמנה היא {מק"ט: כמות}."""
    n, m = len(before), len(recent)
    return ([dict(date=(TODAY - dt.timedelta(days=31 + gap * (n - 1 - i))).isoformat(), lines=o) for i, o in enumerate(before)]
            + [dict(date=(TODAY - dt.timedelta(days=1 + gap * (m - 1 - i))).isoformat(), lines=o) for i, o in enumerate(recent)])


def rules(found):
    return [r["rule"] for r in found["reasons"]] if found else []


@pytest.mark.parametrize("quantity,flagged", [(75, True), (76, False)])
def test_drop_boundary_of_a_quarter(quantity, flagged):
    found = customer_signals(orders([{"A": 100}] * 8, [{"A": quantity}] * 4), CATALOG, TODAY)
    assert rules(found) == (["R-11"] if flagged else [])


def test_stopped_product_is_caught_even_when_the_total_is_steady():
    found = customer_signals(orders([{"A": 100, "B": 2}] * 8, [{"A": 101}] * 4), CATALOG, TODAY)
    assert rules(found) == ["R-12"] and "טונה" in found["reasons"][0]["text"] and "טונה" in found["opener"]


@pytest.mark.parametrize("recent,flagged", [([1, 0, 0, 0], True), ([0, 1, 0, 0], False)])
def test_stopped_product_needs_three_missing_orders(recent, flagged):
    lines = [{"A": 100, "B": 2} if has else {"A": 100} for has in recent]
    assert bool(customer_signals(orders([{"A": 100, "B": 2}] * 8, lines), CATALOG, TODAY)) is flagged


@pytest.mark.parametrize("times,flagged", [(5, True), (4, False)])  # 5/8 = 62%, 4/8 = 50%
def test_occasional_product_is_not_regular(times, flagged):
    before = [{"A": 100, "B": 2}] * times + [{"A": 100}] * (8 - times)
    assert bool(customer_signals(orders(before, [{"A": 100}] * 4), CATALOG, TODAY)) is flagged


def test_customer_who_left_completely():
    found = customer_signals(orders([{"A": 100}] * 8, []), CATALOG, TODAY)
    assert rules(found) == ["R-11"] and "לא הזמין כלום" in found["reasons"][0]["text"]


def test_new_customer_has_no_normal_to_compare_to():
    assert customer_signals(orders([{"A": 100}] * 3, []), CATALOG, TODAY) is None


@pytest.fixture
def sample():
    conn = db.connect(":memory:")
    db.init(conn)
    yield conn
    conn.close()


def test_sample_data_finds_the_three_planted_customers_and_no_other(sample):
    found = {c["customer_id"]: rules(c) for r in report(sample, TODAY) for c in r["customers"]}
    assert set(found) == {"C008", "C013", "C012"} and found["C012"] == ["R-12"]


def test_agent_gets_only_their_own_customers(sample):
    for r in report(sample, TODAY):
        mine = {c["name"] for c in sample.execute("SELECT name FROM customers WHERE agent=?", (r["agent"],))}
        assert {c["name"] for c in r["customers"]} <= mine
        only = report(sample, TODAY, r["agent"])
        assert only == [r]
        others = {c["name"] for c in sample.execute("SELECT name FROM customers WHERE agent<>?", (r["agent"],))}
        assert not any(name in message(r, TODAY) for name in others)
