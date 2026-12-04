# Lab 8 — диагностика и восстановление Fishing Firm

## Доступ к инструментам

Grafana и Prometheus слушают только loopback application VM. На рабочей машине открой SSH-туннель:

```bash
ssh -L 3000:127.0.0.1:3000 -L 9090:127.0.0.1:9090 devops@APP_VM_IP
```

- Grafana: `http://127.0.0.1:3000`
- Prometheus: `http://127.0.0.1:9090`
- API: `http://APP_VM_IP:8000`
- API metrics: `http://APP_VM_IP:8000/metrics`

В Grafana открыть dashboard **Fishing Firm — Observability Overview**. Для связи запроса с логом использовать ответный заголовок `X-Request-ID` и искать тот же `request_id` в `docker logs fishing-firm-api`. Логи JSON не содержат URL query, Authorization, Cookie, body или текста исключений.

## Быстрая диагностика

Для каждого инцидента фиксировать evidence по шаблону `docs/LR8_INCIDENT_TEMPLATE.md`: симптомы, затронутый компонент, request ID, метрику/alert, root cause, восстановление и действие по предотвращению повторения.

1. Grafana: посмотреть API availability, app readiness, HTTP error rate, p95, CPU, RAM, disk и container memory.
2. Prometheus → Status → Targets: проверить `fishing-firm-api`, `node-exporter` (оба VM targets), `cadvisor`. `UP=0` означает, что Prometheus не может опросить target.
3. На app VM: `docker ps`, `docker compose -f /opt/fishing-firm/app-compose.yml logs --tail=100 api` (если Compose project directory содержит этот файл, выполнять из `/opt/fishing-firm`), либо `docker logs --tail=100 fishing-firm-api`.
4. На DB VM: `docker ps`, `docker logs --tail=100 fishing-firm-db` (имя контейнера сверить через `docker ps`).
5. Проверить API: `curl -i http://127.0.0.1:8000/health`, `curl -s http://127.0.0.1:8000/version`, `curl -s http://127.0.0.1:8000/metrics`.
6. Проверить хост: `df -h`, `free -h`, `uptime`, `docker stats --no-stream`.

Не выводить `.env`, Ansible Vault, Docker inspect с переменными окружения и реальные секреты на экран.

## Инцидент: PostgreSQL недоступен

Проводить только на учебном стенде в согласованное окно: остановка БД делает API-запросы, которым нужна БД, временно неработоспособными.

1. Зафиксировать состояние до изменения: `python scripts/capture_release_state.py --url http://APP_VM_IP:8000 --output reports/release-state-before-db-stop.json`.
2. На DB VM остановить именно учебный сервис БД: `docker ps` → определить контейнер PostgreSQL → `sudo docker stop <db-container>`.
3. На app VM выполнить `curl -i http://APP_VM_IP:8000/health`; ожидается HTTP 503. В Grafana должна измениться `fishing_firm_app_ready` на 0; Prometheus rule `FishingFirmDatabaseNotReady` должен перейти в Pending/Firing после установленного времени `for`.
4. Проверить JSON-лог приложения: `sudo docker logs --since 3m fishing-firm-api`; найти `event_type=http_request`, `/health`, `status_code=503` и `request_id`. В логах не должно быть пароля/сообщения драйвера с credentials.
5. Восстановить БД: `sudo docker start <db-container>` на DB VM. Не удалять контейнер или volume.
6. Дождаться `pg_isready`/healthy, затем проверить `curl -i http://APP_VM_IP:8000/health`; ожидается HTTP 200 и `fishing_firm_app_ready=1`.
7. Снять состояние после: `python scripts/capture_release_state.py --url http://APP_VM_IP:8000 --output reports/release-state-after-db-recovery.json`. Сопоставить время, health и version в двух JSON-файлах.

Если PostgreSQL управляется Ansible другим именем/Compose project, определить точное имя через `docker ps`; не использовать случайный контейнер.

## Типовые неисправности

