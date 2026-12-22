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
        result = json.load(response)
    step = json.loads(result["message"]["content"])
    return step, result["prompt_eval_count"], result["eval_count"]
