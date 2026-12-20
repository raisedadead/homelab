# Ansible Playbooks

See [Architecture](../architecture.md) for topology and the [site guide](../sites/arpigesh.md) for service operations.

## Setup

```bash
cd ansible
make install
direnv allow
```

`make install` uses `uv`. direnv adds `.venv/bin` to `PATH`, sets `ANSIBLE_INVENTORY` and loads the Homebridge environment from 1Password. Set `OP_ACCOUNT` in the root `.envrc`; see [Secrets Management](../reference/secrets.md#homebridge-secrets).

## Playbooks

| Playbook | Purpose | Tags |
|---|---|---|
| `bootstrap.yml` | Set up user, SSH, locale and hostname on a reachable host | `user`, `ssh`, `locale`, `hostname` |
| `services.yml` | Install Docker and Tailscale | `docker`, `tailscale` |
| `apps.yml` | Deploy apps selected by `<app>_stack` membership or `deploy_apps` | `apps`, `homeassistant`, `homebridge`, `scrypted` |
| `site.yml` | Run base and service roles; deploy Home Assistant on `homeassistant_stack` hosts only | `bootstrap`, `services`, `apps` and role tags |
| `maintenance/check.yml` | Show system status | — |
| `maintenance/update.yml` | Upgrade packages and report whether a reboot is needed; do not reboot | — |
| `maintenance/reboot.yml` | Reboot selected hosts regardless of need; `-e shutdown=true` powers them off | — |

`site.yml` does not run `apps.yml`, honor `deploy_apps` or deploy Homebridge or Scrypted. App tags do not bypass eligibility.

## Usage

Run from `ansible/`. Set `INVENTORY` to the intended inventory path and `TARGET` to one inventory host. Preview the selection before maintenance:

```bash
ansible-playbook -i "${INVENTORY:?}" playbooks/maintenance/update.yml -l "${TARGET:?}" --list-hosts
```

Without a limit, maintenance targets the entire inventory. Updates and reboots default to one host at a time, not one host total. `make check`, `make update` and `make reboot` use the whole inventory selected by `SITE`; `HOST` limits only `make bootstrap`. Use `ansible-playbook -l` for single-host maintenance.

For a first boot or rebuild, use the [bootstrap runbook](bootstrap.md), not `make bootstrap` alone. It covers SSH verification, LAN targeting, sudo, enrollment and recovery.

## Tailscale enrollment

The role runs `tailscale up` if status fails, the backend is not running or the hostname differs. It reads the 1Password key for that step. Tags, Tailscale SSH and exit-node advertisement are join options, not settings reconciled on an already running node with the expected hostname. Certificate generation is separate. See [Tailscale](../reference/tailscale.md) and [Secrets Management](../reference/secrets.md#tailscale-auth-key).
