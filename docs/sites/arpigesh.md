# Site operations

## Current state

The Raspberry Pi 5 runs 64-bit Debian 13 from an ext4 NVMe root filesystem. Wi-Fi carried the only IPv4 default route; NetworkManager used automatic IPv4 at the expected reserved address. The reservation is reported, not verified on the router. Check it against the active interface's MAC, especially before moving to Ethernet. Direct LAN SSH worked with the known host key.

| Service | Observed |
| --- | --- |
| Home Assistant | 2026.12.2. Direct HTTP GET on port `8123` returned `200` from the Mac and on Pi loopback. Use the [native dashboard](../reference/home-assistant.md#native-dashboard). |
| Homebridge | 2.5.1. Docker reported healthy. Direct UI port `8581` gave an empty HTTP reply and presented a self-signed certificate over HTTPS. Its loopback IP SAN verified offline with the exact leaf as trust anchor; that did not verify the running UI through a proxy. |
| Scrypted | Optional; the expected container was absent. See the [camera runbook](../runbooks/scrypted-camera.md). |
| Caddy | Caddy and the legacy gateway run as separate Compose projects. The proxy config and CA state live under the trial directory, which also holds the gateway's Unix socket, not a Docker socket. The HA HTTPS endpoint uses a short-lived private CA certificate that the Mac trusts but a public CA bundle rejects. That does not establish iPhone or iPad trust. |

Home Assistant and Homebridge use Compose host networking and persistent bind mounts. Their backend ports bind on all addresses; Caddy does not protect direct access.

## LAN HTTPS target — not deployed

- **Names and DNS.** Keep the router's advertised DNS. Preserve the deployed `ha.lan.<domain>` name and its working HTTPS route, and keep the DNS-only `home.<domain>` management alias at its private target during transition. If the router supports exact local records, have it answer `homeassistant.lan.<domain>` and `homebridge.lan.<domain>` with the reserved Pi IPv4. No wildcard, custom client resolver, zone forwarding or Pi DNS, even as secondary. If exact records are unsupported, stop; leave the existing setup in place.
- **Certificates.** Use public ACME DNS-01 for `homeassistant.lan.<domain>` and `homebridge.lan.<domain>` only. Delegate only their challenge records with scoped credentials. No wildcard certificate, public app addresses or port forwards. Persist Caddy's issuer state and monitor expiry.
- **Proxy.** Use separate host-networked Caddy with its own config and issuer storage, a LAN IPv4 listener on `443` and no trial socket. Match the same two exact hostnames on that listener. Proxy HA to HTTP `127.0.0.1:8123`; HA must trust forwarded headers only from `127.0.0.1`. Keep Homebridge on HTTPS `127.0.0.1:8581`. Independently verify its self-signed leaf over the trusted admin connection, then configure Caddy to trust that leaf and verify the loopback IP. If the leaf changes or verification fails, leave the route unavailable until reverified. The [away design](../reference/tailscale.md#serve) uses private Serve to HA loopback and a separate admin Serve port to Caddy's loopback admin listener, which applies the same Homebridge TLS check.
- **Access gates.** On LAN `443`, restrict the HA virtual host to trusted clients and Homebridge to admins, including when a client changes the requested name on the same IP. Keep the verified direct LAN admin recovery route; deny direct backend ports on both IPv4 and IPv6 to non-admin clients. Check ordinary SSH and Tailscale SSH separately: prove intended admin access and non-admin denials wherever each is reachable. Prove untrusted clients cannot reach either app or SSH and trusted non-admins cannot reach Homebridge by HTTPS or directly.
- **Client gates.** On each iPhone and iPad, set the Companion internal URL to `https://homeassistant.lan.<domain>` and select home Wi-Fi; test the external Serve HTTPS URL away on the personal tailnet. Verify URL selection, hostname and public trust without prompts, HA app login and dashboard updates, and Homebridge admin login. On the LAN, start with cold DNS caches and internet disconnected: prove the two exact answers and working HTTPS, and verify ordinary DNS still goes to the router. Online DNS-only answers do not prove offline access. Test with Tailscale off, personal and another profile where applicable; stop on any failing client. Keep discovery and existing pairings working.

Back up the working Caddy config and CA state. Follow the [trial retirement runbook](../runbooks/retire-trial.md); do not remove the trial until independent HA HTTPS works on the required clients.

## Service changes

From `ansible/`, define [`strict_play`](../runbooks/bootstrap.md#strict-ansible-ssh) and verify the [direct LAN SSH destination](../runbooks/bootstrap.md#2-first-contact-over-the-lan). Set `INVENTORY` to the private inventory path, `LAB_HOST` to its single target, `LAB_USER` to the SSH user and `LAN_ADDRESS` to the verified Pi address, not a tailnet alias.

### Homebridge

Save changes in the Homebridge UI. A normal deploy preserves `config.json`, including a restored copy. Only a missing file is seeded from `roles/apps/homebridge/templates/config.json.j2`, host variables and [Homebridge secrets](../reference/secrets.md#homebridge-secrets).

```sh
strict_play playbooks/apps.yml -i "${INVENTORY:?}" -l "${LAB_HOST:?}" -e "ansible_host=${LAN_ADDRESS:?}" --tags homebridge
```

Take an [encrypted snapshot](../reference/home-assistant.md#encrypted-snapshots) after UI changes and before replacing the config. Keep the age key in the private password manager. A template is not a backup of plugins, pairings or UI settings. Keep config and candidate files out of logs and Git.

To compare without restarting Homebridge, render a root-only candidate and compare bytes without printing values. `cmp` exits 0 for identical files, 1 for differences and otherwise indicates an error.

```sh
strict_play playbooks/apps.yml -i "${INVENTORY:?}" -l "${LAB_HOST:?}" -e "ansible_host=${LAN_ADDRESS:?}" --tags homebridge -e homebridge_render_only=true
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
strict_play playbooks/apps.yml -i "${INVENTORY:?}" -l "${LAB_HOST:?}" -e "ansible_host=${LAN_ADDRESS:?}" --tags homebridge -e homebridge_replace_config=true
```

### Home Assistant

Ansible owns Compose and `configuration.yaml`; edit `roles/apps/homeassistant/templates/configuration.yaml.j2`, not the deployed copy. The role restarts HA when that file changes, removes legacy `http.yaml` and seeds automations, scripts and scenes only when missing. Preserve UI-managed state in the config mount.

The live [HTTP server settings](https://www.home-assistant.io/integrations/http/) are UI-managed, with no YAML `http:` block in the template. Before applying, back up the current config, reconcile any settings still needed from legacy `http.yaml`, and confirm the UI enables forwarded headers with exactly `127.0.0.1` trusted. Do not add proxy YAML.

On a provisioned host, review the dry-run diff privately:

```sh
strict_play playbooks/apps.yml -i "${INVENTORY:?}" -l "${LAB_HOST:?}" -e "ansible_host=${LAN_ADDRESS:?}" --tags homeassistant --check --diff
```

Apply only after reconciling the HTTP settings and approving the diff:

```sh
strict_play playbooks/apps.yml -i "${INVENTORY:?}" -l "${LAB_HOST:?}" -e "ansible_host=${LAN_ADDRESS:?}" --tags homeassistant
```

Verify direct LAN HTTP and existing HTTPS. Roll back to the saved working config and UI settings if either fails.

After a rebuild, in **Settings > System > Network > HTTP server**, turn on **Enable IP banning**, turn off **Unlimited login attempts**, and set **Login attempts before ban** to **5**. Set this in the UI, not in the template.

## Rebuild

Follow [Rebuild an existing host](../runbooks/bootstrap.md#rebuild-an-existing-host). Do not erase the boot drive until every enabled app has a verified, recoverable backup and a known restore destination. Verify the LAN SSH host key, restore the full mounts after provisioning and before starting the apps, then verify integrations, history and existing pairings. On cloud-init hosts use the hostname role, not a standalone `/etc/hosts` edit; it also writes `99-fqdn.cfg` when the cloud-init config directory exists.
