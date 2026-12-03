# LR7 — Configuration Management / Reproducible Infrastructure (Ansible)

This implementation manages two Linux VMs: an application VM and a PostgreSQL VM. Ansible installs baseline packages and Docker, copies the project SQL/source, templates Compose files and DB credentials, deploys containers, configures UFW, and checks the API health endpoint. Run against Ubuntu/Debian hosts with SSH and sudo.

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
Edit `inventory/hosts.yml` and `group_vars/all.yml` to set both private IPs and the SSH account. Ensure the SSH account can sudo on both VMs. Both hosts should be on a private network and reachable from the controller.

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
ansible-playbook -i inventory/hosts.yml playbooks/site.yml --ask-vault-pass
```
For subsequent runs, use the same playbook command: idempotence should produce few/no changed tasks. Check status:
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
