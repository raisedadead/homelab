# Tailscale

This page tells you where the tailnet policy and DNS are managed, and how Tailscale Serve is set up.

## Policy and DNS

OpenTofu manages the policy file and the DNS configuration of the tailnet in `terraform/tailscale`. Change them there. Do not change them in the admin console: the next apply overwrites a console change. The commands are in the [OpenTofu runbook](../runbooks/opentofu.md).

- `policy.hujson.tftpl` holds the policy. Do not write a user email, the tailnet name or a `100.x` address in it: add a template variable that loads from 1Password.
- `dns.tf` holds the nameservers, the split DNS, the search paths and MagicDNS. The two nameserver addresses are variables that load from the fields `dns_nameserver` and `split_dns_nameserver` of `Homelab-Tailscale-OAuth`.
- The OAuth client in `Homelab-Tailscale-OAuth` has the scopes `policy_file`, `dns`, `devices:core:read` and `devices:posture_attributes`. Tailscale requires the two device scopes with `policy_file` ([trust credentials](https://tailscale.com/docs/reference/trust-credentials)).

## Serve

Tailscale Serve provides HTTPS access to services with valid Let's Encrypt certificates via your `*.ts.net` domain.

## Services

No host uses Tailscale Serve now. Example for a service on port 8123:

```bash
sudo tailscale serve --https=443 http://localhost:8123
```

- **Backend**: `http://localhost:8123` (HTTP - no TLS)
- **Frontend**: `https://<hostname>.<tailnet>.ts.net` (HTTPS via Tailscale)
- **Home Assistant**: it trusts no proxy, so it answers 400 to Serve. Its HTTP settings are in the UI, under Settings > System > Network, not in `configuration.yaml`. Before you use Serve, set it there to accept forwarded headers from `127.0.0.1` and `::1` only. Do not trust the LAN or the Tailscale address ranges.

## Backend Protocol Reference

| Backend Type | Tailscale Serve URL | Use Case |
|--------------|---------------------|----------|
| HTTP | `http://localhost:PORT` | Service without TLS (e.g., Home Assistant) |
| HTTPS (valid cert) | `https://localhost:PORT` | Service with valid TLS cert |
| HTTPS (self-signed) | `https+insecure://localhost:PORT` | Service with self-signed cert |

## Management Commands

```bash
# Check status
tailscale serve status

# Reset all serve config
sudo tailscale serve reset

# Run in background
sudo tailscale serve --bg ...
```

## Notes

- Tailscale Serve handles TLS termination with valid Let's Encrypt certificates
- The `https+insecure://` prefix tells Tailscale to connect to an HTTPS backend but ignore certificate validation (for self-signed certs)
- Services are accessible only within your Tailnet (not exposed to public internet unless using Funnel)
