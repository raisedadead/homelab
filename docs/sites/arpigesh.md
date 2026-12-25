# Site operations

This page shows the live state of the site and how to operate it.

## Current state

The Raspberry Pi 5 runs 64-bit Debian 13 from an ext4 NVMe root filesystem. It uses Wi-Fi at `192.168.1.200`. Before you use Ethernet, reserve this address for the Ethernet card on the router.

| Service | State |
| --- | --- |
| Home Assistant | 2026.12.2, at `https://homeassistant.home.mrugesh.net` and HTTP port `8123`. |
| Homebridge | 2.6.0, image `2026-12-22`, at `https://homebridge.home.mrugesh.net`. HTTPS port `8581` presents a self-signed certificate. |
| HTTPS proxy | Traefik 3.8.3 with one Let's Encrypt certificate. |
| Landing page | Caddy 2.11.9, at `https://home.mrugesh.net`. |
| DNS for [away access](../runbooks/away-access.md) | dnsmasq, on Tailscale only. |

Home Assistant and Homebridge use Compose host networking and persistent bind mounts. Their backend ports bind on all addresses. The default Docker bridge is off. Give each container `network_mode: host`.

The WiZ bulbs send their changes to UDP port `38900`, and Home Assistant listens there. The WiZ plugin of Homebridge asks the bulbs instead, and uses port `38901`.

## Main app for each device

Each kind of device has one main app. Add, name and automate the device there. For the role of Home Assistant, see [what it is for](../reference/home-assistant.md#what-home-assistant-is-for).

| Kind of device | Main app | Also in |
| --- | --- | --- |
| WiZ bulbs | Homebridge | Home Assistant |
| Elgato Key Lights | Homebridge | Home Assistant |
| Xiaomi Yeelight lamps | Homebridge | Home Assistant |
| Google speakers | Home Assistant | — |
| Android TV | Home Assistant | — |
| Weather | Home Assistant | — |
| Apple TV | Apple Home | — |

## Names at home and over Tailscale

- `https://homeassistant.home.mrugesh.net` opens Home Assistant, and `https://homebridge.home.mrugesh.net` opens Homebridge.
- The bare name `https://home.mrugesh.net` opens the [landing page](../runbooks/landing-page.md).
- HTTP goes to HTTPS, and an unknown name gives `404`.
- With Tailscale off, public DNS and the router answer the names with the home address of the Pi. The records are not proxied.
- With Tailscale on, the names also open away from home, through [away access](../runbooks/away-access.md).
- Ports `8123` and `8581` stay open at home, as the way in when the proxy is down.

To deploy, check or repair the names, use the [HTTPS names runbook](../runbooks/https-names.md).

## Service changes

Run from `ansible/`, where [strict SSH](../runbooks/bootstrap.md#strict-ansible-ssh) applies. Verify the [direct LAN SSH destination](../runbooks/bootstrap.md#2-first-contact-over-the-lan). In the `ssh` commands, replace `<SSH user>` and `<LAN address>` with the SSH user and the verified Pi address, not a tailnet alias. On a new or rebuilt host, also add `-e "ansible_host=<LAN address>"` to the plays.

### Homebridge

Use the [Homebridge runbook](../runbooks/homebridge.md) to deploy, add a device or a plugin, check, repair, undo and restore.

### Home Assistant

Ansible owns Compose and `configuration.yaml`; edit `roles/apps/homeassistant/templates/configuration.yaml.j2`, not the deployed copy. The role restarts HA when that file changes, removes legacy `http.yaml` and seeds automations, scripts and scenes only when missing. Preserve UI-managed state in the config mount.

The live [HTTP server settings](https://www.home-assistant.io/integrations/http/) are UI-managed, with no YAML `http:` block in the template. Before applying, back up the current config, reconcile any settings still needed from legacy `http.yaml`, and confirm the [proxy settings](#home-assistant-proxy-settings). Do not add proxy YAML.

On a provisioned host, review the dry-run diff privately:

**Not run**

```sh
ansible-playbook playbooks/apps.yml -l home --tags homeassistant --check --diff
```

Apply only after reconciling the HTTP settings and approving the diff:

**Not run**

```sh
ansible-playbook playbooks/apps.yml -l home --tags homeassistant
```

**You see:** `unreachable=0` and `failed=0` in the play recap.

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

Follow [Rebuild an existing host](../runbooks/bootstrap.md#rebuild-an-existing-host). Do not erase the boot drive until every enabled app has a verified, recoverable backup and a known restore destination.
