from __future__ import annotations
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env", override=False)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def profile_config(profile: str, root: Path = ROOT) -> dict:
    if profile not in {
        "baseline",
        "candidate",
        "candidate-verified",
    }:
        raise ValueError("Unknown profile")
    return json.loads(
        (root / "profiles" / f"{profile}.json").read_text(encoding="utf-8")
    )


def prompt_for(profile: str, root: Path = ROOT) -> str:
    return (root / "prompts" / profile_config(profile, root)["prompt"]).read_text(
        encoding="utf-8"
    )


def source_hash(root: Path = ROOT) -> str:
    h = hashlib.sha256()
    for folder in (
        "app",
        "prompts",
        "profiles",
        "shop",
        "eval",
        "pipeline",
        "dags",
        "tests",
    ):
        for p in sorted((root / folder).glob("**/*"), key=lambda f: f.as_posix()):
            if (
                p.is_file()
                and p.suffix in {".py", ".txt", ".json", ".jsonl", ".md", ".sql"}
                and "__pycache__" not in p.parts
            ):
                h.update(p.relative_to(root).as_posix().encode())
                h.update(p.read_bytes())
    for name in ("requirements.txt", "requirements-ops.txt", "Dockerfile"):
        p = root / name
        if p.exists():
            h.update(name.encode())
            h.update(p.read_bytes())
    return h.hexdigest()


@dataclass(frozen=True)
class Settings:
    profile: str
    base_url: str
    model: str
    api_key: str
    timeout: float
    max_tokens: int
    temperature: float
    db: Path
    trace_file: Path
    root: Path = ROOT
    release_id: str | None = None
    model_revision: str = "unspecified"
    published_source_hash: str | None = None

    @classmethod
    def from_env(
        cls, profile: str | None = None, root: Path = ROOT, honor_release: bool = True
    ) -> "Settings":
        selected = profile or os.environ.get("AGENT_PROFILE", "candidate-verified")
        release_id = None
        published_source_hash = None
        expected_fingerprint = None
        # Opt-in immutable release pointer; explicit profile is for eval/rollback diagnostics.
        if (
            honor_release
            and profile is None
            and os.environ.get("USE_PUBLISHED_RELEASE") == "1"
        ):
            pointer = Path(
                os.environ.get(
                    "RELEASE_POINTER", str(root / "runtime" / "release" / "active.json")
                )
            )
            rec = json.loads(pointer.read_text(encoding="utf-8"))
            if rec["source_hash"] != source_hash(root):
                raise ValueError("Published release does not match current source tree")
            selected = rec["profile"]
            release_id = rec["release_id"]
            published_source_hash = rec["source_hash"]
            expected_fingerprint = rec.get("version_fingerprint")
            if rec["model"] != os.environ.get("QWEN_MODEL", "qwen3.6-27b") or rec.get(
                "model_revision", "unspecified"
            ) != os.environ.get("QWEN_MODEL_REVISION", "unspecified"):
                raise ValueError("Published release model mismatch")
            for name, env, default, convert in [
                ("temperature", "QWEN_TEMPERATURE", "0", float),
                ("max_tokens", "QWEN_MAX_TOKENS", "8192", int),
                ("timeout", "QWEN_TIMEOUT", "240", float),
            ]:
                if rec["generation"][name] != convert(os.environ.get(env, default)):
                    raise ValueError(
                        "Published release generation configuration mismatch"
                    )
        profile_config(selected, root)
        settings = cls(
            selected,
            os.environ.get("QWEN_BASE_URL", "http://127.0.0.1:11434/v1").rstrip("/"),
            os.environ.get("QWEN_MODEL", "qwen3.6-27b"),
            os.environ.get("QWEN_API_KEY", ""),
            float(os.environ.get("QWEN_TIMEOUT", "240")),
            int(os.environ.get("QWEN_MAX_TOKENS", "8192")),
            float(os.environ.get("QWEN_TEMPERATURE", "0")),
            Path(
                os.environ.get("SHOP_DB", str(root / "runtime" / "shop.sqlite"))
            ).resolve(),
            Path(
                os.environ.get("TRACE_FILE", str(root / "runtime" / "requests.jsonl"))
            ).resolve(),
            root,
            release_id,
            os.environ.get("QWEN_MODEL_REVISION", "unspecified"),
            published_source_hash,
        )
        if (
            not 1 <= settings.max_tokens <= 8192
            or not 0 < settings.timeout <= 300
            or not 0 <= settings.temperature <= 2
        ):
            raise ValueError("Invalid Qwen generation settings")
        if not settings.base_url.startswith(("http://", "https://")):
            raise ValueError("QWEN_BASE_URL must be HTTP(S)")
        if (
            expected_fingerprint
            and fingerprint(settings.version()) != expected_fingerprint
        ):
            raise ValueError("Published release fingerprint mismatch")
        return settings

    def version(self) -> dict:
        config = profile_config(self.profile, self.root)
        return {
            "profile": self.profile,
            "model": self.model,
            "model_revision": self.model_revision,
            "retriever": config.get("retriever", "lexical"),
            "prompt_sha256": sha(self.root / "prompts" / config["prompt"]),
            "profile_sha256": sha(self.root / "profiles" / f"{self.profile}.json"),
            "generation": {
                "temperature": self.temperature,
                "max_tokens": self.max_tokens,
                "timeout": self.timeout,
            },
            "limits": {
                "max_model_calls": config["max_steps"],
                "max_output_tokens_per_call": self.max_tokens,
                "max_read_retries": config.get("max_tool_retries", 0),
                "max_tool_calls": config["max_steps"]
                + config.get("max_tool_retries", 0),
            },
            "source_hash": source_hash(self.root),
            "data_sha256": {
                name: sha(self.root / "shop" / name)
                for name in ("shop.sql", "rules.md", "courses.md", "policy.json")
            },
            "release_id": self.release_id,
        }


def fingerprint(version: dict) -> str:
    return hashlib.sha256(
        json.dumps(
            {k: v for k, v in version.items() if k != "release_id"},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode()
    ).hexdigest()
