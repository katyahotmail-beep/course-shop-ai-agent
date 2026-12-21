# Результаты проверки и отката выпуска

Коммит интеграции `4a36058ce77f42f60e4c7abaeecd513c4b29b070`. Образ API `course-shop-api:bookworm-test`.

Реестр shop-agent, эксперимент shop-agent-lifecycle. Активная версия shop-agent-v2, профиль candidate-verified, MLflow run `4667aa9f319146b78dc726003511c85e`.

SHA-256 исходных файлов агента `619ee6ffcaa5d4ec45c3fd71bb07f82809ec3975b0dc271508edf04440e2e028`.

[Сравнение и ошибки](measurements/REPORT.md) · [Запуски и зависимости DAG](summary.json)

| Профиль | Run ID | Успех | Решение |
|---|---|---:|---|
| [baseline](baseline/manifest.json) | 99c409a02326479a83af3dde8423b73c | 47.83% | [quality_block](baseline/validation.json) |
| [candidate](candidate/manifest.json) | 4271e30dc15247c78670380cd85608b3 | 97.83% | [pass](candidate/validation.json) |
| [candidate-verified](candidate-verified/manifest.json) | 4667aa9f319146b78dc726003511c85e | 100.00% | [pass](candidate-verified/validation.json) |

## Airflow

- baseline manual__2026-12-20T20:59:40.145139+00:00 → failed (failed, upstream_failed)
- candidate manual__2026-12-20T20:59:50.252763+00:00 → success (success, success)
- candidate-verified manual__2026-12-20T21:00:02.601033+00:00 → success (success, success)
- candidate-verified manual__2026-12-20T21:00:14.790270+00:00 → success (success, success)

Контрольные суммы результатов сохранились при повторе.

## Проверки сервиса

- 7d0323-1-active · [Ответы](deployment/7d0323-1-active/smoke.json) · [Мониторинг](deployment/7d0323-1-active/monitor.json)
- 7d0323-2-rollback · [Ответы](deployment/7d0323-2-rollback/smoke.json) · [Мониторинг](deployment/7d0323-2-rollback/monitor.json)
- 7d0323-3-restored · [Ответы](deployment/7d0323-3-restored/smoke.json) · [Мониторинг](deployment/7d0323-3-restored/monitor.json)
