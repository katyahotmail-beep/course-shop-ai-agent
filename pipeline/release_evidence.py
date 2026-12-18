"""Capture image identity and post-deployment smoke for a qualified release.

This is local operational evidence, not a signed attestation or independent proof
of network routing. Run against the URL of the inspected container.
"""

import argparse, json, re, subprocess, sys
from pathlib import Path
import httpx
from app.smoke import smoke
from app.config import fingerprint
from .lifecycle import now, read, write


def docker_inspect(args):
    return subprocess.check_output(
        ["docker", *args], text=True, stderr=subprocess.PIPE, timeout=30
    ).strip()


CONTAINER_FORMAT = '{"Id":{{json .Id}},"Image":{{json .Image}},"State":{"Running":{{json .State.Running}}}}'


def collect(image, container, pointer, url, inspect=None, smoke_fn=None):
    real = inspect is None and smoke_fn is None
    inspect = inspect or docker_inspect
    smoke_fn = smoke_fn or smoke
    rec = read(pointer)
    image_id = inspect(["image", "inspect", "--format", "{{.Id}}", "--", image])
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
        raise ValueError("Invalid image ID")
    container_info = json.loads(
        inspect(["container", "inspect", "--format", CONTAINER_FORMAT, "--", container])
    )
    if (
        container_info["Image"] != image_id
        or container_info["State"]["Running"] is not True
    ):
        raise ValueError("Container is not running the inspected image")
    digests = (
        json.loads(
            inspect(
                ["image", "inspect", "--format", "{{json .RepoDigests}}", "--", image]
            )
        )
        or []
    )
    result = smoke_fn(url)
    v = result["version"]
    if (
        result["health"] != "ok"
        or result["main_request"] != "ok"
        or set(result.get("scenarios", {}))
        != {"order", "grounded_document", "unanswerable_refusal"}
        or v.get("release_id") != rec["release_id"]
        or v.get("version_fingerprint") != rec["version_fingerprint"]
        or fingerprint({k: val for k, val in v.items() if k != "version_fingerprint"})
        != rec["version_fingerprint"]
        or any(
            v.get(k) != rec.get(k)
            for k in (
                "source_hash",
                "model",
                "model_revision",
                "profile",
                "generation",
                "limits",
                "data_sha256",
            )
        )
    ):
        raise ValueError("Live API does not match qualified release pointer")
    # Re-inspect identity after inference; reject a tag/container switched mid-smoke.
    if inspect(["image", "inspect", "--format", "{{.Id}}", "--", image]) != image_id:
        raise ValueError("Image tag changed during smoke")
    after = json.loads(
        inspect(["container", "inspect", "--format", CONTAINER_FORMAT, "--", container])
    )
    if (
        after["Id"] != container_info["Id"]
        or after["Image"] != image_id
        or after["State"]["Running"] is not True
    ):
        raise ValueError("Container changed during smoke")
    if read(pointer) != rec:
        raise ValueError("Active release changed during smoke")
    return {
        "schema_version": 1,
        "evidence_type": "live_docker_smoke" if real else "test_double",
        "collected_at": now(),
        "image_tag": image,
        "image_id": image_id,
        "repo_digests": digests,
        "container_id": container_info["Id"],
        "release": {
            k: rec[k]
            for k in (
                "release_id",
                "run_id",
                "registry_version",
                "git_commit",
                "version_fingerprint",
                "evaluation_sha256",
                "model",
                "model_revision",
            )
        },
        "smoke": result,
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--image", required=True)
    p.add_argument("--container", required=True)
    p.add_argument("--pointer", type=Path, default=Path("runtime/release/active.json"))
    p.add_argument("--url", default="http://127.0.0.1:8080")
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    try:
        value = collect(a.image, a.container, a.pointer, a.url)
        if a.output.exists():
            raise ValueError("Evidence file already exists; choose a new path")
        write(a.output, value)
        print(a.output)
        return 0
    except (
        OSError,
        ValueError,
        KeyError,
        subprocess.SubprocessError,
        httpx.HTTPError,
    ) as exc:
        print("Release evidence failed:", type(exc).__name__, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
