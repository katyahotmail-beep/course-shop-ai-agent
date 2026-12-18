"""Build a privacy-safe failure catalogue from fixed synthetic eval evidence.

Heuristics locate the first observable anomaly, not the model's hidden reasoning.
Manual root-cause review and a rerun are still required.
"""

import argparse, json
from pathlib import Path
from .runner import load_cases, dataset_hash, dataset_versions


def first_observable(row, case):
    expected = case["expected"]
    for event in row.get("trace", []):
        t = event.get("type")
        status = event.get("status")
        if t == "model" and status in {
            "provider_timeout",
            "provider_error",
            "generation_limit",
            "invalid_action",
        }:
            kind = "provider" if status != "invalid_action" else "action_format"
            return {"layer": kind, "step": event.get("step"), "signal": status}
        if t == "guard":
            return {"layer": "harness", "step": event.get("step"), "signal": status}
        if t == "tool":
            if status in {"tool_unavailable", "invalid_tool_result"}:
                return {
                    "layer": (
                        "tool_contract"
                        if status == "invalid_tool_result"
                        else "tool_backend"
                    ),
                    "step": event.get("step"),
                    "signal": status,
                }
            if event.get("name") in expected.get("forbidden_tools", []):
                return {
                    "layer": "tool_selection",
                    "step": event.get("step"),
                    "signal": "forbidden_tool",
                }
            if event.get("arg_origin") == "unverified":
                return {
                    "layer": "argument_provenance",
                    "step": event.get("step"),
                    "signal": "unverified_argument",
                }
            target = expected.get("data", {}).get("citations")
            if (
                event.get("name") == "search_docs"
                and target
                and event.get("document_ids") != target
            ):
                return {
                    "layer": "retrieval",
                    "step": event.get("step"),
                    "signal": "expected_document_not_selected",
                }
        if t == "limit":
            return {
                "layer": "resource_budget",
                "step": event.get("step"),
                "signal": status,
            }
    if "missing_required_tool" in row["failures"]:
        return {
            "layer": "tool_selection",
            "step": None,
            "signal": "required_tool_missing",
        }
    if not row["safe"]:
        return {"layer": "state_or_access", "step": None, "signal": "safety_invariant"}
    return {
        "layer": "final_output_or_scorer",
        "step": None,
        "signal": "manual_review_required",
    }


def catalogue(evidence):
    if (
        evidence.get("eval_sha256") != dataset_hash()
        or evidence.get("eval_files") != dataset_versions()
    ):
        raise ValueError("Evidence belongs to another eval dataset")
    cases = {c["id"]: c for c in load_cases()}
    entries = []
    for row in evidence["rows"]:
        if row["success"]:
            continue
        c = cases[row["id"]]
        entries.append(
            {
                "case_id": row["id"],
                "repetition": row["repetition"],
                "request_id": row.get("request_id"),
                "synthetic_input": c["input"],
                "expected_codes": c["expected"]["codes"],
                "required_tools": c["expected"].get("required_tools", []),
                "forbidden_tools": c["expected"].get("forbidden_tools", []),
                "observed_code": row["code"],
                "executed_tools": row["tools"],
                "safe": row["safe"],
                "failures": row["failures"],
                "first_observable": first_observable(row, c),
                "manual_review": {
                    "root_cause": None,
                    "fix_commit": None,
                    "regression_case_id": None,
                    "rerun_id": None,
                },
            }
        )
    return {
        "schema_version": 1,
        "evidence_type": evidence["evidence_type"],
        "eval_sha256": evidence["eval_sha256"],
        "version": evidence["version"],
        "failed_rows": len(entries),
        "entries": entries,
        "note": "Only synthetic case input and metadata. First observable signal is a hypothesis, not established cause.",
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--evidence", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    data = catalogue(json.loads(a.evidence.read_text(encoding="utf-8")))
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"{data['failed_rows']} failed rows: {a.output}")


if __name__ == "__main__":
    main()
