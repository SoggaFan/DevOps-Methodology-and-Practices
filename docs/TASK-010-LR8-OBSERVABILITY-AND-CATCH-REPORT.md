# TASK-010 — Lab 8 observability and fish-type catch report

## Goal

Instrument the Fishing Firm API and managed infrastructure so that failures can be detected, correlated with structured request logs and diagnosed from metrics. Add one small business-facing report as the final end-to-end feature.

## Scope

- JSON request logs with timestamp, severity, event type, operation, status, result, duration and request ID.
- No request body, query string, Authorization, Cookie, password, token or raw exception message in logs.
- Prometheus request/error/latency/readiness and catches-created metrics.
- Prometheus, Grafana, Node Exporter on both VMs and cAdvisor on app VM.
- Provisioned dashboard and alert rules.
- Runbook and before/after release-state evidence.
- `GET /api/reports/catch-by-fish-type` aggregation endpoint.

## Acceptance criteria

- [ ] All application tests, style and security checks pass.
- [ ] A test verifies request ID and JSON log shape.
- [ ] A test verifies Authorization and query secrets are absent from logs.
- [ ] `/metrics` exposes all required metric families.
- [ ] Catch creation increments the subject metric only after DB commit.
- [ ] Prometheus config/rules and Grafana dashboard validate in CI.
- [ ] Ansible syntax/lint pass for both the site and rollback playbooks.
- [ ] Ansible pulls the full-SHA image from Docker Hub (no build on the application VM).
- [ ] Ansible verifies `/health`, `/version`, the business report and `/metrics`; failed checks restore the cached previous image.
- [ ] Prometheus scrapes API, both Node Exporter targets and cAdvisor.
- [ ] Grafana dashboard displays API, host, container and business metrics.
- [ ] At least one alert reaches Pending/Firing under a controlled test condition.
- [ ] Before/after snapshots and an incident/recovery record are captured.
- [ ] New feature is reviewed through a Pull Request and deployed from its immutable image tag.
