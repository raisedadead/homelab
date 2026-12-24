# homelab

A Raspberry Pi homelab for Home Assistant and Homebridge. Start with the [site guide](docs/sites/arpigesh.md) for the Pi's current state and operating decisions, or the [documentation index](docs/index.md) for procedures.

[Ansible](ansible/) provisions the host and runs Compose apps. [OpenTofu](terraform/) manages DNS, storage and network resources.

See [dashboard artwork](docs/reference/dashboard-artwork.md) for reusable drawing guidance and fictional assets.

## Development

This repository is public. Review diffs for private data; a clean scan is not proof they are safe to publish.

1. Install the tools: `brew install gitleaks lefthook opentofu`.
2. In your clone, run `lefthook install` once.

The hook scans staged changes and checks staged `.tf` formatting. [CI](.github/workflows/ci.yml) scans reachable history, validates OpenTofu without a backend and lints and syntax-checks the Ansible plays; it does not verify a deployment. See [public-repository rules](docs/reference/secrets.md#public-repository).

## License

ISC License - see [LICENSE](./LICENSE) file for details.
