# Лабораторная работа №6 — Continuous Delivery и проверка работающего релиза

## 1. Архитектура выпуска

После публикации образа CI запускает временный pre-production smoke test на GitHub-hosted runner:

- Compose запускает опубликованный API image и отдельную PostgreSQL с тестовыми данными;
- `release-smoke-check.py` проверяет `/health`, `/version` и read-only сценарии API;
- после проверки контейнеры, сеть и выделенный для job volume удаляются;
- runner временный: этот smoke test не создаёт постоянную preprod-среду и не требует SSH-сервера.

Схема потока:

```text
feature branch → PR → CI checks → merge to main
                                  ↓
                           Docker Hub :<commit-sha>
                                  ↓
                 GitHub Actions: временный Compose
                                  ↓
                     smoke checks → cleanup

          optional: PREPROD_DEPLOY_ENABLED=true
                                  ↓
              SSH fishing-deploy → постоянный сервер
```

Реальный SSH deploy и ручной release/rollback сохранены для будущего постоянного сервера. Они пропускаются, пока repository Actions variable `PREPROD_DEPLOY_ENABLED` не установлена в точное значение `true`. В deploy Compose нет секции `build:`: на целевой сервер скачивается уже опубликованный image.

## 2. Что добавлено в проект

| Файл | Назначение |
|---|---|
| `deploy/preprod/compose.yml` | Pre-production Compose stack с отдельной БД и настраиваемым volume |
| `deploy/preprod/.env.example` | Шаблон серверных настроек без действующих паролей |
| `deploy/preprod/host-setup.sh` | Создание пользователя `fishing-deploy`, SSH-доступа, sudo-ограничения и серверных файлов |
| `deploy/preprod/remote-release.sh` | Pull конкретного SHA, запуск, health/smoke-check и автоматический rollback |
| `deploy/preprod/release-smoke-check.py` | Проверка `/health`, `/version` и GET-сценариев веб-интерфейса |
| `.github/workflows/ci.yml` | Публикация образа и временный preprod smoke test; опциональный SSH deploy |
| `.github/workflows/preprod-release.yml` | Ручное развертывание SHA-тега или rollback на постоянный сервер |
| `app/main.py` | Endpoint `GET /version` |
| `tests/test_api.py` | Тест endpoint версии |

## 3. Подготовка Linux-сервера

Следующие шаги нужны только для будущего постоянного SSH preprod-сервера. Временный smoke test из раздела 1 работает без VM, Tailscale и SSH.

Для постоянного сервера требуется отдельная Ubuntu VM с Docker Engine и Docker Compose v2, доступом к Docker Hub и подключением к тому же Tailscale tailnet, что и GitHub Actions runner. `PREPROD_HOST` должен указывать на Tailscale IPv4-адрес или MagicDNS-имя сервера. Tailnet ACL должен разрешать узлу с тегом `tag:ci` подключаться к серверу по TCP/22, а firewall — входящий SSH через интерфейс `tailscale0`. Для firewall, настроенного скриптом `deploy/firewall/app-ufw.sh`, запускайте скрипт после подключения Tailscale.

### 3.1. Создать отдельную SSH-учётную запись

На доверенном компьютере создать отдельную пару ключей для pipeline:

```bash
ssh-keygen -t ed25519 -f fishing-preprod-deploy -C "github-actions-preprod"
```

Скопировать **только публичный** файл `fishing-preprod-deploy.pub` на Linux-сервер (например, через `scp`). На Linux-сервере из корня клона репозитория выполнить установку, передав публичный ключ:

```bash
sudo ./deploy/preprod/host-setup.sh "$(cat fishing-preprod-deploy.pub)"
```

Перед запуском подключите сервер к Tailscale. Если UFW установлен, `host-setup.sh` разрешит SSH на TCP/22 через `tailscale0`; если интерфейс отсутствует, установка завершится с понятной ошибкой вместо оставления недоступного deploy-хоста.

Скрипт создаёт пользователя `fishing-deploy`, каталог `/opt/fishing-firm-preprod`, копирует Compose/SQL/smoke-check файлы и устанавливает root-owned команду `/usr/local/sbin/fishing-preprod-release`. Пользователь `fishing-deploy` **не добавляется** в группу `docker`; через sudo ему разрешена только эта команда. При изменении серверных release-скриптов повторно запустить `host-setup.sh`; существующий `.env` скрипт не перезаписывает.

### 3.2. Настроить серверный `.env`

Открыть файл:

```bash
sudo nano /opt/fishing-firm-preprod/.env
```

