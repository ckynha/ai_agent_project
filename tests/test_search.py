import json
import unittest
from pathlib import Path

from search import search_docs, sections, trigrams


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
