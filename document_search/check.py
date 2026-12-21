"""Сравнение двух вариантов извлечения на одних и тех же вопросах."""

import json
from pathlib import Path
from app.config import ROOT
from .original import Corpus as Original
from app.rag import Corpus, SECTIONS


def evaluate():
    original, focused = Original(ROOT), Corpus(ROOT)
    data = Path(__file__).with_name("questions.jsonl").read_text(encoding="utf-8")
    rows = []
    for line in data.splitlines():
        case = json.loads(line)
        question = case["question"]
        row = dict(id=case["id"], question=question, topic=case.get("topic"))
        for name, tool in (("original", original), ("focused", focused)):
            response = tool.search(question, question, True)
            source_ok = response["code"] == case.get("code", "doc_answer")
            if "topic" in case:
                source_ok &= response["data"].get("source") == case["source"]
                source_ok &= response["data"].get("citations") == [case["topic"]]
            else:
                source_ok &= not response["data"].get("citations")
            text = response["answer"]
            row[name] = dict(
                source_ok=source_ok,
                answer=text,
                passed=source_ok and ("answer" not in case or text == case["answer"]),
            )
        rows.append(row)
    if {response["topic"] for response in rows if response["topic"]} != {
        k for group in SECTIONS.values() for k in group
    }:
        raise ValueError("Проверены не все разделы")
    if len({response["question"] for response in rows}) != len(rows):
        raise ValueError("Повтор вопроса")
    return rows


if __name__ == "__main__":
    rows = evaluate()
    for name in ("original", "focused"):
        print(
            name,
            "source/status",
            sum(response[name]["source_ok"] for response in rows),
            "exact/status",
            sum(response[name]["passed"] for response in rows),
            "of",
            len(rows),
        )
    destination = ROOT / "runtime/document_search.json"
    destination.parent.mkdir(exist_ok=True, parents=True)
    destination.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    bad = [response for response in rows if not response["focused"]["passed"]]
    for response in bad:
        print(response["question"], response["focused"]["answer"])
    raise SystemExit(int(bool(bad)))
