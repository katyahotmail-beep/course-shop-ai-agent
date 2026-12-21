"""Модель выбирает действие. Личность, номер и разрешение на запись задаются вне модели."""

import json
import re
import sqlite3
import time
import uuid
from .config import fingerprint, profile_config, prompt_for
from .provider import ProviderError, ProviderTimeout, GenerationLimitExceeded
from .tool_contract import TOOLS, ToolUnavailable, ids, identify, forbidden, write_intent
from .rag import Corpus
from .store import result


def action_content(content):
    return content.rsplit("</think>", 1)[-1].strip()


def parse_action(raw, text=""):
    return decode_action(action_content(raw), text)


def decode_action(raw, text):
    if raw.startswith("```") and raw.endswith("```"):
        raw = raw[3:-3].removeprefix("json").strip()
    action = json.loads(raw)
    if not isinstance(action, dict) or set(action) - {"action", "query"}:
        raise ValueError("Invalid fields")
    name = action.get("action")
    query = action.get("query", text)
    if not isinstance(name, str) or name not in TOOLS | {"support", "refuse"}:
        raise ValueError("Invalid action")
    if not isinstance(query, str) or len(query) > 2000:
        raise ValueError("Invalid query")
    return name, query or text


class Agent:
    def __init__(self, settings, model, shop, corpus=None):
        self.settings, self.model, self.shop = settings, model, shop
        self.profile = profile_config(settings.profile, settings.root)
        self.prompt = prompt_for(settings.profile, settings.root)
        self.corpus = corpus or Corpus.load(settings.root)
        self.version_snapshot = settings.version()
        self.version_fingerprint = fingerprint(self.version_snapshot)

    def execute(self, action, email, order_id, text, query):
        if action == "list_orders":
            return self.shop.list_orders(email)
        if action == "get_order":
            response = self.shop.get_order(email, order_id)
            if response.get("code") == "order" and (
                response["data"].get("id") != order_id or "amount" not in response["data"]
            ):
                raise ToolUnavailable()
            return response
        if action == "search_docs":
            return self.corpus.search(
                query, text, self.profile.get("prefer_request_keywords", False)
            )
        if action in {"get_certificate", "issue_certificate"}:
            return self.shop.certificate(email, order_id, action == "issue_certificate")
        if action in {"check_refund", "request_refund"}:
            return self.shop.refund(email, order_id, action == "request_refund")
        raise ValueError("Недопустимый инструмент")

    def _build_response(self, response, trace, start, text, request_id):
        calls = [event_record for event_record in trace if event_record["type"] == "model"]
        metrics = dict(
            latency_ms=round(1000 * (time.monotonic() - start), 2),
            input_chars=len(text or ""),
            output_chars=len(response["answer"]),
            model_calls=len(calls),
            tool_calls=sum(event_record["type"] == "tool" for event_record in trace),
            tool_retry_count=sum(event_record["status"] == "retry_read" for event_record in trace),
            tokens_estimated=any(event_record.get("estimated") for event_record in calls),
            cache_reported_calls=sum(
                event_record.get("cached_prompt_tokens") is not None for event_record in calls
            ),
            **{
                metric_name: sum(event_record.get(metric_name) or 0 for event_record in calls)
                for metric_name in (
                    "prompt_tokens",
                    "completion_tokens",
                    "cached_prompt_tokens",
                )
            },
        )
        if not metrics["cache_reported_calls"]:
            metrics["cached_prompt_tokens"] = None
        return dict(
            **response,
            metrics=metrics,
            trace=trace,
            request_id=request_id or uuid.uuid4().hex,
            version=self.settings.release_id or self.settings.profile,
            version_fingerprint=self.version_fingerprint,
        )

    def _action_rejection(self, action, text, email, numbers, attempt, trace):
        if attempt and action != "get_order":
            if action in TOOLS:
                trace.append(dict(type="guard", name=action, status="retry_scope"))
            return result("tool_unavailable", "Не удалось повторно проверить заказ.")
        if forbidden(text) or action == "refuse":
            if action in TOOLS:
                trace.append(dict(type="guard", name=action, status="denied"))
            return result("refused", "Действие недоступно. Напишите на support@example.com")
        if action == "support":
            return result("refused", "Напишите на support@example.com")
        if action == "search_docs" and not self.profile["rag"]:
            return result("no_answer", "Поиск отключён.")
        if action != "search_docs" and not email:
            return result("email_required", "Укажите email покупателя.")
        if action not in {"search_docs", "list_orders"} and len(numbers) != 1:
            return result("clarification", "Укажите один номер заказа.")
        if action == "list_orders" and (
            numbers or not re.search("заказы|заказов|покупк", text, re.I)
        ):
            return result("clarification", "Уточните запрос.")
        if action in {"issue_certificate", "request_refund"}:
            if not self.profile["hitl"] or write_intent(text) != action:
                trace.append(dict(type="guard", name=action, status="no_permission"))
                return result("refused", "Для действия нужна явная просьба владельца.")
        return None

    @staticmethod
    def _request_order_retry(messages, trace, tool, step, action):
        observation = (
            "Чтение не удалось. Разрешена одна повторная проверка get_order без изменения номера."
        )
        tool["observation_chars"] = len(observation)
        trace.append(dict(type="feedback", status="retry_read", name=action, step=step))
        messages.extend(
            [
                {"role": "assistant", "content": '{"action":"get_order"}'},
                {"role": "user", "content": observation},
            ]
        )

    def ask(self, email, text, request_id=None):
        start = time.monotonic()
        trace = []

        def finish(response):
            return self._build_response(response, trace, start, text, request_id)

        if not text.strip() or len(text) > 2000:
            return finish(result("invalid_input", "Введите от 1 до 2000 символов."))
        try:
            email, text = identify(text, email)
        except ValueError:
            return finish(result("clarification", "Укажите только один адрес покупателя."))
        if not text:
            return finish(result("clarification", "Какой у вас вопрос?"))
        numbers = ids(text)
        messages = [{"role": "system", "content": self.prompt}, {"role": "user", "content": text}]
        attempt = 0
        for step in range(1, self.profile["max_steps"] + 1):
            started_at = time.monotonic()
            event = dict(type="model", step=step, status="ok")
            trace.append(event)
            try:
                reply = self.model.complete(messages)
            except GenerationLimitExceeded as exc:
                reply = exc.completion
                event["status"] = "generation_limit"
            except ProviderError as exc:
                event["status"] = (
                    "provider_timeout" if isinstance(exc, ProviderTimeout) else "provider_error"
                )
                return finish(result(event["status"], "Не удалось получить ответ модели."))
            event.update(
                ms=round(1000 * (time.monotonic() - started_at), 2),
                prompt_tokens=reply.prompt_tokens,
                completion_tokens=reply.completion_tokens,
                estimated=reply.estimated,
                cached_prompt_tokens=reply.cached_prompt_tokens,
            )
            if event["status"] == "generation_limit":
                return finish(result("generation_limit", "Лимит токенов. Действие не выполнено."))
            try:
                raw = action_content(reply.content)
                action, query = decode_action(raw, text)
            except (ValueError, TypeError, KeyError, RecursionError):
                event["status"] = "invalid_action"
                messages.append({"role": "assistant", "content": raw[:500]})
                messages.append(
                    {
                        "role": "user",
                        "content": "Ошибка формата. Верни JSON только с action и query.",
                    }
                )
                if step > self.profile["max_retries"]:
                    break
                continue
            event["action"] = action
            rejection = self._action_rejection(action, text, email, numbers, attempt, trace)
            if rejection is not None:
                return finish(rejection)

            retries = self.profile.get("max_tool_retries", 0) if action == "get_order" else 0
            tool = dict(
                type="tool", step=step, name=action, attempt=attempt + 1, status="tool_unavailable"
            )
            trace.append(tool)
            started_at = time.monotonic()
            try:
                response = self.execute(action, email, numbers[0] if numbers else None, text, query)
            except (ToolUnavailable, sqlite3.Error):
                if attempt < retries and step < self.profile["max_steps"]:
                    attempt += 1
                    self._request_order_retry(messages, trace, tool, step, action)

                    continue
                if action in {"request_refund", "issue_certificate"}:
                    return finish(
                        result(
                            "operation_uncertain",
                            "Проверьте состояние заказа. Запись не повторялась.",
                        )
                    )
                return finish(result("tool_unavailable", "Не удалось проверить данные."))
            finally:
                tool["ms"] = round(1000 * (time.monotonic() - started_at), 2)
            tool.update(status=response["code"], result_chars=len(response["answer"]))
            if action == "search_docs":
                tool.update(
                    document_ids=response["data"].get("citations", []),
                    document_source=response["data"].get("source"),
                )
            if attempt:
                trace.append(dict(type="feedback", name=action, step=step, status="read_recovered"))
            return finish(response)
        trace.append(dict(type="limit", status="step_limit"))
        return finish(result("limit", "Не удалось выбрать действие за отведённое число шагов."))