Обязательно изменить (удобно сгенерировать значения командами `openssl rand -hex 32`, используя разный результат для каждого пароля):

- `POSTGRES_PASSWORD` — длинный пароль администратора БД;
- `POSTGRES_APP_PASSWORD` — другой длинный пароль пользователя приложения;
- `IMAGE_REPOSITORY` — `docker.io/<DockerHubUsername>/fishing-firm`.

`IMAGE_TAG`, `APP_VERSION` и `APP_COMMIT` при первом выпуске обновит release-скрипт. Файл должен принадлежать root и иметь права `600`:

```bash
sudo chown root:root /opt/fishing-firm-preprod/.env
sudo chmod 600 /opt/fishing-firm-preprod/.env
```

### 3.3. Дать серверу доступ на чтение Docker Hub

В Docker Hub создать отдельный Access Token с правом **Read** для нужного repository. На сервере выполнить вход именно для root Docker client, не помещая токен в командную историю:

```bash
read -rsp "Docker Hub read-only token: " DOCKERHUB_TOKEN; echo
printf '%s' "$DOCKERHUB_TOKEN" | sudo docker login --username '<DockerHubUsername>' --password-stdin
unset DOCKERHUB_TOKEN
```

Проверить, что команда завершилась `Login Succeeded`. Учетные данные будут сохранены в root Docker config; deploy-пользователю они не выдаются.

### 3.4. Добавить настройки GitHub Actions

Чтобы включить реальный SSH deploy, сначала в **Settings → Secrets and variables → Actions → Variables** создать **repository variable**:

| Variable | Значение |
|---|---|
| `PREPROD_DEPLOY_ENABLED` | `true` |

Пока постоянный сервер не подготовлен, оставьте эту переменную неустановленной или задайте значение `false`: автоматический и ручной SSH deploy будут пропущены, а временный smoke test продолжит выполняться.

В репозитории открыть **Settings → Environments** и создать окружение `preproduction`. При наличии такой возможности ограничить deployment branch веткой `main`; можно включить Required reviewers для ручного одобрения. В GitHub Free обязательное approval для приватного репозитория может быть недоступно — само ограничение workflow на `main` всё равно действует.

В Variables окружения `preproduction` добавить:

| Variable | Значение |
|---|---|
| `PREPROD_HOST` | Tailscale IPv4-адрес или MagicDNS-имя Linux-сервера |
| `PREPROD_PORT` | SSH-порт, обычно `22` |
| `PREPROD_USER` | `fishing-deploy` |

В Secrets окружения `preproduction` добавить:

| Secret | Значение |
|---|---|
| `PREPROD_SSH_KEY` | Содержимое приватного файла `fishing-preprod-deploy` |
| `PREPROD_KNOWN_HOSTS` | Проверенная строка host key для этого сервера из `known_hosts` |

В существующих repository Actions secrets должны быть настроены `DOCKERHUB_USERNAME` и `DOCKERHUB_TOKEN` (Read & Write token), которые уже использует job `publish` ЛР5.

Host key нельзя слепо доверять результату `ssh-keyscan`: сверить fingerprint с администратором сервера, затем сохранить соответствующую строку `known_hosts` в `PREPROD_KNOWN_HOSTS`. При нестандартном SSH-порту запись обычно имеет вид `[host]:port ...`.

## 4. Автоматический выпуск

1. Разработать функцию в отдельной feature-ветке.
2. Выполнить локально `make verify` и проверки изменённого поведения.
3. Push и открыть PR в `main`; обязательные CI jobs должны пройти.
4. После merge push в `main` запускает существующие CI jobs. Job `publish-image` публикует Docker Hub image с полным `github.sha`.
5. Job `preprod-smoke` скачивает SHA image и запускает его с тестовой БД во временном Compose-проекте. После проверки CI удаляет контейнеры и volume.
6. Если настроен постоянный сервер и repository variable `PREPROD_DEPLOY_ENABLED=true`, job `deploy-preprod` дополнительно подключается по SSH как `fishing-deploy` и выполняет:

```bash
sudo /usr/local/sbin/fishing-preprod-release deploy <40-character-commit-sha>
```

Для обоих job tag берётся из `github.sha`; вводить его вручную не нужно. Эфемерная среда существует только в рамках job. Для просмотра постоянной preprod из браузера можно открыть SSH-туннель `ssh -L 18000:127.0.0.1:18000 fishing-deploy@<host>` и обратиться к `http://127.0.0.1:18000/` локально.

### Сквозной выпуск функции (задание 12)

