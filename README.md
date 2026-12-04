# ЛР1 — Рыболовная фирма

Минимальная информационная система учета деятельности рыболовной фирмы. Проект разработан по ТЗ из `docs/TECHNICAL_SPECIFICATION.md` и требованиям ЛР1 по дисциплине «Методология и практики DevOps».

## 1. Что реализовано

- HTTP API на FastAPI.
- Реляционная БД PostgreSQL 17.
- 5 связанных сущностей: `boats`, `crews`, `fish_types`, `trips`, `catches`.
- Проверка внешних ключей при создании рейса и улова.
- Бизнес-правило: суммарная масса улова рейса не может превышать грузоподъемность катера.
- Обработка ошибок HTTP 404/409/422.
- `GET /health` с проверкой соединения с БД.
- `GET /version` с версией и commit SHA работающего релиза.
- Отчет по рейсам и отчет за период.
- Конфигурация через переменные окружения.
- Docker Compose для API и PostgreSQL.
- SQL-схема и начальные данные.
- Тесты и Makefile.
- Git-процесс: feature-ветка, несколько коммитов, PR/MR, merge, конфликт и тег `v0.1.0`.

## 2. Документы проекта

- `docs/TECHNICAL_SPECIFICATION.md` — формальное ТЗ.
- `docs/API.md` — описание API.
- `docs/DATA_MODEL.md` — схема БД и связи.
- `docs/GIT_DEFENSE.md` — сценарий защиты Git.
- `docs/DEMO.md` — пошаговая демонстрация API.

## 3. Быстрый запуск

Инструкция по полноценному запуску, учётной записи приложения, volume и проверкам находится в `docs/LR4_CONTAINERIZATION.md`.

```bash
# Только если .env ещё не существует. Существующий .env не перезаписывайте.
cp .env.example .env
# добавьте отдельный POSTGRES_APP_PASSWORD в .env
make up
make db-bootstrap
make migrate
make container-check
```

Swagger UI: `http://127.0.0.1:8000/docs`. Проверка: `curl http://127.0.0.1:8000/health` (ожидается HTTP 200 и JSON со `status = ok`).

### БД

PostgreSQL не публикует порт на хост. Для доступа используйте контейнер администратора:

