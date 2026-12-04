# Lab 8 — старт и порядок выполнения

Эта инструкция предназначена для работы из Git checkout репозитория после переноса файлов из архива. Каталог `.git` должен оставаться от существующего клона; архив с исходниками не заменяет Git repository metadata.

## 1. Создать задачу и отдельную ветку

В GitHub открыть Issues → New issue → `Lab 8 — Observability and release process`. Записать цель, критерии приёмки и способ проверки; не включать credentials. Затем создать отдельную ветку:

```bash
git status --short
git switch -c feature/lr8-observability
```

Все изменения Lab 8 выполнять в этой ветке. Не сливать её в `main`, пока не получено отдельное разрешение.

## 2. Проверить параметры двух VM

Проверить и при необходимости изменить:

- `ansible/inventory/hosts.yml` — IP application и database VM;
- `ansible/group_vars/all.yml` и `ansible/inventory/group_vars/all.yml` — SSH user, IP адреса, порт API и Docker Hub namespace. Два файла `all.yml` должны оставаться одинаковыми;
- `ansible/ansible.cfg` — SSH private key path.

Текущие IP из этой версии проекта: application VM `172.28.128.18`, database VM `172.28.128.17`. Сверить их со своей реальной VM перед запуском.

## 3. Подготовить Ansible Vault

Сгенерировать Compose-safe случайные значения:

```bash
openssl rand -hex 32
```

Выполнить команду три раза. Каждое полученное значение предназначено для отдельной переменной: `postgres_admin_password`, `postgres_app_password` и `grafana_admin_password`. Значения должны быть разными.

Скопировать example-файл:

```bash
cp ansible/group_vars/secrets.yml.example ansible/group_vars/secrets.yml
```

Заполнить `ansible/group_vars/secrets.yml` тремя сгенерированными значениями вместо `CHANGE_ME_*`, затем зашифровать:

```bash
cd ansible
ansible-vault encrypt group_vars/secrets.yml
cd ..
```

Если файл уже зашифрован и ты не уверен, что заменил placeholders, проверь это без вывода самих секретов:

```bash
ansible-vault view ansible/group_vars/secrets.yml --ask-vault-pass | grep -q 'CHANGE_ME' \
  && echo "ERROR: placeholders remain; edit the Vault file" \
  || echo "OK: no example placeholders detected"
```

Если placeholders остались, отредактируй зашифрованный файл:

```bash
ansible-vault edit ansible/group_vars/secrets.yml
```

Не коммитить незашифрованный `secrets.yml`, `.env`, Vault password или private SSH keys. В Git хранится только `secrets.yml.example`.

## 4. Локальные проверки

Проект закреплён на Python `3.12.16` в `.python-version`; Docker image и GitHub Actions также используют Python 3.12. Не запускай `make setup` через системный Python 3.14: в закреплённых зависимостях есть бинарный пакет Psycopg, который в версии `3.2.9` не содержит подходящего Linux wheel для Python 3.14. Сначала проверь интерпретатор:

```bash
python3.12 --version
```

Если команда показывает Python 3.12.x, создай окружение именно им. Если предыдущее окружение уже было создано Python 3.14, удали только локальный `.venv` и пересоздай:

```bash
rm -rf .venv
make setup PYTHON=python3.12
```

Из корня проекта затем выполни:

```bash
make verify
make observability-config-check
make ansible-collections
make ansible-syntax
```

`make ansible-syntax` запросит пароль Ansible Vault для каждого playbook. Введи тот пароль, который использовал при шифровании `ansible/group_vars/secrets.yml`. Пароль не передавай в командной строке и не добавляй в Git.

`observability-config-check` использует Docker Compose и запускает `promtool` в официальном Prometheus image. Скрипт открывает права чтения на временные каталоги и YAML только для проверки из контейнера; исходные файлы проекта не меняются. Ansible syntax/lint также проверяется отдельным CI job `ansible-validation`.

