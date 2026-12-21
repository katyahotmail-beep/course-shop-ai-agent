"""Проверка поиска без вызовов модели."""

import argparse
import json
from pathlib import Path
from app.config import ROOT
from app.rag import Corpus


def run():
    corpus = Corpus.load(ROOT)
    rows = []
    for line in (ROOT / "eval/retrieval_cases.jsonl").read_text(encoding="utf-8").splitlines():
        case = json.loads(line)
        query = case["question"]
        answer = corpus.search(query, query, True)
        found = answer["data"].get("citations", [None])[0]
        rows.append(dict(**case, found=found, success=found == case["target"]))
    return dict(correct=sum(x["success"] for x in rows), total=len(rows), rows=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "runtime/search.json")
    args = parser.parse_args()
    data = run()
    args.output.parent.mkdir(exist_ok=True, parents=True)
    args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(data["correct"], "/", data["total"])
    raise SystemExit(int(data["correct"] != data["total"]))