Для этой работы сквозной функцией является определение версии работающего приложения через `/version` и проверка выпуска в pre-production. Пример рабочего цикла разработчика:

```bash
git switch main
git pull --ff-only origin main
git switch -c feature/lr6-continuous-delivery
make verify
# После локальной проверки оформить commit и отправить ветку.
git add app/main.py tests/test_api.py deploy/preprod .github docs/LR6_CONTINUOUS_DELIVERY.md README.md docs/API.md .gitignore
git commit -m "feat: add pre-production continuous delivery"
git push -u origin feature/lr6-continuous-delivery
```

Далее открыть PR в `main`, дождаться обязательных CI jobs и review, выполнить merge. После публикации Docker Hub image с SHA запускается временный preprod smoke test. Постоянный SSH deploy и запись deployment environment появятся только после установки `PREPROD_DEPLOY_ENABLED=true` и настройки сервера.

## 5. Проверки после развертывания

Release-скрипт принимает выпуск только после всех проверок:

1. Docker containers `db` и `api` находятся в состоянии `healthy`.
2. `GET /health` возвращает HTTP 200 и `status=ok` (включая запрос к БД).
3. `GET /version` возвращает ожидаемые `version` и `commit`, совпадающие с SHA-тегом выпуска.
4. `GET /api/boats`, `/api/crews` и `/api/fish-types` возвращают HTTP 200 и непустые JSON-массивы; `/api/trips` возвращает JSON-массив; `/api/reports/catch-by-period` возвращает все ожидаемые поля отчёта. Это read-only запросы, которые веб-интерфейс выполняет при загрузке данных и отчёта.

Если любая проверка после замены API не прошла, скрипт восстанавливает предыдущий `.env` и контейнер с предыдущим образом. Даже когда rollback удался, команда возвращает ненулевой код: новый выпуск считается неуспешным и GitHub Actions job остаётся красным.

При ошибке pull (неверный тег, отсутствующий образ или недоступный registry) текущий `.env` и работающий API не заменяются: образ скачивается до переключения конфигурации.

## 6. Ручное развертывание и rollback

Открыть **Actions → Manual pre-production release → Run workflow**. Workflow разрешает операции только при запуске с `main` и установленной repository variable `PREPROD_DEPLOY_ENABLED=true`; без неё release job пропускается.

- `operation = deploy`: указать `image_tag` — полный 40-символьный commit SHA, который уже опубликован в Docker Hub.
- `operation = rollback`: оставить `image_tag` пустым, чтобы развернуть предыдущий успешный тег, сохранённый на сервере. При необходимости можно задать полный SHA явно.

Workflow и серверный `flock` используют одну группу блокировки. Поэтому автоматический и ручной выпуск не выполняются одновременно; конфликтующий вызов ждёт на уровне GitHub concurrency либо получает отказ от серверного lock.

## 7. Сценарии демонстрации отказов на защите

| Сценарий | Ожидаемое поведение |
|---|---|
| Неверный SHA-тег | `docker pull` завершается ошибкой; текущий релиз остаётся запущенным |
| Отсутствующая переменная | `docker compose config --quiet` завершается ошибкой до замены API |
| Неуспешный healthcheck | выпуск не принимается; выполняется попытка автоматического возврата предыдущего SHA |
| API запущен, но пользовательский сценарий неисправен | smoke-check `/api/boats`, `/api/crews` или `/api/fish-types` падает; выполняется rollback |
| Docker Hub недоступен | pull не проходит; активный контейнер не заменяется |
| Ручной возврат | workflow `rollback` разворачивает previous tag и снова проверяет release |

Для демонстрации не портить `main` и не менять действующий образ. Использовать отдельный опубликованный тестовый тег/ветку или заведомо неверный SHA; после теста вернуть стабильный SHA через ручной workflow.

## 8. Ограничения и операции, выполняемые вручную

Изменения в репозитории подготавливают CI/CD-механику, но не создают удалённый сервер, GitHub Variables/Secrets, Docker Hub token или сетевые правила автоматически. Пока постоянный сервер не настроен, оставьте `PREPROD_DEPLOY_ENABLED` выключенной: CI выполнит временный smoke test и пропустит SSH jobs. Для первого постоянного выпуска выполните разделы 3.1–3.4 и только после этого включите variable.

Постоянный preprod использует отдельный volume. На сервере не запускать `docker compose down -v` и не удалять `fishing-firm-preprod-postgres-data` во время демонстрации rollback. В CI применяется уникальный volume на один запуск; workflow удаляет его после smoke test.
