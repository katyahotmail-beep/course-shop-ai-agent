"""Даты и пороги взяты из выданных правил, а не из часов ноутбука."""

import json
from pathlib import Path

POLICY = json.loads(
    (Path(__file__).resolve().parents[1] / "shop/policy.json").read_text(encoding="utf-8")
)
TODAY = POLICY["evaluation_date"]


def allowed(row):
    return row["status"] == "paid" and (
        row["start_date"] > TODAY
        or (
            row["created_at"] >= POLICY["refund_since"]
            and row["progress_pct"] < POLICY["refund_progress_lt"]
        )
    )


def certificate_rule():
    return (
        f"Сертификат можно получить, если курс оплачен и "
        f"пройдено не менее {POLICY['certificate_min']}% программы."
    )
