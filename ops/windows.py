"""Импорт последней локальной серии измерений без повторной оценки."""

import subprocess
import sys

from app.config import ROOT
from ops.verify import PROFILES


def main():
    measurements = max((ROOT / "artifacts").glob("qwen-*"), default=None)
    if measurements is None:
        raise SystemExit("Для импорта сохраненного выпуска используйте инструкцию docs/llmops.md.")

    for profile in PROFILES:
        if not (measurements / (profile + ".json")).is_file():
            raise SystemExit(
                f"Серия измерений не завершена. Отсутствует {profile}.json в {measurements}"
            )

    subprocess.run([sys.executable, "dual.py", "check"], cwd=ROOT, check=True)
    subprocess.run(
        [sys.executable, "dual.py", "import", "--from-dir", str(measurements)],
        cwd=ROOT,
        check=True,
    )


if __name__ == "__main__":
    main()
