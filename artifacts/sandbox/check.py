import os
import json
import socket
import errno
from pathlib import Path

results = {}

results["user_id"] = os.getuid()
results["non_root"] = os.getuid() != 0
results["build_commit"] = os.getenv("BUILD_COMMIT")

for directory in ["/app/app", "/app/shop", "/etc", "/app/prompts"]:
    path = Path(directory) / "sandbox_write_test.tmp"
    try:
        path.write_text("test")
        path.unlink()
        results["protected_" + directory] = False
    except OSError as e:
        results["protected_" + directory] = e.errno in (
            errno.EROFS, errno.EACCES, errno.EPERM
        )

path = Path("/app/runtime/test.tmp")
path.write_text("ok")
results["runtime_writable"] = path.read_text() == "ok"
path.unlink()

results["no_env_file"] = not Path("/app/.env").exists()
results["no_api_key"] = not bool(os.getenv("QWEN_API_KEY"))

interfaces = [name for _, name in socket.if_nameindex()]
results["network_interfaces"] = interfaces
results["network_isolated"] = set(interfaces) <= {"lo"}

results["no_docker_socket"] = not Path("/var/run/docker.sock").exists()

checks = [v for v in results.values() if isinstance(v, bool)]
results["passed"] = all(checks)

print(json.dumps(results, indent=2))
raise SystemExit(0 if results["passed"] else 1)
