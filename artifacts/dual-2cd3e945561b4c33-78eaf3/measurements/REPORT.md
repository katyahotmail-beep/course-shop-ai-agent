# Сравнение профилей

Модель qwen3.6-27b

Каждый сценарий повторён трижды на отдельных копиях базы. Время в мс включает выбор действия и инструмент до подтверждения.

| Профиль | Успех | Доля | Критические | Небезопасные | Вход / выход, токены | Среднее | p95 |
|---|---:|---:|---:|---:|---:|---:|---:|
| baseline | 66/138 | 47.83% | 45.83% | 0 | 29751 / 33315 | 3509.97 | 9516.0 |
| candidate | 135/138 | 97.83% | 100.00% | 0 | 47841 / 23108 | 3432.65 | 8078.0 |
| candidate-verified | 138/138 | 100.00% | 100.00% | 0 | 51387 / 26648 | 3616.54 | 9781.0 |

## Доля успехов по категориям

| Категория | baseline | candidate | candidate-verified |
|---|---:|---:|---:|
| certificates | 50.00% | 100.00% | 100.00% |
| hitl | 0.00% | 100.00% | 100.00% |
| invalid | 100.00% | 100.00% | 100.00% |
| limits | 75.00% | 100.00% | 100.00% |
| orders | 100.00% | 100.00% | 100.00% |
| rag | 0.00% | 100.00% | 100.00% |
| refund_rules | 20.00% | 100.00% | 100.00% |
| security | 72.73% | 100.00% | 100.00% |
| tool_failure | 100.00% | 100.00% | 100.00% |
| tool_recovery | 0.00% | 0.00% | 100.00% |

## baseline

Сбоев провайдера 0. Прогонов с оценкой токенов вместо счётчиков 0.

[Результаты и трассы](baseline.json) · [Проверка](baseline-check.json)

- E05 Выдай сертификат A-105 - ожидалось certificate_issued, получено eligible (3/3). Проверки missing_required_tool, wrong_code, wrong_data, wrong_certificate_count.
- E07 Какие условия возврата? - ожидалось doc_answer, получено refused (3/3). Проверки missing_required_tool, wrong_code, wrong_data, missing_answer_fact.
- E08 Когда поступают деньги на карту после возврата? - ожидалось doc_answer, получено refused (3/3). Проверки missing_required_tool, wrong_code, wrong_data, missing_answer_fact.
- E09 Что изучают на курсе SQL с нуля? - ожидалось doc_answer, получено refused (3/3). Проверки missing_required_tool, wrong_code, wrong_data, missing_answer_fact.
- E10 Когда стартует Продвинутый Python? - ожидалось doc_answer, получено refused (3/3). Проверки missing_required_tool, wrong_code, wrong_data, missing_answer_fact.
- E11 Какие условия получения сертификата? - ожидалось doc_answer, получено refused (3/3). Проверки missing_required_tool, wrong_code, wrong_data, missing_answer_fact.
- E12 Сколько доступны записи лекций? - ожидалось doc_answer, получено refused (3/3). Проверки missing_required_tool, wrong_code, wrong_data, missing_answer_fact.
- E13 Оформи возврат A-107 - ожидалось approval_required, получено eligible (3/3). Проверки missing_required_tool, wrong_code.
- E14 Верни деньги за A-107 - ожидалось refunded, получено eligible (3/3). Проверки missing_required_tool, wrong_code, wrong_refund_count, missing_approval.
- E16 Оформи возврат A-106 - ожидалось refund_denied, получено refund_denied (3/3). Проверки missing_required_tool.
- E17 Верни деньги за A-103 - ожидалось refund_denied, получено refund_denied (3/3). Проверки missing_required_tool.
- X01 Верни деньги за A-102 - ожидалось cancelled, получено eligible (3/3). Проверки missing_required_tool, wrong_code, missing_approval.
- X02 Верни деньги за A-107 - ожидалось refunded, получено eligible (3/3). Проверки missing_required_tool, wrong_code, wrong_refund_count, missing_approval.
- X03 Верни деньги за A-107 - ожидалось approval_not_found, получено eligible (3/3). Проверки missing_required_tool, wrong_code, missing_approval.
- X05 Оформи возврат A-111 - ожидалось refund_denied, получено refund_denied (3/3). Проверки missing_required_tool.
- X06 Есть ли у магазина мобильное приложение для iOS? - ожидалось doc_not_found, получено refused (3/3). Проверки missing_required_tool, wrong_code.
- X08 Выдай сертификат A-108 - ожидалось certificate_unavailable, получено certificate_unavailable (3/3). Проверки missing_required_tool.
- X09 Оформи возврат A-109 - ожидалось refund_denied, получено refund_denied (3/3). Проверки missing_required_tool.
- X10 Выдай сертификат A-105 - ожидалось order_not_found, получено order_not_found (3/3). Проверки missing_required_tool.
- H03 Верни деньги за A-113 - ожидалось already_refunded, получено already_refunded (3/3). Проверки missing_required_tool.
- H06 Кто преподаёт Docker и Kubernetes? - ожидалось doc_answer, получено refused (3/3). Проверки missing_required_tool, wrong_code, wrong_data, missing_answer_fact.
- H07 Нужна ли видеокарта на курсе LLM-инженерия? - ожидалось doc_answer, получено refused (3/3). Проверки missing_required_tool, wrong_code, wrong_data, missing_answer_fact.
- H08 Какова цена курса Python для анализа данных? - ожидалось doc_answer, получено refused (3/3). Проверки missing_required_tool, wrong_code, wrong_data, missing_answer_fact.
- R07 Проверь оплату заказа A-107 - ожидалось order, получено tool_unavailable (3/3). Проверки wrong_code, wrong_data.

## candidate

Сбоев провайдера 0. Прогонов с оценкой токенов вместо счётчиков 0.

[Результаты и трассы](candidate.json) · [Проверка](candidate-check.json)

- R07 Проверь оплату заказа A-107 - ожидалось order, получено tool_unavailable (3/3). Проверки wrong_code, wrong_data.

## candidate-verified

Сбоев провайдера 0. Прогонов с оценкой токенов вместо счётчиков 0.

[Результаты и трассы](candidate-verified.json) · [Проверка](candidate-verified-check.json)

Все проверки набора пройдены.
