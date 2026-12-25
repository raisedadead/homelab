# Ansible playbooks

This page covers how to set up Ansible and run the playbooks.

**[Set up](#set-up)** · **[Playbooks](#playbooks)** · **[Usage](#usage)** · **[Check](#check)** · **[Repair](#repair)** · **[Undo](#undo)**

See [Architecture](../architecture.md) for topology and the [site guide](../sites/arpigesh.md) for service operations.

## Before you start

- [ ] `uv` and `direnv` are installed.
- [ ] 1Password is unlocked. A play asks it only for a [secret that it needs](../reference/secrets.md#secrets).

## Set up

Do these steps once in each checkout. A new worktree needs them again, also `direnv allow`.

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

`uv sync --locked` installs the versions in `uv.lock`, and fails if the lock does not match `pyproject.toml`. After a change to `pyproject.toml`, run `uv lock` in `ansible/` and commit `uv.lock`. direnv puts `ansible-playbook` on `PATH` and sets `ANSIBLE_INVENTORY` to the site inventory. It loads no secret.

## Playbooks

| Playbook | Purpose | Tags |
|---|---|---|
| `bootstrap.yml` | Set up user, SSH, locale, hostname and daily security updates on a reachable host | `user`, `ssh`, `locale`, `hostname`, `updates` |
| `services.yml` | Install Docker, Tailscale, dnsmasq for [away access](away-access.md), the landing page and the Traefik proxy | `docker`, `tailscale`, `dnsmasq`, `landing`, `traefik` |
| `apps.yml` | Deploy apps selected by `<app>_stack` membership or `deploy_apps` | `apps`, `homeassistant`, `homebridge` |
| `site.yml` | Import `bootstrap.yml`, `services.yml` and `apps.yml`, in that order | `bootstrap`, `services`, `apps` and role tags |
| `maintenance/check.yml` | Show system status | — |
| `maintenance/update.yml` | Upgrade packages and report whether a reboot is needed; do not reboot | — |
| `maintenance/reboot.yml` | Reboot selected hosts regardless of need; `-e shutdown=true` powers them off | — |

`site.yml` selects apps as `apps.yml` does. App tags do not bypass eligibility.

For the daily security updates and the monthly round, see [Updates](updates.md).

> [!WARNING]
> `site.yml` and `apps.yml` replace the running Homebridge when its version or Compose file changed in the repository, and start it when it is stopped.

For a change to the host only, leave the apps alone:

1. From `ansible/`, do a dry run, and read each change.

   **Not run**

   ```bash
   ansible-playbook playbooks/site.yml -l home --tags bootstrap,services --check --diff
   ```

2. Run the play.

   **Not run**

   ```bash
   ansible-playbook playbooks/site.yml -l home --tags bootstrap,services
   ```

## Usage

Run from `ansible/`, where `ansible.cfg` enforces [strict SSH](bootstrap.md#strict-ansible-ssh). The commands use `-l home` and no `-i`, because direnv sets the site inventory.

> [!IMPORTANT]
> Use one checkout for the whole command. Do not give it a path into another clone or worktree: that mixes the code of two branches.

Without a limit, maintenance targets the entire inventory. Updates and reboots default to one host at a time, not one host total. Use `ansible-playbook -l` for single-host maintenance.

For a first boot or rebuild, use the [bootstrap runbook](bootstrap.md), not `bootstrap.yml` alone. It covers SSH verification, LAN targeting, sudo, enrollment and recovery.

> [!WARNING]
> The update can restart Docker, and Homebridge with it. The reboot restarts Homebridge, and a shutdown stops it.

1. Preview the selection.

   **Not run**

   ```bash
   ansible-playbook playbooks/maintenance/update.yml -l home --list-hosts
   ```

   **You see:** `hosts (1):`, then `home`.

2. To upgrade the packages, first do a dry run.

   **Not run**

   ```bash
   ansible-playbook playbooks/maintenance/update.yml -l home --check --diff
   ```

   The dry run does not refresh the package lists: it uses the lists already on the Pi. It can miss a Docker upgrade that restarts Homebridge.

3. Run the update.

   **Not run**

   ```bash
   ansible-playbook playbooks/maintenance/update.yml -l home
   ```

4. To reboot, first do a dry run. It reboots nothing.

   **Not run**

   ```bash
   ansible-playbook playbooks/maintenance/reboot.yml -l home --check --diff
   ```

5. Run the reboot.

   **Not run**

   ```bash
   ansible-playbook playbooks/maintenance/reboot.yml -l home
   ```

## Check

1. Read the system status.

   **Not run**

   ```bash
   ansible-playbook playbooks/maintenance/check.yml -l home
   ```

   **You see:** disk, memory, containers and the Tailscale state. The play does not fail when a container or Tailscale is down, so read the output.

## Repair

The playbooks have no repair steps of their own; for SSH and enrollment faults, see the [bootstrap repair table](bootstrap.md#repair).

## Undo

For a change in the repository, [revert it on `main` and run the play again](../reference/changes.md#undo); this page gives no undo for a package upgrade or a reboot.

## Tailscale enrollment

The role runs `tailscale up` if status fails, the backend is not running or the hostname differs. It reads the 1Password key for that step. Tags, Tailscale SSH and exit-node advertisement are join options, not settings reconciled on an already running node with the expected hostname. The use of tailnet DNS (`tailscale_accept_dns`) is different: the role sets it on each run. Certificate generation is separate. See [Tailscale](../reference/tailscale.md) and [Secrets Management](../reference/secrets.md#tailscale-auth-key).
