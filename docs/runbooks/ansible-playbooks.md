# Ansible playbooks

This page covers how to set up Ansible and run the playbooks.

**[Set up](#set-up)** · **[Playbooks](#playbooks)** · **[Usage](#usage)** · **[Check](#check)** · **[Repair](#repair)** · **[Undo](#undo)**

See [Architecture](../architecture.md) for topology and the [site guide](../sites/arpigesh.md) for service operations.

## Before you start

- [ ] `uv` and `direnv` are installed.
- [ ] `OP_ACCOUNT` is set in the root `.envrc`; see [Secrets Management](../reference/secrets.md#homebridge-secrets).
- [ ] 1Password is unlocked.

## Set up

1. Go to the Ansible folder.

   ```bash
   cd ansible
   ```

2. Install the locked Python packages.

   ```bash
   uv sync --locked
   ```

3. Install the roles.

   ```bash
   uv run ansible-galaxy install -r requirements.yml --force -p .ansible/roles
   ```

4. Install the collections.

   ```bash
   uv run ansible-galaxy collection install -r requirements.yml --force -p .ansible/collections
   ```

5. Allow direnv.

   ```bash
   direnv allow
   ```

`uv sync --locked` installs the versions in `uv.lock`, and fails if the lock does not match `pyproject.toml`. After a change to `pyproject.toml`, run `uv lock` in `ansible/` and commit `uv.lock`. direnv adds `.venv/bin` to `PATH`, sets `ANSIBLE_INVENTORY` and loads the Homebridge environment from 1Password.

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

Run from `ansible/`, where `ansible.cfg` enforces [strict SSH](bootstrap.md#strict-ansible-ssh).

Without a limit, maintenance targets the entire inventory. Updates and reboots default to one host at a time, not one host total. Use `ansible-playbook -l` for single-host maintenance.

For a first boot or rebuild, use the [bootstrap runbook](bootstrap.md), not `bootstrap.yml` alone. It covers SSH verification, LAN targeting, sudo, enrollment and recovery.

> [!WARNING]
> The update can restart Docker, and Homebridge with it. The reboot restarts Homebridge, and a shutdown stops it.

1. Set `INVENTORY` to the intended inventory path and `TARGET` to one inventory host.
2. Preview the selection.

   ```bash
   ansible-playbook -i "${INVENTORY:?}" playbooks/maintenance/update.yml -l "${TARGET:?}" --list-hosts
   ```

3. To upgrade the packages, run the update.

   **Not run**

   ```bash
   ansible-playbook -i "${INVENTORY:?}" playbooks/maintenance/update.yml -l "${TARGET:?}"
   ```

4. To reboot, run the reboot.

   **Not run**

   ```bash
   ansible-playbook -i "${INVENTORY:?}" playbooks/maintenance/reboot.yml -l "${TARGET:?}"
   ```

## Check

1. Read the system status.

   **Not run**

   ```bash
   ansible-playbook -i "${INVENTORY:?}" playbooks/maintenance/check.yml -l "${TARGET:?}"
   ```

   **You see:** disk, memory, containers and the Tailscale state. The play does not fail when a container or Tailscale is down, so read the output.

## Repair

The playbooks have no repair steps of their own; for SSH and enrollment faults, see the [bootstrap repair table](bootstrap.md#repair).

## Undo

For a change in the repository, [revert it on `main` and run the play again](../reference/changes.md#undo); this page gives no undo for a package upgrade or a reboot.

## Tailscale enrollment

The role runs `tailscale up` if status fails, the backend is not running or the hostname differs. It reads the 1Password key for that step. Tags, Tailscale SSH and exit-node advertisement are join options, not settings reconciled on an already running node with the expected hostname. Certificate generation is separate. See [Tailscale](../reference/tailscale.md) and [Secrets Management](../reference/secrets.md#tailscale-auth-key).
