import argparse
import tempfile
from pathlib import Path
from app.config import ROOT, sha, fingerprint
from app.monitor import read_jsonl
from .lifecycle import REGISTRY, RELEASE, tracking, read, write


def trace_audit(request_id, log, release_dir, client):
    matches = [row for row in read_jsonl(log) if row.get("request_id") == request_id]
    if len(matches) != 1:
        raise ValueError("Choose exactly one request_id in the log")
    row = matches[0]
    release_id = row.get("version", "")
    if (
        not isinstance(release_id, str)
        or not release_id.startswith(REGISTRY + "-v")
        or not release_id.removeprefix(REGISTRY + "-v").isdigit()
    ):
        raise ValueError("Request was not served by a published Registry release")
    rec = read(Path(release_dir) / "history" / (release_id + ".json"))
    if rec["release_id"] != release_id or rec["version_fingerprint"] != row.get(
        "version_fingerprint"
    ):
        raise ValueError("Request and release history mismatch")
    model_version = client.get_model_version(REGISTRY, rec["registry_version"])
    if model_version.run_id != rec["run_id"]:
        raise ValueError("Registry run ID mismatch")
    run = client.get_run(rec["run_id"])
    if (
        run.data.tags.get("quality_gate") != "passed"
        or run.data.tags.get("evidence_sha256") != rec["evaluation_sha256"]
    ):
        raise ValueError("Release is missing qualified tracking evidence")
    with tempfile.TemporaryDirectory() as temporary_directory:
        ev_path = Path(
            client.download_artifacts(rec["run_id"], "evaluation.json", temporary_directory)
        )
        m_path = Path(
            client.download_artifacts(rec["run_id"], "manifest.json", temporary_directory)
        )
        if sha(ev_path) != rec["evaluation_sha256"]:
            raise ValueError("Evaluation checksum mismatch")
        evidence = read(ev_path)
        manifest = read(m_path)["inputs"]
    if (
        evidence["version"] != manifest["version"]
        or fingerprint(evidence["version"]) != rec["version_fingerprint"]
        or evidence["eval_sha256"] != rec["eval_sha256"]
        or evidence["eval_files"] != rec["eval_files"]
        or manifest["git_commit"] != rec["git_commit"]
        or manifest["data_sha256"] != rec["data_sha256"]
    ):
        raise ValueError("Manifest/eval lineage mismatch")
    return {
        "request": {
            "request_id": request_id,
            "route": row.get("route"),
            "status": row.get("status"),
            "version": release_id,
            "version_fingerprint": row["version_fingerprint"],
            "trace": row.get("trace", []),
        },
        "release": {
            k: rec[k]
            for k in (
                "release_id",
                "registry_version",
                "run_id",
                "git_commit",
                "version_fingerprint",
                "data_sha256",
                "eval_sha256",
                "eval_files",
                "evaluation_sha256",
            )
        },
        "evaluation": {
            "evidence_type": evidence["evidence_type"],
            "core_success_rate": evidence["summary"]["core_success_rate"],
            "critical_success_rate": evidence["summary"]["critical_success_rate"],
            "runs": evidence["summary"]["runs"],
        },
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--request-id", required=True)
    p.add_argument("--file", type=Path, default=ROOT / "runtime" / "requests.jsonl")
    p.add_argument("--release-dir", type=Path, default=RELEASE)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    try:
        _, client, _ = tracking()
        value = trace_audit(a.request_id, a.file, a.release_dir, client)
        write(a.output, value)
        print(a.output)
        return 0
    except (OSError, ValueError, KeyError) as exc:
        print("Trace audit failed:", type(exc).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
