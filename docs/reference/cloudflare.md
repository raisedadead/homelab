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
| `terraform/bootstrap` | The R2 bucket `homelab-tfstate`, the tokens `homelab-tofu-state` and `homelab-tofu-dns`, and their 1Password items | The root token, `CF-Account-Token-Homelab` |
| `terraform/cloudflare` | The `mrugesh.net` zone and its records | The token `homelab-tofu-dns`, `Homelab-Tofu-DNS-Token` |

## Import blocks

`terraform/cloudflare/imports.tf` adopted the live zone and records into the state. OpenTofu skips an import block when the state already has its resource, so the blocks stay.

## Files

```
terraform/
├── .envrc                 # use_op: loads a refs file from 1Password
├── backend.refs           # 1Password references for the R2 state backend
├── bootstrap/             # R2 state bucket, tokens and their 1Password items
└── cloudflare/
    ├── .envrc             # Loads op.refs and ../backend.refs
    ├── backend.tf         # s3 backend on R2
    ├── encryption.tf      # State and plan encryption
    ├── imports.tf         # Import blocks for the live zone and records
    ├── main.tf            # Provider and zone
    ├── op.refs            # 1Password references for this stack
    ├── variables.tf       # Variable definitions
    ├── versions.tf        # OpenTofu and provider versions
    └── zone-mrugesh-net.tf  # DNS records
```

The secrets are in [Secrets Management](./secrets.md#opentofu).
