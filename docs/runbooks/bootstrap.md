# Bootstrap New Host

Use Raspberry Pi Imager, 1Password and the [Ansible setup](ansible-playbooks.md#setup). Set `INVENTORY` to the intended inventory path, `LAB_HOST` to its one target and `LAB_USER` to the SSH user. The Mac's public key must also belong to an account listed in `default_github_users`.

### Strict Ansible SSH

`ansible/ansible.cfg` makes Ansible reject unknown or changed host keys. The plays share one SSH connection, which closes 10 minutes after its last use. Run the plays below from `ansible/`: Ansible reads that file from the current directory. A separate inventory needs the same `ansible_ssh_args` as `inventories/arpigesh/group_vars/all/main.yml`.

## Quick start

### 1. Flash the card with Raspberry Pi Imager

Select the board and Raspberry Pi OS Lite (64-bit). For NVMe, use an NVMe-to-USB adapter or the Pi's Network Install (Ethernet, monitor and USB keyboard; hold Shift at power-on). Review all saved Imager settings: hostname, time zone, Wi-Fi country and network, local user and password. Enable public-key-only SSH with the Mac's public key. There is no default `pi` login.

### 2. First contact over the LAN

Set `LAN_ADDRESS` to the Pi's direct LAN address. At the Pi's console, read the system SSH fingerprint with `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`. Compare the known-hosts entry for that exact address or check the enrollment prompt before accepting:

```bash
ssh -S none -o StrictHostKeyChecking=ask "${LAB_USER:?}@${LAN_ADDRESS:?}" hostname
```

Stop on an unexpected key. A router lease or DNS answer does not prove identity. For a new or rebuilt host, use this verified direct LAN SSH endpoint until the apps are deployed and checked, even after tailnet enrollment.

Later plays connect to the inventory's `ansible_host`, which is `home.<domain>` for `home`. Set `HOST_NAME` to it and enroll that name too, with the same fingerprint check:

```bash
ssh -S none -o StrictHostKeyChecking=ask "${LAB_USER:?}@${HOST_NAME:?}" hostname
```

### 3. Run the plays

Add the host to the private inventory and review its host variables and app groups. From `ansible/`, run:

```bash
ansible-playbook playbooks/bootstrap.yml -i "${INVENTORY:?}" -l "${LAB_HOST:?}" -e "ansible_host=${LAN_ADDRESS:?}" --ask-become-pass
ansible-playbook playbooks/services.yml -i "${INVENTORY:?}" -l "${LAB_HOST:?}" -e "ansible_host=${LAN_ADDRESS:?}"
```

Bootstrap fixes locale warnings and configures passwordless sudo. Services joins the tailnet; approve the 1Password read of the [one-time auth key](../reference/secrets.md#make-a-new-key). Check for pending exit-node approval if required. Services also deploys the [HTTPS names](https-names.md), so approve the read of the [proxy DNS token](../reference/secrets.md#proxy-dns-token). For a new host, [deploy the apps](#deploy-the-apps). For a rebuild, **do not run `site.yml` or `apps.yml` before restoring data**: either can start Home Assistant and Homebridge.

## Rebuild an existing host

**Do not erase the drive until every enabled app has a verified, recoverable backup and a known restore destination.** Use the following order: back up and rehearse, reimage and run base and service plays, restore, then deploy apps.

### Back up each enabled app

1. Reconcile the live apps with `<app>_stack` membership and `deploy_apps` in the exact target inventory. Verify the source's [direct LAN SSH key](#2-first-contact-over-the-lan), active interface and address method, and any DHCP reservation. Do not assume Wi-Fi.
2. Record live Compose settings, image versions and digests, and actual `docker inspect` mounts. Resolve each replacement mount from its inventory and Compose:

   | App | Container mount | Replacement host path |
   |---|---|---|
   | Home Assistant | `/config` | `homeassistant_config_dir` |
   | Homebridge | `/homebridge` | `homebridge_deploy_dir/homebridge` |
   | Scrypted | `/server/volume` | `scrypted_deploy_dir/volume` |

3. Stop the apps. Copy the full mounts, including dotfiles, preserving numeric owners and permissions. Include HA `.storage`, custom integrations and recorder data, Homebridge `persist/`, `accessories/`, `node_modules/` and UI backups, and all of Scrypted `volume/`. Back up required external stores and extra mounts too. Use a fresh private directory (`0700`) on encrypted storage outside Git. Set `BACKUP_DIR` to it and substitute the source path and a distinct archive name for each mount:

   ```bash
   umask 077
   ssh -S none -T -o StrictHostKeyChecking=yes "${LAB_USER:?}@${LAN_ADDRESS:?}" \
     'sudo -n tar --numeric-owner -czf - -C /path/to/source-mount .' \
     > "${BACKUP_DIR:?}/app.tgz"
   ```

4. Discard partial archives. Extract each on private encrypted storage and compare file inventory, contents, owners and modes against the stopped source. Check required state; matching Homebridge pairing counts alone is not enough. Verify archive checksums and keep a second encrypted copy. If the apps restart before the wipe, take and verify a fresh stopped copy. [Encrypted configuration snapshots](../reference/home-assistant.md#encrypted-snapshots) are optional and do not replace these backups.

### Rehearse before erasing

Use an isolated Debian trixie ARM64 OrbStack guest with a separate inventory, the same enabled apps, and fictional settings. No live data, HomeKit identities, tailnet join or production direnv settings. Use cloud-init to set the SSH user, public key and passwordless sudo. Enroll the guest key using its console fingerprint. In a clean shell, put `ansible/.venv/bin` on `PATH`, change to `ansible/` and target only that guest. Run bootstrap with `--skip-tags hostname`, services with `--skip-tags tailscale-configure,traefik`, then apps. Require no failed or unreachable hosts and check each app starts. This verifies provisioning, not real app recovery. Remove the disposable guest when done.

### Reimage and enroll

1. Power off over verified LAN SSH and wait for the Pi to stop. Remove the old machine from the Tailscale Admin Console to free its name.
2. [Reimage](#1-flash-the-card-with-raspberry-pi-imager) with the same site settings. If SSH was skipped, enable it from the Pi console with `sudo systemctl enable --now ssh`.
3. Check the replacement address and fingerprint at the console. Remove the stale known-hosts entries with `ssh-keygen -R "${LAN_ADDRESS:?}"` and `ssh-keygen -R "${HOST_NAME:?}"` only for the confirmed replacement. Repeat [first contact](#2-first-contact-over-the-lan) and run only the [bootstrap and services plays](#3-run-the-plays).

### Restore app data before first start

Keep all app containers stopped. Create the resolved destination mounts as empty directories. Verify the LAN endpoint and each destination path. Restore from the verified archives without leaving a plaintext tarball on the host:

```bash
ssh -S none -T -o StrictHostKeyChecking=yes "${LAB_USER:?}@${LAN_ADDRESS:?}" \
  'sudo -n tar --numeric-owner -xzpf - -C /path/to/destination-mount' \
  < "${BACKUP_DIR:?}/app.tgz"
```

Restore external state and check the extracted data, ownership and modes before starting anything. Keep rollback copies; never run two copies with the same HomeKit identity. Do not overlay a configuration snapshot on a full restore. For config-only recovery, [restore a verified snapshot](../reference/home-assistant.md#restore-a-snapshot) and recover omitted state before starting.

### Deploy the apps

Unlock 1Password and run from `ansible/` with direnv allowed. Homebridge keeps a restored `config.json` unless replacement is requested. Home Assistant writes managed `configuration.yaml` and removes legacy `http.yaml`; reconcile needed local settings before deploying.

```bash
ansible-playbook playbooks/apps.yml -i "${INVENTORY:?}" -l "${LAB_HOST:?}" -e "ansible_host=${LAN_ADDRESS:?}"
```

Check HA integrations, automations and expected history; existing Homebridge Apple Home pairings; and Scrypted's camera and HomeKit function, as applicable. Stop on missing state; do not initialize or re-pair around a bad restore.

## Troubleshooting

- **SSH refused:** Check the address and whether SSH is enabled at the console. Do not remove host keys to fix a refused connection.
- **Tailscale join failed:** Unlock 1Password and [test the key without printing it](../reference/secrets.md#test-the-key-without-showing-it). Replace an expired or used key and rerun only the services play.
- **HA startup timeout:** Check the container before retrying; the role waits 120 seconds for HA's port, and first start may take longer.
