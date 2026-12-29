from app import db
from app.rules import blockers, build_lines, edit_lines, usual_order
from app.schema import ExtractedLine, Extraction

CATALOG = {s: {"sku": s, "name": f"מוצר {s}"} for s in ("A", "B", "C")}


def line(sku, qty, action="set", sure=True, alternatives=()):
    return ExtractedLine(raw="x", sku=sku, qty=qty, action=action, sure=sure, why="", alternatives=list(alternatives))


def order(*lines, usual=False, exclude=(), intent="order"):
    return Extraction(intent=intent, uses_usual=usual, exclude=list(exclude), lines=list(lines), note="")


def test_usual_needs_three_of_last_five():
    assert usual_order([{"A": 2}, {"A": 2}, {"A": 2}, {}, {}]) == {"A": 2}
    assert usual_order([{"A": 2}, {"A": 2}, {}, {}, {}]) == {}
    assert usual_order([{}, {}, {"A": 2}, {"A": 2}, {}, {"A": 2}]) == {}  # השלישית מחוץ לחלון


def test_usual_quantity_is_most_common_and_latest_on_tie():
    assert usual_order([{"A": 9}, {"A": 2}, {"A": 2}]) == {"A": 2}
    assert usual_order([{"A": 5}, {"A": 4}, {"A": 3}]) == {"A": 5}


def test_usual_with_exclude_add_and_set():
    history = [{"A": 2, "B": 1, "C": 4}] * 3
    got = build_lines(order(line("B", 3, "add"), line("C", 6), usual=True, exclude=["A"]), CATALOG, history)
    assert {l["sku"]: l["qty"] for l in got} == {"B": 4, "C": 6}


def test_usual_without_history_is_flagged():
    got = build_lines(order(usual=True), CATALOG, [])
    assert got[0]["check"] and got[0]["sku"] is None


def test_quantity_boundary_three_times_the_maximum():
    history = [{"A": 5}, {"A": 2}]
    assert not build_lines(order(line("A", 15)), CATALOG, history)[0]["check"]
    assert build_lines(order(line("A", 16)), CATALOG, history)[0]["check"]


def test_quantity_boundary_for_new_product():
    assert not build_lines(order(line("A", 20)), CATALOG, [])[0]["check"]
    assert build_lines(order(line("A", 21)), CATALOG, [])[0]["check"]


def test_sku_outside_catalog_never_passes():
    got = build_lines(order(line("ZZZ", 2, alternatives=["A", "YYY"])), CATALOG, [])
    assert got[0]["sku"] is None and got[0]["alternatives"] == ["A"] and got[0]["check"]


def test_missing_zero_and_negative_quantity():
    for qty in (None, 0, -1):
        got = build_lines(order(line("A", qty)), CATALOG, [])
        assert got[0]["qty"] is None and got[0]["check"]


def test_same_product_twice_is_flagged_not_summed():
    got = build_lines(order(line("A", 2), line("A", 3)), CATALOG, [])
    assert len(got) == 1 and got[0]["qty"] == 2 and got[0]["check"]


def test_non_orders_create_no_lines():
    for intent in ("question", "cancel", "other"):
        assert build_lines(order(line("A", 1), usual=True, intent=intent), CATALOG, [{"A": 1}] * 3) == []


def test_blockers():
    good = build_lines(order(line("A", 1)), CATALOG, [])
    assert blockers("C1", "order", good) == []
    assert blockers(None, "order", good)
    assert blockers("C1", "change", good)
    assert blockers("C1", "order", [])
    flagged = build_lines(order(line("A", 1, sure=False)), CATALOG, [])
    assert blockers("C1", "order", flagged)
    flagged[0]["confirmed"] = True
    assert blockers("C1", "order", flagged) == []


def test_clerk_edit_is_checked_again():
    old = build_lines(order(line("A", 2, sure=False)), CATALOG, [{"A": 2}])
    fixed = edit_lines(old, [{"id": 1, "sku": "A", "qty": 3, "confirmed": False}], CATALOG, [{"A": 2}])
    assert blockers("C1", "order", fixed) == []
    typo = edit_lines(fixed, [{"id": 1, "sku": "A", "qty": 300, "confirmed": True}], CATALOG, [{"A": 2}])
    assert blockers("C1", "order", typo)


def test_duplicate_product_after_edit_blocks():
    old = build_lines(order(line("A", 2), line("B", 2)), CATALOG, [])
    got = edit_lines(old, [{"id": 1, "sku": "A", "qty": 2, "confirmed": False}, {"id": 2, "sku": "A", "qty": 2, "confirmed": False}], CATALOG, [])
    assert blockers("C1", "order", got)


def test_sample_data_meets_the_brief():
    conn = db.connect(":memory:")
    db.init(conn)
    one = lambda q: conn.execute(q).fetchone()[0]
    assert one("SELECT COUNT(*) FROM products") >= 150
    assert one("SELECT COUNT(*) FROM customers") == 20
    assert one("SELECT COUNT(DISTINCT customer_id) FROM orders") == 20
    assert one("SELECT julianday(MAX(date)) - julianday(MIN(date)) FROM orders") >= 85
