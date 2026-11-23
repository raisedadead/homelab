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
│   │   │   ├── all.yml
│   │   │   └── vault.yml   # Encrypted secrets
│   │   └── host_vars/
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
└── group_vars/
    └── all.yml             # Global defaults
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

# Deploy services (requires vault password)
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

# With vault
ansible-playbook playbooks/services.yml -i inventories/arpigesh/hosts.yml --ask-vault-pass

# Limit to specific host
ansible-playbook playbooks/site.yml -i inventories/arpigesh/hosts.yml -l home --ask-vault-pass
```

## Vault Management

Secrets are stored in `inventories/<site>/group_vars/vault.yml` and encrypted with ansible-vault.

```bash
# Create vault password file (one-time, gitignored)
echo "your-vault-password" > .vault_pass
chmod 600 .vault_pass

# Encrypt vault file
make vault-encrypt

# Edit vault secrets
make vault-edit
```

### Vault Variables

| Variable | Description |
|----------|-------------|
| `vault_tailscale_auth_key` | Tailscale auth key |

## Variables

### Global Defaults (`group_vars/all.yml`)

| Variable | Default | Description |
|----------|---------|-------------|
| `default_user` | `mrugesh` | Primary user |
| `default_github_users` | `[raisedadead, prayashm]` | SSH key sources |
| `default_locale_lang` | `en_US.UTF-8` | System locale |
| `default_timezone` | `Asia/Kolkata` | Timezone |
| `default_domain` | `lan.mrugesh.net` | FQDN domain |
| `default_tailscale_tags` | `tag:services` | Tailscale ACL tags |

### Site Overrides

Override in `inventories/<site>/group_vars/all.yml` or `host_vars/<host>.yml`.

## New Host Bootstrap

See [Bootstrap Runbook](bootstrap.md) for detailed new host onboarding.
