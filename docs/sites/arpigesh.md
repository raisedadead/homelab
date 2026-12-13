# Arpigesh

Primary site (home).

## Hardware

### DeskPi Super6C Cluster

| Slot | Module | Hostname | Services |
| ---- | ------ | -------- | -------- |
| 1    | CM4    | TBD      | TBD      |
| 2    | CM4    | TBD      | TBD      |
| 3    | CM4    | TBD      | TBD      |
| 4    | CM4    | TBD      | TBD      |
| 5    | CM4    | TBD      | TBD      |
| 6    | CM4    | TBD      | TBD      |

### Standalone Devices

| Device         | Storage    | Hostname | OS                                          | Services                   |
| -------------- | ---------- | -------- | ------------------------------------------- | -------------------------- |
| Raspberry Pi 5 | NVMe drive | `home`   | Raspberry Pi OS Lite 64-bit (Debian trixie) | Homebridge, Home Assistant |

#### Raspberry Pi 5

- Model: Raspberry Pi 5 Model B Rev 1.1, 15 GiB usable memory
- Boots from a 238.5 GiB NVMe drive
- Uses the onboard Wi-Fi
- Uses the Ethernet port only for Network Install
- Hostname: `home.lan.mrugesh.net`. The hostname role writes it to `/etc/hosts` and to `/etc/cloud/cloud.cfg.d/99-fqdn.cfg`, because cloud-init rewrites `/etc/hosts` at each boot.
- Kernel at the rebuild (2026-12-13): `6.18.65+rpt-rpi-2712`

## Services

### Homebridge

- **Host**: `home`
- **Container**: `homebridge/homebridge:2026-12-11` (pinned in the role defaults; Renovate updates it)
- **Access**: Tailscale MagicDNS
- **Purpose**: HomeKit bridge for non-HomeKit smart devices
- **Web UI**: `https://home:8581` (self-signed certificate)
- **Config**: the role renders `config.json` from `roles/apps/homebridge/templates/config.json.j2`. The other values are in `host_vars/home.yml`. The PIN, the Xiaomi tokens and the bridge IDs come from 1Password: see [Secrets](../reference/secrets.md#homebridge-secrets).
- **Deploy**: in `ansible/`, run `ansible-playbook playbooks/apps.yml -l home --tags homebridge`.

Do not change the config in the Web UI. The next play writes over `config.json`. Change the template or `host_vars/home.yml`, then run the play.

### Home Assistant

- **Host**: `home`
- **Container**: `ghcr.io/home-assistant/home-assistant:2026.12.2` (pinned in the role defaults)
- **Access**: Tailscale MagicDNS
- **Purpose**: Dashboards. Apple Home, through Homebridge, controls the lights and holds the automations.
- **Web UI**: `http://home:8123`
- **Disk writes**: recorder `commit_interval: 30`
- **HTTP settings**: in the UI, under Settings > System > Network, not in `configuration.yaml`. After a rebuild, turn on the IP ban and set the login attempts threshold to 5 there.
- **Config**: every play writes `configuration.yaml` from `roles/apps/homeassistant/templates/configuration.yaml.j2`. When the file changes, the play restarts Home Assistant.
- **Deploy**: in `ansible/`, run `ansible-playbook playbooks/apps.yml -l home --tags homeassistant --check --diff` first. Read the diff, then run the same command without `--check --diff`.

Do not change `configuration.yaml` on `home`. The next play writes over it. Change the template, then run the play.

### Scrypted (paused)

Scrypted is off since the 2026-11-23 rebuild. `home` is not in `scrypted_stack`. The data is in the backup on the Mac. To bring it back, add `home` to `scrypted_stack` again.

- **Host**: `home`
- **Container**: `ghcr.io/koush/scrypted:v0.143.0`
- **Access**: Tailscale MagicDNS (admin only)
- **Purpose**: RTSP -> HomeKit + HSV
- **Web UI**: `https://home:10443`
- **Runbook**: [Scrypted Camera](../runbooks/scrypted-camera.md)

## Network

- LAN: `192.168.1.200/24` on `wlan0` (onboard Wi-Fi; address from DHCP, with a router reservation on the Wi-Fi MAC)
- Tailscale: Connected (`home`, tag `tag:services`); offers exit node
- Subnet `192.168.1.0/24` — reserve `.201` for the play-area camera phone
- Camera node: Nothing Phone 1 (`192.168.1.201`, Android IP Webcam, RTSP source) — LAN-only, zero WAN egress
- Apple TV home hub — HomeKit Secure Video E2E to iCloud+

## Ansible Inventory

```yaml
# inventories/arpigesh/hosts.yml
all:
  children:
    standalone:
      hosts:
        home:
          ansible_host: home
    homebridge_stack:
      hosts:
        home:
    homeassistant_stack:
      hosts:
        home:
    scrypted_stack:
      hosts: {}
```

## Rebuild

Follow [Rebuild an existing host](../runbooks/bootstrap.md#rebuild-an-existing-host) in the bootstrap runbook: back up, rehearse, flash with Raspberry Pi Imager, run the plays, restore Homebridge.
