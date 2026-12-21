from app.config import ROOT, sha, source_hash
from pipeline.lifecycle import read
from pipeline.gate import check


def verify(folder):
    summary = read(folder / "summary.json")
    releases = {x["release_id"]: x for x in summary["releases"]}
    for rec in releases.values():
        sub = folder / rec["profile"]
        evidence = read(sub / "evaluation.json")
        manifest = read(sub / "manifest.json")
        ref = rec["champion_reference"]
        champion = None
        if ref:
            previous = folder / releases[ref["release_id"]]["profile"] / "evaluation.json"
            if sha(previous) != ref["evaluation_sha256"]:
                raise ValueError("Wrong champion")
            champion = read(previous)
        if rec["evaluation_sha256"] != sha(sub / "evaluation.json") or rec != read(
            sub / "published.json"
        ):
            raise ValueError("Wrong published evaluation")
        gate = check(
            evidence,
            expected_version=manifest["inputs"]["version"],
            champion_evidence=champion,
            champion_required=bool(ref),
        )
        if not gate["passed"] or rec["source_hash"] != source_hash():
            raise ValueError("Release mismatch: " + str(gate["reasons"]))
    if summary["active"] not in releases.values() or not summary["repeat_preserved"]:
        raise ValueError("Unexpected active version or repeat")
    print(folder.name, "passed", summary["active"]["release_id"])


if __name__ == "__main__":
    found = sorted((ROOT / "artifacts").glob("dual-*/summary.json"))
    if not found:
        print("No attached joint release. Only offline checks apply.")
    for path in found:
        verify(path.parent)
