import hashlib
import json
from pathlib import Path
from app.config import Settings, source_hash
from pipeline.gate import check

PROFILES = ("baseline", "candidate", "candidate-verified")


def load(folder):
    data = {}
    identity = None
    for name in PROFILES:
        item = json.loads((Path(folder) / (name + ".json")).read_text(encoding="utf-8"))
        version = item["version"]
        if item["profile"] != name or item["evidence_type"] != "real_local_qwen":
            raise ValueError(f"{name}: нужен результат start.py live с Qwen")
        if version["source_hash"] != source_hash():
            raise ValueError(f"{name}: изменился код или набор данных")
        current = [
            version[field] for field in ("model", "model_revision", "generation", "data_sha256")
        ] + [item["eval_files"], item["eval_sha256"]]
        if identity is not None and current != identity:
            raise ValueError("Несопоставимые версии")
        identity = current
        data[name] = item
    return data


def decisions(data):
    out = {}
    for name, item in data.items():
        expected = Settings.from_env(name, honor_release=False).version()
        if expected != item["version"]:
            raise ValueError(f"{name}: настройки модели отличаются от измеренных")
        result = check(item, expected_version=expected)
        out[name] = result
        if result["decision_type"] not in ("pass", "quality_block"):
            raise ValueError(f"{name}: {result['reasons']}")
    return out


def key(folder):
    hasher = hashlib.sha256()
    for profile in PROFILES:
        hasher.update((Path(folder) / (profile + ".json")).read_bytes())
    return hasher.hexdigest()[:16]
