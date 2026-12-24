# Tailscale

OpenTofu manages tailnet policy and DNS. Tailscale Serve is a separate, per-node setting.

## Policy and DNS

Change the managed policy and DNS in `terraform/tailscale`, not in the admin console. A later apply can overwrite console edits. See the [OpenTofu runbook](../runbooks/opentofu.md).

- `policy.hujson.tftpl` contains literal rules; `acl.tf` renders it without inputs. The wildcard grant allows traffic between tailnet devices on all ports. The separate rule limits **Tailscale SSH** to members connecting to tagged service nodes as listed local users. It does not limit ordinary SSH.
- `dns.tf` configures MagicDNS, global and split DNS, and a search domain. Resolver addresses come from private inputs. DNS override replaces local resolvers on clients that accept tailnet DNS. The settings do not prove that a resolver is reachable or a name resolves on a given client.
- Give the OAuth client `policy_file`, `dns`, `devices:core:read` and `devices:posture_attributes`. The two device scopes are required with `policy_file` ([trust credentials](https://tailscale.com/docs/reference/trust-credentials)).

## Serve

Serve runs on the node, outside OpenTofu. It provides public CA HTTPS on a Tailscale name. Do not use Funnel.

The service `svc:homebridge` is live. It serves the Homebridge UI to the tailnet at `https://homebridge.<tailnet>`, from `https+insecure://127.0.0.1:8581`. The wildcard grant applies to it, so Homebridge login is the access control.

Away access by the [HTTPS names](../runbooks/https-names.md) is not set up yet.

Before you add a handler, list the current handlers. Stop on a conflict; do not replace or reset a handler. A status list does not prove that the app answers.

## Management Commands

```bash
# Check status
tailscale serve status
```

Do not reset Serve. Remove one exact route at a time and keep the shared handlers.

## Notes

Pi exit routing remains blocked. The join configuration can advertise the exit again; verify both withdrawal and lack of approval after any rejoin. Any later away-only opt-in is limited to approved operator-owned devices on the personal tailnet, not all tailnet members. Before approving it, prove a non-Pi DNS exception works on the intended clients and ordinary LAN DNS still goes to the router. In a controlled test, verify that another member's device and other unauthorized clients cannot use the exit. Review [exit-node DNS behavior](https://tailscale.com/docs/features/exit-nodes/use#dns-and-exit-nodes); home DNS tests alone do not prove it. Keep Apple TV out of exit routing unless separately approved after availability and upstream tests. Stop on a failing client.
