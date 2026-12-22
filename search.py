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


PRICE_WORDS = set("стоит стоят стоить цена цену цены стоимость почём почем".split())
FOLLOW_UP = PRICE_WORDS | set("""
    а и его него у он это этот этого нём нем на по в за курс курса курсе курсу этому
    будет какие какая какой сколько часов неделю недель нагрузка кто преподаватель ведёт ведет
    когда старт стартует начинается заканчивается длится там пожалуйста подскажите
""".split())


def prepare_query(text, previous=None):
    """Вернуть вопрос для поиска и название курса. Пустой вопрос означает «уточнить»."""
    question = text.lower()
    words = set(re.findall(r"\w+", question))
    named = {title for title in COURSES if title.lower() in question}
    # Убираем полные названия, чтобы в «Продвинутом Python» не найти два курса.
    rest = question
    for title in named:
        rest = rest.replace(title.lower(), " ")
    names = set(re.findall(r"[a-z]+", rest))
    named.update(title for title in COURSES if names.intersection(re.findall(r"[a-z]+", title.lower())))
    if len(named) > 1:
        return "", None
    course = named.pop() if named else None
    if not course and words and words <= FOLLOW_UP:
        course = previous
    if not course and (words & PRICE_WORDS or words <= FOLLOW_UP):
        return "", None
    if course and course.lower() not in question:
        text = f"Курс «{course}». {text}"
    money = re.search(r"\b(средств|денег|деньг|карт|оплат)", question)
    if money and re.search(r"\b(обратно|зачисл|верн|поступ)", question):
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
