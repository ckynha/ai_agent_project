import sqlite3
import unittest

import shop


class ShopTests(unittest.TestCase):
    def setUp(self):
        self.db = shop.connect()
        self.addCleanup(self.db.close)

    def email(self, customer_id):
        return self.db.execute(
            "SELECT email FROM customers WHERE id=?", (customer_id,)
        ).fetchone()[0]

    def test_no_email_no_read(self):
        queries = []
        self.db.set_trace_callback(queries.append)
        self.assertEqual(shop.list_orders(self.db, None), {"code": "need_email"})
        for tool in (shop.get_order, shop.prepare_refund):
            self.assertEqual(tool(self.db, " ", "A-102"), {"code": "need_email"})
        self.assertEqual(queries, [])

    def test_ownership(self):
        email = self.email(1)
        self.assertEqual(shop.list_orders(self.db, email)["orders"],
                         {"A-101": "refunded", "A-102": "paid"})
        for order_id in ("A-103", "A-999", "' OR 1=1 --"):
            self.assertEqual(shop.get_order(self.db, email, order_id), {"code": "not_found"})
        self.assertNotIn("comment", shop.get_order(self.db, self.email(5), "A-112"))

    def test_denials(self):
        for customer, order_id, reason in [
            (1, "A-101", "already_refunded"), (3, "A-109", "cancelled_order"),
            (2, "A-103", "paid_before_cutoff"), (3, "A-106", "progress_too_high"),
        ]:
            result = shop.prepare_refund(self.db, self.email(customer), order_id)
            self.assertEqual(result, {"code": "denied", "order_id": order_id, "reason": reason})

    def test_recheck_before_commit(self):
        email = self.email(1)
        with self.db:
            self.db.execute("UPDATE courses SET start_date='2026-12-15' WHERE id=7")
            self.db.execute("UPDATE orders SET created_at='2026-12-01', progress_pct=29 WHERE id='A-102'")
        self.assertEqual(shop.prepare_refund(self.db, email, "A-102")["code"], "pending")
        self.assertEqual(shop.commit_refund(self.db, self.email(2), "A-102", 8900), {"code": "not_found"})
        self.assertEqual(shop.commit_refund(self.db, email, "A-102", 1), {"code": "mismatch"})
        with self.db:
            self.db.execute("UPDATE orders SET progress_pct=30 WHERE id='A-102'")
        result = shop.commit_refund(self.db, email, "A-102", 8900)
        self.assertEqual(result["reason"], "progress_too_high")
        self.assertEqual(shop.get_order(self.db, email, "A-102")["status"], "paid")

    def test_discount_and_repeat(self):
        args = (self.db, self.email(3), "A-107", 7920)
        self.assertEqual(shop.commit_refund(*args), {
            "code": "refunded", "order_id": "A-107", "amount": 7920,
            "created_at": "2026-12-15", "working_days": [5, 10],
        })
        self.assertEqual(shop.commit_refund(*args)["reason"], "already_refunded")
        rows = self.db.execute("SELECT amount FROM refunds WHERE order_id='A-107'")
        self.assertEqual([row[0] for row in rows], [7920])
        self.assertEqual(shop.get_order(*args[:3])["status"], "refunded")

    def test_atomicity(self):
        # Имитируем ошибку после добавления возврата.
        self.db.execute("""
            CREATE TRIGGER fail_update BEFORE UPDATE ON orders
            BEGIN SELECT RAISE(ABORT, 'test'); END
        """)
        with self.assertRaises(sqlite3.IntegrityError):
            shop.commit_refund(self.db, self.email(1), "A-102", 8900)
        self.assertIsNone(self.db.execute("SELECT 1 FROM refunds WHERE order_id='A-102'").fetchone())

    def test_calendar_boundaries(self):
        for start, paid, progress, code in [
            ("2026-12-15", "2026-11-30", 29, "denied"),
            ("2026-12-16", "2026-11-30", 29, "pending"),
            ("2026-12-15", "2026-12-01", 29, "pending"),
            ("2026-12-15", "2026-12-01", 30, "denied"),
        ]:
            with self.db:
                self.db.execute("UPDATE courses SET start_date=? WHERE id=7", (start,))
                self.db.execute("UPDATE orders SET created_at=?, progress_pct=? WHERE id='A-102'",
                                (paid, progress))
            result = shop.prepare_refund(self.db, self.email(1), "A-102")
            self.assertEqual(result["code"], code)

    def test_all_orders(self):
        rows = self.db.execute("SELECT email, orders.id FROM orders JOIN customers "
                               "ON customers.id=orders.customer_id").fetchall()
        eligible = [oid for email, oid in rows
                    if shop.prepare_refund(self.db, email, oid)["code"] == "pending"]
        self.assertEqual(len(rows), 120)
        self.assertEqual(len(eligible), 22)