| Симптом | Компонент-кандидат | Подтверждение | Восстановление |
|---|---|---|---|
| API `/health` HTTP 503, app readiness 0 | PostgreSQL, сеть API↔DB, DB credentials | API JSON logs, DB logs, `pg_isready`, Prometheus readiness gauge | Восстановить DB/network/config; проверить grants и повторить `/health` |
| `fishing-firm-api` target DOWN | API, app host, firewall, порт 8000 | Prometheus Targets, `curl /metrics`, `ss -lntp`, `docker ps` | Запустить/restart API, исправить bind/firewall; повторно проверить target |
| Node Exporter target DOWN | Node Exporter, DB firewall, маршрут между VM | Prometheus Targets, `docker ps`, `curl http://DB_VM_IP:9100/metrics`, UFW status | Запустить exporter; разрешить TCP/9100 только от app VM |
| Disk alert firing / нехватка места | Корневая файловая система app или DB VM | Grafana disk panel, Prometheus `HostRootFilesystemLowSpace`, `df -h`, `du -xhd1 /var` | Удалять только подтверждённые ненужные журналы/образы; сохранить данные БД, volumes и резервные копии |
| Container restart | API container / Docker daemon / host | Grafana restart panel, Prometheus `FishingFirmApiContainerRestarted`, `docker events --since 10m`, `docker inspect fishing-firm-api` | Изучить exit/OOM и JSON logs, устранить первопричину; затем `docker start` или повторить Ansible deploy после проверки |
| Container memory limit exceeded / OOM | API container | Grafana container memory panel, Prometheus `FishingFirmApiContainerMemoryNearLimit`, `docker inspect` (`State.OOMKilled`) и `docker stats --no-stream` | Исправить утечку/нагрузку или обоснованно изменить лимит; повторить тесты и проверить отсутствие OOM после запуска |
| Ошибки 5xx или latency p95 | Новая версия приложения, DB или ресурсное ограничение | HTTP metrics, request_id JSON log, deploy SHA, зависимость DB | Ansible автоматически возвращает предыдущую manifest/image при ошибке проверок; для ручного возврата выполнить `make ansible-rollback`; подтвердить `/version` и business report |
| Grafana недоступна | Grafana container, disk, provisioning | `docker ps`, `docker logs fishing-firm-grafana`, `curl http://127.0.0.1:3000/api/health` | Исправить конфигурацию/ресурс, `docker compose up -d grafana`; не очищать Grafana volume |
| Неверная конфигурация | Ansible vars, Compose/Jinja template, Prometheus rules | `make ansible-syntax`, `make observability-config-check`, Ansible task output | Исправить tracked config, повторить syntax/config checks, затем Ansible deploy |
| Порт недоступен / target недоступен | listener, firewall, маршрут между VM | Prometheus → Status → Targets (`UP=0`), `ss -lntp`, `ufw status`, `curl -v` с app VM | Восстановить listener или открыть только нужный порт/источник; повторить scrape check |
| Недостаточно прав | owner/mode, UFW/SSH account, sudo policy | `stat -c '%a %U:%G %n' /opt/fishing-firm/app-compose.yml /opt/fishing-observability/.env`, Ansible output | Восстановить root:root и mode 0600 для секретных файлов, минимальные sudo/UFW grants |
| Healthcheck failed | API process, DB dependency, app configuration | Docker health state, `/health`, `fishing_firm_app_ready`, request JSON logs | Исправить причину, дождаться healthy, повторить release verification |
| Секрет может попасть в лог | application logging middleware or another logger | `make verify`, тест `test_request_logging_does_not_include_query_or_authorization_secrets`, тест exception redaction | Остановить публикацию логов, удалить доступ к небезопасному логу, сменить секрет и добавить регрессионный тест |

## Конфигурационные проверки и восстановление

```bash
make ansible-collections
make ansible-syntax
make observability-config-check
make ansible-deploy
```

После изменения monitoring config повторно применить Ansible playbook. Docker Compose volume `prometheus_data` и `grafana_data` не удалять: они содержат историю метрик и состояние Grafana.

## Безопасность журналов

Приложение пишет JSON-записи в stdout. Middleware записывает только метод, route template, статус, длительность и UUID request ID. Не добавлять в логи request/response body, query strings, cookies, Authorization, пароли БД, токены или текст исключения от драйвера. При подозрении на утечку остановить публикацию логов, ограничить доступ к Docker logs, сменить скомпрометированный secret и проверить историю логирования.


## Application rollback with Ansible

The application role saves the previous Compose file and full SHA in `/opt/fishing-firm/current-tag` before changing the running container, then updates `previous-tag` after a successful release. If `/health`, `/version`, the business report or `/metrics` verification fails, the role restores the saved Compose file, starts the previous image from the local cache (`pull: never`), verifies the old `/version`, and returns a failed deployment result. This keeps the release red while the service is restored.

For an intentional manual rollback, run from the repository root after confirming `/opt/fishing-firm/previous-tag` is present on the app VM:

```bash
make ansible-rollback
```

The rollback playbook reads and validates the full SHA, applies the previous release, and verifies health, version, business report and metrics. It keeps the currently running SHA as the next rollback target.


