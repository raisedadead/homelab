# Site operations

## Current state

The Raspberry Pi 5 runs 64-bit Debian 13 from an ext4 NVMe root filesystem. Wi-Fi carried the only IPv4 default route; NetworkManager used automatic IPv4 at the expected reserved address. The reservation is reported, not verified on the router. Check it against the active interface's MAC, especially before moving to Ethernet. Direct LAN SSH worked with the known host key.

| Service | Observed |
| --- | --- |
| Home Assistant | 2026.12.2. `https://homeassistant.home.mrugesh.net` and HTTP port `8123` return `200`. Use the [native dashboard](../reference/home-assistant.md#native-dashboard). |
| Homebridge | 2.5.1. Docker reports healthy. `https://homebridge.home.mrugesh.net` returns `200`. HTTPS port `8581` presents a self-signed certificate. |
| Scrypted | Optional; the expected container was absent. See the [camera runbook](../runbooks/scrypted-camera.md). |
| HTTPS proxy | Traefik 3.8.3 with one Let's Encrypt certificate. |

Home Assistant and Homebridge use Compose host networking and persistent bind mounts. Their backend ports bind on all addresses.

## Names on the home network

- `https://homeassistant.home.mrugesh.net` opens Home Assistant, and `https://homebridge.home.mrugesh.net` opens Homebridge.
- HTTP goes to HTTPS, and an unknown name gives `404`.
- Public DNS and the router answer the names with the home address of the Pi. The records are not proxied.
- Ports `8123` and `8581` stay open at home, as the way in when the proxy is down.
- Away access by these names is not set up.

To deploy, check or repair the names, use the [HTTPS names runbook](../runbooks/https-names.md).

## Service changes

Run from `ansible/`, where [strict SSH](../runbooks/bootstrap.md#strict-ansible-ssh) applies. Verify the [direct LAN SSH destination](../runbooks/bootstrap.md#2-first-contact-over-the-lan). Set `INVENTORY` to the private inventory path, `LAB_HOST` to its single target, `LAB_USER` to the SSH user and `LAN_ADDRESS` to the verified Pi address for the direct `ssh` commands, not a tailnet alias. On a new or rebuilt host, also add `-e "ansible_host=${LAN_ADDRESS:?}"` to the plays.

### Homebridge

A new `homebridge_version` in the repository takes effect at the next `site.yml` or `apps.yml` run, which replaces the container. Take an [encrypted snapshot](../reference/home-assistant.md#encrypted-snapshots) first.

Save changes in the Homebridge UI. A normal deploy preserves `config.json`, including a restored copy. Only a missing file is seeded from `roles/apps/homebridge/templates/config.json.j2`, host variables and [Homebridge secrets](../reference/secrets.md#homebridge-secrets).

```sh
ansible-playbook playbooks/apps.yml -i "${INVENTORY:?}" -l "${LAB_HOST:?}" --tags homebridge
```

Take an [encrypted snapshot](../reference/home-assistant.md#encrypted-snapshots) after UI changes and before replacing the config. Keep the age key in the private password manager. A template is not a backup of plugins, pairings or UI settings. Keep config and candidate files out of logs and Git.

To compare without restarting Homebridge, render a root-only candidate and compare bytes without printing values. `cmp` exits 0 for identical files, 1 for differences and otherwise indicates an error.

```sh
ansible-playbook playbooks/apps.yml -i "${INVENTORY:?}" -l "${LAB_HOST:?}" --tags homebridge -e homebridge_render_only=true
ssh -S none -o StrictHostKeyChecking=yes "${LAB_USER:?}@${LAN_ADDRESS:?}" \
  'sudo cmp -s ~/homebridge/homebridge/config.json ~/homebridge/homebridge/config.json.candidate'
```

After checking the result, remove the candidate:

```sh
ssh -S none -o StrictHostKeyChecking=yes "${LAB_USER:?}@${LAN_ADDRESS:?}" \
  'sudo rm -f ~/homebridge/homebridge/config.json.candidate'
```

If the files differ, prefer selective UI edits. To **replace the entire file**, first reconcile UI changes and verify the bridge IDs and PIN privately. This renders again from current inputs, not from the candidate, and can restart Homebridge. Never set the replacement flag in inventory.

```sh
ansible-playbook playbooks/apps.yml -i "${INVENTORY:?}" -l "${LAB_HOST:?}" --tags homebridge -e homebridge_replace_config=true
```

### Home Assistant

Ansible owns Compose and `configuration.yaml`; edit `roles/apps/homeassistant/templates/configuration.yaml.j2`, not the deployed copy. The role restarts HA when that file changes, removes legacy `http.yaml` and seeds automations, scripts and scenes only when missing. Preserve UI-managed state in the config mount.

The live [HTTP server settings](https://www.home-assistant.io/integrations/http/) are UI-managed, with no YAML `http:` block in the template. Before applying, back up the current config, reconcile any settings still needed from legacy `http.yaml`, and confirm the [proxy settings](#home-assistant-proxy-settings). Do not add proxy YAML.

On a provisioned host, review the dry-run diff privately:

```sh
ansible-playbook playbooks/apps.yml -i "${INVENTORY:?}" -l "${LAB_HOST:?}" --tags homeassistant --check --diff
```

Apply only after reconciling the HTTP settings and approving the diff:

```sh
ansible-playbook playbooks/apps.yml -i "${INVENTORY:?}" -l "${LAB_HOST:?}" --tags homeassistant
```

Verify direct LAN HTTP. Roll back to the saved working config and UI settings if it fails.

### Home Assistant proxy settings

Set these in the UI, not in the template. Set them again after a rebuild without a full restore.

> [!WARNING]
> Home Assistant restarts when you save. If you do not confirm the new settings within 5 minutes, it [goes back to the old ones](https://www.home-assistant.io/integrations/http/).

In **Settings > System > Network**:

1. Under **HTTP server**, turn on **Trust X-Forwarded-For**.
2. Set **Trusted proxies** to `127.0.0.1` only.
3. Turn on **Enable IP banning**.
4. Turn off **Unlimited login attempts**.
5. Set **Login attempts before ban** to **5**.
6. Save, and wait for the restart. Log in again as an administrator, and confirm the new settings.
7. When the [HTTPS names](../runbooks/https-names.md) work, set **Local network** under **Home Assistant URL** to `https://homeassistant.home.mrugesh.net`.

## Rebuild

Follow [Rebuild an existing host](../runbooks/bootstrap.md#rebuild-an-existing-host). Do not erase the boot drive until every enabled app has a verified, recoverable backup and a known restore destination. Verify the LAN SSH host key, restore the full mounts after provisioning and before starting the apps, then verify integrations, history and existing pairings. On cloud-init hosts use the hostname role, not a standalone `/etc/hosts` edit; it also writes `99-fqdn.cfg` when the cloud-init config directory exists.
