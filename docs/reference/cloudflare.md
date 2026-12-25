# Cloudflare

This page gives the zone, stacks, tokens and backup bucket. Use the [OpenTofu runbook](../runbooks/opentofu.md) to change the zone, DNS records or R2 configuration.

## Zone

Use the account and zone IDs from the private operator configuration. Check the target zone in the plan before applying. OpenTofu stores encrypted state in R2.

## DNS records

[Read the plan before you apply](../runbooks/opentofu.md#plan-and-apply-a-stack). Review each record's name, type, content, proxy setting and TTL. A DNS-only record publishes the target address, even if it is private. DNS alone does not open a route or port, or prove a service is up.

## Stacks

| Stack | Manages | Cloudflare credentials |
|-------|---------|------------------------|
| `terraform/bootstrap` | R2 buckets, scoped tokens and their 1Password items | Root token |
| `terraform/cloudflare` | Zone and DNS records | Scoped DNS token |
| `terraform/tailscale` | [Tailnet DNS](./tailscale.md#dns) | R2 state keys only |

## Tokens

The `bootstrap` stack makes these tokens:

| Token | Access | User |
|-------|--------|------|
| `homelab-tofu-state` | Read and write objects in the state bucket | OpenTofu backend |
| `homelab-tofu-dns` | DNS read and write, Zone read, on one zone | `cloudflare` stack |
| `homelab-acme-dns` | DNS write, Zone read, on one zone | [HTTPS proxy](../runbooks/https-names.md) |
| Backup token | Read and write objects in the backup bucket | [Backup bucket](#backup-bucket) |

## Backup bucket

The backup token can only read and write objects in the backup bucket. The stack expires daily Homebridge backup objects after 30 days and aborts unfinished multipart uploads after one day. Those rules do not create backups or test restores. Verify the live lifecycle after a retention change; removing the resource from the stack does not prove the rules are gone. No Ansible play writes to this bucket.

## Import blocks

Keep the import blocks in `terraform/cloudflare/imports.tf`. OpenTofu skips an import when state already contains the resource.

## Files

In `terraform/cloudflare/`, `main.tf` defines the provider and `cloudflare_zone`, `versions.tf` specifies provider versions, `backend.tf` configures R2 and `encryption.tf` covers state and plans. For credential injection, see [Secrets Management](./secrets.md#opentofu).
