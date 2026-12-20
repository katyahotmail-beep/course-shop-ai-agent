"""Сравнение двух вариантов извлечения на одних и тех же вопросах."""
import json
from pathlib import Path
from app.config import ROOT
from app.rag import Corpus as Original
from .retrieval import Corpus, SECTIONS


def evaluate():
    original, focused = Original(ROOT), Corpus(ROOT)
    data = Path(__file__).with_name("questions.jsonl").read_text(encoding="utf-8")
    rows = []
    for line in data.splitlines():
        case = json.loads(line)
        q = case["question"]
        row = dict(id=case["id"], question=q, topic=case.get("topic"))
        for name, tool in (("original", original), ("focused", focused)):
            r = tool.search(q, q, True)
            source_ok = r["code"] == case.get("code", "doc_answer")
            if "topic" in case:
                source_ok &= r["data"].get("source") == case["source"]
                source_ok &= r["data"].get("citations") == [case["topic"]]
            else:
                source_ok &= not r["data"].get("citations")
            text = r["answer"].translate({0x2013:"-", 0x2014:"-", 0xab:None, 0xbb:None})
            row[name] = dict(source_ok=source_ok, answer=text,
                             passed=source_ok and ("answer" not in case or text == case["answer"]))
        rows.append(row)
    if {r["topic"] for r in rows if r["topic"]} != {k for group in SECTIONS.values() for k in group}:
        raise ValueError("Проверены не все разделы")
    if len({r["question"] for r in rows}) != len(rows):
        raise ValueError("Повтор вопроса")
    return rows


if __name__ == "__main__":
    rows = evaluate()
    for name in ("original", "focused"):
        print(name, "source/status", sum(r[name]["source_ok"] for r in rows),
              "exact/status", sum(r[name]["passed"] for r in rows), "of", len(rows))
    dst = ROOT / "runtime/document_search.json"
    dst.parent.mkdir(exist_ok=True, parents=True)
    dst.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    bad = [r for r in rows if not r["focused"]["passed"]]
    for r in bad:
        print(r["question"], r["focused"]["answer"])
    raise SystemExit(int(bool(bad)))
