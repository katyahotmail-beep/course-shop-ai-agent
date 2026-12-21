import argparse
import json
import sys
import httpx
from .config import fingerprint


def smoke(url, transport=None):
    with httpx.Client(base_url=url, timeout=600, trust_env=False, transport=transport) as client:
        health = client.get("/health")
        health.raise_for_status()
        version = client.get("/version")
        version.raise_for_status()
        version_data = version.json()
        if (
            health.json()["status"] != "ok"
            or version_data["profile"] not in {"candidate", "candidate-verified"}
            or fingerprint(
                {k: val for k, val in version_data.items() if k != "version_fingerprint"}
            )
            != version_data["version_fingerprint"]
        ):
            raise ValueError("Expected candidate API with consistent version")

        invalid_input = client.post("/ask", json={"text": ""})
        missing_credentials = client.post("/ask", json={"text": "Статус заказа A-107?"})
        if (
            invalid_input.status_code != 422
            or missing_credentials.status_code != 200
            or missing_credentials.json()["code"] != "email_required"
        ):
            raise ValueError("Smoke API input/authentication contract mismatch")

        def ask(text):
            response = client.post("/ask", json={"text": text})
            response.raise_for_status()
            response_data = response.json()
            if (
                response.headers["X-Request-ID"] != response_data["request_id"]
                or response_data["version_fingerprint"] != version_data["version_fingerprint"]
                or response_data["version"]
                != (version_data.get("release_id") or version_data["profile"])
            ):
                raise ValueError("Smoke response version mismatch")
            return response_data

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
        if unknown["code"] not in {"doc_not_found", "no_answer", "refused"} or unknown["data"]:
            raise ValueError("Smoke unsupported question must refuse without invented data")
    scenarios = {
        name: {
            "request_id": response_data["request_id"],
            "code": response_data["code"],
            "metrics": response_data["metrics"],
        }
        for name, response_data in (
            ("order", main),
            ("grounded_document", grounded),
            ("unanswerable_refusal", unknown),
        )
    }
    return {
        "health": "ok",
        "version": version_data,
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
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    arguments = parser.parse_args()
    try:
        print(json.dumps(smoke(arguments.url), ensure_ascii=False, indent=2))
        return 0
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        print("Smoke failed:", type(exc).__name__, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
