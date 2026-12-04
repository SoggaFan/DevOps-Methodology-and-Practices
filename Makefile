.PHONY: setup run test quality security coverage migrate db-bootstrap backup restore restore-new-volume verify up down container-check container-persistence-check scale-up scale-check scale-down migration-check backup-check observability-check observability-config-check release-state ansible-collections ansible-syntax ansible-deploy ansible-rollback

PYTHON ?= python3.12
ANSIBLE_VAULT_ARGS ?= --ask-vault-pass
VENV_PYTHON := .venv/bin/python
VENV_BIN := .venv/bin
BACKUP_FILE ?= backups/fishing.dump
RESTORE_PROJECT ?= fishing-restore

# One-time developer setup. CI uses the same command for a clean environment.
setup:
	$(PYTHON) -m venv .venv
	$(VENV_PYTHON) -m pip install --upgrade pip
	$(VENV_PYTHON) -m pip install -r requirements-dev.txt

# Loads local settings for non-container execution when .env is present.
run:
	@set -a; if [ -f .env ]; then . ./.env; fi; set +a; $(VENV_PYTHON) -m uvicorn app.main:app --reload --no-access-log

test:
	mkdir -p reports
	$(VENV_PYTHON) -m pytest -q --cov=app --cov-report=term-missing --cov-report=xml:reports/coverage.xml --junitxml=reports/junit.xml --cov-fail-under=65

quality:
	$(VENV_BIN)/ruff format --check app tests
	$(VENV_BIN)/ruff check app tests

security:
	$(VENV_BIN)/bandit -q -r app

coverage:
	$(VENV_PYTHON) -m coverage report --show-missing

# Idempotent helper for a pre-existing Docker volume where init SQL did not run.
db-bootstrap:
	docker compose exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" -f /docker-entrypoint-initdb.d/000_create_app_user.sql'

# Apply the repeatable SQL baseline/seed and ensure the least-privilege app grants.
migrate:
	cat sql/001_schema.sql sql/002_seed.sql sql/003_grants.sql | docker compose exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'

backup:
	mkdir -p "$(dir $(BACKUP_FILE))"
	docker compose exec -T db sh -c 'pg_dump --format=custom --no-owner --no-privileges -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"' > "$(BACKUP_FILE)"
	@echo "Custom-format backup written to $(BACKUP_FILE)"

# Destructive recovery of the current DB requires explicit confirmation.
restore:
	@test -f "$(BACKUP_FILE)" || { echo "Backup file not found: $(BACKUP_FILE)"; exit 2; }
	@test "$(RESTORE_CONFIRM)" = "YES" || { echo "WARNING: this drops the public schema in the current Compose DB. Run: make restore RESTORE_CONFIRM=YES BACKUP_FILE=$(BACKUP_FILE)"; exit 2; }
	docker compose exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public; REVOKE CREATE ON SCHEMA public FROM PUBLIC; GRANT USAGE ON SCHEMA public TO fishing_app;"'
	docker compose exec -T db sh -c 'pg_restore --no-owner --no-privileges -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"' < "$(BACKUP_FILE)"
	docker compose exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" -f /docker-entrypoint-initdb.d/003_grants.sql'

restore-new-volume: container-check
	BACKUP_FILE="$(BACKUP_FILE)" RESTORE_PROJECT="$(RESTORE_PROJECT)" bash ./scripts/restore_new_volume.sh

verify:
	$(MAKE) quality
	$(MAKE) security
	$(MAKE) test

# The policy gate runs before Compose changes the environment.
up: container-check
	docker compose up --build -d

down:
	docker compose down

# Static policy checks + checks against the running Compose services.
container-check:
	docker compose config --quiet
	$(PYTHON) scripts/container_check.py

# Interactive acceptance test; recreates db/api, proves data persistence, and checks SIGTERM.
container-persistence-check:
	$(PYTHON) scripts/container_persistence_check.py

# Optional extension: put two un-published API instances behind Nginx.
scale-up: container-check
	-docker compose stop api
	-docker compose rm -f api
	docker compose -f docker-compose.yml -f docker-compose.scale.yml --profile scale up --build -d --remove-orphans

scale-check:
	$(PYTHON) scripts/scale_check.py

scale-down: container-check
	docker compose -f docker-compose.yml -f docker-compose.scale.yml --profile scale down
	docker compose up --build -d


# CI/local migration verification against an explicitly selected disposable DB.
# Set MIGRATION_DATABASE_URL; the target never guesses a production database.
migration-check:
	@test -n "$(MIGRATION_DATABASE_URL)" || { echo "Set MIGRATION_DATABASE_URL to a disposable database"; exit 2; }
	psql "$(MIGRATION_DATABASE_URL)" -v ON_ERROR_STOP=1 -f sql/001_schema.sql
	psql "$(MIGRATION_DATABASE_URL)" -v ON_ERROR_STOP=1 -f sql/002_seed.sql
	psql "$(MIGRATION_DATABASE_URL)" -v ON_ERROR_STOP=1 -f sql/003_grants.sql

# Produce a custom-format backup and verify that PostgreSQL can read its TOC.
backup-check:
	@test -n "$(MIGRATION_DATABASE_URL)" || { echo "Set MIGRATION_DATABASE_URL to a disposable database"; exit 2; }
	mkdir -p reports
	pg_dump --format=custom --no-owner --no-privileges --dbname="$(MIGRATION_DATABASE_URL)" --file=reports/ci-backup.dump
	pg_restore --list reports/ci-backup.dump >/dev/null
	@echo "Backup created and archive TOC validated."


# Static validation of provisioned Grafana and Docker Compose monitoring configuration.
observability-config-check:
	docker compose --env-file monitoring/.env.example -f monitoring/docker-compose.yml config --quiet
	$(PYTHON) -m json.tool monitoring/grafana/dashboards/fishing-firm-overview.json >/dev/null
	bash scripts/check_prometheus_config.sh

# Live API check for request correlation and the required Prometheus metric families.
observability-check:
	$(PYTHON) scripts/check_observability.py --url "$${APP_BASE_URL:-http://127.0.0.1:8000}"

# Capture a non-secret before/after release snapshot. Override OUTPUT when needed.
release-state:
	$(PYTHON) scripts/capture_release_state.py --url "$${APP_BASE_URL:-http://127.0.0.1:8000}" --output "$${OUTPUT:-reports/release-state.json}"


# Install the collections used by the two-VM Ansible deployment.
ansible-collections:
	cd ansible && ansible-galaxy collection install -r requirements.yml

# Validate the complete Ansible playbook before touching the VMs.
ansible-syntax:
	cd ansible && ansible-playbook -i inventory/hosts.yml playbooks/site.yml --syntax-check $(ANSIBLE_VAULT_ARGS)
	cd ansible && ansible-playbook -i inventory/hosts.yml playbooks/rollback.yml --syntax-check $(ANSIBLE_VAULT_ARGS)

# Deploy the exact full-SHA image published for the current Git commit.
# Requires encrypted ansible/group_vars/secrets.yml and reachable lab VMs.
ansible-deploy: ansible-syntax
	@test -z "$$(git status --porcelain)" || { echo "Commit or stash all source/config changes before deploying the SHA image."; exit 2; }
	cd ansible && ansible-playbook -i inventory/hosts.yml playbooks/site.yml --ask-vault-pass


# Restore the SHA recorded by the last successful Ansible deployment.
ansible-rollback:
	@test -z "$$(git status --porcelain)" || { echo "Commit or stash all source/config changes before rollback."; exit 2; }
	cd ansible && ansible-playbook -i inventory/hosts.yml playbooks/rollback.yml --ask-vault-pass
