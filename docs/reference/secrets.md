# Secrets Management

## Overview

Ansible and OpenTofu read credentials from 1Password on the operator's laptop at run time. Use the references in your private operator configuration, not raw values.

## Public repository

Keep credentials, vault and item locators, account identifiers, hostnames, network assignments, device identifiers and inventories out of public docs. Use placeholders such as `<tailnet>` and `<host>`. See [Home Assistant](home-assistant.md#do-not-commit) for configuration, exports and backups.

Run Gitleaks with `--redact` and review the diff by hand. `.gitleaks.toml` cannot recognise every identifier or inventory. Use `gitleaks:allow` only for a confirmed false positive.

## Secrets

- Keep the Home Assistant admin token off the frame. See [Home Assistant](home-assistant.md#change-a-name-with-hass-cli) and [home-dashboard](../runbooks/home-display.md).
- `scripts/home-snapshot init` creates the local snapshot age identity once. Retain it for recovery.
- `scripts/home-frame-sign` reads the encrypted Android keystore and password. Keep the same signing key for all Frame updates.

### LAN gateway

The [public gateway image](../runbooks/home-display.md#release-the-lan-gateway) needs no registry account, personal access token or local signing key. Only the manual release workflow on protected `main` publishes, using `GITHUB_TOKEN` and GitHub attestations. On approved deploys, the operator uses GitHub CLI for the attestation API only. The target pulls anonymously. Keep Home Assistant credentials and private display data outside the image.

### OpenTofu

- Review `terraform/.envrc`, `terraform/backend.refs` and `terraform/<stack>/op.refs` before entering a stack folder after a pull. See the [OpenTofu runbook](../runbooks/opentofu.md#preconditions).
- Refs files use `NAME=op://...`, not secret values. Each stack's `.envrc` runs `op inject` through direnv. `OP_ACCOUNT` selects the account for injection and the `bootstrap` stack's `onepassword` provider.
- Supply the Cloudflare root token, account and zone IDs, state passphrase and Tailscale OAuth credentials and DNS inputs privately. `bootstrap` creates the R2 state and backup credentials and the scoped DNS token.
- Use the root token only for `bootstrap`. Create it in the Cloudflare dashboard: `cf` OAuth cannot grant Account API Tokens Write. Grant Account API Tokens and Workers R2 Storage read/edit on the target account, and DNS read/edit and Zone read only on the target zone.

### Tailscale auth key

`roles/services/tailscale` uses `tailscale_auth_key` to join a new node. The inventory's `pipe` lookup calls `op read` only when a join is needed, not during inventory reads, `--syntax-check`, `--list-tasks` or normal runs on an enrolled node.

### Homebridge secrets

Run the play from `ansible/`. Its `.envrc` loads `OP_ACCOUNT` from the root `.envrc` and uses `op run --environment` with the configured 1Password Environment ID, not its name. Keep pairing PINs, device tokens and bridge IDs private.

To change a value, open **Developer > View Environments** in 1Password, edit the configured Environment, then run `direnv reload` in `ansible/`. Follow the [Homebridge procedure](../sites/arpigesh.md#homebridge) to reconcile the live config. The role reads environment values when seeding, rendering a candidate or explicitly replacing the config. Normal runs preserve UI edits and do not rotate credentials.

## Workflow

### Make a new key

Generate a one-time, pre-approved key with `tag:services` in the [Tailscale Admin Console](https://login.tailscale.com/admin/settings/keys). Save it to the 1Password field referenced by `tailscale_auth_key` in the target inventory.

### Test the key without showing it

From `ansible/`, set `TAILSCALE_AUTH_KEY_REF` to the private 1Password reference and `INVENTORY_HOST` to the target inventory name. Approve each read. These checks verify the prefix, not whether the key is unused or unexpired.

```bash
# Expect 1
op read --account "${OP_ACCOUNT:?}" "${TAILSCALE_AUTH_KEY_REF:?}" | grep -c '^tskey-auth-'

# Expect "msg": true
ansible localhost -m ansible.builtin.debug -e "target=${INVENTORY_HOST:?}" -a "msg={{ hostvars[target].tailscale_auth_key is match('tskey-auth-') }}"
```

### Run the services play

```bash
make services SITE="${SITE:?}"
```

If a join stops with `lookup_plugin.pipe(op read …) returned 1`, unlock 1Password, test the key and run the play again.

## Security Notes

- OpenTofu encrypts state and plans with the state passphrase.
- Tailscale tasks that use the key have `no_log: true`. Make a new key for each join.
