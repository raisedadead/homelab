# Homelab Documentation

## Quick Access

| Site | Host | Services | Access |
|------|------|----------|--------|
| Arpigesh | `home` | Homebridge, Home Assistant (Scrypted paused) | `home.tail<TAB>` |
| Arpigesh | cluster | TBD | TBD |

## Documentation

### Sites
- [Architecture Overview](architecture.md) - Topology
- [Arpigesh](sites/arpigesh.md) - Primary site (home)

### Runbooks
- [Ansible Playbooks](runbooks/ansible-playbooks.md) - Configuration management
- [Bootstrap](runbooks/bootstrap.md) - New host setup
- [Mac Work Tailnet](runbooks/mac-work-tailnet.md) - Work tailnet from a Mac on the personal tailnet
- [OpenTofu](runbooks/opentofu.md) - Plan and apply the OpenTofu stacks

### Reference
- [Tailscale](reference/tailscale.md) - Policy, DNS, serve config
- [Cloudflare](reference/cloudflare.md) - DNS, OpenTofu
- [Home Assistant](reference/home-assistant.md) - Naming rules, hass-cli