```bash
docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

Внутри `psql`: `\dt`, затем `SELECT * FROM boats;`, `SELECT * FROM crews;`, `SELECT * FROM fish_types;`, `SELECT * FROM trips;`, `SELECT * FROM catches;`.

## 4. API

### Служебный

- `GET /health`

### Справочники

- `GET/POST /api/boats`
- `GET/POST /api/crews`
- `GET/POST /api/fish-types`

### Операционные сущности

- `GET/POST /api/trips`
- `GET/POST /api/catches`

### Отчеты

- `GET /api/reports/catch-by-trip`
- `GET /api/reports/catch-by-period?date_from=2026-09-01&date_to=2026-09-30`
- `GET /api/reports/catch-by-fish-type`

Полное описание — в `docs/API.md`.

## 5. Главное бизнес-правило

Для одного рейса:

```text
SUM(catches.weight_kg) <= boats.capacity_kg
```

Если новая запись нарушает правило, API отвечает `422`.

## 6. Проверка требований ТЗ

```bash
make verify
make container-check
```

Матрица соответствия «требование → реализация → проверка» находится в приложении А файла `docs/TECHNICAL_SPECIFICATION.md`.

## 7. Git-процесс

Каждая новая функция выполняется по цепочке:

```text
задача → feature-ветка → несколько коммитов → локальная проверка → push → PR/MR → review → merge → tag
```

Пример:

```bash
git switch main
git pull --rebase
git switch -c feature/catch-capacity-rule
make verify
git add .
git commit -m "feat: validate catch capacity"
git push -u origin feature/catch-capacity-rule
```

После ревью выполняется merge в `main`.

## 8. Конфликт слияния

```bash
git switch main
git switch -c conflict-demo
# изменить одну строку README.md и сделать commit
# в main изменить ту же строку и сделать commit
git switch conflict-demo
git merge main
```

После возникновения конфликта исправить файл и:

```bash
git add README.md
git commit -m "chore: resolve merge conflict"
```

## 9. Версия

```bash
git tag -a v0.1.0 -m "ЛР1: первая минимально рабочая версия"
git push origin v0.1.0
```

## 10. Что не должно попасть в Git

`.env`, `.venv/`, кэши Python, `backup.sql`, локальные файлы IDE и другие служебные файлы.

Проверка:

```bash
git ls-files .env
```

Команда не должна выводить `.env`.

## 11. Команды Makefile и проверочный контур ЛР3

Первоначальная настройка и полный проверочный gate:

```bash
make setup
make verify
```

`make verify` включает форматирование и lint (Ruff), SAST (Bandit), unit/API-тесты, отчёт покрытия и JUnit-отчёт. Тесты локально используют изолированную SQLite в памяти, если не задан `TEST_DATABASE_URL`; CI запускает тот же набор на отдельном PostgreSQL `fishing_test`.

Полное описание команд, конфигурации тестовой БД и матрица покрытия ТЗ: `docs/TESTING.md`. Правила недопустимости пропуска тестов и ослабления анализаторов: `docs/QUALITY_RULES.md`. Разделение задач ЛР3 между участниками: `docs/LR3_MY_PART.md`.

Доступные команды: `make setup`, `make run`, `make test`, `make quality`, `make security`, `make coverage`, `make migrate`, `make backup`, `make restore`, `make restore-new-volume`, `make verify`, `make up`, `make down`, `make container-check`, `make container-persistence-check`, `make scale-up`, `make scale-check`, `make scale-down`.


## 12. Лабораторная работа №2 — Linux deployment

ЛР2 выполняется **без Docker**. Готовая схема, systemd unit, скрипты повторного развертывания и чек-лист приемки находятся в:

- `docs/LR2_DEPLOYMENT.md`
- `docs/LR2_REQUIREMENTS.md`
- `deploy/app/fishing-firm.service`
- `deploy/app/install.sh`
- `deploy/db/setup-db.sh`
- `deploy/firewall/app-ufw.sh`
- `deploy/firewall/db-ufw.sh`

В ЛР2 схема БД создается отдельно администратором PostgreSQL. Приложение не выполняет DDL при старте, что позволяет ограничить права `fishing_app` операциями DML.

## 13. Лабораторная работа №4 — Containerization

- `Dockerfile` и `.dockerignore` закрепляют базовый image, запускают API от UID `10001` и не включают секреты в образ.
- `docker-compose.yml` задаёт внутреннюю сеть, named volume, healthchecks, лимиты ресурсов и закрытый порт БД.
- `make container-check` проверяет политики конфигурации и запущенных контейнеров.
- `make container-persistence-check` проверяет пересоздание контейнеров/образа, сохранность данных и завершение по SIGTERM. Запускать только на учебной VM.
- `make restore-new-volume` восстанавливает backup в отдельный новый volume.
- Дополнительный профиль Nginx и два API-экземпляра: `make scale-up`, `make scale-check`, `make scale-down`.

Полная матрица требований и сценарий защиты: `docs/LR4_CONTAINERIZATION.md`.


## 14. Лабораторная работа №5 — Continuous Integration

CI настроен через GitHub Actions: проверки стиля, тесты на отдельной PostgreSQL БД, миграции и backup, поиск секретов, аудит зависимостей, SAST, проверка Docker-образа и публикация в Docker Hub только после успешных обязательных jobs. Настройка secrets, branch protection, CODEOWNERS и сценарии защиты: `docs/LR5_CONTINUOUS_INTEGRATION.md`.

## 15. Лабораторная работа №6 — Continuous Delivery

После успешной публикации commit-SHA образа в Docker Hub workflow автоматически разворачивает его в отдельном pre-production Compose-проекте. На целевом сервере выполняется только pull; конфигурация и пароли хранятся отдельно от образа. Выпуск принимается только после healthcheck, `/health`, `/version` и read-only smoke-check основных API-сценариев. Неуспешная проверка вызывает rollback и оставляет deploy job красным. Ручное развертывание SHA и возврат предыдущего релиза: `docs/LR6_CONTINUOUS_DELIVERY.md`.


## Lab 8 — Observability

The repository includes application JSON request logs, `X-Request-ID` correlation, Prometheus metrics (`/metrics`), Prometheus alert rules, a provisioned Grafana dashboard, Node Exporter on both Ansible-managed VMs, and cAdvisor on the application VM. GitHub Actions publishes the immutable SHA image; the Ansible application role pulls that exact image (it no longer rebuilds the API on the target VM) and verifies `/health`, `/version`, the business report and `/metrics`.

Start with `docs/LR8_START_HERE.md`. See `docs/LR8_OBSERVABILITY.md` for the implementation, `docs/OBSERVABILITY_RUNBOOK.md` for deployment, incident diagnosis and recovery, and `docs/LR8_INCIDENT_TEMPLATE.md` to record incident evidence. The observability stack is deployed by the Ansible playbook; Grafana and Prometheus bind to loopback and should be accessed through an SSH tunnel.
