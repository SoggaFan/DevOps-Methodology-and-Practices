# LR7 — Configuration Management / Reproducible Infrastructure (Ansible)

This implementation manages two Linux VMs: an application VM and a PostgreSQL VM. Ansible installs baseline packages, Docker, the Docker Compose plugin and the Python Docker SDK required by its modules, copies SQL/bootstrap files, templates Compose files and DB credentials, pulls the immutable application image published by GitHub Actions, configures UFW, deploys observability and verifies the API release. Run against Ubuntu/Debian hosts with SSH and sudo.

## Layout
- `inventory/hosts.yml`: target VM addresses
- `group_vars/all.yml`: common non-secret settings
- `group_vars/secrets.yml`: Vault-encrypted credentials (local-only)
- `roles/`: reusable setup/deployment/firewall tasks
- `templates/`: Jinja Compose and DB env templates
- `playbooks/site.yml`: ordered deployment and HTTP health verification

## Controller preparation
From the repository root, install Ansible and required collections:
```bash
sudo apt update && sudo apt install -y ansible
cd ansible
ansible-galaxy collection install -r requirements.yml
```
Edit `inventory/hosts.yml` and `group_vars/all.yml` to set both private IPs, SSH account and Docker Hub repository (`app_image_repository`). `project_root` is derived from the playbook location. Ensure the SSH account can sudo on both VMs. Both hosts should be on a private network and reachable from the controller.

Create and encrypt secrets:
```bash
cp group_vars/secrets.yml.example group_vars/secrets.yml
# Edit secrets.yml and replace placeholders with strong, different passwords
ansible-vault encrypt group_vars/secrets.yml
```

The encrypted file is ignored by Git. Never commit plaintext passwords or publish your Vault password.

## Run and verify
```bash
ansible -i inventory/hosts.yml all -m ping --ask-vault-pass
ansible-playbook -i inventory/hosts.yml playbooks/site.yml --syntax-check
# CI must publish the current HEAD SHA to Docker Hub before deployment.
git -C .. rev-parse HEAD
ansible-playbook -i inventory/hosts.yml playbooks/site.yml --ask-vault-pass
```
The application role does not build the image on the application VM. It pulls `app_image_repository:app_image_tag`, where the tag is the full 40-character SHA of the current controller checkout. Push the commit and wait for the `publish-image` job to finish before running Ansible; otherwise the registry tag may not exist yet. The role verifies `/health`, `/version` commit equality, the business report and `/metrics`. Before changing the release it preserves the previous Compose manifest and version SHA. If deployment checks fail, Ansible restores the previous manifest and cached image, verifies its `/version`, and leaves the deployment play failed. The manual rollback playbook reads the saved SHA from `/opt/fishing-firm/previous-tag`. For subsequent runs, use the same playbook command: idempotence should produce few/no changed tasks. Check status:
```bash
ansible -i inventory/hosts.yml all -m shell -a 'docker ps --format "table {{.Names}}\t{{.Status}}"' --ask-vault-pass
curl -i http://APP_VM_IP:8000/health
```
Avoid using Ansible shell for routine configuration; tasks are declarative. The shell status command above is only for demonstration.

## Lab defense demonstrations
1. Clean provision: show `ansible-playbook ...` on newly prepared VMs, Docker containers and `curl /health`.
2. Idempotence: rerun the playbook and show the summary has no changes (or only justified changes).
3. Drift correction: on app VM manually edit `/opt/fishing-firm/app-compose.yml` (e.g. temporarily change the published app port in `app-compose.yml`). Rerun Ansible; its template task restores the desired file and the deployment role converges. Show `diff` before/after.
4. Secrets: show encrypted `group_vars/secrets.yml` (`ansible-vault view` only if authorized; do not screen-share actual values). Confirm `git status` does not list the file and `git check-ignore group_vars/secrets.yml`.
5. Availability: demonstrate `curl -i http://APP_VM_IP:8000/health`; the playbook itself retries the check and fails if the endpoint is not HTTP 200.

## Security notes
- PostgreSQL is bound to its VM private IP; UFW permits 5432 only from the application VM IP.
- Application host firewall allows SSH and app port 8000. Restrict the app port further to your lab/client subnet if required.
- Use private networking; do not expose database port publicly.
- SSH key access and a sudo-capable remote account are prerequisites. Review inbound SSH policy before applying UFW remotely to avoid locking yourself out.
- This lab uses the Docker daemon (root-equivalent). Do not grant the deploy account docker-group access unless the risk is understood.


## Lab 8 observability deployment

The complete playbook now also deploys the observability stack:

- Node Exporter on both application and database VMs (port 9100; the database firewall allows only the application VM).
- Prometheus, Grafana and cAdvisor on the application VM. Prometheus and Grafana bind to loopback ports 9090 and 3000.
- Prometheus scrapes API metrics, both Node Exporter targets and cAdvisor.
- Grafana dashboard and Prometheus datasource are provisioned from repository files.

Add a strong `grafana_admin_password` to `group_vars/secrets.yml` before encrypting it with Ansible Vault. The password is rendered to `/opt/fishing-observability/.env` with mode 0600; it is never committed.

After deployment, use an SSH tunnel from the workstation:

```bash
ssh -L 3000:127.0.0.1:3000 -L 9090:127.0.0.1:9090 devops@APP_VM_IP
```

Then open Grafana at `http://127.0.0.1:3000` and sign in with `admin` plus the Vault-managed password. Prometheus is available at `http://127.0.0.1:9090`.

The database VM firewall permits TCP/9100 only from the application VM. Do not expose Prometheus or Grafana ports on the public interface. cAdvisor needs privileged access to host cgroup and Docker metadata to report per-container metrics; it is restricted to the application VM and its HTTP listener is loopback-only.


## Lab 8 release workflow

For the Lab 8 feature branch, GitHub Actions runs quality/tests/security/config validation and publishes `docker.io/<DOCKERHUB_USERNAME>/fishing-firm:<full-commit-sha>`. The old LR6 `deploy-preprod` job intentionally does not run for `feature/lr8-observability`, because it targets a different pre-production VM. After the `publish-image` job succeeds, run Ansible from the repository controller to deploy that exact SHA to the two LR7 lab VMs:

```bash
git rev-parse HEAD
make ansible-syntax
make ansible-deploy
curl -fsS http://APP_VM_IP:8000/version
make observability-check APP_BASE_URL=http://APP_VM_IP:8000
```

The repository defaults `app_image_repository` to `docker.io/zakharzverev/fishing-firm`, the public image namespace used by this project. Change the value in both `group_vars/all.yml` files if the registry namespace changes. Do not deploy until the SHA shown by `git rev-parse HEAD` has completed the CI `publish-image` job.

The application role preserves `/opt/fishing-firm/app-compose.yml.previous` and `/opt/fishing-firm/previous-tag` and `/opt/fishing-firm/current-tag` (root-owned, mode 0600). A failed release restores the former manifest and uses the cached previous image; it does not try to access the registry during rescue. Manual rollback is `make ansible-rollback` or the `playbooks/rollback.yml` command above.
