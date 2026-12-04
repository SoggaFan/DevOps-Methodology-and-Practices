# Lab 8 — incident record template

Use one copy of this template per simulated or real incident. Do not write passwords, access tokens, cookies, database connection strings or request bodies into the record. Use timestamps, commit SHAs, component names, alert names and sanitized request IDs.

## Incident summary

- Incident ID: `INC-YYYYMMDD-NN`
- Date/time started (UTC):
- Date/time recovered (UTC):
- Environment: `lab / preproduction`
- Reporter / operator:
- Severity: `info / warning / critical`

## User-visible symptom

What failed from the user's perspective? Which endpoint or business operation was affected?

## Detection

- How was it detected? `Grafana / Prometheus alert / healthcheck / CI / user report`
- Alert or panel name:
- Before snapshot: `reports/release-state-before.json`
- Affected release SHA (`/version`):
- Affected components: `API / PostgreSQL / app VM / DB VM / Docker / network / configuration`

## Evidence and root cause

- JSON log timestamp:
- `X-Request-ID` (UUID only):
- Log event type / status / operation:
- Relevant metric and observed value:
- Prometheus target state (`UP=0/1`):
- Relevant Docker / Ansible result:
- Root cause (evidence-based):

Do not paste full environment output or `docker inspect` environment fields.

## Recovery

- Recovery action:
- Was previous release restored? `yes / no / not applicable`
- `/health` after recovery:
- `/version` after recovery:
- Business smoke check:
- Prometheus target and alert after recovery:
- After snapshot: `reports/release-state-after.json`

## Prevention / post-incident improvement

What changed so that the same problem is detected earlier or blocked before deployment?

- New/updated unit or integration test:
- New/updated CI or configuration gate:
- New/updated metric or alert:
- Runbook / recovery change:
- Responsible owner and follow-up issue:

## Review

- [ ] Evidence contains no secrets or personal data
- [ ] Root cause is supported by logs and metrics, not just assumption
- [ ] Recovery is verified by health, version and business checks
- [ ] Prevention action is implemented or tracked in an issue
- [ ] Reviewed by a CODEOWNER
