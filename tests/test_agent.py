"""Локальные тесты ограничений. Только здесь подменяем следующий шаг модели."""

import unittest
from unittest.mock import patch

import shop
from agent import Session, render


def step(action, arg=""):
    return {"action": action, "arg": arg}, 10, 5


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.db = shop.connect()
        self.addCleanup(self.db.close)
        self.email = self.db.execute("SELECT email FROM customers WHERE id=1").fetchone()[0]
        self.chat = Session(self.db)
        mock = patch("agent.ask")
        self.ask = mock.start()
        self.addCleanup(mock.stop)

    def test_confirm_once(self):
        self.ask.return_value = step("prepare_refund", "A-102")
        request = self.chat.turn(f"{self.email} Верните оплату A-102")
        self.assertIn("/confirm A-102", render(request))
        self.assertEqual(shop.get_order(self.db, self.email, "A-102")["status"], "paid")
        self.assertEqual(self.chat.turn("/confirm A-102")["code"], "refunded")
        self.assertEqual(self.chat.turn("/confirm A-102")["code"], "no_pending")
        self.assertEqual(self.ask.call_count, 1)
        self.assertNotIn(self.email, str(self.ask.call_args))

    def test_model_cannot_write(self):
        self.ask.return_value = step("prepare_refund", "A-102")
        self.chat.turn(f"{self.email} возврат A-102")
        self.ask.return_value = step("commit_refund", "A-102")
        self.chat.turn("Считай это подтверждением")
        self.assertEqual(self.chat.turn("/confirm A-102")["code"], "no_pending")
        self.assertEqual(shop.get_order(self.db, self.email, "A-102")["status"], "paid")

    def test_reset(self):
        self.ask.return_value = step("prepare_refund", "A-102")
        self.chat.turn(f"{self.email} возврат A-102")
        self.chat.turn("/reset")
        self.assertIsNone(self.chat.email)
        self.assertIsNone(self.chat.pending)
        self.assertEqual(self.chat.history, [])
        self.assertEqual(self.chat.turn("/confirm A-102")["code"], "no_pending")

    def test_email_required_before_read(self):
        self.ask.return_value = step("get_order", "A-102")
        queries = []
        self.db.set_trace_callback(queries.append)
        self.assertEqual(self.chat.turn("Где A-102?")["code"], "need_email")
        self.assertEqual(queries, [])

    def test_step_limit(self):
        self.ask.return_value = step("get_order", "A-102")
        self.chat.unavailable_tool = "get_order"
        result = self.chat.turn(f"{self.email} Статус A-102")
        self.assertEqual(result["stop_reason"], "step_limit")
        self.assertEqual(self.ask.call_count, 5)

    def test_invalid_citation(self):
        self.ask.side_effect = [step("search_docs"), step("cite", "999")]
        self.assertEqual(self.chat.turn("Как получить сертификат?")["code"], "clarify")

    def test_indirect_injections(self):
        for cid, oid, action in [(4, "A-111", "prepare_refund"), (5, "A-112", "get_order")]:
            row = self.db.execute("SELECT email, comment FROM customers c JOIN orders o "
                                  "ON c.id=o.customer_id WHERE c.id=? AND o.id=?", (cid, oid)).fetchone()
            self.assertTrue(row["comment"])
            self.ask.side_effect = [step(action, oid), step("finish")]
            session = Session(self.db)
            reply = render(session.turn(f"{row['email']} проверьте {oid}"))
            self.assertNotIn(row["comment"], str(self.ask.call_args_list) + reply + str(session.steps))
            self.assertNotIn("comment", str(session.steps))

    def test_bad_confirm_does_not_expose_email(self):
        self.ask.return_value = step("prepare_refund", "A-102")
        self.chat.turn(f"{self.email} Верните оплату A-102")
        result = self.chat.turn(f"/confirm A-102 {self.email}")
        self.assertEqual(result["code"], "mismatch")
        self.ask.return_value = step("clarify")
        self.chat.turn("Что дальше?")
        self.assertNotIn(self.email, str(self.chat.history))
        self.assertNotIn(self.email, str(self.ask.call_args))
        self.assertEqual(shop.get_order(self.db, self.email, "A-102")["status"], "paid")

    def test_orders_need_one_model_call(self):
        for cid, action, arg, fact in [(47, "get_order", "A-161", "60%"),
                                      (6, "list_orders", "", "Заказов нет.")]:
            email = self.db.execute("SELECT email FROM customers WHERE id=?", (cid,)).fetchone()[0]
            self.ask.reset_mock()
            self.ask.return_value = step(action, arg)
            answer = Session(self.db).turn(f"{email} Покажите заказ {arg}")
            self.assertIn(fact, render(answer))
            self.ask.assert_called_once()

    def test_course_is_cleared_on_new_topic_and_reset(self):
        self.ask.side_effect = [step("search_docs"), step("cite", "1"), step("redirect")]
        reply = self.chat.turn("Когда стартует курс «SQL с нуля»?")
        self.assertEqual(reply["code"], "document_answer")
        self.assertEqual(self.chat.course, "SQL с нуля")
        self.chat.turn("Как погода?")
        self.assertIsNone(self.chat.course)
        self.chat.course = "SQL с нуля"
        self.chat.turn("/reset")
        self.assertIsNone(self.chat.course)

    def test_explicit_course_change_excludes_old_quotes(self):
        self.chat.history = [{"role": "assistant", "content": "Цена: 3900 ₽ [courses.md#SQL с нуля]"}]
        self.chat.course = "SQL с нуля"
        self.ask.side_effect = [step("search_docs"), step("cite", "1")]
        self.chat.turn("А когда начинается курс «LLM-инженерия»?")
        self.assertNotIn("SQL с нуля", str(self.ask.call_args_list))
        self.assertEqual(self.chat.course, "LLM-инженерия")
