# Cloudflare

This page tells you how OpenTofu manages the Cloudflare DNS for `mrugesh.net`. To change it, use the [OpenTofu runbook](../runbooks/opentofu.md).

## Zone

- **Domain**: `mrugesh.net`
- **Plan**: Free
- **Provider**: `cloudflare/cloudflare` 5.30.0
- **State**: `cloudflare/terraform.tfstate` in the R2 bucket `homelab-tfstate`, encrypted with the state passphrase

## DNS records

| Record | Type | Content | Proxied |
|--------|------|---------|---------|
| `mrugesh.net` | A | `192.0.2.1` | Yes |
| `www.mrugesh.net` | CNAME | `mrugesh.net` | Yes |
| `home.mrugesh.net` | A | `192.168.1.200` | No |
| `_dmarc.mrugesh.net` | TXT | DMARC policy | No |
| `mrugesh.net` | TXT | SPF policy | No |

The zone is the `cloudflare_zone` resource in `terraform/cloudflare/main.tf`. Each record is a `cloudflare_dns_record` resource in `terraform/cloudflare/zone-mrugesh-net.tf`.

## Stacks

| Stack | Manages | Cloudflare token (1Password item) |
|-------|---------|-----------------------------------|
| `terraform/bootstrap` | The R2 buckets `homelab-tfstate` and `homelab-backups`, the tokens `homelab-tofu-state`, `homelab-tofu-dns` and `homelab-backups`, and their 1Password items | The root token, `CF-Account-Token-Homelab` |
| `terraform/cloudflare` | The `mrugesh.net` zone and its records | The token `homelab-tofu-dns`, `Homelab-Tofu-DNS-Token` |
| `terraform/tailscale` | The tailnet policy file and DNS ([Tailscale](./tailscale.md#policy-and-dns)) | None. The R2 state keys only, through `terraform/backend.refs` |

## Backup bucket

The R2 bucket `homelab-backups` holds the homelab backups. The token `homelab-backups` can read and write the objects in this bucket only. The bucket has two lifecycle rules:

- Objects under `homebridge/daily/` expire after 30 days.
- Unfinished multipart uploads stop after 1 day.

If you remove `cloudflare_r2_bucket_lifecycle.backups` from the stack, the rules stay on the bucket. Delete them in the Cloudflare dashboard.

## Import blocks

`terraform/cloudflare/imports.tf` adopted the live zone and records into the state. OpenTofu skips an import block when the state already has its resource, so the blocks stay.

## Files

```
terraform/
├── .envrc                 # use_op: loads a refs file from 1Password
├── backend.refs           # 1Password references for the R2 state backend
├── bootstrap/             # R2 buckets, tokens and their 1Password items
├── cloudflare/
│   ├── .envrc             # Loads op.refs and ../backend.refs
│   ├── backend.tf         # s3 backend on R2
│   ├── encryption.tf      # State and plan encryption
│   ├── imports.tf         # Import blocks for the live zone and records
│   ├── main.tf            # Provider and zone
│   ├── op.refs            # 1Password references for this stack
│   ├── variables.tf       # Variable definitions
│   ├── versions.tf        # OpenTofu and provider versions
│   └── zone-mrugesh-net.tf  # DNS records
└── tailscale/
    ├── .envrc             # Loads op.refs and ../backend.refs
    ├── .gitignore         # Keeps generated.tf out of git
    ├── acl.tf             # Policy file, rendered from the template
    ├── backend.tf         # s3 backend on R2
    ├── dns.tf             # DNS configuration of the tailnet
    ├── encryption.tf      # State and plan encryption
    ├── imports.tf         # Import blocks for the policy and DNS
    ├── op.refs            # 1Password references for this stack
    ├── policy.hujson.tftpl  # Policy template
    ├── providers.tf       # Tailscale provider
    ├── variables.tf       # Variable definitions
    └── versions.tf        # OpenTofu and provider versions
```

The secrets are in [Secrets Management](./secrets.md#opentofu).
