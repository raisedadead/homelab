# homelab

Infrastructure, applications and operator tools for a Raspberry Pi homelab. The [site guide](docs/sites/arpigesh.md) covers hosts and services.

## Repository map

| Path | Responsibility | Start here |
| --- | --- | --- |
| [apps/apartment-dashboard](apps/apartment-dashboard/) | Office lighting dashboard for the Pi and a paired laptop | [Office setup and use](apps/apartment-dashboard/README.md#office-on-a-mac) |
| [apps/frame-launcher](apps/frame-launcher/) | Offline Android display and touch controls for maintenance | [Build locally](docs/runbooks/home-display.md#offline-launcher-trial) |
| [scripts](scripts/) | Manage the live home dashboard, frame preview and encrypted snapshots | [Home display](docs/runbooks/home-display.md) |
| [ansible](ansible/) | Provision hosts and run containers | [Bootstrap](docs/runbooks/bootstrap.md) |
| [terraform](terraform/) | Manage DNS, storage and networking with OpenTofu | [OpenTofu](docs/runbooks/opentofu.md) |
| [docs](docs/index.md) | Site configuration, runbooks and reference | [Architecture](docs/architecture.md) |

Application builds are local to each app. Building a prototype never deploys it. Home Assistant and Homebridge keep their editable settings on the host, not in this repository.

## Development

This repository is public. A leak guard stops a commit that holds a secret, a tailnet name, a Tailscale address or a public IP.

1. Install the tools: `brew install gitleaks lefthook opentofu`.
2. In your clone, run `lefthook install` one time.

The pre-commit hook runs `gitleaks git --pre-commit --staged` and `tofu fmt -check`. CI scans the full history and checks the OpenTofu format. The rules are in [Secrets Management](./docs/reference/secrets.md#public-repository).

## License

ISC License - see [LICENSE](./LICENSE) file for details.
