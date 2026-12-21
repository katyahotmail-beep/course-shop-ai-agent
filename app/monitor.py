import argparse
import json
import statistics
from pathlib import Path
from collections import Counter, defaultdict

ASK_ROUTES = {"/ask", "cli_ask"}
REFUSAL_CODES = {"doc_not_found", "no_answer", "refused"}
FEEDBACK_CATEGORIES = {"wrong_answer", "wrong_refusal", "wrong_action", "other", "none"}


def calculate_rate(numerator, denominator):
    return numerator / denominator if denominator else None


def read_jsonl(path):
    return [
        json.loads(line)
        for line in Path(path).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def feedback_index(rows):
    result = {}
    for row in rows:
        if set(row) != {
            "request_id",
            "version_fingerprint",
            "outcome",
            "category",
        } or any(not isinstance(value, str) for value in row.values()):
            raise ValueError("Feedback must contain only four metadata string fields")
        if (
            not row["request_id"]
            or not row["version_fingerprint"]
            or row["outcome"] not in {"correct", "incorrect"}
            or row["category"] not in FEEDBACK_CATEGORIES
            or (row["outcome"] == "correct") != (row["category"] == "none")
        ):
            raise ValueError("Invalid feedback outcome or category")
        key = (row["request_id"], row["version_fingerprint"])
        if key in result:
            raise ValueError("Duplicate feedback request/version pair")
        result[key] = row
    return result


def summarize_requests(rows, feedback=None):
    feedback = feedback or {}
    asks = [r for r in rows if r.get("route") in ASK_ROUTES]
    times = sorted(r["latency_ms"] for r in asks if "latency_ms" in r)
    errors = sum(r.get("http_status", 200) >= 500 for r in rows)
    ask_errors = sum(r.get("http_status", 200) >= 500 for r in asks)
    refusals = sum(r.get("status") in REFUSAL_CODES for r in asks)
    limits = sum(r.get("status") == "limit" for r in asks)
    repeat_stops = sum(
        any(e.get("type") == "limit" and e.get("status") == "repeat" for e in r.get("trace", []))
        for r in asks
    )
    guarded = sum(any(e.get("type") == "guard" for e in r.get("trace", [])) for r in asks)
    model_measured = [r["model_calls"] for r in asks if type(r.get("model_calls")) is int]
    tool_measured = [r["tool_calls"] for r in asks if type(r.get("tool_calls")) is int]
    retries = sum(r.get("tool_retry_count", 0) > 0 for r in asks)
    recovered = sum(
        any(
            e.get("type") == "feedback" and e.get("status") == "read_recovered"
            for e in r.get("trace", [])
        )
        for r in asks
    )
    measured_cache = [
        r["cached_prompt_tokens"] for r in asks if type(r.get("cached_prompt_tokens")) is int
    ]
    tokens = [r for r in asks if "prompt_tokens" in r and "completion_tokens" in r]
    prompt = sum(r["prompt_tokens"] for r in tokens)
    completion = sum(r["completion_tokens"] for r in tokens)
    labeled = [
        feedback[(r.get("request_id"), r.get("version_fingerprint"))]
        for r in asks
        if (r.get("request_id"), r.get("version_fingerprint")) in feedback
    ]
    issues = [r for r in labeled if r["outcome"] == "incorrect"]
    return {
        "requests": len(rows),
        "ask_requests": len(asks),
        "versions": Counter(r.get("version", "unknown") for r in rows),
        "levels": Counter(r.get("level", "legacy") for r in rows),
        "status": Counter(r.get("status", "unknown") for r in rows),
        "mean_ask_ms": round(statistics.mean(times), 2) if times else None,
        "p95_ask_ms": times[(95 * len(times) + 99) // 100 - 1] if times else None,
        "ask_latency_samples": len(times),
        "server_errors": errors,
        "server_error_rate": calculate_rate(errors, len(rows)),
        "ask_server_errors": ask_errors,
        "ask_server_error_rate": calculate_rate(ask_errors, len(asks)),
        "ask_refusals": refusals,
        "ask_refusal_rate": calculate_rate(refusals, len(asks)),
        "ask_limits": limits,
        "ask_limit_rate": calculate_rate(limits, len(asks)),
        "repeat_stop_asks": repeat_stops,
        "repeat_stop_rate": calculate_rate(repeat_stops, len(asks)),
        "guarded_asks": guarded,
        "guarded_ask_rate": calculate_rate(guarded, len(asks)),
        "model_call_samples": len(model_measured),
        "mean_model_calls": calculate_rate(sum(model_measured), len(model_measured)),
        "tool_call_samples": len(tool_measured),
        "mean_tool_calls": calculate_rate(sum(tool_measured), len(tool_measured)),
        "read_retry_asks": retries,
        "read_recovered_asks": recovered,
        "cache_reported_asks": len(measured_cache),
        "cached_prompt_tokens": sum(measured_cache) if measured_cache else None,
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "token_samples": len(tokens),
        "mean_tokens_per_measured_ask": calculate_rate(prompt + completion, len(tokens)),
        "estimated_token_requests": sum(bool(r.get("tokens_estimated")) for r in tokens),
        "feedback_labeled_asks": len(labeled),
        "feedback_coverage": calculate_rate(len(labeled), len(asks)),
        "feedback_issues": len(issues),
        "feedback_issue_rate_among_labeled": calculate_rate(len(issues), len(labeled)),
        "reported_issues_per_ask": calculate_rate(len(issues), len(asks)),
        "feedback_issue_categories": Counter(r["category"] for r in issues),
    }


def report(rows, feedback_rows=()):
    feedback = feedback_index(feedback_rows)
    cohorts = defaultdict(list)
    for row in rows:
        cohorts[row.get("version_fingerprint") or "unknown_legacy"].append(row)
    keys = {
        (r.get("request_id"), r.get("version_fingerprint"))
        for r in rows
        if r.get("route") in ASK_ROUTES
    }
    return {
        "overall": summarize_requests(rows, feedback),
        "by_version_fingerprint": {
            version_fingerprint: summarize_requests(group, feedback)
            for version_fingerprint, group in sorted(cohorts.items())
        },
        "feedback_unmatched_in_window": len(set(feedback) - keys),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", default="runtime/requests.jsonl")
    parser.add_argument("--last", type=int, default=0, help="Last N requests, 0=all")
    parser.add_argument("--feedback", help="Optional metadata-only feedback JSONL")
    arguments = parser.parse_args()
    if arguments.last < 0:
        parser.error("--last must be nonnegative")
    try:
        rows = read_jsonl(arguments.file)
        print(
            json.dumps(
                report(
                    rows[-arguments.last :] if arguments.last else rows,
                    read_jsonl(arguments.feedback) if arguments.feedback else (),
                ),
                ensure_ascii=False,
                indent=2,
            )
        )
    except (OSError, ValueError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
