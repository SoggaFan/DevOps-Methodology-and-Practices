# Лабораторная работа №8 — наблюдаемость, диагностика и итоговый процесс

## Цель

Добавить в существующую систему Fishing Firm наблюдаемость на уровне приложения и инфраструктуры, чтобы обнаруживать отклонения, связывать пользовательские запросы с журналами, диагностировать первопричину и восстанавливать работоспособность. Конфигурация должна храниться в репозитории и проходить проверки CI.

## Архитектура

- FastAPI: JSON request logs, `X-Request-ID`, `/metrics`, health/readiness gauge.
- Prometheus: scrape API, Node Exporter на app и DB VM, cAdvisor на app VM; хранение метрик 7 дней; alert rules.
- Grafana: provisioned Prometheus datasource и dashboard.
- Node Exporter: CPU, memory, disk and network на обеих Linux VM.
- cAdvisor: per-container CPU и memory на application VM.
- Ansible: создание exporters и provisioned monitoring stack; пароль Grafana берётся из Ansible Vault.

Порты Prometheus 9090 и Grafana 3000 bind to `127.0.0.1`; внешний доступ выполняется через SSH tunnel. Docker JSON-file logs ограничены ротацией (`max-size`/`max-file`), чтобы журналы контейнеров не заполняли файловую систему без ограничения. Node Exporter DB host слушает private DB VM IP и firewall принимает TCP/9100 только от app VM. cAdvisor listener также привязан к loopback.

## Изменения приложения

### JSON request logs

Для каждого HTTP-запроса middleware пишет JSON с timestamp, level, event_type, method, operation/route template, path, status_code, result, duration_ms и request_id. Ответ содержит `X-Request-ID` и `X-Instance-ID`. При отсутствии корректного UUID в `X-Request-ID` генерируется новый UUID.

В журнал не записываются query strings, заголовки, cookies, тело запроса/ответа и текст исключения. Отдельные тесты проверяют, что маркеры токена в query string, Authorization, Cookie, теле и тексте исключения не появляются в access log. Uvicorn access log отключён, чтобы не создавать дополнительный неструктурированный URL-журнал. Не добавлять секретные данные в новые `logger.*` вызовы.

### Метрики

| Metric | Значение |
|---|---|
| `fishing_firm_http_requests_total` | количество HTTP-запросов с labels method/operation/status |
| `fishing_firm_http_errors_total` | количество ответов 4xx/5xx |
| `fishing_firm_http_request_duration_seconds` | histogram времени ответа |
| `fishing_firm_app_ready` | 1 если `SELECT 1` к DB успешен, иначе 0 |
| `fishing_firm_catches_created_total` | предметный counter успешно созданных записей улова с момента запуска процесса API; Prometheus корректно обрабатывает reset counter после рестарта |

`/metrics` не зависит от FastAPI database dependency: он остаётся доступен, если DB недоступна, и выставляет `fishing_firm_app_ready=0`. Scrape endpoint исключён из request counter, чтобы Prometheus не создавал сам себе нагрузку в метриках бизнес-трафика. Labels используют route templates, а не произвольные URL/ID, чтобы избежать high cardinality.

## Мониторинг и правила обнаружения

Prometheus scrape jobs: `fishing-firm-api`, `node-exporter` (два targets), `cadvisor`, `prometheus`. Alert rules: API target down, DB readiness false, HTTP error ratio выше 5%, p95 выше 1.5 s, инфраструктурный exporter down, API container memory выше 90% лимита, перезапуск API container и свободное место root filesystem ниже 15%. Grafana dashboard содержит availability, request rate, errors, p95 latency, DB readiness, catches created, CPU, RAM, root filesystem, network traffic, container CPU, memory, процент использования memory limit и число перезапусков API за последние 10 минут. Prometheus evaluates and exposes alert states; external email/Slack notifications are not configured.

## Ansible deployment

`ansible/playbooks/site.yml` запускает Node Exporter на обеих VM и observability role на app VM. Grafana credentials добавляются в `ansible/group_vars/secrets.yml` и хранятся через Ansible Vault. Не хранить plaintext `secrets.yml` в Git. Ansible создаёт `/opt/fishing-observability/.env` с mode 0600.

## CI gate

CI дополнен jobs `observability-config` и `ansible-validation`: Compose-конфигурация проходит `docker compose config`, dashboard JSON валидируется `python -m json.tool`, Prometheus scrape config и alert rules проверяются `promtool`, Ansible playbooks проходят syntax-check и ansible-lint. Job `publish-image` зависит от обоих новых gates, поэтому образ не публикуется при ошибке monitoring/Ansible конфигурации. Для `feature/lr8-observability` CI публикует immutable SHA image. Развёртывание двух LR7 VM выполняется Ansible с controller после успешной публикации. Старый LR6 `deploy-preprod` workflow намеренно не запускается для LR8, поскольку он направлен на отдельный preproduction host.

## Функциональное изменение для end-to-end процесса

