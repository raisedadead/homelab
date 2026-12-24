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
- `removed.tf` tells OpenTofu to forget the access rules, and not to delete them.
- Give the OAuth client only the `dns` scope. With `policy_file`, an apply from an old checkout can put old access rules back ([trust credentials](https://tailscale.com/docs/reference/trust-credentials)).

## Serve

Serve runs on the node, outside OpenTofu. It provides public CA HTTPS on a Tailscale name. Do not use Funnel.

The service `svc:homebridge` is live. It serves the Homebridge UI to the tailnet at `https://homebridge.<tailnet>`, from `https+insecure://127.0.0.1:8581`. The [access rules](#access-rules) decide which devices reach it. Homebridge also asks for its own login. An admin approves the host of the service by hand.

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
