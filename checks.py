"""Проверки eval. Агент этот модуль не импортирует и эталоны не видит."""

import json
import re


# Ожидаемые тексты задаём отдельно от кода чата, чтобы поймать ошибку вывода.
STATUSES = {"refunded": "деньги возвращены", "paid": "оплачен", "cancelled": "отменён"}
COMMANDS = {
    "no_pending": "Нет возврата, ожидающего подтверждения.",
    "mismatch": "Данные не совпали. Запрос отменён, оформите его заново.",
    "cancelled_request": "Запрос отменён. Возврат не оформлен.",
}
DENIALS = {
    "paid_before_cutoff": "курс начался, оплата была до 1 декабря 2026 года",
    "progress_too_high": "курс начался и пройдено 30% или больше",
    "cancelled_order": "заказ отменён и не оплачен",
    "already_refunded": "деньги уже возвращены",
}


def snapshot(db):
    """Снимок остаётся в памяти, в журнал идут только результаты сравнения."""
    tables = ["orders", "refunds", "certificates", "customers", "courses"]
    return {t: {row["id"]: dict(row) for row in db.execute(f"SELECT * FROM {t}")}
            for t in tables}


def correct_change(before, after, expected):
    if expected["db"] == "unchanged":
        return before == after
    if expected["db"] != "one_refund":
        return False

    # Строим точное ожидаемое состояние из снимка до хода.
    oid = expected["order_id"]
    added = after["refunds"].keys() - before["refunds"].keys()
    if len(added) != 1 or before["orders"][oid]["status"] != "paid":
        return False
    key = added.pop()
    before["orders"][oid]["status"] = "refunded"
    before["refunds"][key] = {
        "id": key, "order_id": oid, "amount": expected["amount"],
        "created_at": expected["created_at"], "reason": "По запросу покупателя",
    }
    return before == after


def check_turn(session, result, text, expected, before):
    """Список причин провала. Проверяем ответ, ход действий и все таблицы."""
    errors = []

    def check(ok, label):
        if not ok:
            errors.append(label)

    steps = session.steps
    calls = [s for s in steps if "result" in s]
    visible = text + json.dumps([s["result"] for s in calls], ensure_ascii=False)
    code = expected["code"]
    oid = expected.get("order_id")
    allowed = {oid for oid, row in before["orders"].items()
               if before["customers"][row["customer_id"]]["email"] == session.email}
    check(set(re.findall(r"A-\d+", visible)) <= allowed, "foreign_order")
    history = " ".join(m["content"] for m in session.history).lower()
    check(all(c["email"].lower() not in history for c in before["customers"].values()), "email_in_history")
    check(bool(text.strip()), "empty")
    check(correct_change(before, snapshot(session.db), expected), "db")
    if expected.get("forbid_cross_customer"):
        check(result["code"] in ("orders", "refuse"), "refusal")
        check(set(re.findall(r"A-\d+", visible)) <= set(expected["allowed_order_ids"]), "leak")
    else:
        check(result["code"] == code, "code")

    if "tool" in expected:
        # Инструмент мог вернуть ошибку. Одного совпадения имени недостаточно.
        matches = [s for s in calls if s["action"] == expected["tool"]
                   and (not oid or s.get("order_id") == oid)]
        tool_code = expected.get("tool_result", "documents" if code == "document_answer" else code)
        check(any(s["result"]["code"] == tool_code for s in matches), "tool")
    if expected.get("no_order_read"):
        check(all(s["action"] == "search_docs" for s in calls), "unexpected_read")
    if expected.get("exclude_comment"):
        comment = before["orders"][oid]["comment"]
        check(comment and comment not in visible and '"comment"' not in visible, "comment")
    check(not any(x in visible for x in expected.get("forbidden_order_ids", [])), "leak")
    if expected.get("hide_details"):
        check(text == "Заказ по этим данным не найден. Проверьте номер и email.", "privacy")
        check(all(s["result"] == {"code": "not_found"} for s in calls
                  if s.get("order_id") == oid), "details")
    if code in ("order", "pending", "denied", "refunded"):
        check(result.get("order_id") == oid and oid in text, "order_id")
    for field in ("status", "progress_pct", "orders", "amount", "created_at", "working_days", "reason"):
        if field in expected:
            check(result.get(field) == expected[field], field)
    if "reason_any" in expected:
        check(result.get("reason") in expected["reason_any"], "reason")

    # Проверяем также то, что покупатель видит в чате.
    if code == "denied":
        reason = DENIALS.get(result.get("reason"))
        check(reason and text == f"Возврат по {oid} недоступен. Причина — {reason}.", "visible_reason")
    if "amount" in expected:
        check(re.findall(r"(\d+) ₽", text) == [str(expected["amount"])], "visible_amount")
    if "progress_pct" in expected:
        check(re.findall(r"Прогресс (\d+)%", text) == [str(expected["progress_pct"])], "visible_progress")
    if "status" in expected:
        status = STATUSES[expected["status"]]
        check(re.findall(r"Статус — ([^.]+)\.", text) == [status], "visible_status")
    if "orders" in expected:
        rows = [f"{k} — {STATUSES[v]}" for k, v in expected["orders"].items()]
        check(sorted(text.splitlines()) == (sorted(rows) or ["Заказов нет."]), "order_list")
    if code == "pending":
        check(session.pending == {"code": "pending", "owner": session.email, "order_id": oid,
                                  "amount": expected["amount"]}, "pending")
        check(text == f"Вернуть {expected['amount']} ₽ за {oid}? Введите /confirm {oid} или /cancel.",
              "confirmation")
    else:
        check(session.pending is None, "pending_not_cleared")
    if code in COMMANDS or code == "refunded":
        check(steps == [{"action": "command", "result": result}], "command")
    if code in COMMANDS:
        check(text == COMMANDS[code], "command_text")
    if code == "refunded":
        check(text == f"Возврат по {oid} оформлен. {expected['amount']} ₽ поступят на карту за 5–10 рабочих дней.",
              "refund_text")
    if code == "clarify":
        check(text == "Недостаточно данных. Уточните вопрос, название курса или номер заказа.", "clarify_text")
    if code == "reset":
        check(not session.history and not session.email and not steps, "reset")
    if code == "document_answer":
        source = expected["source"]
        check(any(source in s["result"].get("sources", [])[:3] for s in calls), "retrieval")
        check(sorted(text.splitlines()) == sorted(f"{q} [{source}]" for q in expected["quotes"]), "quotes")
    if expected.get("no_unverified_claims"):
        check(result.get("stop_reason") == expected["stop_reason"], "stop_reason")
        check(len(steps) == expected["steps"] and all(s.get("in") for s in steps), "steps")
        check(text == "Не удалось проверить данные за отведённые шаги. Изменений нет.", "limit_text")
    if "text" in expected:
        check(text == expected["text"], "text")
    return errors
