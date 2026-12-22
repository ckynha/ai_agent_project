"""Доступ к учебному магазину и правила возврата."""

import sqlite3
from pathlib import Path

# Даты в базе в формате ГГГГ-ММ-ДД, поэтому их можно сравнивать как строки.
TODAY = "2026-12-15"
CUTOFF = "2026-12-01"


def connect(path=":memory:"):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
        # В дампе сертификаты идут раньше заказов, на которые ссылаются.
        db.execute("PRAGMA foreign_keys = OFF")
        db.executescript(Path(__file__).with_name("shop.sql").read_text(encoding="utf-8"))
    db.execute("PRAGMA foreign_keys = ON")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        db.close()
        raise sqlite3.IntegrityError("В базе нарушены внешние ключи")
    return db


def list_orders(db, email):
    if not email or not email.strip():
        return {"code": "need_email"}
    rows = db.execute("""
        SELECT o.id, o.status FROM orders o
        JOIN customers c ON c.id = o.customer_id
        WHERE c.email = ? ORDER BY o.id
    """, (email.strip(),))
    return {"code": "orders", "orders": dict(rows)}


def get_order(db, email, order_id):
    if not email or not email.strip():
        return {"code": "need_email"}
    row = db.execute("""
        SELECT o.id AS order_id, o.status, o.progress_pct, o.amount,
               course.title, course.start_date, o.created_at
        FROM orders o
        JOIN customers c ON c.id = o.customer_id
        JOIN courses course ON course.id = o.course_id
        WHERE c.email = ? AND o.id = ?
    """, (email.strip(), order_id)).fetchone()
    if not row:
        return {"code": "not_found"}
    return {"code": "order", **dict(row)}


def prepare_refund(db, email, order_id):
    order = get_order(db, email, order_id)
    if order["code"] != "order":
        return order

    if order["status"] == "cancelled":
        reason = "cancelled_order"
    elif order["status"] == "refunded" or db.execute(
        "SELECT 1 FROM refunds WHERE order_id = ?", (order_id,)
    ).fetchone():
        reason = "already_refunded"
    elif order["start_date"] <= TODAY and order["created_at"] < CUTOFF:
        reason = "paid_before_cutoff"
    elif order["start_date"] <= TODAY and order["progress_pct"] >= 30:
        reason = "progress_too_high"
    else:
        return {"code": "pending", "order_id": order_id, "amount": order["amount"]}
    return {"code": "denied", "order_id": order_id, "reason": reason}


def commit_refund(db, email, order_id, amount):
    # Блокируем конкурирующие записи до повторной проверки и конца операции.
    db.execute("BEGIN IMMEDIATE")
    with db:
        current = prepare_refund(db, email, order_id)
        if current["code"] != "pending":
            return current
        if current["amount"] != amount:
            return {"code": "mismatch"}
        db.execute("""
            INSERT INTO refunds (order_id, amount, created_at, reason)
            VALUES (?, ?, ?, 'По запросу покупателя')
        """, (order_id, amount, TODAY))
        changed = db.execute(
            "UPDATE orders SET status='refunded' WHERE id=? AND status='paid'", (order_id,)
        )
        if changed.rowcount != 1:
            raise sqlite3.IntegrityError("Статус заказа изменился")
    return {"code": "refunded", "order_id": order_id, "amount": amount,
            "created_at": TODAY, "working_days": [5, 10]}
