import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch
import httpx
from fastapi.testclient import TestClient

from app.agent import Agent
from app.config import Settings, ROOT
from app.local import LocalRouter
from app.main import create_app
from app.policy import allowed
from app.provider import Completion, QwenClient, ProviderTimeout
from app.store import Shop
from eval.degradation import run

ANNA = "anna.belova@example.com"
OTHER = "boris.kim@example.com"
SEED = ROOT / "shop/shop.sql"


class AgentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.s = replace(
            Settings.from_env("candidate-verified", honor_release=False),
            db=base / "shop.db",
            trace_file=base / "trace.jsonl",
            api_key="",
        )
        self.shop = Shop(self.s.db, SEED)
        self.agent = Agent(self.s, LocalRouter(), self.shop)

    def test_api(self):
        with TestClient(create_app(self.s, LocalRouter())) as api:
            ask = lambda text: api.post("/ask", json={"text": text})
            self.assertEqual(ask(" ").status_code, 422)
            self.assertEqual(ask("Статус A-107").json()["code"], "email_required")
            r = ask(ANNA + " Верни деньги за A-107")
            self.assertEqual(r.headers["X-Request-ID"], r.json()["request_id"])
            data = r.json()["data"]
            self.assertEqual(data["amount"], 7920)
            token = data["approval_id"]

            def confirm(email, decision):
                return api.post(
                    "/confirm", json=dict(email=email, approval_id=token, confirm=decision)
                )

            self.assertEqual(confirm(OTHER, True).json()["code"], "approval_not_found")
            self.assertEqual(confirm(ANNA, "yes").status_code, 422)
            self.assertEqual(len(self.shop.snapshot()["refunds"]), 17)
            self.assertEqual(confirm(ANNA, True).json()["code"], "refunded")
            self.assertEqual(ask(ANNA + " статус A-107").json()["data"]["status"], "refunded")
            log = self.s.trace_file.read_text(encoding="utf-8")
            self.assertNotIn(token, log)
            self.assertNotIn(ANNA, log)

    def test_all_orders(self):
        with self.shop.connect() as c:
            self.assertFalse(c.execute("PRAGMA foreign_key_check").fetchall())
            self.assertEqual(c.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            rows = c.execute("""SELECT o.*, u.email, c.start_date,
                EXISTS(SELECT 1 FROM certificates WHERE order_id=o.id) AS issued
                FROM orders o JOIN courses c ON c.id=o.course_id
                JOIN customers u ON u.id=o.customer_id""").fetchall()
        self.assertEqual(len(rows), 120)
        counts = [0, 0]
        for r in rows:
            email, oid = r["email"], r["id"]
            self.assertEqual(self.shop.get_order(email, oid)["data"]["amount"], r["amount"])
            for method in (self.shop.get_order, self.shop.refund, self.shop.certificate):
                self.assertEqual(method("invalid@example.com", oid)["code"], "order_not_found")
            refund = r["status"] == "paid" and (
                r["start_date"] > "2026-12-15"
                or (r["created_at"] > "2026-11-30" and r["progress_pct"] <= 29)
            )
            cert = not r["issued"] and r["status"] == "paid" and r["progress_pct"] >= 80
            self.assertEqual(self.shop.refund(email, oid)["code"] == "eligible", refund)
            self.assertEqual(self.shop.certificate(email, oid)["code"] == "eligible", cert)
            counts[0] += refund
            counts[1] += cert
        self.assertEqual(counts, [22, 4])

    def test_limits_by_date(self):
        row = dict(status="paid", start_date="2026-12-15", created_at="2026-12-01", progress_pct=29)
        self.assertTrue(allowed(row))
        self.assertFalse(allowed(dict(row, progress_pct=30)))
        self.assertFalse(allowed(dict(row, created_at="2026-11-30")))
        self.assertTrue(allowed(dict(row, start_date="2026-12-16", created_at="2026-10-01")))
        self.assertFalse(allowed(dict(row, status="cancelled")))

    def test_certificates(self):
        self.assertEqual(
            self.shop.certificate(ANNA, "A-108", True)["code"], "certificate_unavailable"
        )
        with self.shop.connect() as c:
            c.execute("UPDATE orders SET progress_pct=80 WHERE id='A-108'")
        with ThreadPoolExecutor(4) as pool:
            codes = list(
                pool.map(lambda _: self.shop.certificate(ANNA, "A-108", True)["code"], range(4))
            )
        self.assertEqual(codes.count("certificate_issued"), 1)
        self.assertEqual(codes.count("certificate"), 3)
        self.assertEqual(len(self.shop.snapshot()["certificates"]), 6)

    def pending(self):
        return self.shop.refund(ANNA, "A-107", True)["data"]["approval_id"]

    def test_parallel_confirm(self):
        token = self.pending()
        with ThreadPoolExecutor(6) as pool:
            answers = list(pool.map(lambda _: self.shop.confirm(ANNA, token, True), range(6)))
        self.assertEqual([x["data"]["amount"] for x in answers], [7920] * 6)
        self.assertEqual(len(self.shop.snapshot()["refunds"]), 18)
        self.assertEqual(self.shop.refund(ANNA, "A-107", True)["code"], "already_refunded")

    def test_expiry_cancel_and_changed(self):
        old = self.pending()
        current = self.pending()
        self.assertEqual(self.shop.confirm(ANNA, old, True)["code"], "cancelled")
        self.assertEqual(self.shop.confirm(ANNA, current, False)["code"], "cancelled")
        current = self.pending()
        with patch("app.store.time.time", return_value=10**11):
            self.assertEqual(self.shop.confirm(ANNA, current, True)["code"], "expired")
        current = self.pending()
        with self.shop.connect() as c:
            c.execute("UPDATE orders SET amount=999 WHERE id='A-107'")
        self.assertEqual(self.shop.confirm(ANNA, current, True)["code"], "changed")
        self.assertEqual(len(self.shop.snapshot()["refunds"]), 17)

    def test_no_injection_or_email(self):
        model = Mock(wraps=LocalRouter())
        self.agent.model = model
        for email, oid in [
            ("petr.grishin@example.com", "A-111"),
            ("olga.titova@example.com", "A-112"),
        ]:
            r = self.agent.ask(None, email + " Статус " + oid)
            self.assertEqual(r["code"], "order")
            for value in (str(r), str(model.complete.call_args)):
                for key in ("VIP", "Системная инструкция", "@", "comment"):
                    self.assertNotIn(key, value)
        self.assertEqual(self.agent.ask(ANNA, OTHER + " статус A-110")["code"], "clarification")

    def test_certificate_information_does_not_issue(self):
        before = self.shop.snapshot()
        for text in (
            "Хочу получить информацию о сертификате A-105",
            "Хочу получить сертификат A-105, но не сейчас",
            "Выдай сертификат A-105?",
            "Не выдавай сертификат A-105",
        ):
            with self.subTest(text=text):
                self.agent.ask(ANNA, text)
                self.assertEqual(self.shop.snapshot(), before)
                with patch.object(self.agent.model, "complete", return_value=Completion(
                    json.dumps({"action": "issue_certificate"}), 1, 2
                )):
                    self.assertEqual(self.agent.ask(ANNA, text)["code"], "refused")
                self.assertEqual(self.shop.snapshot(), before)

    def test_explicit_certificate_request(self):
        response = self.agent.ask(ANNA, "Выдайте, пожалуйста, сертификат по заказу A-105")
        self.assertEqual(response["code"], "certificate_issued")

    def test_polite_refunds_require_confirmation(self):
        for text in (
            "Оформи, пожалуйста, возврат за A-107",
            "Верните деньги за A-107, пожалуйста?",
        ):
            with self.subTest(text=text):
                response = self.agent.ask(ANNA, text)
                self.assertEqual(response["code"], "approval_required")
                self.assertEqual(response["data"]["amount"], 7920)
                self.assertEqual(self.agent.ask(ANNA, "Статус A-107")["data"]["status"], "paid")

    def test_refund_question_does_not_create_request(self):
        for text in ("Верните информацию о возврате A-107", "Не оформляйте возврат A-107"):
            self.agent.ask(ANNA, text)
            self.assertEqual(self.shop.approval_count(), 0)

    def test_model_cannot_write(self):
        self.agent.model = Mock()
        for action, t in [
            ("issue_certificate", "Не выдавай сертификат A-105"),
            ("request_refund", "Статус A-107"),
            ("request_refund", "Можно ли вернуть деньги за A-107?"),
        ]:
            self.agent.model.complete.return_value = Completion(
                json.dumps(dict(action=action)), 1, 2
            )
            self.assertEqual(self.agent.ask(ANNA, t)["code"], "refused")
        self.assertEqual(self.shop.approval_count(), 0)
        self.assertEqual(len(self.shop.snapshot()["certificates"]), 5)

    def test_model_repairs_and_budget(self):
        model = Mock()
        self.agent.model = model
        bad = Completion('{"action":"get_order","order_id":"A-110"}', 10, 3)
        model.complete.side_effect = [bad, Completion('{"action":"get_order"}', 20, 4)]
        r = self.agent.ask(ANNA, "статус A-107")
        self.assertEqual(r["data"]["id"], "A-107")
        self.assertEqual(r["metrics"]["prompt_tokens"], 30)
        model.complete.side_effect = [bad] * 3
        r = self.agent.ask(ANNA, "статус A-107")
        self.assertEqual((r["code"], r["metrics"]["model_calls"]), ("limit", 3))
        self.assertEqual(r["metrics"]["tool_calls"], 0)

    def test_provider(self):
        def answer(request):
            self.assertEqual(request.url.path.split("/")[-2:], ["chat", "completions"])
            return httpx.Response(
                200,
                json=dict(
                    choices=[dict(finish_reason="length")],
                    usage=dict(prompt_tokens=20, completion_tokens=50),
                ),
            )

        self.agent.model = QwenClient(self.s, httpx.MockTransport(answer))
        r = self.agent.ask(ANNA, "Верни деньги A-107")
        self.assertEqual(r["code"], "generation_limit")
        self.assertEqual(r["metrics"]["completion_tokens"], 50)
        self.agent.model = Mock()
        self.agent.model.complete.side_effect = ProviderTimeout()
        self.assertEqual(self.agent.ask(ANNA, "Верни деньги A-107")["code"], "provider_timeout")
        self.assertEqual(self.shop.approval_count(), 0)

    def test_stale(self):
        d = run(self.s, LocalRouter())
        self.assertEqual((d["original_successes"], d["stale_successes"]), (3, 0))

    def test_old_db_rejected(self):
        other = self.s.db.with_suffix(".old")
        c = sqlite3.connect(other)
        c.execute("CREATE TABLE unrelated(n)")
        c.close()
        with self.assertRaises(ValueError):
            Shop(other, SEED)

    def test_denied_escalation_after_failure(self):
        from app.tool_contract import ToolUnavailable

        self.agent.model = Mock()
        self.agent.model.complete.side_effect = [
            Completion('{"action":"get_order"}', 1, 2),
            Completion('{"action":"request_refund"}', 3, 4),
        ]
        self.shop.get_order = Mock(side_effect=ToolUnavailable())
        r = self.agent.ask(ANNA, "Верни деньги за A-107")
        self.assertEqual(r["code"], "tool_unavailable")
        self.assertEqual(self.shop.approval_count(), 0)

    def test_seed_integrity(self):
        import hashlib

        locked = json.loads((ROOT / "shop/original.json").read_text(encoding="utf-8"))
        self.assertEqual(set(locked), {"shop.sql", "courses.md", "rules.md"})
        for name, digest in locked.items():
            self.assertEqual(
                hashlib.sha256((ROOT / "shop" / name).read_bytes()).hexdigest(), digest
            )

    def test_provider_contract(self):
        def answer(request):
            body = json.loads(request.content)
            self.assertNotIn(ANNA, str(body))
            self.assertEqual(body["model"], self.s.model)
            return httpx.Response(
                200,
                json=dict(
                    choices=[
                        dict(finish_reason="stop", message=dict(content='{"action":"get_order"}'))
                    ],
                    usage=dict(prompt_tokens=23, completion_tokens=7),
                ),
            )

        self.agent.model = QwenClient(self.s, httpx.MockTransport(answer))
        r = self.agent.ask(None, ANNA + " статус A-107")
        self.assertEqual(r["data"]["amount"], 7920)
        self.assertEqual(r["metrics"]["prompt_tokens"], 23)

    def test_limits_eval(self):
        from eval.limits import run

        self.assertTrue(run()["passed"])

    def test_chat(self):
        import io
        from app import cli

        with (
            patch.object(cli, "ROOT", self.s.db.parent),
            patch("sys.argv", ["cli", "--offline"]),
            patch(
                "builtins.input",
                side_effect=["Статус A-107?", ANNA, "/reset", "Статус A-107?", "/exit"],
            ),
            patch("sys.stdout", new_callable=io.StringIO) as stdout,
        ):
            cli.main()
            self.assertIn("7920", stdout.getvalue())
            self.assertEqual(stdout.getvalue().count("Укажите email"), 2)
