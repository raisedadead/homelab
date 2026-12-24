# Secrets Management

## Overview

Ansible and OpenTofu read credentials from 1Password on the operator's laptop at run time. Use the references in your private operator configuration, not raw values.

## Public repository

Keep credentials, vault and item locators, account identifiers, hostnames, network assignments, device identifiers and inventories out of public docs. Use placeholders such as `<tailnet>` and `<host>`. The [HTTPS names](../runbooks/https-names.md) and the home address of the Pi are the exception: public DNS shows them. See [Home Assistant](home-assistant.md#do-not-commit) for configuration, exports and backups.

Run Gitleaks with `--redact` and review the diff by hand. `.gitleaks.toml` cannot recognise every identifier or inventory. Use `gitleaks:allow` only for a confirmed false positive.

## Secrets

- Use 1Password references for [hass-cli](home-assistant.md#change-a-name-with-hass-cli) and the [native dashboard](home-assistant.md#native-dashboard).
- Keep the original age identity in 1Password for [encrypted snapshot recovery](home-assistant.md#encrypted-snapshots).

### OpenTofu

- Review `terraform/.envrc`, `terraform/backend.refs` and `terraform/<stack>/op.refs` before entering a stack folder after a pull. See the [OpenTofu runbook](../runbooks/opentofu.md#preconditions).
- Refs files contain 1Password references, not secret values. Each stack's `.envrc` runs `op inject` through direnv. `OP_ACCOUNT` selects the account for injection and the `bootstrap` stack's `onepassword` provider.
- Supply the Cloudflare root token, account and zone IDs, state passphrase and Tailscale OAuth credentials and DNS inputs privately. `bootstrap` creates the R2 state and backup credentials, the scoped DNS token and the [DNS token of the proxy](#proxy-dns-token).
- Use the root token only for `bootstrap`. Create it in the Cloudflare dashboard: `cf` OAuth cannot grant Account API Tokens Write. Grant Account API Tokens and Workers R2 Storage read/edit on the target account, and DNS read/edit and Zone read only on the target zone.

### Tailscale auth key

`roles/services/tailscale` uses `tailscale_auth_key` to join a new node. The inventory's `pipe` lookup calls `op read` only when a join is needed, not during inventory reads, `--syntax-check`, `--list-tasks` or normal runs on an enrolled node.

### Proxy DNS token

The `services/traefik` role uses `traefik_cloudflare_dns_token` to get and renew the certificate. The inventory's `pipe` lookup calls `op read` when a play runs the role. The role writes the token to a root-only file on the Pi. To change it, see [Replace the key](../runbooks/https-names.md#replace-the-key).

### Homebridge secrets

Run the play from `ansible/`. Its `.envrc` loads `OP_ACCOUNT` from the root `.envrc` and uses `op run --environment` with the configured 1Password Environment ID, not its name. Keep pairing PINs, device tokens and bridge IDs private.

To change a value, open **Developer > View Environments** in 1Password, edit the configured Environment, then run `direnv reload` in `ansible/`. Follow the [Homebridge procedure](../sites/arpigesh.md#homebridge) to reconcile the live config. The role reads environment values when seeding, rendering a candidate or explicitly replacing the config. Normal runs preserve UI edits and do not rotate credentials.

## Workflow

### Make a new key

Generate a one-time, pre-approved key with the site's configured tags in the [Tailscale Admin Console](https://login.tailscale.com/admin/settings/keys). Save it to the 1Password field referenced by `tailscale_auth_key` in the target inventory.

### Test the key without showing it

From `ansible/`, set `TAILSCALE_AUTH_KEY_REF` to the private 1Password reference and `INVENTORY_HOST` to the target inventory name. Approve each read. These checks verify the prefix, not whether the key is unused or unexpired.

```bash
# Expect 1
op read --account "${OP_ACCOUNT:?}" "${TAILSCALE_AUTH_KEY_REF:?}" | grep -c '^tskey-auth-'

# Expect "msg": true
ansible localhost -m ansible.builtin.debug -e "target=${INVENTORY_HOST:?}" -a "msg={{ hostvars[target].tailscale_auth_key is match('tskey-auth-') }}"
```

### Run the services play

Use the [bootstrap runbook](../runbooks/bootstrap.md#3-run-the-plays) to target only the intended host. If the 1Password lookup fails, unlock 1Password, test the key and rerun the services play.

## Security Notes

- OpenTofu encrypts state and plans with the state passphrase.
- Tailscale tasks that use the key have `no_log: true`. Make a new key for each join.
