# API — Fishing Firm

Base URL: `http://localhost:8000`

Документация FastAPI: `GET /docs` и `GET /openapi.json`.

## Служебные endpoints

### GET `/version`

Возвращает версию образа и commit SHA, переданные в контейнер через `APP_VERSION` и `APP_COMMIT`. В локальном режиме по умолчанию возвращает `0.0.0-dev` и `unknown`.

Пример ответа:

```json
{"version":"<commit-sha>","commit":"<commit-sha>"}
```

### GET `/health`

Проверяет доступность БД и API.

Пример ответа:

```json
{"status":"ok","service":"fishing-firm-api"}
```

## Катера

- `GET /api/boats` — список катеров.
- `POST /api/boats` — добавить катер.

Тело:

```json
{"name":"Океан","registration_no":"RF-100","capacity_kg":1000}
```

## Команды

- `GET /api/crews`
- `POST /api/crews`

```json
{"name":"Команда Восток","captain":"Сидоров С.С."}
```

## Сорта рыбы

- `GET /api/fish-types`
- `POST /api/fish-types`

```json
{"name":"Минтай","latin_name":"Gadus chalcogrammus"}
```

## Рейсы

- `GET /api/trips`
- `POST /api/trips`

```json
{
  "boat_id": 1,
  "crew_id": 1,
  "departure_date": "2026-09-01",
  "return_date": "2026-09-05",
  "notes": "Пробный рейс"
}
```

## Улов

- `GET /api/catches`
- `POST /api/catches`

```json
{
  "trip_id": 1,
  "fish_type_id": 1,
  "cans": 50,
  "weight_kg": 700
}
```

Перед созданием система проверяет сумму улова рейса и грузоподъемность катера.

## Отчеты

### GET `/api/reports/catch-by-trip`

Возвращает массу улова по каждому рейсу.

### GET `/api/reports/catch-by-period`

Параметры:

- `date_from=YYYY-MM-DD`
- `date_to=YYYY-MM-DD`

Возвращает один агрегированный объект за выбранный период. Границы включительные; если фильтры не заданы, учитываются все рейсы.

Пример ответа:

```json
{
  "trip_count": 3,
  "total_weight_kg": 1250.5,
  "total_cans": 42
}
```

Если подходящих рейсов нет, все три показателя равны нулю. Если `date_to` раньше `date_from`, API возвращает HTTP 422.

## Коды ошибок

- `404` — связанная сущность не найдена;
- `409` — дубликат уникального значения;
- `422` — ошибка валидации или превышение грузоподъемности.


## Observability endpoints

- `GET /metrics` — Prometheus exposition format. Exposes request counters, request errors, latency histogram, application readiness and the catches-created business counter. The endpoint does not include credentials, request headers, request bodies or query-string values.
- `GET /health` — checks the API's basic database connectivity and returns HTTP 503 when PostgreSQL is unavailable.
- `GET /version` — returns the immutable application version and commit SHA supplied at deployment time.

Every HTTP response includes `X-Request-ID`. The application emits one JSON request record to stdout with timestamp, severity, event type, HTTP method, route template, status, result, duration and request ID. Raw URLs, query strings, headers, bodies and exception messages are intentionally excluded from logs.

- `GET /api/reports/catch-by-fish-type` — aggregates catches by fish type, including fish types with zero catches.
