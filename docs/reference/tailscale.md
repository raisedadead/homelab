# Tailscale

The access rules, the DNS settings and Tailscale Serve each have a different owner.

## Access rules

The access rules live in a private repository. That repository is their only owner.

- To change a rule, open a pull request there. A workflow tests the rules. A merge applies them.
- To undo a change, revert its commit there.
- Do not change the rules in the admin console. The next merge overwrites that change.

A Tailscale SSH login needs two rules: one that lets the device reach port 22, and one that names the local user. The access rules apply to a Tailscale address, also at home. They do not apply to an address of the home network.

## DNS

Change tailnet DNS in `terraform/tailscale`, not in the admin console. A later apply can overwrite console edits. See the [OpenTofu runbook](../runbooks/opentofu.md).

- `dns.tf` configures MagicDNS, global and split DNS, and a search domain. Resolver addresses come from private inputs. DNS override replaces local resolvers on clients that accept tailnet DNS. The settings do not prove that a resolver is reachable or a name resolves on a given client.
- A split DNS entry in `dns.tf` sends `home.mrugesh.net` and its subnames to dnsmasq on the Pi, also on a device that uses an exit node. dnsmasq listens on Tailscale only, and refuses other names.
- The Pi does not use tailnet DNS (`tailscale_accept_dns: false`), so it gets the public answer for its own names.
- When a device uses the Pi as its exit node, its ordinary names go to the resolver of the Pi, not to the global nameserver of the tailnet. This does not change the DNS of other exit nodes.
- `removed.tf` tells OpenTofu to forget the access rules, and not to delete them.
- Give the OAuth client only the `dns` scope. With `policy_file`, an apply from an old checkout can put old access rules back ([trust credentials](https://tailscale.com/docs/reference/trust-credentials)).

## Serve

Serve runs on the node, outside OpenTofu. It provides public CA HTTPS on a Tailscale name. Do not use Funnel.

The service `svc:homebridge` is live. It serves the Homebridge UI to the tailnet at `https://homebridge.<tailnet>`, from `https+insecure://127.0.0.1:8581`. The [access rules](#access-rules) decide which devices reach it. Homebridge also asks for its own login. An admin approves the host of the service by hand.

To reach the [HTTPS names](../runbooks/https-names.md) away from home, see [Away access](../runbooks/away-access.md).

Before you add a handler, list the current handlers. Stop on a conflict; do not replace or reset a handler. A status list does not prove that the app answers.

## Management Commands

```bash
# Check status
tailscale serve status
```

Do not reset Serve. Remove one exact route at a time and keep the shared handlers.

## Exit nodes

The join of the Pi advertises it as an exit node. The tailnet must approve an exit node before a device can use it, so check the approval after each new join. The [access rules](#access-rules) decide which devices can use an exit node. For the DNS of such a device, see [DNS](#dns) and [exit-node DNS behavior](https://tailscale.com/docs/features/exit-nodes/use#dns-and-exit-nodes).
