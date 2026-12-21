import json
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock

_lock = Lock()


def write_trace(path: Path, record: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    status = record.get("http_status", 200)
    level = "ERROR" if status >= 500 else "WARNING" if status >= 400 else "INFO"
    line = (
        json.dumps(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "level": level,
                **record,
            },
            ensure_ascii=False,
        )
        + "\n"
    )
    with _lock:
        with path.open("a", encoding="utf-8") as f:
            f.write(line)


def record_response(path: Path, response: dict, route: str, http_status: int):
    # В журнал попадают только технические показатели без текста запроса и ключей.
    write_trace(
        path,
        {
            "route": route,
            "request_id": response["request_id"],
            "version": response["version"],
            "version_fingerprint": response.get("version_fingerprint"),
            "status": response["code"],
            "http_status": http_status,
            **response.get("metrics", {}),
            "trace": response.get("trace", []),
        },
    )
