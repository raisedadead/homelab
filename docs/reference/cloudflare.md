# Cloudflare

Use the [OpenTofu runbook](../runbooks/opentofu.md) to change the zone, DNS records or R2 configuration.

## Zone

Use the account and zone IDs from the private operator configuration. Check the target zone in the plan before applying. OpenTofu stores encrypted state in R2.

## DNS records

Review the name, type, content, proxy setting and TTL of each changed `cloudflare_dns_record`. Public DNS can disclose a private address. A record alone neither makes the address reachable nor confirms that a service is running.

## Stacks

| Stack | Manages | Cloudflare credentials |
|-------|---------|------------------------|
| `terraform/bootstrap` | R2 buckets, scoped tokens and their 1Password items | Root token |
| `terraform/cloudflare` | Zone and DNS records | Scoped DNS token |
| `terraform/tailscale` | [Tailnet policy and DNS](./tailscale.md#policy-and-dns) | R2 state keys only |

## Backup bucket

Limit the backup token to object reads and writes in the backup bucket. Review object expiration and unfinished multipart upload rules before changing retention. Removing `cloudflare_r2_bucket_lifecycle.backups` from the stack leaves the rules on the bucket. To retire them, delete them in the Cloudflare dashboard.

## Import blocks

Keep the import blocks in `terraform/cloudflare/imports.tf`. OpenTofu skips an import when state already contains the resource.

## Files

In `terraform/cloudflare/`, `main.tf` defines the provider and `cloudflare_zone`, `versions.tf` specifies provider versions, `backend.tf` configures R2 and `encryption.tf` covers state and plans. For credential injection, see [Secrets Management](./secrets.md#opentofu).
