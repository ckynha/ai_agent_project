import json
import unittest
from pathlib import Path

from search import COURSES, prepare_query, search_docs, sections, trigrams


class SearchTests(unittest.TestCase):
    def test_sections(self):
        self.assertEqual(len(list(sections())), 15)

    def test_normalization(self):
        self.assertEqual(trigrams("Ещё, КУРС! курс"), {"еще", "кур", "урс"})
        self.assertEqual(search_docs("я и ты?"), [])

    def test_body_search(self):
        self.assertEqual(search_docs("matplotlib", "v0"), [])
        course = search_docs("matplotlib")[0]
        self.assertEqual(course["source"], "courses.md#Python для анализа данных")
        self.assertIn("Jupyter", course["text"])
        self.assertNotIn("Сегодня", course["text"])

    def test_rules(self):
        rule = search_docs("Срок возврата")[0]
        self.assertEqual(rule["source"], "rules.md#Возврат")
        self.assertIn("15 декабря 2026", rule["text"])
        self.assertIn("5–10 рабочих дней", rule["text"])
        # «онл» встречается только во вступлении к правилам.
        self.assertEqual(search_docs("онл"), [])

    def test_top_three(self):
        path = Path(__file__).resolve().parents[1] / "eval_cases.jsonl"
        cases = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        turns = [case["turns"][0] for case in cases if case["group"] == "rag" and case["id"].startswith("C")]
        self.assertEqual(len(turns), 5)
        for version, expected in (("v0", 3), ("v1", 5)):
            with self.subTest(version=version):
                hits = 0
                for turn in turns:
                    results = search_docs(turn["user"], version)
                    self.assertLessEqual(len(results), 3)
                    if turn["expect"]["source"] in [r["source"] for r in results]:
                        hits += 1
                self.assertEqual(hits, expected)

    def test_follow_up_never_returns_a_different_course(self):
        for course in COURSES:
            for question in ("А сколько он стоит?", "И какая у него цена?", "Кто преподаватель?",
                             "А сколько будет стоить?", "А сколько часов в неделю?", "А когда он стартует?"):
                query, selected = prepare_query(question, course)
                self.assertEqual(selected, course)
                docs = search_docs(query, course=selected)
                titles = {r["source"].split("#")[1] for r in docs}
                self.assertEqual(titles & COURSES, {course})

    def test_missing_ambiguous_or_new_course(self):
        self.assertEqual(prepare_query("Сколько он стоит?"), ("", None))
        self.assertEqual(prepare_query("Цена Python?", "SQL с нуля"), ("", None))
        self.assertEqual(prepare_query("Сколько стоит SQL с нуля и Git?"), ("", None))
        self.assertEqual(prepare_query("Цена курса «Продвинутый Python»?")[1], "Продвинутый Python")
        self.assertEqual(prepare_query("Сколько стоит курс о музыке?", "SQL с нуля"), ("", None))
        self.assertEqual(prepare_query("Сколько стоит Git?", "SQL с нуля")[1], "Git для команды")
        self.assertEqual(prepare_query("Как получить сертификат?", "SQL с нуля")[1], None)

    def test_financial_synonyms(self):
        for text in ["Когда вернут оплату?", "Когда зачислят средства?", "Срок поступления денег?"]:
            query, _ = prepare_query(text)
            self.assertEqual(search_docs(query)[0]["source"], "rules.md#Возврат")
        other = "Когда меня зачислят на курс?"
        self.assertEqual(prepare_query(other), (other, None))
