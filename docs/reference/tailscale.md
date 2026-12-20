# Tailscale

OpenTofu manages tailnet policy and DNS. Tailscale Serve is a separate, per-node setting.

## Policy and DNS

Change the managed policy and DNS in `terraform/tailscale`, not in the admin console. A later apply can overwrite console edits. See the [OpenTofu runbook](../runbooks/opentofu.md).

- `policy.hujson.tftpl` contains literal rules; `acl.tf` renders it without inputs. The wildcard grant allows traffic between tailnet devices on all ports. The separate rule limits **Tailscale SSH** to members connecting to tagged service nodes as listed local users. It does not limit ordinary SSH.
- `dns.tf` configures MagicDNS, global and split DNS, and a search domain. Resolver addresses come from private inputs. DNS override replaces local resolvers on clients that accept tailnet DNS. The settings do not prove that a resolver is reachable or a name resolves on a given client.
- Give the OAuth client `policy_file`, `dns`, `devices:core:read` and `devices:posture_attributes`. The two device scopes are required with `policy_file` ([trust credentials](https://tailscale.com/docs/reference/trust-credentials)).

**Migration gate:** Independently review the managed wildcard grant, global DNS override and broad split DNS before changing anything. A narrower grant does not cancel an overlapping wildcard grant. Before cutover, separately review and remove any broad permissions that overlap the proposed away service or exit access, while preserving unrelated rights. Prove the admin/trusted-client separation and the router DNS path without changing another tailnet. Stop if those constraints cannot be met.

## Serve

Serve runs on the node, outside OpenTofu. It provides public CA HTTPS on the Pi's exact Tailscale FQDN. The proposal permits away access only from approved operator-owned devices on the personal tailnet, not from every member or device. Switch the Mac to the personal tailnet as needed while away; do not rely on an exit node or subnet routing. Do not use Funnel.

Before proposing ports, inventory existing Serve handlers, TCP listeners and policy. Preserve the existing handler. If there is a conflict, stop rather than replacing it or resetting Serve. A status listing is not proof the backend responds or access policy works.

## Services

Proposed, not deployed: use two distinct available HTTPS ports on the Pi's exact Tailscale FQDN.

- **HA port:** Trusted clients only. Serve proxies HTTP to `127.0.0.1:8123`; HA accepts forwarded headers only from `127.0.0.1`. Use the full HTTPS URL, including its port, as the Companion external URL. Test away with the personal tailnet on, then show that the away URL is unavailable with Tailscale off or on another tailnet. Passing tailnet policy does not replace HA login.
- **Admin port:** Admin clients only. Serve proxies to Caddy's dedicated loopback admin listener; Caddy verifies the Homebridge TLS leaf and IP at `127.0.0.1:8581`. Require Homebridge login. Prove a trusted non-admin who can reach the HA port cannot reach this port, the LAN Homebridge virtual host, either backend port directly over IPv4 or IPv6, or either form of SSH. Test ordinary SSH separately from Tailscale SSH, including allowed admin access. Keep the [direct LAN admin recovery route](../sites/arpigesh.md#lan-https-target--not-deployed).

In a controlled test, show that another member's device and other unauthorized clients cannot reach either proposed port, and that an approved trusted non-admin device can reach HA but not the admin port. Tailnet membership alone must not grant access.

## Backend Protocol Reference

Use HTTP only over loopback for the two proposed Serve targets. Do not bypass HTTPS verification: Caddy verifies Homebridge's leaf and loopback IP before forwarding, and clients verify the HTTPS name and chain.

## Management Commands

```bash
# Check status
tailscale serve status
```

Do not reset Serve. Retire an exact trial route only after identifying it and preserving shared handlers; see the [retirement runbook](../runbooks/retire-trial.md).

## Notes

Pi exit routing is separate from service access and remains blocked. The join configuration can advertise the exit again; verify both withdrawal and lack of approval after any rejoin. Any later away-only opt-in is limited to approved operator-owned devices on the personal tailnet, not all approved service clients or tailnet members. Before approving it, prove a non-Pi DNS exception works on the intended clients and ordinary LAN DNS still goes to the router. In a controlled test, verify that another member's device and other unauthorized clients cannot use the exit. Review [exit-node DNS behavior](https://tailscale.com/docs/features/exit-nodes/use#dns-and-exit-nodes); home DNS tests alone do not prove it. Keep Apple TV out of exit routing unless separately approved after availability and upstream tests. Stop on a failing client.
