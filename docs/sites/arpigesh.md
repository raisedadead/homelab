# Site operations

Use the private site configuration for service URLs, inventory and connection details. Run the commands below from `ansible/` with `INVENTORY` set to the inventory path, `TARGET` to one inventory host and `SSH_HOST` to its SSH destination.

## Services

### Homebridge

Save changes in the Homebridge UI. A normal deploy preserves `config.json`, including a restored copy. Only a missing file is seeded from `roles/apps/homebridge/templates/config.json.j2`, host variables and [Homebridge secrets](../reference/secrets.md#homebridge-secrets).

```sh
ansible-playbook -i "${INVENTORY:?}" playbooks/apps.yml -l "${TARGET:?}" --tags homebridge
```

Take an encrypted snapshot after UI changes and before replacing the config. Keep the age key in the private password manager. The template is not a backup of UI settings, plugins or pairings. Keep both files out of logs and Git.

To compare without restarting Homebridge, render a root-only candidate and compare bytes without printing values. `cmp` exits 0 for identical files, 1 for differences and otherwise indicates an error.

```sh
ansible-playbook -i "${INVENTORY:?}" playbooks/apps.yml -l "${TARGET:?}" --tags homebridge -e homebridge_render_only=true
ssh "${SSH_HOST:?}" 'sudo cmp -s ~/homebridge/homebridge/config.json ~/homebridge/homebridge/config.json.candidate'
```

After checking the result, remove the candidate:

```sh
ssh "${SSH_HOST:?}" 'sudo rm -f ~/homebridge/homebridge/config.json.candidate'
```

If the files differ, prefer selective UI edits. To **replace the entire file**, first reconcile UI changes and verify the bridge IDs and PIN privately. This renders again from current inputs, not from the candidate, and can restart Homebridge. Never set the replacement flag in inventory.

```sh
ansible-playbook -i "${INVENTORY:?}" playbooks/apps.yml -l "${TARGET:?}" --tags homebridge -e homebridge_replace_config=true
```

### Home Assistant

Edit `roles/apps/homeassistant/templates/configuration.yaml.j2`, not the deployed `configuration.yaml`. Each play overwrites the file and restarts Home Assistant if it changed. Review the diff privately, then repeat without `--check --diff` to apply.

```sh
ansible-playbook -i "${INVENTORY:?}" playbooks/apps.yml -l "${TARGET:?}" --tags homeassistant --check --diff
```

After a rebuild, enable IP bans and set the login attempt threshold to 5 under **Settings > System > Network**.

### Scrypted

For camera isolation, deployment and recording checks, see [Scrypted camera](../runbooks/scrypted-camera.md).

## Network

Verify the host's DHCP reservation against the active interface's MAC address in the private site configuration. Use the configured DNS name for the dashboard. Keep the reserved address for [DNS failure and recovery](../runbooks/home-display.md#if-a-name-stops-working).

On cloud-init hosts, use the hostname role rather than editing `/etc/hosts` alone. It also writes `/etc/cloud/cloud.cfg.d/99-fqdn.cfg` so the name survives a reboot.

## Rebuild

Follow [Rebuild an existing host](../runbooks/bootstrap.md#rebuild-an-existing-host): back up, rehearse, reimage, run the plays and restore Homebridge.