## 5. Commit, push и Pull Request

```bash
git status --short
git add app tests monitoring ansible scripts docs .github Makefile README.md requirements.txt Dockerfile .gitignore
git diff --cached --check
git commit -m "feat: add lab8 observability"
git push -u origin feature/lr8-observability
```

В GitHub открыть **Actions → CI** и дождаться успешных jobs, включая `observability-config`, `ansible-validation` и `publish-image`. В PR проверить вкладку **Files changed**, дождаться CI и получить CODEOWNER review. В Settings → Branches/Rulesets настроить обязательные review и status checks, если эти ограничения ещё не включены.

## 6. Состояние до выпуска

До функционального изменения и развертывания сохранить состояние текущего релиза. Сначала проверить, что API доступен с controller:

```bash
APP_BASE_URL=http://172.28.128.18:8000 OUTPUT=reports/release-state-before.json make release-state
```

Заменить IP на фактический адрес application VM, если он отличается. Snapshot содержит HTTP health/version и не-секретные metric samples.

## 7. Развернуть опубликованный SHA через Ansible

Перед deployment `make ansible-deploy` требует чистый Git working tree. JSON snapshots игнорируются через `.gitignore`, поэтому не мешают deployment; после проверки их можно явно добавить в PR командой `git add -f reports/release-state-before.json reports/release-state-after.json`. Сверить текущий commit:

```bash
git rev-parse HEAD
```

В GitHub Actions убедиться, что job `publish-image` успешно опубликовал образ именно для этого SHA. Только после этого:

```bash
make ansible-syntax
make ansible-deploy
```

Ansible не собирает приложение на application VM: он выполняет pull immutable image по полному SHA, сравнивает OCI label `org.opencontainers.image.revision` с ожидаемым SHA до запуска Compose, а затем проверяет `/health`, `/version`, бизнес-отчёт и `/metrics`. Если проверка релиза завершается ошибкой, роль пытается вернуть предыдущий Compose manifest/image и оставляет deployment failed.

## 8. Проверить выпуск и Grafana

```bash
make observability-check APP_BASE_URL=http://172.28.128.18:8000
APP_BASE_URL=http://172.28.128.18:8000 OUTPUT=reports/release-state-after.json make release-state
curl -fsS http://172.28.128.18:8000/version
curl -fsS http://172.28.128.18:8000/health
```

Чтобы открыть Grafana и Prometheus безопасно, с controller/workstation выполнить:

```bash
ssh -L 3000:127.0.0.1:3000 -L 9090:127.0.0.1:9090 devops@172.28.128.18
```

Открыть `http://127.0.0.1:3000` и `http://127.0.0.1:9090`. В Prometheus → Status → Targets проверить API, оба Node Exporter и cAdvisor. В Grafana открыть dashboard **Fishing Firm — Observability Overview**.

## 9. Инцидент и восстановление

Выполнять инцидентные сценарии только на учебных VM и по одному за раз. Сохранить before/after state и заполнить `docs/LR8_INCIDENT_TEMPLATE.md`. Runbook: `docs/OBSERVABILITY_RUNBOOK.md`. Для ручного rollback:

```bash
make ansible-rollback
```

После восстановления проверить `/health`, `/version`, `/metrics`, Prometheus Targets и бизнес-сценарий. Не удалять DB/Grafana/Prometheus volumes при обычной диагностике.

## Важные ограничения

- LR8 image publish выполняется из `feature/lr8-observability` только после CI gates.
- LR6 `deploy-preprod` job намеренно не работает на LR8 branch: он относится к другому host. LR8 two-VM deployment выполняется Ansible с repository controller.
- Наличие кода/правил в архиве не доказывает, что удалённый deployment, alert firing, incident recovery или PR review уже выполнены. Их нужно реально провести и приложить evidence.
- Не добавлять реальные секреты, `.env`, Vault password или private SSH keys в архив/репозиторий.