## Матрица демонстрационных проверок ЛР8

Выполнять только на учебных VM и по одному сценарию за раз. Перед изменением сохранить before snapshot; после восстановления — after snapshot. Не удалять Docker volumes и не использовать `docker system prune --volumes`.

| Проверка | Как показать/создать событие на учебном стенде | Где увидеть подтверждение | Восстановление |
|---|---|---|---|
| Остановка базы данных | На DB VM выполнить `sudo docker stop fishing-firm-db` | API `/health` вернёт 503, `fishing_firm_app_ready=0`, alert `FishingFirmDatabaseNotReady`, JSON request log с request ID | `sudo docker start fishing-firm-db`; дождаться healthy и readiness=1 |
| Неверная конфигурация | В локальной копии временно изменить тестовую копию переменной/Compose YAML, не рабочий `/opt`; запустить `docker compose config --quiet` или `make observability-config-check` | Ненулевой exit code CI/config validation и конкретная ошибка конфигурации | Вернуть tracked config; повторить `make observability-config-check` |
| Нехватка места | Использовать snapshot/клон учебной VM с намеренно небольшим root-диском и тестовыми данными; не заполнять root-диск рабочей VM | Grafana Root filesystem panel, `df -h` и alert `HostRootFilesystemLowSpace` при свободном месте ниже 15% | Удалить клон или тестовые данные на нём; дождаться, что свободное место восстановилось и alert перешёл в Resolved |
| Перезапуск контейнера | На app VM зафиксировать время и выполнить `sudo docker restart fishing-firm-api` | `docker events`, `container_start_time_seconds`, Grafana restart panel и alert `FishingFirmApiContainerRestarted` | Дождаться `healthy`, проверить `/health`, `/version` и `/metrics` |
| Превышение ограничения памяти | Только на клоне application VM: временно уменьшить `mem_limit` у Compose-сервиса `api` в тестовой копии до небольшого значения и создать контролируемую нагрузку. Не менять лимит рабочего API | `docker inspect` (`State.OOMKilled`), `docker stats`, cAdvisor memory panel; правило `FishingFirmApiContainerMemoryNearLimit` использует Compose label `service=api` и должно перейти в Pending/Firing до OOM при устойчивом превышении 90% | Удалить тестовый Compose-проект/вернуть исходный manifest клона; убедиться, что основной application VM не менялась |
| Ошибка новой версии | Использовать отдельный кандидатный SHA с заведомо проваленной release verification; не менять production/main | Ansible deploy task fails, `/version` mismatch или бизнес-check fails; логи и метрики показывают затронутый компонент | Автоматическое восстановление предыдущего Compose manifest/image; при необходимости `make ansible-rollback` |
| Нарушение прав доступа | На копии конфигурации/тестовом файле изменить права, не менять секретный `.env` на работающем хосте; выполнить Ansible syntax/config/access check | `stat`, Ansible failed task, `Permission denied` в сервисном журнале | Восстановить владельца root и минимальные права (секретные файлы 0600), повторить проверку |
| Недоступный порт | На DB VM временно остановить только контейнер Node Exporter: `sudo docker stop node-exporter`; не трогать SSH, порт PostgreSQL и API | Prometheus → Status → Targets показывает database Node Exporter `DOWN`, `up=0`; после `for: 1m` срабатывает `FishingFirmInfrastructureExporterDown` | `sudo docker start node-exporter`; проверить target `UP=1` и разрешённый TCP/9100 с application VM |
| Ошибка служебной проверки | В тестовой копии endpoint/ожидаемого значения сделать несовпадение или остановить DB в согласованном сценарии | `/health` или `scripts/check_observability.py` возвращает ошибку, CI/Ansible acceptance check становится красным | Исправить причину и повторить acceptance check |
| Утечка секрета в журнал | Не использовать настоящий секрет. Отправить в тестовый query/header/body уникальный маркер `TEST_SECRET_MARKER` и проверить логи через regression test | `tests/test_observability.py` подтверждает отсутствие marker в JSON access logs; CI job `tests` | Если marker обнаружен — отключить публикацию небезопасного лога, исправить logger, добавить regression test; скомпрометированный настоящий secret ротировать |

Некоторые сценарии проверяются непосредственно на живом приложении (например, остановка БД и рестарт контейнера), другие — изолированной симуляцией, чтобы не заполнять диск и не вызывать OOM на рабочей VM. В отчёте защиты явно указывать, какой тип демонстрации был выполнен.
