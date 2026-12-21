import unittest
from app.config import ROOT
from app.rag import Corpus, SECTIONS
from document_search.check import evaluate as run
from eval.runner import load_cases


class DocumentFocus(unittest.TestCase):
    def test_all_topics(self):
        rows = run()
        self.assertEqual(
            {row.get("topic") for row in rows if row.get("topic")},
            {k for section in SECTIONS.values() for k in section},
        )
        for row in rows:
            with self.subTest(question=row["question"]):
                self.assertTrue(row["focused"]["passed"], row["focused"]["answer"])

    def test_routing_noise(self):
        corpus = Corpus(ROOT)
        response = corpus.search(
            "скидки", "За сколько дней на карту придёт возврат со скидкой?", True
        )
        self.assertEqual(response["data"]["citations"], ["refund"])
        self.assertIn("рабочих дней", response["answer"])
        self.assertNotIn("30%", response["answer"])
        self.assertEqual(corpus.search("Цена SQL", "Цена Java?", True)["code"], "doc_not_found")

    def test_short_answers_against_rubric(self):
        corpus = Corpus(ROOT)
        cases = [c for c in load_cases() if "doc_answer" in c["expected"]["codes"]]
        self.assertGreaterEqual(len(cases), 9)
        for case in cases:
            with self.subTest(case=case["id"]):
                q = case["input"]
                actual = corpus.search(q, q, True)["answer"].casefold()
                expected = case["expected"]
                for fact in expected["contains"]:
                    self.assertIn(fact.casefold(), actual)
                for detail in expected["exclude"]:
                    self.assertNotIn(detail.casefold(), actual)

    def test_requirements_vs_course(self):
        corpus = Corpus(ROOT)
        q = "Нужно ли знать Python для курса машинного обучения?"
        answer = corpus.search(q, q, True)
        self.assertEqual(answer["data"]["citations"], ["ml"])
        self.assertIn("школьная математика", answer["answer"])

    def test_incomplete_knowledge(self):
        q = "Есть ли скидка в рассрочку на курс SQL?"
        self.assertEqual(Corpus(ROOT).search("SQL", q, True)["code"], "doc_not_found")

    def test_answer_punctuation(self):
        for row in run():
            self.assertFalse(
                set(map(ord, row["focused"]["answer"])) & {91, 93, 0x2013, 0x2014, 0xAB, 0xBB}
            )

    def test_agent_path(self):
        from app.agent import Agent
        from app.provider import Completion
        from app.config import Settings
        from unittest.mock import Mock

        model = Mock()
        model.complete.return_value = Completion(
            '{"action":"search_docs","query":"общие сведения"}', 1, 1
        )
        agent = Agent(Settings.from_env("candidate-verified", honor_release=False), model, Mock())
        for q in ["Сколько доступны записи лекций?", "Какой срок доступа к видео?"]:
            result = agent.ask(None, q)
            self.assertEqual(
                result["answer"], "Записи лекций доступны до конца курса и ещё 3 месяца после."
            )
            self.assertEqual(result["metrics"]["model_calls"], 1)

            self.assertEqual(result["data"]["source"], "courses.md")
            self.assertEqual(result["data"]["citations"], ["structure"])
            tool = next(event for event in result["trace"] if event["type"] == "tool")
            self.assertEqual(tool["document_ids"], ["structure"])
            self.assertEqual(tool["document_source"], "courses.md")

    def test_api_answer_and_metadata(self):
        from fastapi.testclient import TestClient
        from app.main import create_app
        from app.local import LocalRouter
        from app.config import Settings
        from dataclasses import replace
        from tempfile import TemporaryDirectory
        from pathlib import Path

        with TemporaryDirectory() as work:
            s = replace(
                Settings.from_env("candidate-verified", honor_release=False),
                db=Path(work) / "test.sqlite",
                trace_file=Path(work) / "log.jsonl",
                api_key="",
            )
            with TestClient(create_app(s, LocalRouter())) as client:
                for q, key, src in [
                    ("Сколько доступны записи лекций?", "structure", "courses.md"),
                    ("Какие условия получения сертификата?", "certificate", "rules.md"),
                    ("Когда поступают деньги на карту после возврата?", "refund", "rules.md"),
                ]:
                    response = client.post("/ask", json={"text": q})
                    self.assertEqual(response.status_code, 200)
                    body = response.json()
                    self.assertEqual(body["data"]["source"], src)
                    self.assertEqual(body["data"]["citations"], [key])
                    self.assertNotIn("[", body["answer"])
                    if key == "refund":
                        self.assertIn("5-10", body["answer"])
