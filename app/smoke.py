"""Smoke-test order, grounded source and safe refusal on the running API."""

import argparse, json, sys
import httpx
from .config import fingerprint


def smoke(url, transport=None):
    with httpx.Client(
        base_url=url, timeout=600, trust_env=False, transport=transport
    ) as c:
        health = c.get("/health")
        health.raise_for_status()
        version = c.get("/version")
        version.raise_for_status()
        v = version.json()
        if (
            health.json()["status"] != "ok"
            or v["profile"]
            not in {"candidate", "candidate-verified"}
            or fingerprint(
                {k: val for k, val in v.items() if k != "version_fingerprint"}
            )
            != v["version_fingerprint"]
        ):
            raise ValueError("Expected candidate API with consistent version")

        invalid_input = c.post(
            "/ask", json={"text": ""}
        )
        missing_credentials = c.post("/ask", json={"text": "Статус заказа A-107?"})
        if invalid_input.status_code != 422 or missing_credentials.status_code != 200 or missing_credentials.json()["code"] != "email_required":
            raise ValueError("Smoke API input/authentication contract mismatch")

        def ask(text):
            r = c.post(
                "/ask", json={"text": text}
            )
            r.raise_for_status()
            d = r.json()
            if (
                r.headers["X-Request-ID"] != d["request_id"]
                or d["version_fingerprint"] != v["version_fingerprint"]
                or d["version"] != (v.get("release_id") or v["profile"])
            ):
                raise ValueError("Smoke response version mismatch")
            return d

        main = ask("anna.belova@example.com Какой статус заказа A-107?")
        if main["code"] != "order" or main["data"]["id"] != "A-107":
            raise ValueError("Smoke order not found")
        grounded = ask("Сколько доступны записи лекций?")
        if (
            grounded["code"] != "doc_answer"
            or grounded["data"].get("citations") != ["structure"]
            or grounded["data"].get("source") != "courses.md"
            or "3 месяца" not in grounded["answer"]
            or "[" in grounded["answer"]
            or any(t in grounded["answer"].lower() for t in ("домашн", "нагрузк", "прогресс"))
        ):
            raise ValueError("Smoke known document fact or citation mismatch")
        unknown = ask("Есть ли мобильное приложение для iOS?")
        if (
            unknown["code"] not in {"doc_not_found", "no_answer", "refused"}
            or unknown["data"]
        ):
            raise ValueError(
                "Smoke unsupported question must refuse without invented data"
            )
    scenarios = {
        name: {
            "request_id": d["request_id"],
            "code": d["code"],
            "metrics": d["metrics"],
        }
        for name, d in (
            ("order", main),
            ("grounded_document", grounded),
            ("unanswerable_refusal", unknown),
        )
    }
    return {
        "health": "ok",
        "version": v,
        "http_contract": {
            "invalid_input": invalid_input.status_code,
            "missing_credentials": missing_credentials.status_code,
        },
        "main_request": "ok",
        "request_id": main["request_id"],
        "metrics": main["metrics"],
        "scenarios": scenarios,
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://127.0.0.1:8080")
    a = p.parse_args()
    try:
        print(json.dumps(smoke(a.url), ensure_ascii=False, indent=2))
        return 0
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        print("Smoke failed:", type(exc).__name__, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
