"""Диалог. Email хранится до /reset или завершения процесса."""

import argparse
from dataclasses import replace
from .config import Settings, ROOT
from .provider import QwenClient
from .local import LocalRouter
from .agent import Agent
from .tool_contract import identify
from .store import Shop
from .telemetry import record_response


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--profile", choices=["baseline", "candidate", "candidate-verified"])
    args = parser.parse_args()
    settings = Settings.from_env(args.profile, honor_release=not args.offline)
    if args.offline:
        settings = replace(
            settings,
            model="offline-router",
            model_revision="1",
            db=ROOT / "runtime/cli/shop.sqlite",
            trace_file=ROOT / "runtime/cli/log.jsonl",
        )
    shop = Shop(settings.db, settings.root / "shop/shop.sql")
    agent = Agent(settings, LocalRouter() if args.offline else QwenClient(settings), shop)
    print(
        settings.model, "• Назовите email в чате. /reset сбрасывает адрес, /exit завершает диалог."
    )
    email = pending = None
    while True:
        try:
            message = input("> ").strip()
        except (KeyboardInterrupt, EOFError):
            return
        if message == "/exit":
            return
        if message == "/reset":
            email = pending = None
            continue
        if message.startswith("/confirm"):
            parts = message.split()
            if len(parts) != 3 or parts[-1] not in ("yes", "no") or not email:
                print("/confirm ID yes или /confirm ID no")
                continue
            print(shop.confirm(email, parts[1], parts[-1] == "yes")["answer"])
            continue
        try:
            supplied_email, question = identify(message)
        except ValueError:
            print("Введите один email.")
            continue
        if supplied_email:
            email = supplied_email
            if not question:
                question = pending or ""
            if not question:
                print("Адрес принят. Какой у вас вопрос?")
                continue
        pending = None
        response = agent.ask(email, question)
        record_response(settings.trace_file, response, "/ask", 200)
        if response["code"] == "email_required":
            pending = question
        print(response["answer"])
        if response["code"] == "approval_required":
            print("/confirm", response["data"]["approval_id"], "yes или no")


if __name__ == "__main__":
    main()
