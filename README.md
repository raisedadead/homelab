# homelab

> Infrastructure as code for my home lab.

## What is this about?

Ansible playbooks and Terraform configs managing a home lab, reached remotely via Tailscale mesh VPN.

## Tech Stack

- **Configuration Management**: [Ansible](https://www.ansible.com/) (roles-based)
- **DNS/CDN**: [Terraform](https://www.terraform.io/) + [Cloudflare](https://www.cloudflare.com/)
- **Container Orchestration**: [Docker](https://www.docker.com/)
- **Networking**: [Tailscale](https://tailscale.com/) (mesh VPN)
- **Hardware**: Raspberry Pi CM4, DeskPi Super6C cluster

## Development

This repository is public. A leak guard stops a commit that holds a secret, a tailnet name, a Tailscale address or a public IP.

1. Install the tools: `brew install gitleaks lefthook opentofu`.
2. In your clone, run `lefthook install` one time.

The pre-commit hook runs `gitleaks git --pre-commit --staged` and `tofu fmt -check`. CI scans the full history and checks the OpenTofu format. The rules are in [Secrets Management](./docs/reference/secrets.md#public-repository).

## License

ISC License - see [LICENSE](./LICENSE) file for details.
