"""Один шаг модели. Ollama работает локально, зависимости только из Python."""

import json
from urllib.request import Request, urlopen

MODEL = "qwen3:4b-instruct-2507-q4_K_M"
URL = "http://127.0.0.1:11434/api/chat"
ACTIONS = ["list_orders", "get_order", "prepare_refund", "search_docs",
           "finish", "cite", "clarify", "refuse", "redirect"]

# Модель предлагает действие. Право на его выполнение проверяет приложение.
FORMAT = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ACTIONS},
        "arg": {"type": "string"},
    },
    "required": ["action", "arg"],
}


def ask(messages, model=MODEL):
    payload = {
        "model": model, "messages": messages, "format": FORMAT, "stream": False,
        "options": {"temperature": 0.2, "num_predict": 96, "num_ctx": 4096},
    }
    request = Request(URL, json.dumps(payload, ensure_ascii=False).encode(),
                      {"Content-Type": "application/json"})
    with urlopen(request, timeout=120) as response:
        try:
            result = json.load(response)
        except ValueError:
            return {"action": "invalid", "reason": "invalid_json"}, None, None
    if not isinstance(result, dict):
        return {"action": "invalid", "reason": "invalid_json"}, None, None
    # Даже прерванная генерация расходует токены.
    tin = result.get("prompt_eval_count")
    tout = result.get("eval_count")
    if result.get("done_reason") == "length":
        return {"action": "invalid", "reason": "length"}, tin, tout
    try:
        step = json.loads(result["message"]["content"])
    except (ValueError, KeyError, TypeError):
        return {"action": "invalid", "reason": "invalid_json"}, tin, tout
    if (not isinstance(step, dict) or step.get("action") not in ACTIONS
            or not isinstance(step.get("arg"), str)):
        return {"action": "invalid", "reason": "invalid_action"}, tin, tout
    return step, tin, tout
