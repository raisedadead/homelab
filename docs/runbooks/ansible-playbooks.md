# Ansible Playbooks

Role-based configuration management for homelab infrastructure.

## Setup

```bash
cd ansible
make install
source .venv/bin/activate
```

## Directory Structure

```
ansible/
├── inventories/
│   ├── arpigesh/           # Primary site
│   │   ├── hosts.yml
│   │   ├── group_vars/
│   │   │   └── all/
│   │   │       └── main.yml  # Site-wide vars
│   │   └── host_vars/
│   │       └── home.yml    # Host vars; reads the Tailscale key from 1Password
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

### Using Make (Recommended)

```bash
# SITE defaults to arpigesh

# Test connection
make ping

# Check system status
make check

# Bootstrap new host
make bootstrap HOST=home

# Deploy services (1Password asks to approve the Tailscale key when a node joins)
make services

# Deploy applications
make apps

# Full site deployment
make site

# System maintenance
make update
make reboot
```

### Using ansible-playbook Directly

```bash
# Bootstrap
ansible-playbook playbooks/bootstrap.yml -i inventories/arpigesh/hosts.yml -l home

# With tags
ansible-playbook playbooks/bootstrap.yml -i inventories/arpigesh/hosts.yml --tags user,ssh

# Services
ansible-playbook playbooks/services.yml -i inventories/arpigesh/hosts.yml

# Limit to specific host
ansible-playbook playbooks/site.yml -i inventories/arpigesh/hosts.yml -l home
```

## Secrets

There is no Ansible vault. The Tailscale auth key is in 1Password at `op://1P-CLI-AND-API/Tailscale-Homelab-Auth-Key/credential`. `tailscale_auth_key` in `inventories/arpigesh/host_vars/home.yml` reads it with `op read` at run time, on the laptop only, and only when the node must join the tailnet. See [Secrets Management](../reference/secrets.md).

## Variables

### Site Vars (`inventories/arpigesh/group_vars/all/main.yml`)

| Variable | Default | Description |
|----------|---------|-------------|
| `default_user` | `mrugesh` | Primary user |
| `default_github_users` | `[raisedadead]` | SSH key sources |
| `default_locale_lang` | `en_US.UTF-8` | System locale |
| `default_timezone` | `Asia/Kolkata` | Timezone |
| `default_domain` | `lan.mrugesh.net` | FQDN domain |
| `default_tailscale_tags` | `tag:services` | Tailscale ACL tags |

### Site Overrides

Override in `inventories/<site>/group_vars/all/main.yml` or `host_vars/<host>.yml`.

## New Host Bootstrap

See [Bootstrap Runbook](bootstrap.md) for detailed new host onboarding.
