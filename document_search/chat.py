"""Локальный чат с выбором пункта документа. Отдельная учебная база."""

from dataclasses import replace
import hashlib
import json
from pathlib import Path
from app.agent import Agent
from app.config import Settings, ROOT, fingerprint
from app.local import LocalRouter
from app.provider import Completion
from app.store import Shop
from app.telemetry import record_response
from app.tool_contract import identify
from app.rag import Corpus, topic


class Router(LocalRouter):
    def complete(self, messages):
        reply = super().complete(messages)
        text = messages[1]["content"]
        if json.loads(reply.content)["action"] == "support" and topic(text):
            return Completion(json.dumps({"action": "search_docs", "query": text}), 0, 0)
        return reply


def build(directory):
    directory.mkdir(parents=True, exist_ok=True)
    settings = replace(
        Settings.from_env("candidate-verified", honor_release=False),
        model="offline-router",
        model_revision="document-search-1",
        api_key="",
        db=directory / "shop.sqlite",
        trace_file=directory / "requests.jsonl",
    )
    agent = Agent(
        settings, Router(), Shop(settings.db, ROOT / "shop/shop.sql"), corpus=Corpus(ROOT)
    )
    digest = hashlib.sha256()
    for path in sorted(Path(__file__).parent.glob("*.py")):
        digest.update(path.read_bytes())
    agent.version_snapshot.update(
        retriever="document-search-1", extension_sha256=digest.hexdigest()
    )
    agent.version_fingerprint = fingerprint(agent.version_snapshot)
    return agent


def main():
    agent = build(ROOT / "runtime/document_search")
    print("Автономный чат с поиском по пунктам. /reset сбрасывает адрес, /exit завершает диалог.")
    email = pending = None
    while True:
        try:
            text = input("> ").strip()
        except (KeyboardInterrupt, EOFError):
            return
        if text == "/exit":
            return
        if text == "/reset":
            email = pending = None
            continue
        if text.startswith("/confirm"):
            parts = text.split()
            if len(parts) != 3 or parts[-1] not in ("yes", "no") or not email:
                print("/confirm ID yes или /confirm ID no")
                continue
            print(agent.shop.confirm(email, parts[1], parts[-1] == "yes")["answer"])
            continue
        try:
            new, question = identify(text)
        except ValueError:
            print("Введите один email.")
            continue
        if new:
            email = new
            question = question or pending
            if not question:
                print("Адрес принят. Какой у вас вопрос?")
                continue
        response = agent.ask(email, question)
        record_response(agent.settings.trace_file, response, "/ask", 200)
        pending = question if response["code"] == "email_required" else None
        print(response["answer"])
        if response["code"] == "approval_required":
            print("/confirm", response["data"]["approval_id"], "yes или no")


if __name__ == "__main__":
    main()
