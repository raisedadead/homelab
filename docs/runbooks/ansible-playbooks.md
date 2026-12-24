# Ansible Playbooks

See [Architecture](../architecture.md) for topology and the [site guide](../sites/arpigesh.md) for service operations.

## Setup

```bash
cd ansible
uv sync --locked
uv run ansible-galaxy install -r requirements.yml --force -p .ansible/roles
uv run ansible-galaxy collection install -r requirements.yml --force -p .ansible/collections
direnv allow
```

`uv sync --locked` installs the versions in `uv.lock`, and fails if the lock does not match `pyproject.toml`. After a change to `pyproject.toml`, run `uv lock` in `ansible/` and commit `uv.lock`. direnv adds `.venv/bin` to `PATH`, sets `ANSIBLE_INVENTORY` and loads the Homebridge environment from 1Password. Set `OP_ACCOUNT` in the root `.envrc`; see [Secrets Management](../reference/secrets.md#homebridge-secrets).

## Playbooks

| Playbook | Purpose | Tags |
|---|---|---|
| `bootstrap.yml` | Set up user, SSH, locale and hostname on a reachable host | `user`, `ssh`, `locale`, `hostname` |
| `services.yml` | Install Docker, Tailscale, the landing page and the Traefik proxy | `docker`, `tailscale`, `landing`, `traefik` |
| `apps.yml` | Deploy apps selected by `<app>_stack` membership or `deploy_apps` | `apps`, `homeassistant`, `homebridge` |
| `site.yml` | Import `bootstrap.yml`, `services.yml` and `apps.yml`, in that order | `bootstrap`, `services`, `apps` and role tags |
| `maintenance/check.yml` | Show system status | — |
| `maintenance/update.yml` | Upgrade packages and report whether a reboot is needed; do not reboot | — |
| `maintenance/reboot.yml` | Reboot selected hosts regardless of need; `-e shutdown=true` powers them off | — |

`site.yml` selects apps as `apps.yml` does. App tags do not bypass eligibility.

> [!WARNING]
> `site.yml` and `apps.yml` replace the running Homebridge when its version or Compose file changed in the repository, and start it when it is stopped. For a change to the host only, leave the apps alone:
>
> ```bash
> ansible-playbook playbooks/site.yml -l "${TARGET:?}" --tags bootstrap,services
> ```

## Usage

Run from `ansible/`, where `ansible.cfg` enforces [strict SSH](bootstrap.md#strict-ansible-ssh). Set `INVENTORY` to the intended inventory path and `TARGET` to one inventory host. Preview the selection before maintenance:

```bash
ansible-playbook -i "${INVENTORY:?}" playbooks/maintenance/update.yml -l "${TARGET:?}" --list-hosts
```

Without a limit, maintenance targets the entire inventory. Updates and reboots default to one host at a time, not one host total. Use `ansible-playbook -l` for single-host maintenance.

For a first boot or rebuild, use the [bootstrap runbook](bootstrap.md), not `bootstrap.yml` alone. It covers SSH verification, LAN targeting, sudo, enrollment and recovery.

## Tailscale enrollment

The role runs `tailscale up` if status fails, the backend is not running or the hostname differs. It reads the 1Password key for that step. Tags, Tailscale SSH and exit-node advertisement are join options, not settings reconciled on an already running node with the expected hostname. Certificate generation is separate. See [Tailscale](../reference/tailscale.md) and [Secrets Management](../reference/secrets.md#tailscale-auth-key).