Добавлен `GET /api/reports/catch-by-fish-type`: агрегирует количество рейсов, вес улова и количество банок по каждому типу рыбы, включая виды с нулевым уловом. Тест проверяет aggregation и empty rows. Рекомендуемый release process: GitHub Issue (форма `.github/ISSUE_TEMPLATE/lr8-observability.yml`) → `feature/lr8-observability` → локальные `make verify` → PR → review CODEOWNER → CI → immutable Docker image SHA → Ansible pull/deployment на app VM → `/version`, `/health`, бизнес-отчёт и `/metrics`. Обязательные review и успешные status checks нужно включить в GitHub Rulesets/Branch protection; наличие CODEOWNERS и PR template само по себе не запрещает merge. Ansible вычисляет полный SHA текущего Git checkout, скачивает точный tag и сравнивает его с OCI label `org.opencontainers.image.revision`, который записывается при сборке в CI. Runtime `/version` дополнительно проверяется после запуска. Это не позволяет принять только переменную окружения за доказательство идентичности image. Не запускать Ansible до успешного `publish-image` для того же SHA. Не считать deployment фактически выполненным до применения playbook на своих VM и успешной проверки окружения.

## До/после и incident response

`scripts/capture_release_state.py` сохраняет timestamp, commit, `/health`, `/version` и `/metrics` в JSON. Выполнять до и после релиза. JSON snapshot содержит только время, SHA, HTTP-статусы и выбранные не-секретные samples метрик; локальные snapshot-файлы игнорируются при обычном `git status`, а для включения в PR их нужно явно проверить и добавить через `git add -f reports/release-state-before.json reports/release-state-after.json`. `make ansible-deploy` требует чистого Git checkout, чтобы конфигурация на сервере соответствовала опубликованному commit SHA. Файлы snapshot не содержат пароли или токены. `docs/OBSERVABILITY_RUNBOOK.md` содержит безопасный DB outage сценарий: остановить только DB container учебной среды, увидеть HTTP 503 / app readiness 0 / JSON request log, затем запустить DB и подтвердить HTTP 200 / readiness 1. `docs/LR8_INCIDENT_TEMPLATE.md` фиксирует симптомы, request ID, метрики, root cause, восстановление и post-incident action. Этот сценарий нужно фактически выполнить на учебных VM и заполнить incident evidence; наличие процедуры само по себе не доказывает, что инцидент был проведён.

## После инцидента: предотвращение повторения

Добавлены тесты, которые проверяют JSON request record, UUID request ID, отсутствие токена из query string и Authorization header в логах, наличие обязательных metric families и новый business report. CI выполняет эти тесты и отдельную валидацию Prometheus rules/dashboard. Это переносит обнаружение проблем из ручной проверки в постоянный автоматизированный gate.

## Проверка после развертывания

```bash
make verify
make observability-config-check
make observability-check APP_BASE_URL=http://APP_VM_IP:8000
python scripts/capture_release_state.py --url http://APP_VM_IP:8000 --output reports/release-state-after.json
```

Дополнительно в Grafana убедиться, что API, два Node Exporter targets и cAdvisor доступны; метрики CPU/RAM/Disk отображаются; `fishing_firm_catches_created_total` меняется после успешного `POST /api/catches`; алерты видны на странице Alerts.

## Что остаётся за пределами автоматического доказательства

Архив содержит реализацию и автоматические проверки. Фактический deployment на двух VM, Grafana screenshots, before/after snapshots, incident execution, alert firing/resolution и PR review требуют выполнения в вашей инфраструктуре и не считаются выполненными только потому, что конфигурация добавлена в репозиторий.


## Traceability matrix: 15 заданий

1. Structured logs — implemented in API middleware.
2. Timestamp, level, event type, operation/path template, result, request ID — emitted for each non-metrics HTTP request.
3. Secret exclusion — request body, raw URL/query, headers, cookies and exception message are not logged; dedicated test covers query, Authorization, Cookie and body data.
4. Request/error/duration/readiness/business metrics — exposed at `/metrics`.
5. Prometheus and Grafana — provisioned by Ansible observability role.
6. Infrastructure metrics — Node Exporter on both VMs and cAdvisor on application VM.
7. Grafana dashboard — availability, load, errors, p95, app readiness, business counter, CPU, RAM, disk, network and container resources.
8. Problem detection — Prometheus alert rules included and validated in CI; actual firing should be demonstrated after deployment.
9. Diagnosis/recovery instructions — `docs/OBSERVABILITY_RUNBOOK.md`.
10. Observability configuration — stored under `monitoring/` and Ansible roles/templates.
11. Functional change — fish-type catch aggregation endpoint and test are implemented; PR/CI/image/deploy must be executed in the actual GitHub environment.
12. Before/after state — `scripts/capture_release_state.py` writes non-secret JSON snapshots.
13. Incident diagnosis/recovery — DB outage procedure documents how to correlate HTTP 503, JSON request log, readiness gauge and restoration. Execute on the lab VMs and save evidence.
14. Prevention — secret-redaction/API metric tests and Prometheus config validation run as CI gates; alerts make repeat incidents visible earlier.
15. Acceptance barriers — CI checks, immutable SHA image, PR checklist, CODEOWNERS review for application/monitoring/Ansible changes and Ansible Vault. Enable branch protection/required reviews and require successful status checks (`style`, `tests`, `migration`, `backup`, `security`, `build`, `container-check`, `observability-config`, `ansible-validation`) in GitHub repository settings if not already configured; CODEOWNERS alone does not block a merge.

Implementation in this archive is not the same as a completed remote exercise: Ansible deployment, actual alert firing/resolution, incident recovery and PR review must be run and evidenced on the lab infrastructure.
