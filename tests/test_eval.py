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
