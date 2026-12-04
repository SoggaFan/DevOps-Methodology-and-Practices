# PR-003 — Lab 8 observability and final business feature

## Task

TASK-010: `docs/TASK-010-LR8-OBSERVABILITY-AND-CATCH-REPORT.md`

## Summary

- Add structured, secret-safe JSON HTTP request logging and request correlation.
- Expose Prometheus request, error, latency, readiness and catch-created metrics.
- Provision Prometheus, Grafana, Node Exporter and cAdvisor through Ansible.
- Add alert rules, dashboard provisioning, runbook, release snapshots and CI config validation.
- Add fish-type catch report endpoint and aggregation tests.

## Required review

- [ ] `make verify` passes.
- [ ] `make observability-config-check` passes.
- [ ] Prometheus `promtool check config` and `check rules` pass in CI.
- [ ] Secret redaction test passes.
- [ ] Ansible syntax/lint pass.
- [ ] Dashboard and targets checked after Ansible deployment.
- [ ] Ansible deployed the exact full-SHA registry image; no remote image build occurred.
- [ ] Ansible rollback playbook syntax and failed-release rescue path reviewed.
- [ ] Before/after release snapshots attached to the task.
- [ ] Controlled incident was detected and recovered; evidence and follow-up action recorded.
- [ ] Docker image SHA and deployed `/version` match the reviewed commit.
