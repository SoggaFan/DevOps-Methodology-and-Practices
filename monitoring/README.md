# Fishing Firm observability stack (Lab 8)

The managed topology runs Prometheus, Grafana and cAdvisor on the application VM.
Node Exporter runs on both the application and database VMs. Prometheus scrapes
the API, both hosts and cAdvisor. Prometheus and Grafana bind to loopback only;
use an SSH tunnel to reach their web UIs.

## Components and pinned images

- Prometheus `prom/prometheus:v3.16.0` — time-series collection, queries and alert rules.
- Grafana `grafana/grafana:13.3.0` — provisioned dashboard and Prometheus datasource.
- Node Exporter `prom/node-exporter:v1.13.1` — CPU, memory, filesystem and network metrics on both VMs.
- cAdvisor `gcr.io/cadvisor/cadvisor:v0.61.1` — per-container CPU and memory metrics on the application VM.

Versions are explicitly pinned. Check upstream release pages before a planned upgrade.

## Deploy with Ansible

1. Generate Compose-safe random passwords (hex avoids `$` interpolation in `.env` files), for example `openssl rand -hex 32`.
2. Add `grafana_admin_password`, `postgres_admin_password` and `postgres_app_password` to the encrypted `ansible/group_vars/secrets.yml`.
3. Check both host IPs and the SSH user in `ansible/inventory/hosts.yml` and `ansible/group_vars/all.yml`.
4. Install collections and validate the playbooks: `make ansible-collections` and `make ansible-syntax`.
5. Ansible creates Node Exporter on each VM, allows the database VM's port 9100 only from the app VM, provisions Prometheus/Grafana/cAdvisor on the app VM and waits for both web APIs.

For the Lab 8 release, GitHub Actions publishes the immutable SHA image from `feature/lr8-observability` after CI checks pass. The old LR6 `deploy-preprod` job intentionally does not target this Ansible-managed two-VM environment. The `publish-image` job depends on the `observability-config` and `ansible-validation` CI gates. After verifying that `publish-image` succeeded for the current Git SHA, run `make ansible-deploy` from the repository controller. This keeps the deployment explicit and avoids sending the LR6 pipeline to the wrong host.

## Open Grafana safely

From the workstation that can SSH to the application VM:

```bash
ssh -L 3000:127.0.0.1:3000 -L 9090:127.0.0.1:9090 devops@APP_VM_IP
```

Open `http://127.0.0.1:3000`, sign in as `admin`, and use the password stored in Ansible Vault. Prometheus is available at `http://127.0.0.1:9090`. Do not expose ports 3000 or 9090 to the public network.

## API metric families

- `fishing_firm_http_requests_total{method,operation,status_code}`
- `fishing_firm_http_errors_total{method,operation,status_code}`
- `fishing_firm_http_request_duration_seconds` (histogram)
- `fishing_firm_app_ready` (1 when the DB probe succeeds; otherwise 0)
- `fishing_firm_catches_created_total` (business counter; successful catch creates since the current API process start, so it resets on process restart)

The app does not log query strings, request bodies, authorization headers, cookies, database exception messages or other arbitrary request data. Each request receives a UUID correlation ID in `X-Request-ID`.

## Local config checks

```bash
make observability-config-check
make verify
```

A live check against a running API is available with `make observability-check`.
