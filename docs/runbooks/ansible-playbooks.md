# Ansible Playbooks

Role-based configuration management for homelab infrastructure.

## Setup

```bash
cd ansible
make install
direnv allow
```

`direnv allow` lets `ansible/.envrc` run. It puts `.venv/bin` on the `PATH` and sets `ANSIBLE_INVENTORY`, so you run `ansible-playbook` with no `-i`. It also loads the Homebridge secrets from 1Password each time you enter `ansible/`, and 1Password asks you to approve the read. The root `.envrc` must set `OP_ACCOUNT`. See [Secrets Management](../reference/secrets.md#homebridge-secrets).

## Directory Structure

```
ansible/
├── inventories/
│   └── <site>/
│       ├── hosts.yml
│       ├── group_vars/
│       │   └── all/
│       │       └── main.yml  # Site-wide vars
│       └── host_vars/
│           └── <host>.yml  # Host vars; reads the Tailscale key from 1Password
├── roles/
│   ├── base/               # System setup
│   │   ├── user/
│   │   ├── ssh/
│   │   ├── locale/
│   │   └── hostname/
│   ├── services/           # Infrastructure
│   │   ├── docker/
│   │   └── tailscale/
│   └── apps/               # Applications
│       ├── homeassistant/
│       ├── homebridge/
│       └── scrypted/
├── playbooks/
│   ├── bootstrap.yml       # Initial host setup
│   ├── services.yml        # Infrastructure services
│   ├── apps.yml            # Container apps
│   ├── site.yml            # Full deployment
│   └── maintenance/
│       ├── update.yml
│       ├── reboot.yml
│       └── check.yml
```

## Playbooks

| Playbook | Purpose | Tags |
|----------|---------|------|
| `bootstrap.yml` | Initial host setup | user, ssh, locale, hostname |
| `services.yml` | Infrastructure services | docker, tailscale |
| `apps.yml` | Container applications | homeassistant, homebridge, scrypted |
| `site.yml` | Full deployment | all above |
| `maintenance/update.yml` | System updates | - |
| `maintenance/reboot.yml` | Reboot/shutdown | - |
| `maintenance/check.yml` | System status | - |

## Usage

Run each command in `ansible/`. Check `ANSIBLE_INVENTORY` and set `SITE` and `LAB_HOST` to the site and host from your private inventory.

```bash
# Bootstrap
ansible-playbook playbooks/bootstrap.yml -l "${LAB_HOST:?}"

# With tags
ansible-playbook playbooks/bootstrap.yml --tags user,ssh

# Services
ansible-playbook playbooks/services.yml

# Limit to specific host
ansible-playbook playbooks/site.yml -l "${LAB_HOST:?}"
```

### Using Make

```bash
# Test connection
make ping SITE="${SITE:?}"

# Check system status
make check SITE="${SITE:?}"

# Bootstrap new host
make bootstrap SITE="${SITE:?}" HOST="${LAB_HOST:?}"

# Deploy services (1Password asks to approve the Tailscale key when a node joins)
make services SITE="${SITE:?}"

# Deploy applications
make apps SITE="${SITE:?}"

# Full site deployment
make site SITE="${SITE:?}"

# System maintenance
make update SITE="${SITE:?}"
make reboot SITE="${SITE:?}"
```

## Secrets

There is no Ansible vault. `tailscale_auth_key` in `inventories/<site>/host_vars/<host>.yml` reads the key from 1Password with `op read` on the laptop only when the node must join the tailnet. See [Secrets Management](../reference/secrets.md).

## Variables

### Site Vars

| Variable | Description |
|----------|-------------|
| `default_user` | Primary user |
| `default_github_users` | GitHub accounts for SSH keys |
| `default_locale_lang` | System locale |
| `default_timezone` | Timezone |
| `default_domain` | FQDN domain |
| `default_tailscale_tags` | Tailscale ACL tags |

### Site Overrides

Override in `inventories/<site>/group_vars/all/main.yml` or `host_vars/<host>.yml`.

## New Host Bootstrap

See [Bootstrap Runbook](bootstrap.md) for detailed new host onboarding.
