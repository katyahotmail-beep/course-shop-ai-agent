"""Регрессионные проверки перефразировок отдельно от 111 контрольных вопросов."""

import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from fastapi.testclient import TestClient

from app.agent import Agent
from app.config import ROOT, Settings
from app.local import LocalRouter
from app.main import create_app
from app.provider import Completion
from app.rag import Corpus, SECTIONS


REPLAY = "А после окончания обучения я смогу пересматривать лекции?"
RECORDING_RULE = "Записи лекций доступны до конца курса и ещё 3 месяца после."
PROGRESS = "Я прошла 75% курса. Мне выдадут сертификат?"
RULE = "Сертификат можно получить, если курс оплачен и пройдено не менее 80% программы."


class Paraphrases(unittest.TestCase):
    def setUp(self):
        self.corpus = Corpus(ROOT)
        self.settings = Settings.from_env("candidate-verified", honor_release=False)
        self.shop = Mock()
        self.agent = Agent(self.settings, LocalRouter(), self.shop, self.corpus)

    def test_every_section(self):
        examples = [
            ("identity", "Что назвать, чтобы найти заказ?", "Без email"),
            ("refund", "Как долго ждать зачисления средств на карту?", "5-10 рабочих дней"),
            ("certificate", "Я уже прошла 75% курса. Мне положен сертификат?", "пока не выдаётся"),
            ("restrictions", "Разрешается переоформить курс на сестру?", "Не переносим"),
            ("structure", REPLAY, RECORDING_RULE),
            ("python", "На кого рассчитан курс Python для анализа данных?", "начинающим"),
            (
                "sql",
                "Во сколько обойдётся SQL и кто читает лекции?",
                "3900 ₽. Преподаватель: Тимур Ахмедов",
            ),
            ("docker", "Сколько оперативки нужно для Docker?", "8 ГБ"),
            ("ml", "Какая подготовка нужна перед машинным обучением?", "школьная математика"),
            ("git", "Сколько времени в неделю нужно уделять Git?", "2 часа в неделю"),
            ("statistics", "Что разберём на статистике?", "A/B-тесты"),
            ("agents", "Будет ли новогодний перерыв на курсе по агентам?", "лекций нет"),
            ("linux", "Где будем тренироваться на курсе Linux?", "виртуальной машине"),
            ("advanced", "Когда первое занятие по продвинутому Python?", "18 января 2027"),
            ("llm", "Когда финиш курса по LLM?", "28 марта 2027"),
        ]
        self.assertEqual({s for s, _, _ in examples}, {s for ids in SECTIONS.values() for s in ids})
        for section, question, fact in examples:
            with self.subTest(section=section):
                r = self.agent.ask(None, question)
                self.assertEqual(r["code"], "doc_answer")
                self.assertEqual(r["data"]["citations"], [section])
                self.assertIn(fact, r["answer"])
                self.assertFalse(set(map(ord, r["answer"])) & {91, 93, 171, 187, 8211, 8212})
        self.assertEqual(self.shop.mock_calls, [])

    def test_access_vs_schedule(self):
        for question in (
            REPLAY,
            "Могу ли я пересмотреть лекции SQL позже?",
            "Смогу вернуться к лекциям после курса?",
            "Когда закроют доступ к лекциям?",
            "Лекции останутся после выпуска?",
            "Как долго можно просматривать видео?",
            "Можно посмотреть лекцию повторно?",
        ):
            with self.subTest(question=question):
                self.assertEqual(self.agent.ask(None, question)["answer"], RECORDING_RULE)
        answer = self.agent.ask(None, "По каким дням выходят лекции?")["answer"]
        self.assertIn("понедельникам", answer)
        self.assertNotIn("месяца", answer)
        self.assertIn("8 ГБ", self.agent.ask(None, "Нужна ли видеокарта для LLM?")["answer"])

    def test_distinguish_similar_questions(self):
        for question, fact, extra in (
            ("В какие дни проходят лекции?", "понедельникам", "месяца"),
            (
                "Когда каникулы и будут ли лекции на курсе по агентам?",
                "лекций нет",
                "домашнее задание",
            ),
            ("Кто преподает на курсе Python для начинающих?", "Ольга Северина", "Старт"),
            ("Как долго нужно проходить курс?", "8 недель", "Нагрузка"),
            ("Через сколько вернут деньги?", "5-10 рабочих дней", "скидкой"),
            ("Сколько денег нужно заплатить за SQL?", "3900", "возврат"),
            ("Сколько платят за доступ к API на курсе агентов?", "входит в цену", "8900"),
        ):
            with self.subTest(question=question):
                answer = self.agent.ask(None, question)["answer"]
                self.assertIn(fact, answer)
                self.assertNotIn(extra, answer)

    def test_progress(self):
        self.assertEqual(self.agent.ask(None, "Как получить сертификат?")["answer"], RULE)
        for percent in ("0", "33", "75", "79,9", "80", "81", "100"):
            q = f"У меня прогресс {percent}%. Выдадут сертификат?"
            with self.subTest(q=q):
                r = self.agent.ask(None, q)
                self.assertEqual(r["data"]["citations"], ["certificate"])
                self.assertIn(f"При прогрессе {percent}%", r["answer"])
                if float(percent.replace(",", ".")) < 80:
                    self.assertIn("пока не выдаётся", r["answer"])
                    self.assertIn("не менее 80%", r["answer"])
                    self.assertIn("оплачен", r["answer"])
                else:
                    self.assertIn("если курс оплачен", r["answer"])
        self.assertIn(
            "пока не выдаётся",
            self.agent.ask(None, "Прошёл 70 процентов курса. Будет сертификат?")["answer"],
        )
        self.assertIn(
            "Один сертификат",
            self.agent.ask(None, "Сколько сертификатов можно получить?")["answer"],
        )
        self.assertEqual(self.shop.mock_calls, [])

    def test_no_assumptions(self):
        for q in (
            "Оплатила 75% курса, дадут сертификат?",
            "Осталось пройти 20% курса. Дадут сертификат?",
            "Прогресс 150%. Где сертификат?",
            "Я прошла от 70 до 95% курса. Дадут сертификат?",
            "Сдала 95% заданий, мне выдадут сертификат?",
            "У меня прогресс 45% или 90%. Будет сертификат?",
        ):
            with self.subTest(q=q):
                self.assertEqual(self.agent.ask(None, q)["answer"], RULE)
        for q in (
            "Как скачать записи лекций?",
            "Можно продлить доступ к видео?",
            "У лекций есть субтитры?",
            "Есть ли бумажный сертификат?",
            "Есть ли у вас приложение для iOS?",
        ):
            with self.subTest(q=q):
                self.assertEqual(self.corpus.search(q, q, True)["code"], "doc_not_found")
        self.assertEqual(self.shop.mock_calls, [])

    def test_mock_router(self):
        model = Mock()
        model.complete.return_value = Completion(
            '{"action":"search_docs","query":"обучение"}', 1, 1
        )
        agent = Agent(self.settings, model, self.shop)
        self.assertEqual(agent.ask(None, REPLAY)["answer"], RECORDING_RULE)
        self.assertIn("При прогрессе 75%", agent.ask(None, PROGRESS)["answer"])
        self.assertEqual(self.shop.mock_calls, [])

    def test_http_and_order_separation(self):
        with TemporaryDirectory() as work:
            settings = replace(
                self.settings,
                db=Path(work) / "temp.db",
                api_key="",
                trace_file=Path(work) / "requests.jsonl",
            )
            with TestClient(create_app(settings, LocalRouter())) as client:
                for q, expected, source in (
                    (REPLAY, RECORDING_RULE, "courses.md"),
                    (PROGRESS, "пока не выдаётся", "rules.md"),
                ):
                    r = client.post("/ask", json={"text": q})
                    self.assertEqual(r.status_code, 200)
                    self.assertIn(expected, r.json()["answer"])
                    self.assertEqual(r.json()["data"]["source"], source)
                    self.assertNotIn("[", r.json()["answer"])
                q = "Я прошла 100% курса. Можно получить сертификат по заказу A-107?"
                self.assertEqual(
                    client.post("/ask", json={"text": q}).json()["code"], "email_required"
                )
                r = client.post("/ask", json={"text": q, "email": "anna.belova@example.com"})
                self.assertEqual(r.json()["code"], "certificate_unavailable")
