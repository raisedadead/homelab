# How to change the homelab

This page gives the one way to change each part, for people and for agents.

## The tool for each part

| Part | Tool | Command |
| --- | --- | --- |
| Cloudflare settings and tailnet DNS | OpenTofu, one stack for each provider | `tofu plan`, then `tofu apply` in the stack folder |
| Tailnet access rules | The workflow of their [private repository](tailscale.md#access-rules) | A pull request, then its merge |
| The Pi and its services | Ansible, one role for each service | `ansible-playbook` in `ansible/` |
| An app or a service in a container | Docker Compose, from the template in its role | The play that has the role |
| A job that you do more than once | An Ansible playbook in `playbooks/maintenance/` | `ansible-playbook` in `ansible/` |
| Homebridge and Home Assistant settings | Their own web pages | See the [site guide](../sites/arpigesh.md) |
| Homebridge plugins and their versions | Ansible, the `homebridge` role | See the [Homebridge runbook](../runbooks/homebridge.md#add-a-plugin) |

## Rules

1. Merge the change to `main` first. Then apply it from `main`, with one checkout for the whole command.
2. Use the standard commands. Do not write a shell script, a `Makefile` or a `justfile` around them.
3. Put the check of a deploy in the role, so that a bad deploy fails by itself.
4. Do a dry run first: `tofu plan`, or `ansible-playbook --check --diff`. The Ansible dry run needs a host that already has Docker and Tailscale; for a new host, use the [rehearsal](../runbooks/bootstrap.md#rehearse-before-erasing).
5. Read the dry run. Stop if it shows a change that you did not expect.
6. Give another person a command only after its dry run passed.
7. Load the secrets of a folder before you run its commands. A `cd` into an allowed folder loads them at once, so you can paste the `cd` and the command together. After `direnv allow` or `direnv reload`, wait for the next prompt. If direnv says `is blocked`, stop and allow the folder first. Do not go around it.
8. Give each routine standard tools and a runbook that a person follows. An agent is optional help, never a step.

`scripts/home-snapshot` makes [encrypted snapshots](home-assistant.md#encrypted-snapshots) of Home Assistant and Homebridge data. Do not add tools to `scripts/`.

> [!WARNING]
> A play that includes the apps can replace the running Homebridge. Read [Playbooks](../runbooks/ansible-playbooks.md#playbooks) first.

## Undo

Revert the commit on `main`, then apply again in the same way. To go back to data from before a change, use an [encrypted snapshot](home-assistant.md#encrypted-snapshots).

A revert does not bring back an older Homebridge core. See [Undo in the Homebridge runbook](../runbooks/homebridge.md#undo).
