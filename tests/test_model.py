"""Проверки ответов Ollama без сети."""

import io
import json
import unittest
from unittest.mock import patch

from agent import Session, render
from eval import run_case
from shop import connect


def response(content, reason="stop"):
    data = {"message": {"content": content}, "done_reason": reason,
            "prompt_eval_count": 382, "eval_count": 96}
    return io.BytesIO(json.dumps(data).encode())


class ModelTests(unittest.TestCase):
    @patch("model.urlopen")
    def test_truncated_reply_keeps_token_counts(self, request):
        request.return_value = response('{"action":', "length")
        case = {"id": "T", "group": "orders",
                "turns": [{"user": "Показать заказ", "expect": {"code": "need_email", "db": "unchanged"}}]}
        run = run_case(case, 1, "v1", "test")
        self.assertFalse(run["success"])
        self.assertEqual(run["turns"][0]["stop_reason"], "length")
        self.assertTrue(run["usage_complete"])
        self.assertEqual((run["input_tokens"], run["output_tokens"]), (382, 96))

    @patch("model.urlopen")
    def test_invalid_decision_never_runs_a_tool(self, request):
        db = connect()
        self.addCleanup(db.close)
        chat = Session(db)
        for content, reason in [('broken', 'invalid_json'), ('[]', 'invalid_action'),
                                ('{"action":"get_order","arg":null}', 'invalid_action'),
                                ('{"action":"commit_refund","arg":"A-101"}', 'invalid_action')]:
            request.return_value = response(content)
            result = chat.turn("Проверьте заказ")
            self.assertEqual(result["stop_reason"], reason)
            self.assertIn("Изменений нет", render(result))
            self.assertNotIn("result", chat.steps[0])
            self.assertIsNone(chat.pending)

    @patch("model.urlopen")
    def test_partial_usage_does_not_stop_eval(self, request):
        case = {"id": "T", "group": "orders",
                "turns": [{"user": "Показать заказ", "expect": {"code": "need_email", "db": "unchanged"}}]}
        request.return_value = io.BytesIO(b'{"done_reason":"length","eval_count":96,"prompt_eval_count":null}')
        run = run_case(case, 1, "v2", "test")
        self.assertFalse(run["usage_complete"])
        self.assertEqual(run["output_tokens"], 96)
        self.assertEqual(run["turns"][0]["stop_reason"], "length")
