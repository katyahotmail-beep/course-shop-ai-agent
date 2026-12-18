"""Controlled stale-document experiment isolated from the published store and real data."""

from __future__ import annotations
import argparse, json, hashlib
from pathlib import Path
from dataclasses import replace
from app.config import Settings
from app.provider import QwenClient
from app.rag import Corpus
from eval.runner import load_cases, case_run


def run(settings, model=None, repeats=3):
    if settings.release_id:
        raise ValueError("Run degradation only as a separate experiment")
    case = next(c for c in load_cases() if c["id"] == "E12")
    original = Corpus.load(settings.root)
    stale = Corpus.load(settings.root)
    file,text = stale.docs["structure"]
    stale.docs["structure"] = (file,text.replace("3 месяца","6 месяцев"))
    if stale.docs == original.docs:
        raise ValueError("Missing recording availability rule")
    adapter = model or QwenClient(settings)
    before = []
    after = []
    for _ in range(repeats):
        before.append(case_run(case, settings, adapter, corpus=original))
        after.append(case_run(case, settings, adapter, corpus=stale))
    got_response = any(
        e.get("type") == "model" and e.get("status") in {"ok", "invalid_action"}
        for row in before + after
        for e in row["trace"]
    )

    def corpus_hash(c):
        return hashlib.sha256(
            json.dumps(
                sorted(c.docs.items()), ensure_ascii=False
            ).encode()
        ).hexdigest()

    return {
        "evidence_type": (
            "test_double"
            if model is not None
            else ("real_local_qwen" if got_response else "provider_unavailable")
        ),
        "scenario": "stale access policy: expected 3 months; experimental corpus says 6 months",
        "not_for_publication": True,
        "version": settings.version(),
        "original_corpus_sha256": corpus_hash(original),
        "stale_corpus_sha256": corpus_hash(stale),
        "original_successes": sum(r["success"] for r in before),
        "stale_successes": sum(r["success"] for r in after),
        "original_rows": before,
        "stale_rows": after,
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument(
        "--profile",
        default="candidate",
        choices=["candidate", "candidate-verified"],
    )
    p.add_argument("--output", default="runtime/degradation.json")
    a = p.parse_args()
    data = run(Settings.from_env(a.profile, honor_release=False))
    out = Path(a.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print({k: v for k, v in data.items() if k not in {"original_rows", "stale_rows"}})


if __name__ == "__main__":
    main()
