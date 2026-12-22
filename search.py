"""Поиск по разделам правил и каталога курсов."""

import re
from pathlib import Path


def trigrams(text):
    """Уникальные тройки букв или цифр внутри слов. «Курс» даёт «кур» и «урс»."""
    words = re.findall(r"[а-яa-z0-9]+", text.lower().replace("ё", "е"))
    result = set()
    for word in words:
        for i in range(len(word) - 2):
            result.add(word[i:i + 3])
    return result


def sections():
    for name in ("rules.md", "courses.md"):
        text = Path(__file__).with_name(name).read_text(encoding="utf-8")
        intro, *parts = re.split(r"^## ", text, flags=re.MULTILINE)
        for part in parts:
            title, body = part.split("\n", 1)
            yield name, title, body.strip(), intro.strip()


def search_docs(query, version="v1"):
    """Вернуть до трёх разделов с наибольшим числом совпадений."""
    if version not in ("v0", "v1"):
        raise ValueError("Ожидается версия v0 или v1")

    terms = trigrams(query)
    matches = []
    for name, title, body, intro in sections():
        score = len(terms & trigrams(title))
        if version == "v1":
            score = 2 * score + len(terms & trigrams(body))
        if score:
            matches.append((score, f"{name}#{title}", body, intro))

    # Больше совпадений — выше в списке. При равенстве сортируем по источнику.
    matches.sort(key=lambda item: (-item[0], item[1]))
    results = []
    for _, source, body, intro in matches[:3]:
        # Дату прикладываем к ответу, чтобы она не влияла на поиск.
        if source.startswith("rules.md#"):
            body = intro + "\n\n" + body
        results.append({"source": source, "text": body})
    return results
