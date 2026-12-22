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


# У конкретного курса в каталоге есть строка с ценой, у общей главы её нет.
COURSES = {title for name, title, body, _ in sections() if name == "courses.md" and "- Цена:" in body}


def prepare_query(text, previous=None):
    """Вернуть вопрос для поиска и название курса. Пустой вопрос означает «уточнить»."""
    question = text.lower()
    words = set(re.findall(r"\w+", question))
    named = [title for title in COURSES if title.lower() in question]
    if not named:
        # «SQL» однозначен, а «Python» встречается в двух заголовках.
        names = set(re.findall(r"[a-z]+", question))
        named = [title for title in COURSES if names.intersection(re.findall(r"[a-z]+", title.lower()))]
    if len(named) > 1:
        return "", None
    course = named[0] if named else None
    # Подставляем предыдущий курс только в короткую реплику без новой темы.
    follow_up = {"а", "и", "его", "него", "у", "он", "по", "этому", "на", "нём", "этот", "курс",
                 "какая", "какой", "сколько", "стоит", "цена", "стоимость", "нагрузка", "часов",
                 "кто", "преподаватель", "когда", "старт", "начинается", "заканчивается"}
    if not course and words and words <= follow_up:
        course = previous
    if not course and words.intersection({"стоит", "цена", "стоимость", "почём"}):
        return "", None
    if course and course.lower() not in question:
        text = f"Курс «{course}». {text}"
    if re.search(r"\b(средств|денег|деньг|карт|оплат)", question) and re.search(
            r"\b(обратно|зачисл|верн|поступ)", question):
        text += " (возврат денег на карту)"
    return text, course


def search_docs(query, version="v1", course=None):
    """Вернуть до трёх разделов с наибольшим числом совпадений."""
    if version not in ("v0", "v1"):
        raise ValueError("Ожидается версия v0 или v1")

    terms = trigrams(query)
    matches = []
    for name, title, body, intro in sections():
        if course and title in COURSES and title != course:
            continue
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
