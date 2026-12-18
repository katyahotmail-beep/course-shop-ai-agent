"""Диалог. Email хранится до /reset или завершения процесса."""
import argparse
from dataclasses import replace
from .config import Settings,ROOT
from .provider import QwenClient
from .local import LocalRouter
from .agent import Agent
from .tool_contract import identify
from .store import Shop
from .telemetry import record_response

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--offline",action="store_true")
    parser.add_argument("--profile",choices=["baseline","candidate","candidate-verified"])
    args=parser.parse_args()
    s=Settings.from_env(args.profile,honor_release=not args.offline)
    if args.offline:s=replace(s,model="offline-router",model_revision="1",db=ROOT/"runtime/cli/shop.sqlite",trace_file=ROOT/"runtime/cli/log.jsonl")
    shop=Shop(s.db,s.root/"shop/shop.sql")
    agent=Agent(s,LocalRouter() if args.offline else QwenClient(s),shop)
    print(s.model,"• Назовите email в чате. /reset сбрасывает адрес, /exit завершает диалог.")
    email=pending=None
    while True:
        try:t=input("> ").strip()
        except (KeyboardInterrupt,EOFError):return
        if t=="/exit":return
        if t=="/reset":
            email=pending=None
            continue
        if t.startswith("/confirm"):
            parts=t.split()
            if len(parts)!=3 or parts[-1] not in ("yes","no") or not email:
                print("/confirm ID yes или /confirm ID no")
                continue
            print(shop.confirm(email,parts[1],parts[-1]=="yes")["answer"])
            continue
        try:new,q=identify(t)
        except ValueError:
            print("Введите один email.")
            continue
        if new:
            email=new
            if not q:q=pending or ""
            if not q:
                print("Адрес принят. Какой у вас вопрос?")
                continue
        pending=None
        r=agent.ask(email,q)
        record_response(s.trace_file,r,"/ask",200)
        if r["code"]=="email_required":pending=q
        print(r["answer"])
        if r["code"]=="approval_required":
            print("/confirm",r["data"]["approval_id"],"yes или no")

if __name__=="__main__":main()
