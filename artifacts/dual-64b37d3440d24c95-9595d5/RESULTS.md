# Результаты проверки и отката выпуска

Коммит интеграции `dc35fdc56f49c163621b173645f5646e54fd2527`. Образ API `course-dual-api:dc35fdc56f49`.

Реестр shop-agent, эксперимент shop-agent-lifecycle. Активная версия shop-agent-v2, профиль candidate-verified, MLflow run `28e85c0d65bd4b4a8711bfafbd6e7c58`.

SHA-256 исходных файлов агента `a76c3cb6091386e458799345141ad89182cf7f3df14f80468fbdd5ac7bac5378`.

[Сравнение и ошибки](measurements/REPORT.md) · [Запуски и зависимости DAG](summary.json)

| Профиль | Run ID | Успех | Решение |
|---|---|---:|---|
| [baseline](baseline/manifest.json) | bca3d3c4d15e456a9f861cbc38de8208 | 47.83% | [quality_block](baseline/validation.json) |
| [candidate](candidate/manifest.json) | f4b6a0f8371e4e53b788cc94f84610ef | 97.83% | [pass](candidate/validation.json) |
| [candidate-verified](candidate-verified/manifest.json) | 28e85c0d65bd4b4a8711bfafbd6e7c58 | 100.00% | [pass](candidate-verified/validation.json) |

## Airflow

- baseline manual__2026-12-21T10:39:59.944228+00:00 → failed (failed, upstream_failed)
- candidate manual__2026-12-21T10:40:09.525992+00:00 → success (success, success)
- candidate-verified manual__2026-12-21T10:40:21.761636+00:00 → success (success, success)
- candidate-verified manual__2026-12-21T10:40:33.625427+00:00 → success (success, success)

Контрольные суммы результатов сохранились при повторе.

## Проверки сервиса

- bd9e2a-1-active · [Ответы](deployment/bd9e2a-1-active/smoke.json) · [Мониторинг](deployment/bd9e2a-1-active/monitor.json)
- bd9e2a-2-rollback · [Ответы](deployment/bd9e2a-2-rollback/smoke.json) · [Мониторинг](deployment/bd9e2a-2-rollback/monitor.json)
- bd9e2a-3-restored · [Ответы](deployment/bd9e2a-3-restored/smoke.json) · [Мониторинг](deployment/bd9e2a-3-restored/monitor.json)
