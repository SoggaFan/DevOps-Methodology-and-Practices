#!/usr/bin/env bash
set -Eeuo pipefail

APP_LISTEN_PORT=${APP_LISTEN_PORT:-8000}
PROMETHEUS_DB_HOST=${PROMETHEUS_DB_HOST:-172.28.128.17}
PROMETHEUS_IMAGE=${PROMETHEUS_IMAGE:-prom/prometheus:v3.16.0}

[[ "$APP_LISTEN_PORT" =~ ^[0-9]{1,5}$ ]] || {
  echo "APP_LISTEN_PORT must be numeric." >&2
  exit 2
}
(( APP_LISTEN_PORT >= 1 && APP_LISTEN_PORT <= 65535 )) || {
  echo "APP_LISTEN_PORT must be between 1 and 65535." >&2
  exit 2
}

command -v docker >/dev/null 2>&1 || {
  echo "Docker is required to run promtool validation." >&2
  exit 2
}

project_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
tmp_dir=$(mktemp -d)
trap 'rm -rf "$tmp_dir"' EXIT
mkdir -p "$tmp_dir/rules"
# The official Prometheus image runs promtool as an unprivileged user.
# mktemp creates a 0700 directory by default, which would block that user
# from traversing the bind mount even though the YAML files themselves exist.
chmod 0755 "$tmp_dir" "$tmp_dir/rules"
sed \
  -e "s|{{ app_listen_port }}|${APP_LISTEN_PORT}|g" \
  -e "s|{{ db_vm_ip }}|${PROMETHEUS_DB_HOST}|g" \
  "$project_root/monitoring/prometheus/prometheus.yml.j2" \
  > "$tmp_dir/prometheus.yml"
cp "$project_root/monitoring/prometheus/rules/alerts.yml" "$tmp_dir/rules/alerts.yml"
chmod 0644 "$tmp_dir/prometheus.yml" "$tmp_dir/rules/alerts.yml"

docker run --rm --entrypoint /bin/promtool \
  -v "$tmp_dir:/etc/prometheus:ro" \
  "$PROMETHEUS_IMAGE" check config /etc/prometheus/prometheus.yml

docker run --rm --entrypoint /bin/promtool \
  -v "$tmp_dir:/etc/prometheus:ro" \
  "$PROMETHEUS_IMAGE" check rules /etc/prometheus/rules/alerts.yml
