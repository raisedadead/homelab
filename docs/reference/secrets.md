# Secrets Management

This document tells you where the homelab Ansible configuration gets its secrets.

## Overview

The secrets are in 1Password. The repository has no Ansible vault and no secret values. Ansible reads each secret from 1Password at run time, on the laptop only.

## Public repository

The repository is public. Do not commit these:

- a secret value
- a tailnet DNS name: write `<tailnet>` instead
- a Tailscale `100.x` address: name the device instead
- a public IP address

Private IP ranges are fine. The rules are in `.gitleaks.toml`. `.gitleaksignore` lists the old findings in the git history by fingerprint, so a full scan passes.

If a finding is a false positive, add `gitleaks:allow` in a comment on that line.

## Secrets

| Secret | 1Password reference | Read by |
|--------|---------------------|---------|
| Tailscale auth key | `op://1P-CLI-AND-API/Tailscale-Homelab-Auth-Key/credential` | `tailscale_auth_key` in `inventories/arpigesh/host_vars/home.yml` |

### Tailscale auth key

- **Used by:** `roles/services/tailscale`
- **Purpose:** Joins a new node to the tailnet
- **Where to get it:** [Tailscale Admin Console](https://login.tailscale.com/admin/settings/keys) → Generate auth key
- **Key settings:**
  - Reusable: No (one-time key)
  - Pre-approved: Yes
  - Tags: `tag:services`
- **How Ansible reads it:** `host_vars/home.yml` sets `tailscale_auth_key` to a `pipe` lookup that runs `op read --account my.1password.com op://1P-CLI-AND-API/Tailscale-Homelab-Auth-Key/credential`.
- **When Ansible reads it:** only when the node must join the tailnet. An inventory read, `--syntax-check`, `--list-tasks` and a services run on a node that is already on the tailnet do not call `op`.

## Workflow

### Make a new key

1. Generate a one-time, pre-approved key with tag `tag:services` in the Tailscale Admin Console.
2. Save it over the `credential` field of the 1Password item `Tailscale-Homelab-Auth-Key` in the vault `1P-CLI-AND-API`.

### Test the key without showing it

```bash
cd ~/DEV/rd/homelab/ansible

# Prints 1 when the item holds a Tailscale auth key
op read --account my.1password.com "op://1P-CLI-AND-API/Tailscale-Homelab-Auth-Key/credential" | grep -c '^tskey-auth-'

# Prints "msg": true when Ansible reads the key
.venv/bin/ansible localhost -i inventories/arpigesh/hosts.yml -m ansible.builtin.debug -a "msg={{ hostvars['home'].tailscale_auth_key is match('tskey-auth-') }}"
```

1Password asks you to approve each read.

### Run the services play

```bash
make services SITE=arpigesh
```

If the node must join the tailnet, 1Password asks you to approve the read. If the play stops with `lookup_plugin.pipe(op read …) returned 1`, unlock 1Password, test the key, and run the play again.

## Security Notes

- No secret value is in the repository. The inventory holds only the `op read` command.
- The Tailscale tasks that use the key have `no_log: true`.
- A one-time key works for one node only. Make a new key for each join.
- Ansible runs only from the laptop, where 1Password is installed.
