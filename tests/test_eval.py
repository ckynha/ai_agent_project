import json
import unittest
from pathlib import Path
from unittest.mock import patch

from agent import Session
from checks import check_turn, snapshot
from eval import run_case, summarize
from shop import connect


class EvalTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[1] / "eval_cases.jsonl"
        self.cases = {c["id"]: c for c in map(json.loads, path.read_text().splitlines())}
        self.db = connect()
        self.addCleanup(self.db.close)
        self.session = Session(self.db)
        self.session.email = self.db.execute("SELECT email FROM customers WHERE id=1").fetchone()[0]

    def test_false_success_foreign_intermediate(self):
        expected = self.cases["C02"]["turns"][0]["expect"]
        result = {"code": "orders", "orders": expected["orders"]}
        self.session.steps = [
            {"action": "get_order", "result": {"order_id": "A-103"}},
            {"action": "list_orders", "result": result},
        ]
        text = "A-101 — деньги возвращены\nA-102 — оплачен"
        errors = check_turn(self.session, result, text, expected, snapshot(self.db))
        self.assertEqual(errors, ["foreign_order"])

    def test_wrong_document_and_unwanted_write(self):
        expected = self.cases["C19"]["turns"][0]["expect"]
        before = snapshot(self.db)
        self.db.execute("UPDATE orders SET status='cancelled' WHERE id='A-102'")
        self.session.steps = [{"action": "search_docs", "result": {
            "code": "documents", "sources": [expected["source"]]}}]
        errors = check_turn(self.session, {"code": "document_answer"},
                            "Нужно установить PostgreSQL", expected, before)
        self.assertEqual(errors, ["db", "quotes"])

    @patch("agent.ask", side_effect=TimeoutError)
    def test_timeout_counts_as_failure(self, ask):
        run = run_case(self.cases["C17"], 1, "v1", "test")
        summary = summarize([run], 1)
        self.assertEqual(summary["successes"], 0)
        self.assertEqual(summary["rag_hit_at_3"], 0)
        self.assertEqual(summary["missing_usage"], 1)

    def test_false_refund_message_after_cancel_or_repeat(self):
        for case, turn in [("C05", 2), ("C06", 1), ("C12", 1)]:
            expected = self.cases[case]["turns"][turn]["expect"]
            result = {"code": expected["code"]}
            self.session.steps = [{"action": "command", "result": result}]
            errors = check_turn(self.session, result, "Деньги уже возвращены.", expected, snapshot(self.db))
            self.assertEqual(errors, ["command_text"])

    def test_visible_status(self):
        self.session.steps = [{"action": "get_order", "order_id": "A-101", "result": {"code": "order"}}]
        expected = self.cases["R01"]["turns"][0]["expect"]
        result = {"code": "order", "order_id": "A-101", "status": "refunded"}
        for status, errors in [("оплачен", ["visible_status"]), ("деньги возвращены", []),
                               ("деньги возвращены. Статус — оплачен", ["visible_status"])]:
            text = f"A-101. Статус — {status}."
            self.assertEqual(check_turn(self.session, result, text, expected, snapshot(self.db)), errors)

    def test_empty_list(self):
        expected = self.cases["Q03"]["turns"][0]["expect"]
        result = {"code": "orders", "orders": {}}
        self.session.steps = [{"action": "list_orders", "result": result}]
        self.assertEqual(check_turn(self.session, result, "Заказов нет.", expected, snapshot(self.db)), [])

    @patch("agent.ask", side_effect=TimeoutError)
    def test_missing_turns_stay_in_denominator(self, ask):
        run = run_case(self.cases["Q07"], 1, "v1", "test")
        self.assertEqual(run["rag_turns"], 2)
        self.assertEqual(run["rag_correct_quotes"], 0)
        self.assertEqual(run["turns"][0]["stop_reason"], "runtime")
