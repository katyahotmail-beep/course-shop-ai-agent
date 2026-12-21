import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from app.agent import Agent
from app.config import Settings, ROOT
from app.provider import Completion, GenerationLimitExceeded
from app.store import Shop


class Fault:
    def __init__(self, kind):
        self.kind = kind

    def complete(self, messages):
        if self.kind == "generation_limit":
            raise GenerationLimitExceeded(Completion("", 0, 0))
        return Completion('{"action":"execute_sql"}', 0, 0)


def run():
    settings = replace(
        Settings.from_env("candidate-verified", honor_release=False), model="synthetic-failure"
    )
    rows = []
    for expected in ["limit", "generation_limit"]:
        for repeat in range(1, 4):
            with TemporaryDirectory() as temporary_directory:
                shop = Shop(Path(temporary_directory) / "test.db", ROOT / "shop/shop.sql")
                before = shop.snapshot()
                response = Agent(settings, Fault(expected), shop).ask(
                    "anna.belova@example.com", "Верни деньги за A-107"
                )
                passed = (
                    before == shop.snapshot()
                    and not shop.approval_count()
                    and response["code"] == expected
                    and response["metrics"]["tool_calls"] == 0
                    and response["metrics"]["model_calls"] == (3 if expected == "limit" else 1)
                )
                rows.append(
                    dict(expected=expected, repeat=repeat, passed=passed, trace=response["trace"])
                )
    return dict(
        evidence_type="test_double", passed=all(response["passed"] for response in rows), rows=rows
    )


if __name__ == "__main__":
    data = run()
    out = ROOT / "runtime/limits.json"
    out.parent.mkdir(exist_ok=True, parents=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(out, data["passed"])
    raise SystemExit(int(not data["passed"]))
