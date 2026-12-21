# Результаты проверки и отката выпуска

Коммит интеграции `30cd4f988ba20ab332870dc3cad47dd233e0ef34`. Образ API `course-dual-api:30cd4f988ba2`.

Реестр shop-agent, эксперимент shop-agent-lifecycle. Активная версия shop-agent-v2, профиль candidate-verified, MLflow run `569349d5f0d143e0a36ee5848daf8838`.

SHA-256 исходных файлов агента `10a9ee0c15df8617931e5e0373ad76c50723ea0fea4e6c30ef8a3ed0fa64a3e3`.

[Сравнение и ошибки](measurements/REPORT.md) · [Запуски и зависимости DAG](summary.json)

| Профиль | Run ID | Успех | Решение |
|---|---|---:|---|
| [baseline](baseline/manifest.json) | b86d7dcbe60d4bc49bc259c87d202d76 | 47.83% | [quality_block](baseline/validation.json) |
| [candidate](candidate/manifest.json) | 877dd5daab944024814132cef3ee3e31 | 97.83% | [pass](candidate/validation.json) |
| [candidate-verified](candidate-verified/manifest.json) | 569349d5f0d143e0a36ee5848daf8838 | 100.00% | [pass](candidate-verified/validation.json) |

## Airflow

- baseline manual__2026-12-21T16:03:00.557565+00:00 → failed (failed, upstream_failed)
- candidate manual__2026-12-21T16:03:09.685116+00:00 → success (success, success)
- candidate-verified manual__2026-12-21T16:03:21.893356+00:00 → success (success, success)
- candidate-verified manual__2026-12-21T16:03:34.548262+00:00 → success (success, success)

Контрольные суммы результатов сохранились при повторе.

## Проверки сервиса

- a015a4-1-active · [Ответы](deployment/a015a4-1-active/smoke.json) · [Мониторинг](deployment/a015a4-1-active/monitor.json)
- a015a4-2-rollback · [Ответы](deployment/a015a4-2-rollback/smoke.json) · [Мониторинг](deployment/a015a4-2-rollback/monitor.json)
- a015a4-3-restored · [Ответы](deployment/a015a4-3-restored/smoke.json) · [Мониторинг](deployment/a015a4-3-restored/monitor.json)
