# Secrets Management

This document tells you where the homelab Ansible and OpenTofu configuration gets its secrets.

## Overview

The secrets are in 1Password. The repository has no Ansible vault and no secret values. Ansible and OpenTofu read each secret from 1Password at run time, on the laptop only.

## Public repository

The repository is public. Do not commit these:

- a secret value
- a tailnet DNS name: write `<tailnet>` instead
- a Tailscale `100.x` address: name the device instead
- a public IP address
- a MAC address or part of one, a hardware or ADB serial number, a device ID or a HomeKit pairing code
- room and device lists, live configuration, dashboard exports, state and backups: see [Home Assistant](home-assistant.md#do-not-commit)

Private IP ranges are fine. `.gitleaks.toml` checks for tailnet names, Tailscale and public IP addresses, MAC addresses, MAC tails in common entity IDs and WiZ names, labelled hardware identifiers, ADB serials, HomeKit pairing codes and common Home Assistant storage and dashboard exports. Run scans with `--redact`. Review the diff by hand too: the rules cannot recognise every identifier or inventory. `.gitleaksignore` lists old findings in the git history by fingerprint.

If a finding is a false positive, add `gitleaks:allow` in a comment on that line.

## Secrets

| Secret | 1Password reference | Read by |
|--------|---------------------|---------|
| Tailscale auth key | `op://1P-CLI-AND-API/Tailscale-Homelab-Auth-Key/credential` | `tailscale_auth_key` in `inventories/arpigesh/host_vars/home.yml` |
| Cloudflare root token | `op://1P-CLI-AND-API/CF-Account-Token-Homelab/dqvayr3sly4gttc2zwwgr7hvqu` (the field ID of `API Token`) | `terraform/bootstrap/op.refs` |
| Cloudflare account ID | `op://1P-CLI-AND-API/Cloudflare-Homelab-Account/account_id` | `terraform/bootstrap/op.refs`, `terraform/cloudflare/op.refs` |
| `mrugesh.net` zone ID | `op://1P-CLI-AND-API/Cloudflare-Homelab-Account/zone_id_mrugesh_net` | `terraform/bootstrap/op.refs`, `terraform/cloudflare/op.refs` |
| OpenTofu state passphrase | `op://1P-CLI-AND-API/Homelab-Tofu-State-Passphrase/password` | `terraform/bootstrap/op.refs`, `terraform/cloudflare/op.refs`, `terraform/tailscale/op.refs` |
| R2 state keys and endpoint | `op://1P-CLI-AND-API/Homelab-Tofu-State-R2/username`, `password`, `endpoint` | `terraform/backend.refs` |
| Cloudflare DNS token | `op://1P-CLI-AND-API/Homelab-Tofu-DNS-Token/password` | `terraform/cloudflare/op.refs` |
| R2 backup keys, endpoint and bucket | `op://1P-CLI-AND-API/Homelab-Backups-R2/username`, `password`, `endpoint`, `bucket` | Nothing reads it today. |
| Homebridge PIN, Xiaomi tokens and bridge IDs | the Environment `homelab-homebridge`: `HOMEBRIDGE_PIN`, `XIAOMI_TOKEN_LIVING`, `XIAOMI_TOKEN_OFFICE`, `XIAOMI_TOKEN_BEDSIDE`, `HOMEBRIDGE_BRIDGE_ID`, `HOMEBRIDGE_WIZ_BRIDGE_ID`, `HOMEBRIDGE_ELGATO_BRIDGE_ID`, `HOMEBRIDGE_XIAOMI_BRIDGE_ID` | `ansible/.envrc` (`op run --environment`) |
| Home Assistant token (admin, long-lived) | `op://1P-CLI-AND-API/Homelab-HomeAssistant-Token/credential` | `hass-cli` and [home-dashboard](../runbooks/home-display.md). Never store it on the frame. |
| Local snapshot age identity | `op://1P-CLI-AND-API/Homelab-Home-Snapshot-Age/password` | `scripts/home-snapshot`, created once by `init` |
| Gateway publisher | `op://1P-CLI-AND-API/Homelab-Gateway-Release/` fields `publisher`, `publish-credential` | The Mac [release command](../runbooks/home-display.md#release-the-lan-gateway) with `--publish` only. Package owner's login and classic token with `read:packages` and `write:packages`, no `repo` or `delete:packages`. |
| Gateway reader | Same item, fields `username`, `credential` | Separate read-only package account and classic token with only `read:packages`. Approved deploys verify local signed evidence before reading these on the Mac. The Pi receives only a temporary package pull token. |
| Gateway signing key | Dedicated Ed25519 SSH key in the operator's SSH agent (e.g. 1Password) | The Mac signs through the agent. Pin only its independently verified public key at `~/.config/homelab/gateway-signing.pub`. Keep signing material out of Git, CI and the Pi. |
| Frame app signing key | `Homelab-Frame-Signing` in `1P-CLI-AND-API` | `scripts/home-frame-sign` reads the encrypted Android keystore and password. Keep this item for all updates. |
| Tailscale OAuth client and DNS nameservers | `op://1P-CLI-AND-API/Homelab-Tailscale-OAuth/fjnxw5mzofgvnpk3vira5mieza` (the field ID of `Client ID`), `sa5rucda74z3gxx3yapljb5oiy` (the field ID of `Client secret`), `dns_nameserver`, `split_dns_nameserver` | `terraform/tailscale/op.refs` |

### OpenTofu

- **Refs files:** `terraform/backend.refs` and `terraform/<stack>/op.refs` hold only `NAME=op://...` lines. They hold no values.
- **How OpenTofu reads them:** the `.envrc` of each stack runs `op inject` on its refs files through direnv. `op inject` reads `OP_ACCOUNT` to pick the 1Password account. The `onepassword` provider of the `bootstrap` stack also reads `OP_ACCOUNT`, and 1Password asks you to approve each `tofu` run of that stack. The commands are in the [OpenTofu runbook](../runbooks/opentofu.md).
- **Made by hand:** `CF-Account-Token-Homelab`, `Cloudflare-Homelab-Account`, `Homelab-Tofu-State-Passphrase` and `Homelab-Tailscale-OAuth`.
- **Made by the `bootstrap` stack:** `Homelab-Tofu-State-R2` (the R2 state keys and the endpoint), `Homelab-Tofu-DNS-Token` and `Homelab-Backups-R2` (the R2 backup keys, the endpoint and the bucket). In the Cloudflare dashboard, the three tokens are `homelab-tofu-state`, `homelab-tofu-dns` and `homelab-backups`.
- **After a pull:** read the change to `terraform/.envrc` and the refs files before you enter a stack folder. The command is in the [OpenTofu runbook](../runbooks/opentofu.md#preconditions).
- **Root token:** use it only for `bootstrap` runs. It holds "Account API Tokens: Read and Edit" and "Workers R2 Storage: Read and Edit" on the account, and "DNS: Read and Edit" and "Zone: Read" on `mrugesh.net` only. Make it in the dashboard: a `cf` OAuth login cannot grant "Account API Tokens Write".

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

### Homebridge secrets

- **Where:** the 1Password Environment `homelab-homebridge`. An Environment holds key-value secrets for one consumer, apart from the vault items.
- **Bridge IDs:** the 4 bridge usernames look like MAC addresses. Keep them out of the repository.
- **How Ansible reads them:** when you enter `ansible/`, direnv runs `ansible/.envrc`. It loads the root `.envrc` for `OP_ACCOUNT`, then runs `op run --account "$OP_ACCOUNT" --environment <ID> -- direnv dump`, and 1Password asks you to approve the read. `op run` takes the Environment ID, not the name. The ID is in `ansible/.envrc`.
- **What the role does:** it reads the secrets with `lookup('ansible.builtin.env', ...)` when seeding a missing config, rendering a candidate or explicitly replacing the config. Normal runs keep the live config, including UI edits.
- **Change a value:** in the 1Password app, open **Developer** > **View Environments** > `homelab-homebridge`, and edit the secret. Then run `direnv reload` in `ansible/`. Follow the [Homebridge procedure](../sites/arpigesh.md#homebridge) to reconcile the new value with the live config. A normal play does not rotate existing credentials.

Do not run the Homebridge play outside `ansible/`, where direnv does not load the secrets.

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
ansible localhost -m ansible.builtin.debug -a "msg={{ hostvars['home'].tailscale_auth_key is match('tskey-auth-') }}"
```

1Password asks you to approve each read.

### Run the services play

```bash
make services SITE=arpigesh
```

If the node must join the tailnet, 1Password asks you to approve the read. If the play stops with `lookup_plugin.pipe(op read …) returned 1`, unlock 1Password, test the key, and run the play again.

## Security Notes

- No secret value is in the repository. The inventory holds only the `op read` command, and the refs files hold only `op://` references.
- OpenTofu encrypts its state and plans with the state passphrase.
- The Tailscale tasks that use the key have `no_log: true`.
- A one-time key works for one node only. Make a new key for each join.
- Ansible runs only from the laptop, where 1Password is installed.
