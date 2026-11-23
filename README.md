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

## License

ISC License - see [LICENSE](./LICENSE) file for details.
