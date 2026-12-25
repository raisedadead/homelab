# Secrets Management

## Overview

Ansible and OpenTofu read credentials from 1Password on the operator's laptop at run time. Use the references in your private operator configuration, not raw values.

## Public repository

Keep credentials, account identifiers, tailnet names and addresses, public addresses, device identifiers and device lists out of the repository. Use placeholders such as `<tailnet>` and `<host>`.

- Allowed everywhere: private LAN addresses and the [HTTPS names](../runbooks/https-names.md).
- Allowed in code, but not in a page: the names of 1Password vaults and items, and the SSH user of the Pi. In a page, write `<SSH user>`.

See [Home Assistant](home-assistant.md#do-not-commit) for configuration, exports and backups.

Run Gitleaks with `--redact` and review the diff by hand. `.gitleaks.toml` cannot recognise every identifier or inventory. Use `gitleaks:allow` only for a confirmed false positive.

## Secrets

- Use 1Password references for [hass-cli](home-assistant.md#change-a-name-with-hass-cli).
- Keep the original age identity in 1Password for [encrypted snapshot recovery](home-assistant.md#encrypted-snapshots).

### OpenTofu

- Review `terraform/.envrc`, `terraform/backend.refs` and `terraform/<stack>/op.refs` before entering a stack folder after a pull. See the [OpenTofu runbook](../runbooks/opentofu.md#before-you-start).
- Refs files contain 1Password references, not secret values. Each stack's `.envrc` runs `op inject` through direnv. `OP_ACCOUNT` selects the account for injection and the `bootstrap` stack's `onepassword` provider.
- Supply the Cloudflare root token, account and zone IDs, state passphrase and Tailscale OAuth credentials and DNS inputs privately. `bootstrap` creates the R2 state and backup credentials, the scoped DNS token and the [DNS token of the proxy](#proxy-dns-token).
- Use the root token only for `bootstrap`. Create it in the Cloudflare dashboard: `cf` OAuth cannot grant Account API Tokens Write. Grant Account API Tokens and Workers R2 Storage read/edit on the target account, and DNS read/edit and Zone read only on the target zone.

### Tailscale auth key

`roles/services/tailscale` uses `tailscale_auth_key` to join a new node. The inventory's `pipe` lookup calls `op read` only when a join is needed, not during inventory reads, `--syntax-check`, `--list-tasks` or normal runs on an enrolled node.

### Proxy DNS token

The `services/traefik` role uses `traefik_cloudflare_dns_token` to get and renew the certificate. The inventory's `pipe` lookup calls `op read` when a play runs the role. The role writes the token to a root-only file on the Pi. To change it, see [Replace the key](../runbooks/https-names.md#replace-the-key).

### Homebridge secrets

The values are in one 1Password Environment. The inventory's `pipe` lookup calls `op run --environment` with the Environment ID, not its name. The role reads the values once, and only when it makes the config, renders a candidate or replaces the config. A normal deploy reads no secret and keeps the changes of the web page. Keep pairing PINs, device tokens and bridge IDs private.

`homebridge_secret_names` lists the names that the site needs. If a value is missing, the play stops and shows the name, not the value.

To change a value, open **Developer > View Environments** in 1Password and edit the Environment. Then [change the config from Git](../runbooks/homebridge.md#change-the-config-from-git).

## Workflow

### Make a new key

Generate a one-time, pre-approved key with the site's configured tags in the [Tailscale Admin Console](https://login.tailscale.com/admin/settings/keys). Save it to the 1Password field referenced by `tailscale_auth_key` in the target inventory.

### Test the key without showing it

From `ansible/`, set `TAILSCALE_AUTH_KEY_REF` to the private 1Password reference. Approve each read. These checks verify the prefix, not whether the key is unused or unexpired.

```bash
op read --account my.1password.com "${TAILSCALE_AUTH_KEY_REF:?}" | grep -c '^tskey-auth-'
```

**You see:** `1`.

**Not run**

```bash
ansible localhost -m ansible.builtin.debug -a "msg={{ hostvars['home'].tailscale_auth_key is match('tskey-auth-') }}"
```

**You see:** `"msg": true`.

### Run the services play

Use the [bootstrap runbook](../runbooks/bootstrap.md#3-run-the-plays) to target only the intended host. If the 1Password lookup fails, unlock 1Password, test the key and rerun the services play.

## Security Notes

- OpenTofu encrypts state and plans with the state passphrase.
- Tailscale tasks that use the key have `no_log: true`. Make a new key for each join.
