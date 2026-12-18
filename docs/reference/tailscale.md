# Tailscale

This page tells you where the tailnet policy and DNS are managed, and how Tailscale Serve is set up.

## Policy and DNS

OpenTofu manages the policy file and the DNS configuration of the tailnet in `terraform/tailscale`. Change them there. Do not change them in the admin console: the next apply overwrites a console change. The commands are in the [OpenTofu runbook](../runbooks/opentofu.md).

- `policy.hujson.tftpl` holds the policy. Supply user emails, tailnet names and addresses through template variables loaded from 1Password.
- `dns.tf` configures nameservers, split DNS, search paths and MagicDNS. Supply resolver addresses through the private stack inputs.
- Grant the OAuth client `policy_file`, `dns`, `devices:core:read` and `devices:posture_attributes`. Tailscale requires the two device scopes with `policy_file` ([trust credentials](https://tailscale.com/docs/reference/trust-credentials)).

## Serve

Tailscale Serve provides HTTPS access to services with valid Let's Encrypt certificates via your `*.ts.net` domain.

## Services

For a local HTTP service, set `BACKEND_PORT` to its listening port:

```bash
sudo tailscale serve --https=443 "http://localhost:${BACKEND_PORT:?}"
```

Use the HTTPS URL printed by Serve. For Home Assistant, an untrusted reverse proxy can cause HTTP 400 responses. For a local proxy, accept forwarded headers only from the loopback addresses it uses (`127.0.0.1` or `::1`). Do not trust whole LAN or Tailscale address ranges.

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

# Run the local HTTP example in the background
sudo tailscale serve --bg --https=443 "http://localhost:${BACKEND_PORT:?}"
```

`sudo tailscale serve reset` removes **all** Serve configuration on the node. Check the status first.

## Notes

- Tailscale Serve handles TLS termination with valid Let's Encrypt certificates
- The `https+insecure://` prefix tells Tailscale to connect to an HTTPS backend but ignore certificate validation (for self-signed certs)
- Services are accessible only within your Tailnet (not exposed to public internet unless using Funnel)
