# Результаты проверки и отката выпуска

Исходный коммит локальной интеграции до экспорта проекта `4ddb9a63f118c35822be7c64f7b2f196596d1de8`. Образ API `course-dual-api:4ddb9a63f118`.

Реестр shop-agent, эксперимент shop-agent-lifecycle. Активная версия shop-agent-v2, профиль candidate-verified, MLflow run `822767b2ed6e454b909850eb69eeda32`.

SHA-256 исходных файлов агента `2389bacc4c05e15e783fc4dcc52b57434cc09e03a3e46139e36a1d7863bb46fb`.

[Сравнение и ошибки](measurements/REPORT.md) · [Запуски и зависимости DAG](summary.json)

| Профиль | Run ID | Успех | Решение |
|---|---|---:|---|
| [baseline](baseline/manifest.json) | fa03f8f3e64549a3a41e8ddc51135a66 | 47.83% | [quality_block](baseline/validation.json) |
| [candidate](candidate/manifest.json) | 75bcb6ee344042a8be8680a851377b1d | 97.83% | [pass](candidate/validation.json) |
| [candidate-verified](candidate-verified/manifest.json) | 822767b2ed6e454b909850eb69eeda32 | 100.00% | [pass](candidate-verified/validation.json) |

## Airflow

- baseline manual__2025-02-01T00:00:00+00:00 → failed (failed, upstream_failed)
- candidate manual__2025-02-01T00:01:00+00:00 → success (success, success)
- candidate-verified manual__2025-02-01T00:02:00+00:00 → success (success, success)
- candidate-verified manual__2025-02-01T00:04:00+00:00 → success (success, success)

Контрольные суммы результатов сохранились при повторе.

## Проверки сервиса

- 46914c-1-active · [Ответы](deployment/46914c-1-active/smoke.json) · [Мониторинг](deployment/46914c-1-active/monitor.json)
- 46914c-2-rollback · [Ответы](deployment/46914c-2-rollback/smoke.json) · [Мониторинг](deployment/46914c-2-rollback/monitor.json)
- 46914c-3-restored · [Ответы](deployment/46914c-3-restored/smoke.json) · [Мониторинг](deployment/46914c-3-restored/monitor.json)
